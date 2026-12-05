#!/usr/bin/env bash
# check-surface-version-bump.sh - Fail a PR that changes Anvil's installed
# (consumer-visible) surface without either bumping VERSION or declaring an
# explicit no-surface-change marker (issue #1152).
#
# Why this exists: `scripts/install-anvil.sh` copies Anvil's skills, framework
# lib, templates, roles, and agents into every consumer's `.anvil/` +
# `.claude/` + `.agents/` trees at install time -- and NOTHING refreshes those
# copies afterwards short of re-running the installer or
# `.anvil/scripts/resync-installed.sh` (#894). The only mechanical signal a
# consumer has that its installed copies are behind is a VERSION comparison:
# `install-anvil.sh` reads `VERSION` at install time and records it in
# `.anvil/install-metadata.json`, and every downstream "am I current?" check
# (`/repo:update-tools`, fleet drift tooling) diffs against it.
#
# If a PR changes the installed surface without bumping VERSION, that signal
# silently lies. That is exactly the state this repo was in when #1152 was
# filed: `VERSION` read `0.11.0` while `main` was 61 commits past the `v0.11.0`
# tag, so every consumer reported "current" for changes it did not have. This
# is the same failure loom fixed with its `defaults/` gate (loom#5874), and the
# model this script copies: **VERSION on `main` is the release.** Tags and
# GitHub Releases stay manual and occasional; this gate says nothing about them.
#
# Why this is a NEW script rather than a call into the vendored
# `.loom/scripts/check-defaults-version-bump.sh`: that script hardcodes
# `defaults/` (loom's own installed-surface concept, which this repo does not
# have), and it is a vendored copy refreshed wholesale by
# `.loom/scripts/resync-installed.sh` -- an edit there survives until the next
# resync and then vanishes, the same reasoning CLAUDE.md already documents for
# the changelog-discipline and gh-since sections. Once
# `rjwalters/loom#6480` lands (watched paths as an argument), this script can
# become a thin wrapper over the vendored one; the CLI contract below is
# deliberately compatible with it so that swap is mechanical.
#
# This is deliberately NOT trying to force version inflation on every doc typo
# or test-only edit: an explicit marker lets an author declare "this change
# does not alter installed behavior" without a bump.
#
# Usage:
#   check-surface-version-bump.sh --base <ref> [--head <ref>] [--tip <ref>]
#     --base <ref>   Git ref/sha to diff FROM (the PR's base commit, e.g. a
#                    fetched base sha, or origin/main for a local check).
#                    Required.
#     --head <ref>   Git ref/sha to diff TO. Defaults to HEAD.
#     --tip <ref>    The base branch's CURRENT tip (CI: origin/<base_ref>).
#                    Optional; see "Concurrent bumps" below.
#   check-surface-version-bump.sh --pr <number> [--repo <owner/repo>] [--remote <name>]
#                    Merge-time re-check (#1540): resolve one PR's live
#                    metadata, fetch its head and the base branch fresh, and
#                    run the same gate against the base branch's tip right now.
#                    See "Merge-time re-check (--pr)" below.
#     --repo <owner/repo>   Only with --pr. Defaults to $LOOM_REPO, then to
#                    `gh repo view --json nameWithOwner`.
#     --remote <name>       Only with --pr. The git remote to fetch from
#                    (default: origin).
#   check-surface-version-bump.sh --list-paths   # print the watched surface
#   check-surface-version-bump.sh --help
#
# No-surface-change marker: a PR whose body OR whose HEAD-reachable commit
# messages (between --base and --head) contain the literal string
#     <!-- loom:no-surface-change -->
# is exempt even when the surface changed and VERSION did not. Pass the PR body
# via the PR_BODY environment variable (GitHub Actions:
# `env: PR_BODY: ${{ github.event.pull_request.body }}`); the commit-message
# path needs no extra plumbing beyond --base/--head.
#
# Concurrent bumps (--tip, #1508): --base is the PR's merge point, so on its own
# the gate only asks "did this branch bump VERSION relative to where it
# started?". The invariant is "does this merge advance VERSION relative to
# main?". When a sibling PR bumps VERSION on main after this PR branched, both
# can land on the same number and both pass --base alone -- the second merge
# then adds installed surface with no net VERSION change. --tip is NOT a
# replacement for --base (a direct diff against the tip would count main's own
# surface changes as the PR's); it adds one extra check: when the surface
# changed and VERSION was bumped (not exempted by the marker), the head's
# VERSION must be strictly greater than the tip's (compared with `sort -V`).
# Known limit: this narrows the race to the time the gate last ran. A sibling
# can still bump between the last run and the merge; --pr below re-runs the
# check at merge time instead of closing it.
#
# Merge-time re-check (--pr, #1540): the CI gate ran when the PR head was
# pushed; a sibling can bump VERSION on the base branch afterwards, so by merge
# time a green check is minutes stale. --pr re-evaluates one PR against the base
# branch AS IT IS NOW. One uncached REST call (`gh api
# repos/<owner/repo>/pulls/<N>`, never a cached read) supplies base.ref,
# head.sha and the body; PR_BODY is then taken from that live body, overriding
# the environment. `git fetch` refreshes <remote>/<base_ref>
# (refs/heads/<base_ref>:refs/remotes/<remote>/<base_ref>) and pulls
# refs/pull/<N>/head; if the fetched head is not the API's head.sha the PR moved
# mid-check and nothing is evaluated (exit 2). --tip is the commit SHA from
# refs/remotes/<remote>/<base_ref> immediately after the base fetch. --base is
# the merge-base of that same commit and head.sha. GH_BIN names the gh
# executable (default: gh; tests point it at a stub). Without --pr the script
# makes no gh call and no fetch.
#
# Exit codes:
#   0 - nothing on the watched surface changed in the diff, OR VERSION was also
#       changed (and, given --tip, is newer than the tip's), OR the
#       no-surface-change marker is present.
#   1 - the surface changed, VERSION was not bumped (or, given --tip, is not
#       newer than the tip's), and no marker is present.
#   2 - bad usage (missing/invalid --base, --head or --tip, or a VERSION file
#       that cannot be read for the --tip comparison). In --pr mode also: a
#       non-numeric --pr, --pr combined with --base/--head/--tip, no gh, a
#       failed API call, a failed fetch, a PR head that moved mid-check, or an
#       unresolvable merge-base. A 2 is "could not evaluate", never a verdict:
#       retry, do not treat it as a bump defect.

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

BASE=""
HEAD="HEAD"
TIP=""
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
      TIP="${2:-}"
      shift 2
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
  if ! TIP="$(git show-ref --verify --hash "$BASE_TRACKING_REF")"; then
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
  if ! BASE="$(git merge-base "$TIP" "$API_HEAD_SHA")"; then
    echo "check-surface-version-bump: could not compute the merge-base of ${BASE_TRACKING_REF} (${TIP}) and PR #${PR} head ${API_HEAD_SHA} (unrelated histories?). Retry; this is not a VERSION defect." >&2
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

if [[ -n "$TIP" ]] && ! git rev-parse --verify --quiet "${TIP}^{commit}" >/dev/null; then
  echo "check-surface-version-bump: tip ref '$TIP' not found (not fetched?)." >&2
  exit 2
fi

# Deliberately a direct two-ref diff, not a merge-base-narrowed one -- this
# script is invoked from CI checkouts that may be shallow, where base and head
# histories need not share enough depth to resolve a merge-base. A direct diff
# answers the question this check actually cares about ("does applying head's
# changes touch the installed surface without touching VERSION") without
# requiring ancestry.
CHANGED_FILES="$(git diff --name-only "$BASE" "$HEAD" -- "${SURFACE_PATHS[@]}" 2>/dev/null || true)"

if [[ -z "$CHANGED_FILES" ]]; then
  echo "check-surface-version-bump: OK — no installed-surface changes in this diff."
  exit 0
fi

VERSION_CHANGED="$(git diff --name-only "$BASE" "$HEAD" -- VERSION 2>/dev/null || true)"

if [[ -n "$VERSION_CHANGED" ]]; then
  if [[ -n "$TIP" ]]; then
    # A VERSION bump relative to --base is not enough: it must also advance
    # past what the base branch holds NOW (#1508). `git show` failing means one
    # side has no VERSION file -- unevaluable, so exit 2 rather than guess.
    HEAD_VERSION="$(git show "${HEAD}:VERSION" 2>/dev/null | tr -d '[:space:]' || true)"
    TIP_VERSION="$(git show "${TIP}:VERSION" 2>/dev/null | tr -d '[:space:]' || true)"
    if [[ -z "$HEAD_VERSION" || -z "$TIP_VERSION" ]]; then
      echo "check-surface-version-bump: cannot read VERSION at head ('$HEAD') and tip ('$TIP') to compare." >&2
      exit 2
    fi
    NEWEST="$(printf '%s\n%s\n' "$HEAD_VERSION" "$TIP_VERSION" | sort -V | tail -n 1)"
    if [[ "$HEAD_VERSION" == "$TIP_VERSION" || "$NEWEST" != "$HEAD_VERSION" ]]; then
      echo "check-surface-version-bump: FAIL — VERSION $HEAD_VERSION is not newer than $TIP_VERSION on the base branch ($TIP)." >&2
      echo "" >&2
      echo "This PR bumped VERSION relative to where it branched, but the base branch" >&2
      echo "has since reached $TIP_VERSION. Merging would add installed surface with no net" >&2
      echo "VERSION change for consumers, so their installs would read \"current\"." >&2
      echo "Rebase onto $TIP and re-bump past it:" >&2
      echo "    git rebase $TIP   # resolve the VERSION-bearing files" >&2
      echo "    ./scripts/version.sh bump patch" >&2
      exit 1
    fi
    echo "check-surface-version-bump: OK — installed surface changed and VERSION was bumped ($HEAD_VERSION, tip is $TIP_VERSION)."
    exit 0
  fi
  echo "check-surface-version-bump: OK — installed surface changed and VERSION was bumped."
  exit 0
fi

# --- no-surface-change marker check -----------------------------------------

if [[ -n "${PR_BODY:-}" ]] && grep -qF "$MARKER" <<<"$PR_BODY"; then
  echo "check-surface-version-bump: OK — no-surface-change marker found in the PR body."
  exit 0
fi

if grep -qF "$MARKER" <<<"$(git log --format=%B "${BASE}..${HEAD}" 2>/dev/null)"; then
  echo "check-surface-version-bump: OK — no-surface-change marker found in a commit message."
  exit 0
fi

echo "check-surface-version-bump: FAIL — the installed surface changed without a VERSION bump:" >&2
echo "" >&2
while IFS= read -r changed; do
  echo "  $changed" >&2
done <<<"$CHANGED_FILES"
echo "" >&2
echo "These paths are copied into every consumer's .anvil/ (+ .claude/, .agents/)" >&2
echo "trees by scripts/install-anvil.sh and are NOT refreshed by a git pull." >&2
echo "VERSION is the only mechanical signal a consumer has that its installed" >&2
echo "copies are stale, so a surface change must bump it (at minimum the patch" >&2
echo "component):" >&2
echo "    ./scripts/version.sh bump patch" >&2
echo "" >&2
echo "If this change genuinely does not alter installed behavior (e.g. a" >&2
echo "comment, a skill-local test-only edit, a typo fix), declare that" >&2
echo "explicitly instead of bumping VERSION — add this exact marker to the PR" >&2
echo "body or to a commit message in this PR:" >&2
echo "    $MARKER" >&2
exit 1
