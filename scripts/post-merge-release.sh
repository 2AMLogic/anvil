#!/usr/bin/env bash
# post-merge-release.sh - The one trusted writer of VERSION and CHANGELOG.md
# (issue #1708). Run on the base branch after a merge; never from a PR.
#
# Why this exists: every installed-surface PR used to bump the single monotonic
# VERSION, and every changelog-worthy PR used to insert at the same line of
# CHANGELOG.md. Two open PRs therefore always collided on both, and the slower
# one was rebased, re-bumped and re-reviewed for as long as siblings kept
# landing: PR #1685 lost five Doctor -> Judge cycles that way with no code
# finding after the first. PRs now write neither file. Each adds its own
# changelog.d/ fragment, and this script does the two shared edits once, in
# order, on the branch they share.
#
# What it does, against the remote branch's current tip (not the commit that
# triggered the run):
#   1. Bump. The version commit is the newest commit on the branch's
#      first-parent history that changed VERSION. Every first-parent commit
#      after it is classified by `check-surface-version-bump.sh --classify`
#      against its own first parent -- for a merge commit, exactly what the PR
#      changed. One or more `bump` verdicts means one `version.sh bump patch`,
#      which keeps VERSION, CLAUDE.md, pyproject.toml and README.md in step.
#      A merge that carried its own VERSION change (a PR from before this
#      convention) is itself the version commit, so it is not bumped again.
#   2. Collate. `changelog-fragments.py collate` moves every pending fragment
#      under its `[Unreleased]` heading and deletes the file.
#   3. Commit both as one commit on that tip and push it, never forced. If the
#      branch moved first the commit is thrown away and rebuilt on the new tip,
#      so an intervening merge is preserved. A push refused while the branch
#      has NOT moved is not a race (protection, credentials) and exits 2.
#   4. Report the version commit and whether `v<VERSION>` still has to be
#      created for it. The workflow hands that to tag-on-version.yml.
#
# Why it is safe to run again: all of it is derived from the branch. After the
# generated commit lands it is the version commit and no fragment is left, so
# a retry finds nothing to write and only repeats step 4. That is also how a
# retry finishes tagging a version an earlier run wrote but could not tag.
#
# The work happens in a temporary detached worktree, so the checkout this is
# run from is never modified.
#
# No-surface-change marker: `<!-- loom:no-surface-change -->` in a commit
# message on the merged PR is visible from the merge commit. In the PR *body*
# it is not, so with --repo the body of the PR that introduced a surface-
# changing commit is read through `gh api repos/<repo>/commits/<sha>/pulls`.
# A body that cannot be read is treated as carrying no marker: an extra bump
# costs nothing, a missed one makes every consumer read "current".
#
# Usage:
#   post-merge-release.sh [--remote <name>] [--branch <name>] [--repo <owner/repo>]
#                         [--tag-target <sha>] [--dry-run] [--max-attempts <n>]
#                         [--github-output <file>]
#     --remote <name>        Remote to fetch from and push to (default: origin).
#     --branch <name>        Branch to write (default: main).
#     --repo <owner/repo>    Read merged PR bodies for the marker. Without it
#                            only commit messages are searched.
#     --tag-target <sha>     Report this commit for tagging instead of the
#                            current version commit. It must be on the branch.
#                            For finishing the tag of an older version.
#     --dry-run              Print what would be written; commit and push
#                            nothing.
#     --max-attempts <n>     Rebuilds allowed when the branch keeps moving
#                            (default: 5).
#     --github-output <file> Also append the outputs below to this file
#                            ($GITHUB_OUTPUT in a workflow).
#   post-merge-release.sh --help
#
# Environment: GH_BIN names the gh executable (default: gh) and PYTHON_BIN the
# Python 3 interpreter (default: python3); tests point both at their own.
#
# Outputs, one `key=value` per line on stdout:
#   wrote=true|false       a commit was pushed by this run
#   bumped=true|false      that commit bumps the version
#   collated=<n>           changelog fragments it collated
#   commit=<sha>           the pushed commit (empty when wrote=false)
#   sha=<sha>              the commit to tag: the version commit, or --tag-target
#   version=<X.Y.Z>        VERSION at that commit
#   tag=v<X.Y.Z>           the tag it should carry
#   tag_needed=true|false  false only when the remote tag already resolves to
#                          sha. A tag on another commit still reads true:
#                          tag-on-version.yml is what refuses to move one.
#
# Exit codes:
#   0 - done: a commit was pushed, or nothing was pending.
#   2 - could not complete (bad usage, a failed fetch, a refused push, the
#       branch kept moving). Nothing partial is left on the remote. Retry.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
GATE="$SCRIPT_DIR/check-surface-version-bump.sh"
FRAGMENTS="$SCRIPT_DIR/changelog-fragments.py"
PYTHON="${PYTHON_BIN:-python3}"
GH="${GH_BIN:-gh}"

REMOTE="origin"
BRANCH="main"
REPO=""
TAG_TARGET=""
DRY_RUN=0
MAX_ATTEMPTS=5
OUTPUT_FILE=""

log() { echo "post-merge-release: $*"; }
warn() { echo "post-merge-release: warning: $*" >&2; }
die() {
  echo "post-merge-release: $*" >&2
  exit 2
}

operand() {
  [[ $# -ge 2 && -n "$2" ]] || die "$1 expects a value."
  printf '%s' "$2"
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --remote) REMOTE="$(operand "$@")"; shift 2 ;;
    --branch) BRANCH="$(operand "$@")"; shift 2 ;;
    --repo) REPO="$(operand "$@")"; shift 2 ;;
    --tag-target) TAG_TARGET="$(operand "$@")"; shift 2 ;;
    --max-attempts) MAX_ATTEMPTS="$(operand "$@")"; shift 2 ;;
    --github-output) OUTPUT_FILE="$(operand "$@")"; shift 2 ;;
    --dry-run) DRY_RUN=1; shift ;;
    --help|-h)
      # Header block: lines 2 through the line before `set -euo pipefail`.
      sed -n '2,/^set -euo pipefail$/p' "$0" | sed '$d' | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    *) die "unknown argument: $1" ;;
  esac
done

[[ "$MAX_ATTEMPTS" =~ ^[1-9][0-9]*$ ]] || die "--max-attempts expects a positive integer, got '$MAX_ATTEMPTS'."
if [[ -n "$REPO" && ! "$REPO" =~ ^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$ ]]; then
  die "--repo expects <owner/repo>, got '$REPO'."
fi

ROOT="$(git rev-parse --show-toplevel 2>/dev/null)" || die "not inside a git repository."
cd -- "$ROOT"
TRACKING="refs/remotes/${REMOTE}/${BRANCH}"

WORK=""
TREE=""
drop_tree() {
  if [[ -n "$TREE" && -d "$TREE" ]]; then
    git worktree remove --force "$TREE" >/dev/null 2>&1 || true
  fi
  TREE=""
  if [[ -n "$WORK" && -d "$WORK" ]]; then
    rm -rf -- "$WORK"
  fi
  WORK=""
  git worktree prune >/dev/null 2>&1 || true
}
trap drop_tree EXIT

fetch_tip() {
  GIT_TERMINAL_PROMPT=0 git fetch --quiet --no-tags "$REMOTE" "+refs/heads/${BRANCH}:${TRACKING}" \
    || die "could not fetch refs/heads/${BRANCH} from remote '${REMOTE}'."
  git rev-parse --verify --quiet "${TRACKING}^{commit}" \
    || die "could not resolve ${TRACKING} after the fetch."
}

# The newest commit on a tip's first-parent history that changed VERSION: the
# commit a version was introduced by, and the one its tag belongs on.
version_commit_of() {
  local found
  found="$(git log --first-parent -1 --format=%H "$1" -- VERSION)"
  [[ -n "$found" ]] || die "no commit on ${BRANCH}'s first-parent history changes VERSION."
  printf '%s\n' "$found"
}

# none | exempt | bump for one first-parent commit, judged against its own
# first parent. The PR body is fetched only when the commit messages alone say
# `bump`, since only then can a body marker change the answer.
classify() {
  local commit="$1" kind body
  kind="$(PR_BODY="" "$GATE" --classify --base "${commit}^" --head "$commit")" || return 1
  if [[ "$kind" == "bump" && -n "$REPO" ]]; then
    if body="$("$GH" api "repos/${REPO}/commits/${commit}/pulls" --jq '[.[].body // ""] | join("\n")' 2>/dev/null)"; then
      if [[ -n "$body" ]]; then
        kind="$(PR_BODY="$body" "$GATE" --classify --base "${commit}^" --head "$commit")" || return 1
      fi
    else
      warn "could not read the pull request body for ${commit}; treating it as carrying no no-surface-change marker."
    fi
  fi
  printf '%s\n' "$kind"
}

WROTE=false
BUMPED=false
COLLATED=0
COMMIT=""
TIP=""
attempt=0

while :; do
  attempt=$((attempt + 1))
  TIP="$(fetch_tip)"
  VERSION_COMMIT="$(version_commit_of "$TIP")"

  BUMP_FOR=()
  PENDING="$(git rev-list --first-parent --reverse "${VERSION_COMMIT}..${TIP}")"
  while IFS= read -r commit; do
    [[ -n "$commit" ]] || continue
    kind="$(classify "$commit")" || die "could not classify ${commit}."
    if [[ "$kind" == "bump" ]]; then
      BUMP_FOR+=("$commit")
    fi
  done <<<"$PENDING"

  WORK="$(mktemp -d "${TMPDIR:-/tmp}/anvil-post-merge-release.XXXXXX")"
  TREE="$WORK/tree"
  git worktree add --quiet --detach "$TREE" "$TIP" >/dev/null \
    || die "could not create a temporary worktree at ${TIP}."

  FRAGMENT_LIST="$("$PYTHON" "$FRAGMENTS" list --root "$TREE")" \
    || die "could not list the pending changelog fragments."
  FRAGMENT_COUNT=0
  if [[ -n "$FRAGMENT_LIST" ]]; then
    FRAGMENT_COUNT="$(grep -c '' <<<"$FRAGMENT_LIST")"
  fi

  if [[ "${#BUMP_FOR[@]}" -eq 0 && "$FRAGMENT_COUNT" -eq 0 ]]; then
    log "nothing pending on ${BRANCH} at ${TIP:0:12}."
    break
  fi

  OLD_VERSION="$(tr -d '[:space:]' < "$TREE/VERSION")"
  NEW_VERSION="$OLD_VERSION"
  STAGE=()
  if [[ "${#BUMP_FOR[@]}" -gt 0 ]]; then
    if [[ "$DRY_RUN" -eq 1 ]]; then
      NEW_VERSION="$(cd "$TREE" && ./scripts/version.sh bump patch >/dev/null && ./scripts/version.sh)" \
        || die "scripts/version.sh could not compute the next version."
      log "[dry-run] would bump the version ${OLD_VERSION} -> ${NEW_VERSION} for ${#BUMP_FOR[@]} installed-surface change(s): ${BUMP_FOR[*]}"
    else
      (cd "$TREE" && ./scripts/version.sh bump patch >/dev/null && ./scripts/version.sh check >/dev/null) \
        || die "scripts/version.sh could not bump the version at ${TIP}."
      NEW_VERSION="$(tr -d '[:space:]' < "$TREE/VERSION")"
      while IFS= read -r file; do
        [[ -z "$file" ]] || STAGE+=("$file")
      done <<<"$(cd "$TREE" && ./scripts/version.sh list)"
    fi
  fi
  if [[ "$FRAGMENT_COUNT" -gt 0 ]]; then
    if [[ "$DRY_RUN" -eq 1 ]]; then
      while IFS= read -r fragment; do
        log "[dry-run] would collate ${fragment}"
      done <<<"$FRAGMENT_LIST"
    else
      "$PYTHON" "$FRAGMENTS" collate --root "$TREE" >/dev/null \
        || die "could not collate the changelog fragments at ${TIP}."
      STAGE+=("CHANGELOG.md" "changelog.d")
    fi
  fi
  if [[ "$DRY_RUN" -eq 1 ]]; then
    break
  fi

  git -C "$TREE" add -A -- "${STAGE[@]}"
  if git -C "$TREE" diff --cached --quiet; then
    log "nothing to commit on ${BRANCH} at ${TIP:0:12}."
    break
  fi

  # The subject is a conventional commit; the body names commits and files
  # only. No issue reference: a commit on the default branch can close issues.
  plural="fragments"
  [[ "$FRAGMENT_COUNT" -ne 1 ]] || plural="fragment"
  if [[ "${#BUMP_FOR[@]}" -gt 0 && "$FRAGMENT_COUNT" -gt 0 ]]; then
    subject="chore(release): bump Anvil to ${NEW_VERSION} and collate ${FRAGMENT_COUNT} changelog ${plural}"
  elif [[ "${#BUMP_FOR[@]}" -gt 0 ]]; then
    subject="chore(release): bump Anvil to ${NEW_VERSION}"
  else
    subject="chore(release): collate ${FRAGMENT_COUNT} changelog ${plural}"
  fi
  {
    echo "$subject"
    echo ""
    echo "Written by scripts/post-merge-release.sh on ${BRANCH} at ${TIP:0:12}."
    if [[ "${#BUMP_FOR[@]}" -gt 0 ]]; then
      echo ""
      echo "Installed-surface changes since ${OLD_VERSION}:"
      for commit in "${BUMP_FOR[@]}"; do
        echo "  ${commit:0:12}"
      done
    fi
    if [[ "$FRAGMENT_COUNT" -gt 0 ]]; then
      echo ""
      echo "Collated:"
      while IFS= read -r fragment; do
        echo "  ${fragment}"
      done <<<"$FRAGMENT_LIST"
    fi
  } > "$WORK/message"
  git -C "$TREE" commit --quiet -F "$WORK/message" \
    || die "could not commit the generated changes at ${TIP}."
  BUILT="$(git -C "$TREE" rev-parse HEAD)"

  if GIT_TERMINAL_PROMPT=0 git -C "$TREE" push --quiet "$REMOTE" "HEAD:refs/heads/${BRANCH}" 2>"$WORK/push.err"; then
    WROTE=true
    COMMIT="$BUILT"
    COLLATED="$FRAGMENT_COUNT"
    if [[ "${#BUMP_FOR[@]}" -gt 0 ]]; then
      BUMPED=true
    fi
    log "pushed ${COMMIT:0:12} to ${BRANCH}: ${subject#chore(release): }."
    break
  fi

  # The push was refused. It is a race only if the branch moved.
  PUSH_ERROR="$(tr '\n' ' ' < "$WORK/push.err")"
  MOVED="$(fetch_tip)"
  if [[ "$MOVED" == "$TIP" ]]; then
    die "the push to ${BRANCH} was refused although ${BRANCH} has not moved from ${TIP:0:12} (branch protection or credentials?): ${PUSH_ERROR}"
  fi
  if [[ "$attempt" -ge "$MAX_ATTEMPTS" ]]; then
    die "${BRANCH} moved before every one of ${MAX_ATTEMPTS} pushes; nothing was written. Retry."
  fi
  log "${BRANCH} moved ${TIP:0:12} -> ${MOVED:0:12} before the push; rebuilding on the new tip (attempt $((attempt + 1)) of ${MAX_ATTEMPTS})."
  drop_tree
done

drop_tree

# --- which commit should carry v<VERSION>, and does it yet? -------------------

FINAL="${COMMIT:-$TIP}"
if [[ -n "$TAG_TARGET" ]]; then
  SHA="$(git rev-parse --verify --quiet "${TAG_TARGET}^{commit}")" \
    || die "--tag-target '${TAG_TARGET}' not found."
  git merge-base --is-ancestor "$SHA" "$FINAL" \
    || die "--tag-target ${SHA} is not on ${BRANCH}."
else
  SHA="$(version_commit_of "$FINAL")"
fi
VERSION_AT="$(git show "${SHA}:VERSION" 2>/dev/null | tr -d '[:space:]')"
[[ "$VERSION_AT" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || die "VERSION at ${SHA} is not X.Y.Z: '${VERSION_AT}'."
TAG="v${VERSION_AT}"

# An annotated tag lists twice: the tag object, then `<ref>^{}` with the commit.
LISTING="$(GIT_TERMINAL_PROMPT=0 git ls-remote "$REMOTE" "refs/tags/${TAG}" "refs/tags/${TAG}^{}")" \
  || die "could not list ${TAG} on remote '${REMOTE}'."
TAGGED="$(awk -v ref="refs/tags/${TAG}" '$2 == ref "^{}" { peeled = $1 } $2 == ref { plain = $1 } END { print (peeled != "" ? peeled : plain) }' <<<"$LISTING")"
TAG_NEEDED=true
if [[ "$TAGGED" == "$SHA" ]]; then
  TAG_NEEDED=false
elif [[ -n "$TAGGED" ]]; then
  warn "${TAG} already exists at ${TAGGED}, not at ${SHA}; tag-on-version will refuse to move it."
fi

emit() {
  printf '%s\n' "$1"
  if [[ -n "$OUTPUT_FILE" ]]; then
    printf '%s\n' "$1" >> "$OUTPUT_FILE"
  fi
}
emit "wrote=${WROTE}"
emit "bumped=${BUMPED}"
emit "collated=${COLLATED}"
emit "commit=${COMMIT}"
emit "sha=${SHA}"
emit "version=${VERSION_AT}"
emit "tag=${TAG}"
emit "tag_needed=${TAG_NEEDED}"
