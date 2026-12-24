#!/usr/bin/env bash
# check-surface-version-bump.sh - The PR-side half of Anvil's installed-surface
# VERSION discipline (issues #1152, #1708): a PR must leave the version alone,
# and this reports whether the post-merge writer will bump it for the PR.
#
# Why VERSION matters: `scripts/install-anvil.sh` copies Anvil's skills,
# framework lib, templates, roles, and agents into every consumer's `.anvil/` +
# `.claude/` + `.agents/` trees at install time, and NOTHING refreshes those
# copies afterwards short of re-running the installer or
# `.anvil/scripts/resync-installed.sh` (#894). The only mechanical signal a
# consumer has that its installed copies are behind is a VERSION comparison:
# `install-anvil.sh` reads `VERSION` at install time and records it in
# `.anvil/install-metadata.json`, and every downstream "am I current?" check
# (`/repo:update-tools`, fleet drift tooling) diffs against it. So every change
# to the installed surface must move VERSION (#1152).
#
# Why the PR no longer moves it (#1708): VERSION is one monotonic number, so two
# open PRs that both bumped it chose the same value, and whichever merged second
# had to be rebased, re-bumped and re-reviewed. PR #1685 lost five Doctor ->
# Judge cycles that way with no code finding after the first. The bump now
# happens once, on `main`, after the merge: `scripts/post-merge-release.sh`
# (run by `.github/workflows/post-merge-release.yml`) bumps VERSION for every
# merged change to the watched surface that does not carry the marker below.
# Nothing a PR writes can collide with a sibling's, so this check's verdict
# depends on the PR's own diff alone and does not go stale when `main` moves.
#
# What this script checks: the PR's own diff, from merge-base(--base, --head)
# to --head, must not change the version VALUE in any version-bearing file
# (VERSION, CLAUDE.md, pyproject.toml, README.md -- the set
# `scripts/version.sh` manages). Values are compared, not files, so an
# unrelated edit to CLAUDE.md or README.md passes. It then reports, without
# failing, what the writer will do: no surface change, a bump, or no bump
# because the marker is present.
#
# Why an anvil-owned script rather than the vendored
# `.loom/scripts/check-defaults-version-bump.sh`: that script hardcodes loom's
# `defaults/` tree and loom's version-bearing files, and it is a vendored copy
# refreshed wholesale by `.loom/scripts/resync-installed.sh` -- an edit there
# survives until the next resync and then vanishes. Its `--forbid-bump` mode
# (loom#7743) is the model for the check above.
#
# Usage:
#   check-surface-version-bump.sh --base <ref> [--head <ref>]
#     --base <ref>   Required base-branch ref (CI: its tip at event time).
#                    Diffs start at its merge base with --head when available,
#                    otherwise at the supplied ref.
#     --head <ref>   Git ref/sha to diff TO. Defaults to HEAD.
#     --tip <ref>    Accepted and ignored. It compared a PR's bumped VERSION
#                    with the base branch's tip (#1508); a PR carries no VERSION
#                    any more, so there is nothing to compare.
#   check-surface-version-bump.sh --classify --base <ref> [--head <ref>]
#                    Print exactly one word and exit 0, skipping the version
#                    check: `none` (no surface change), `exempt` (surface
#                    change with the marker) or `bump` (surface change the
#                    writer must bump for). scripts/post-merge-release.sh calls
#                    this per merged commit, so the PR-time report and the
#                    post-merge decision are the same code.
#   check-surface-version-bump.sh --pr <number> [--repo <owner/repo>] [--remote <name>]
#                    Champion's pre-merge check (#1540): resolve one PR's live
#                    metadata, fetch its head and the base branch fresh, and
#                    run the same check. See "Pre-merge check (--pr)" below.
#     --repo <owner/repo>   Only with --pr. Defaults to $LOOM_REPO, then to
#                    `gh repo view --json nameWithOwner`.
#     --remote <name>       Only with --pr. The git remote to fetch from
#                    (default: origin).
#   check-surface-version-bump.sh --list-paths   # print the watched surface
#   check-surface-version-bump.sh --help
#
# No-surface-change marker: a change to the watched surface that does not alter
# installed behavior (a comment, a skill-local test-only edit, a typo fix)
# declares it with the literal string
#     <!-- loom:no-surface-change -->
# in the PR body or in a commit message on the PR. The writer then skips the
# bump for that merge. Pass the PR body via the PR_BODY environment variable
# (GitHub Actions: `env: PR_BODY: ${{ github.event.pull_request.body }}`); the
# commit-message path needs no extra plumbing beyond --base/--head.
#
# Pre-merge check (--pr, #1540): a sibling merge can no longer invalidate a PR,
# but a PR opened under the old convention can still carry a hand-written bump
# behind a green check that predates this script. --pr evaluates one PR as it
# is NOW. One uncached REST call (`gh api repos/<owner/repo>/pulls/<N>`, never
# a cached read) supplies base.ref, head.sha and the body; PR_BODY is then taken
# from that live body, overriding the environment. `git fetch` refreshes
# <remote>/<base_ref> (refs/heads/<base_ref>:refs/remotes/<remote>/<base_ref>)
# and pulls refs/pull/<N>/head; if the fetched head is not the API's head.sha
# the PR moved mid-check and nothing is evaluated (exit 2). --base is the
# merge-base of the fetched base tip and head.sha. GH_BIN names the gh
# executable (default: gh; tests point it at a stub). Without --pr the script
# makes no gh call and no fetch.
#
# Exit codes:
#   0 - the PR's own diff leaves every version value alone. (--classify: always
#       0 once the refs resolve.)
#   1 - the PR's own diff changes a version value. The message names each file
#       and prints the command that puts the branch back.
#   2 - bad usage (missing/invalid --base or --head). In --pr mode also: a
#       non-numeric --pr, --pr combined with --base/--head/--tip, no gh, a
#       failed API call, a failed fetch, a PR head that moved mid-check, or an
#       unresolvable merge-base. A 2 is "could not evaluate", never a verdict:
#       retry, do not treat it as a version defect.

set -euo pipefail

MARKER='<!-- loom:no-surface-change -->'

# The consumer-visible surface, verified against `scripts/install-anvil.sh`:
#   anvil/lib/                    -> .anvil/anvil/lib/          (SRC_LIB)
#   anvil/skills/<name>/          -> .anvil/skills/<name>/      (per-skill loop)
#   anvil/templates/              -> theme + voice scaffolds    (SRC_STARTER_THEME,
#                                                                SRC_VOICE_DIR)
#   anvil/roles/                  -> .anvil/roles/              (SRC_ROLES, always
#                                                                installed)
#   anvil/agents/                 -> .claude/agents/anvil-*.md  (SRC_AGENTS)
#   anvil/__init__.py             -> .anvil/anvil/__init__.py   (SRC_ANVIL_INIT)
# so the whole `anvil/` tree is watched as one path rather than enumerating
# five siblings that would drift out of date the next time a stage is added.
#
#   scripts/install-anvil.sh      the installer itself: a behavior change here
#                                 changes what a fresh/updated install does even
#                                 when no file under anvil/ moved.
#   scripts/resync-installed.sh   physically copied to
#                                 .anvil/scripts/resync-installed.sh (Stage 8.7,
#                                 #894) -- an installed artifact in its own right.
SURFACE_PATHS=(
  "anvil/"
  "scripts/install-anvil.sh"
  "scripts/resync-installed.sh"
)

# The version-bearing files, and the same set scripts/version.sh manages
# (`version.sh list`). Kept as a literal copy so this script stays
# self-contained; tests/scripts/test_check_surface_version_bump.py pins the two
# lists equal.
VERSION_FILES=(
  "VERSION"
  "CLAUDE.md"
  "pyproject.toml"
  "README.md"
)

BASE=""
HEAD="HEAD"
CLASSIFY=0
PR=""
REPO=""
REMOTE="origin"
PR_MODE=0
REF_FLAG=""

while [[ $# -gt 0 ]]; do
  # Check the flag before consuming its operand. Even a trailing --base
  # with no value is a usage error when --pr supplies the refs.
  case "$1" in
    --pr) PR_MODE=1 ;;
    --base|--head|--tip) REF_FLAG="$1" ;;
  esac
  if [[ "$PR_MODE" -eq 1 && -n "$REF_FLAG" ]]; then
    echo "check-surface-version-bump: --pr cannot be combined with $REF_FLAG (the PR supplies its own refs)." >&2
    exit 2
  fi

  case "$1" in
    --base)
      BASE="${2:-}"
      shift 2
      ;;
    --head)
      HEAD="${2:-}"
      shift 2
      ;;
    --tip)
      echo "check-surface-version-bump: note: --tip is ignored (#1708): a PR no longer carries a VERSION to compare with the base branch." >&2
      shift 2 || shift
      ;;
    --classify)
      CLASSIFY=1
      shift
      ;;
    --pr)
      PR="${2:-}"
      shift 2 || { echo "check-surface-version-bump: --pr expects a pull request number." >&2; exit 2; }
      ;;
    --repo)
      REPO="${2:-}"
      shift 2 || { echo "check-surface-version-bump: --repo expects <owner/repo>." >&2; exit 2; }
      ;;
    --remote)
      REMOTE="${2:-}"
      shift 2 || { echo "check-surface-version-bump: --remote expects a remote name." >&2; exit 2; }
      ;;
    --list-paths)
      printf '%s\n' "${SURFACE_PATHS[@]}"
      exit 0
      ;;
    --help|-h)
      # Header block: lines 2 through the line before `set -euo pipefail`, so
      # the range follows the preamble when it grows. Keep in sync if the
      # preamble ever needs a `set -euo pipefail` line of its own.
      sed -n '2,/^set -euo pipefail$/p' "$0" | sed '$d' | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    *)
      echo "check-surface-version-bump: unknown argument: $1" >&2
      exit 2
      ;;
  esac
done

if [[ "$PR_MODE" -eq 1 ]]; then
  if ! [[ "$PR" =~ ^[0-9]+$ ]]; then
    echo "check-surface-version-bump: --pr expects a pull request number, got '$PR'." >&2
    exit 2
  fi
  GH="${GH_BIN:-gh}"
  if ! command -v "$GH" >/dev/null 2>&1; then
    echo "check-surface-version-bump: --pr needs gh, and GH_BIN='$GH' is not an executable on PATH." >&2
    exit 2
  fi
  REPO="${REPO:-${LOOM_REPO:-}}"
  if [[ -z "$REPO" ]]; then
    REPO="$("$GH" repo view --json nameWithOwner -q .nameWithOwner 2>/dev/null || true)"
  fi
  if ! [[ "$REPO" =~ ^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$ ]]; then
    echo "check-surface-version-bump: could not determine <owner/repo> (got '${REPO}'); pass --repo or set LOOM_REPO." >&2
    exit 2
  fi
  # One uncached REST call; ref, sha and body are separated by a tab and a
  # newline, since a PR body may span lines. `--jq` is built into gh, so this
  # adds no standalone jq dependency. `.body // ""` keeps a bodyless PR from
  # stringifying to the literal "null".
  if ! PR_META="$("$GH" api "repos/${REPO}/pulls/${PR}" --jq '.base.ref + "\t" + .head.sha + "\n" + (.body // "")')"; then
    echo "check-surface-version-bump: could not fetch PR ${REPO}#${PR} through the REST API (API failure, quota, or no such PR). Retry; this is not a VERSION defect." >&2
    exit 2
  fi
  BASE_REF="$(printf '%s\n' "$PR_META" | sed -n '1p' | cut -f1)"
  API_HEAD_SHA="$(printf '%s\n' "$PR_META" | sed -n '1p' | cut -f2)"
  PR_BODY="$(printf '%s\n' "$PR_META" | sed '1d')"
  if [[ -z "$BASE_REF" || ! "$API_HEAD_SHA" =~ ^[0-9a-f]{40}$ ]]; then
    echo "check-surface-version-bump: unexpected PR metadata for ${REPO}#${PR} (base.ref='${BASE_REF}', head.sha='${API_HEAD_SHA}'). Retry; this is not a VERSION defect." >&2
    exit 2
  fi
  # The gate's watched paths and VERSION pathspec are relative to the worktree root.
  if ! root=$(git rev-parse --show-toplevel) || ! cd -- "$root"; then
    echo "check-surface-version-bump: could not enter the worktree root to evaluate PR #${PR}." >&2
    exit 2
  fi
  BASE_TRACKING_REF="refs/remotes/${REMOTE}/${BASE_REF}"
  if ! GIT_TERMINAL_PROMPT=0 git fetch --quiet --no-tags "$REMOTE" "+refs/heads/${BASE_REF}:${BASE_TRACKING_REF}"; then
    echo "check-surface-version-bump: could not fetch refs/heads/${BASE_REF} from remote '${REMOTE}'. Retry; this is not a VERSION defect." >&2
    exit 2
  fi
  if ! BASE_TIP="$(git show-ref --verify --hash "$BASE_TRACKING_REF")"; then
    echo "check-surface-version-bump: could not resolve fetched base ref '$BASE_TRACKING_REF' for PR #${PR}." >&2
    exit 2
  fi
  if ! GIT_TERMINAL_PROMPT=0 git fetch --quiet --no-tags "$REMOTE" "refs/pull/${PR}/head"; then
    echo "check-surface-version-bump: could not fetch refs/pull/${PR}/head from remote '${REMOTE}'. Retry; this is not a VERSION defect." >&2
    exit 2
  fi
  # FETCH_HEAD lists the requested ref first; auto-followed tags, if any, come
  # after it marked not-for-merge.
  FETCHED_HEAD="$(awk '!/not-for-merge/ { print $1; exit }' "$(git rev-parse --git-path FETCH_HEAD)" 2>/dev/null || true)"
  if [[ "$FETCHED_HEAD" != "$API_HEAD_SHA" ]]; then
    echo "check-surface-version-bump: PR #${PR} head moved mid-check (API reported ${API_HEAD_SHA}, fetch returned '${FETCHED_HEAD:-nothing}'); not evaluating a head the API did not describe. Retry." >&2
    exit 2
  fi
  if ! BASE="$(git merge-base "$BASE_TIP" "$API_HEAD_SHA")"; then
    echo "check-surface-version-bump: could not compute the merge-base of ${BASE_TRACKING_REF} (${BASE_TIP}) and PR #${PR} head ${API_HEAD_SHA} (unrelated histories?). Retry; this is not a VERSION defect." >&2
    exit 2
  fi
  HEAD="$API_HEAD_SHA"
fi

if [[ -z "$BASE" ]]; then
  echo "check-surface-version-bump: --base <ref> is required." >&2
  exit 2
fi

if ! git rev-parse --verify --quiet "${BASE}^{commit}" >/dev/null; then
  echo "check-surface-version-bump: base ref '$BASE' not found (not fetched?)." >&2
  exit 2
fi

if ! git rev-parse --verify --quiet "${HEAD}^{commit}" >/dev/null; then
  echo "check-surface-version-bump: head ref '$HEAD' not found." >&2
  exit 2
fi

# Exclude changes that landed only on the base branch after the PR branched.
# --pr already resolved the merge base above. Explicit refs can come from a
# shallow checkout or unrelated histories, so keep the direct diff as fallback.
DIFF_BASE="$BASE"
if [[ "$PR_MODE" -eq 0 ]]; then
  DIFF_BASE="$(git merge-base "$BASE" "$HEAD")" || DIFF_BASE="$BASE"
fi

# --- 1. the PR must not change a version value -------------------------------

# Print the version a version-bearing file carries at a ref, or nothing when the
# file or its version line is absent there. The patterns mirror
# scripts/version.sh's get_version_from_file(). `grep -m 1` reads a here-string,
# so no writer is left blocked on a closed pipe under pipefail (#1577).
version_at() {
  local ref="$1" file="$2" content line=""
  content="$(git show "${ref}:${file}" 2>/dev/null)" || return 0
  case "$file" in
    VERSION)
      line="$(grep -m 1 -E '^[0-9]+\.[0-9]+\.[0-9]+[[:space:]]*$' <<<"$content" || true)"
      ;;
    CLAUDE.md)
      line="$(grep -m 1 -oE 'Anvil Version\*\*: [0-9]+\.[0-9]+\.[0-9]+' <<<"$content" || true)"
      ;;
    pyproject.toml)
      line="$(grep -m 1 -E '^version = "[0-9]+\.[0-9]+\.[0-9]+"$' <<<"$content" || true)"
      ;;
    README.md)
      line="$(grep -m 1 -oE '\*\*Status:\*\* v[0-9]+\.[0-9]+\.[0-9]+' <<<"$content" || true)"
      ;;
  esac
  [[ -n "$line" ]] || return 0
  grep -m 1 -oE '[0-9]+\.[0-9]+\.[0-9]+' <<<"$line" || true
}

if [[ "$CLASSIFY" -eq 0 ]]; then
  VERSION_EDITS=()
  RESTORE_VERSION=""
  for file in "${VERSION_FILES[@]}"; do
    before="$(version_at "$DIFF_BASE" "$file")"
    after="$(version_at "$HEAD" "$file")"
    # A file (or version line) that exists on one side only cannot be compared:
    # adding or retiring a version-bearing file is not a bump.
    [[ -n "$before" && -n "$after" ]] || continue
    [[ -n "$RESTORE_VERSION" ]] || RESTORE_VERSION="$before"
    if [[ "$before" != "$after" ]]; then
      VERSION_EDITS+=("$file: $before -> $after")
    fi
  done

  if [[ "${#VERSION_EDITS[@]}" -gt 0 ]]; then
    echo "check-surface-version-bump: FAIL — this PR changes Anvil's version:" >&2
    echo "" >&2
    for edit in "${VERSION_EDITS[@]}"; do
      echo "  $edit" >&2
    done
    echo "" >&2
    echo "PRs no longer write the version (#1708)." >&2
    echo ".github/workflows/post-merge-release.yml bumps it on main after the merge," >&2
    echo "so two open PRs can never choose the same number. Put this branch's" >&2
    echo "version fields back to where it started:" >&2
    echo "    ./scripts/version.sh set $RESTORE_VERSION" >&2
    echo "    git commit -am \"chore: leave the version bump to the post-merge writer\"" >&2
    echo "" >&2
    echo "If the branch conflicts with the base branch in a version-bearing file," >&2
    echo "merge the base branch first, keep its side of those lines, and run this" >&2
    echo "check again: it will print the value to restore." >&2
    exit 1
  fi
fi

# --- 2. report what the post-merge writer will do -----------------------------

CHANGED_FILES="$(git diff --name-only "$DIFF_BASE" "$HEAD" -- "${SURFACE_PATHS[@]}" 2>/dev/null || true)"

if [[ -z "$CHANGED_FILES" ]]; then
  if [[ "$CLASSIFY" -eq 1 ]]; then
    echo "none"
  else
    echo "check-surface-version-bump: OK — no installed-surface changes in this diff."
  fi
  exit 0
fi

MARKER_SOURCE=""
if [[ -n "${PR_BODY:-}" ]] && grep -qF "$MARKER" <<<"$PR_BODY"; then
  MARKER_SOURCE="the PR body"
elif grep -qF "$MARKER" <<<"$(git log --format=%B "${BASE}..${HEAD}" 2>/dev/null)"; then
  MARKER_SOURCE="a commit message"
fi

if [[ "$CLASSIFY" -eq 1 ]]; then
  if [[ -n "$MARKER_SOURCE" ]]; then echo "exempt"; else echo "bump"; fi
  exit 0
fi

if [[ -n "$MARKER_SOURCE" ]]; then
  echo "check-surface-version-bump: OK — no-surface-change marker found in ${MARKER_SOURCE}; the post-merge writer will not bump VERSION for this PR."
  exit 0
fi

CHANGED_COUNT="$(grep -c '' <<<"$CHANGED_FILES")"
echo "check-surface-version-bump: OK — installed surface changed (${CHANGED_COUNT} file(s)); the post-merge writer bumps VERSION on main after the merge. Do not bump it in the PR."
echo "If the change does not alter installed behavior (a comment, a skill-local"
echo "test-only edit, a typo fix), say so with this marker in the PR body or in a"
echo "commit message, and the writer will skip the bump:"
echo "    $MARKER"
exit 0
