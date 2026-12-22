#!/usr/bin/env bash
# check-changelog-entry.sh - Deterministic pre-flight: does a changelog-worthy PR
# actually carry a changelog entry? (issues #1037, #1708)
#
# Why this exists: at the v0.11.0 cut, `/repo:release`'s merged-work coverage
# check found `[Unreleased]` covered ~28 items while the cycle had merged ~50
# more feat/fix/security PRs with no entry at all — including two whole new
# skills (`anvil:ip-search` #969, `anvil:diff` #931). All were reconstructed by
# hand at release time, which is exactly the expensive archaeology a changelog
# convention exists to prevent. The convention was real but unenforced: nothing
# in the Builder/Judge cycle ever looked.
#
# This is the cheap mechanical gate that runs BEFORE the expensive content
# review (`CLAUDE.md` § "Pattern overview" — "Deterministic pre-flight before
# judgment"). It answers one question and renders no quality verdict.
#
# Where the entry lives (#1708): in the PR's own fragment file,
# `changelog.d/<slug>.<category>.md`, never in `CHANGELOG.md`. Every PR used to
# insert at the same line of `CHANGELOG.md`, so any two open PRs conflicted
# there; `scripts/post-merge-release.sh` now collates the fragments on `main`
# after the merge. An edit to `CHANGELOG.md` therefore does not count as the
# entry here, and the message says how to move it.
#
# The one `CHANGELOG.md` edit a PR may still make is an editorial correction to
# notes already in the file, declared with `<!-- anvil:changelog-edit -->` in
# the PR body or in a commit message. `scripts/changelog-fragments.py check`
# passes that edit in CI, so this script does not report it as a misplaced
# entry either: the PR is judged on its fragment and its `CHANGELOG:` line, as
# if `CHANGELOG.md` were not in the diff.
#
# Contract (`CLAUDE.md` § "Changelog discipline"):
#   - A PR whose title is a `feat`/`fix`/`security` conventional commit is
#     changelog-worthy; every other type (docs, chore, test, refactor, ci,
#     build, style, perf) is exempt.
#   - A changelog-worthy PR must either add a fragment under `changelog.d/` or
#     carry an explicit `CHANGELOG: no — <reason>` line in its body.
#   - `CHANGELOG: yes` with no fragment in the diff is a contradiction (the
#     false-`yes` case, mirroring a false `TDD: yes`), and is the loudest
#     failure this script reports.
#
# This answers "is there an entry", from the PR title, body and changed-file
# list. Whether a fragment is well-formed, and whether the PR left
# `CHANGELOG.md` alone, is the CI check `scripts/changelog-fragments.py check`.
# Whether the change owes a VERSION bump is a third, independent question
# (`scripts/check-surface-version-bump.sh`): a `refactor:` of installed code
# needs no entry and still gets a bump.
#
# Usage:
#   check-changelog-entry.sh <pr-number> [repo]      # live mode (needs gh)
#   check-changelog-entry.sh --title <t> \
#       --body-file <f> --files-file <f> \
#       [--commits-file <f>]                         # offline mode (tests, hooks)
#
# Exit codes (following .loom/scripts/require-complexity-marker.sh):
#   0 = has an entry, or a valid exemption
#   1 = missing entry (or a contradicted `CHANGELOG: yes` claim)
#   2 = could not evaluate (bad args, no gh, fetch failure)
#
# Advisory by design: this reports, it does not mutate labels or block merges.
set -uo pipefail

usage() {
  cat >&2 <<'EOF'
usage:
  check-changelog-entry.sh <pr-number> [repo]
  check-changelog-entry.sh --title <title> [--body-file <path>] --files-file <path>
                           [--commits-file <path>]

--files-file takes the output of git diff --name-status --no-renames.
Only A (added) records count toward a fragment claim.

exit: 0 = entry present or exempt, 1 = missing/contradicted, 2 = could not evaluate
EOF
}

TITLE=""
BODY=""
FILES=""
COMMITS=""
PR=""
REPO=""
MODE="live"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --title)      TITLE="${2:-}"; MODE="offline"; shift 2 || { usage; exit 2; } ;;
    --body-file)  [[ -f "${2:-}" ]] || { echo "no such body file: ${2:-}" >&2; exit 2; }
                  BODY="$(cat "$2")"; MODE="offline"; shift 2 ;;
    --files-file) [[ -f "${2:-}" ]] || { echo "no such files file: ${2:-}" >&2; exit 2; }
                  FILES="$(cat "$2")"; MODE="offline"; shift 2 ;;
    --commits-file) [[ -f "${2:-}" ]] || { echo "no such commits file: ${2:-}" >&2; exit 2; }
                  COMMITS="$(cat "$2")"; MODE="offline"; shift 2 ;;
    -h|--help)    usage; exit 0 ;;
    -*)           echo "unknown flag: $1" >&2; usage; exit 2 ;;
    *)            if [[ -z "$PR" ]]; then PR="$1"; else REPO="$1"; fi; shift ;;
  esac
done

if [[ "$MODE" == "live" ]]; then
  [[ -n "$PR" ]] || { usage; exit 2; }
  command -v gh >/dev/null 2>&1 || { echo "COULD NOT CHECK: gh not on PATH" >&2; exit 2; }

  # Resolve the repo explicitly. A bare `gh pr view` targets the default remote,
  # which is wrong wherever `origin` is not where the PRs live (a fork checkout,
  # most obviously) — it would report on a same-numbered PR elsewhere.
  REPO="${REPO:-${LOOM_REPO:-}}"
  if [[ -z "$REPO" ]]; then
    REPO="$(gh repo view --json nameWithOwner -q .nameWithOwner 2>/dev/null || true)"
  fi
  [[ -n "$REPO" ]] || { echo "COULD NOT CHECK: could not determine repo; pass it explicitly or set LOOM_REPO" >&2; exit 2; }

  # One API call; title and body separated by a sentinel line. `gh -q` is jq, so
  # this adds no standalone jq dependency. `.body // ""` keeps a bodyless PR
  # from stringifying to the literal "null".
  SEP="---anvil-changelog-check-sep---"
  if ! meta="$(gh pr view "$PR" -R "$REPO" --json title,body -q ".title + \"\n${SEP}\n\" + (.body // \"\")" 2>/dev/null)"; then
    echo "COULD NOT CHECK: could not fetch PR $REPO#$PR (API failure or quota exhaustion). Retry; this is not a changelog defect." >&2
    exit 2
  fi
  TITLE="$(printf '%s\n' "$meta" | sed -n "1,/^${SEP}\$/p" | sed "/^${SEP}\$/d")"
  BODY="$(printf '%s\n' "$meta" | sed -n "/^${SEP}\$/,\$p" | sed "/^${SEP}\$/d")"

  # Match a name-status diff. Keep both paths of a rename for CHANGELOG.md
  # detection, and never count a renamed fragment as a new entry.
  api_repo="$REPO"
  host_args=()
  if [[ "$REPO" == */*/* ]]; then
    host_args=(--hostname "${REPO%%/*}")
    api_repo="${REPO#*/}"
  fi
  if ! FILES="$(gh api "${host_args[@]}" --paginate "repos/$api_repo/pulls/$PR/files?per_page=100" --jq '
    .[] | (if .status == "renamed" then ["D", .previous_filename], ["R", .filename]
           else [(.status | {added:"A", removed:"D", copied:"C"}[.] // "M"), .filename]
           end) | @tsv
  ')"; then
    echo "COULD NOT CHECK: could not fetch changed files for $REPO#$PR" >&2
    exit 2
  fi
fi

[[ -n "$TITLE" ]] || { echo "COULD NOT CHECK: empty PR title" >&2; exit 2; }

# --- 1. Is this PR changelog-worthy? -----------------------------------------
# Conventional-commit type at the head of the title, with an optional scope and
# an optional `!` breaking marker: `feat(skills)!: ...`. Only feat/fix/security
# are changelog-worthy; every other type is exempt by contract.
worthy_re='^(feat|fix|security)(\([^)]*\))?!?:'
conventional_re='^[a-z]+(\([^)]*\))?!?:'
if [[ ! "$TITLE" =~ $worthy_re ]]; then
  if [[ ! "$TITLE" =~ $conventional_re ]]; then
    # Declining to guess is not the same as passing. A title with no declared
    # type can't be classified, and guessing "exempt" is how a real feature
    # slips through (PR #1033, "corpus-provenance: flag claims …", is the live
    # example). The conventional-commit title format is separately required by
    # `builder-pr.md` § "PR Titles"; this just refuses to launder a violation
    # of it into a clean pass.
    echo "COULD NOT CLASSIFY: '$TITLE' is not a conventional-commit title, so changelog-worthiness can't be determined mechanically. Classify by hand (and fix the title)." >&2
    exit 2
  fi
  ctype="$(printf '%s' "$TITLE" | sed -nE 's/^([a-z]+)(\([^)]*\))?!?:.*/\1/p')"
  echo "EXEMPT: '$ctype' title is not feat/fix/security — no CHANGELOG entry required."
  exit 0
fi

# --- 2. Does the diff carry a fragment? --------------------------------------
# A fragment is a file directly in the repo-root changelog.d/ whose name ends
# in a Keep-a-Changelog category: the same rule scripts/changelog-fragments.py
# collates by. A here-string, not a pipe: `grep` may exit before a writer has
# finished, which `pipefail` would turn into a false "absent" (#1577).
fragment_re='^changelog\.d/[A-Za-z0-9][A-Za-z0-9._-]*\.(added|changed|deprecated|removed|fixed|security)\.md$'
added_paths="$(sed -n $'s/^A\t//p' <<<"$FILES")"
fragments="$(grep -E "$fragment_re" <<<"$added_paths" || true)"
has_fragment=0
[[ -z "$fragments" ]] || has_fragment=1

# A direct edit to the root CHANGELOG.md is the old convention, not an entry.
edits_changelog=0
# A legacy name-only list can identify a direct edit, but cannot prove an addition.
if grep -qxE $'([A-Z]\t)?CHANGELOG\.md' <<<"$FILES"; then
  edits_changelog=1
fi

# Unless it is a declared editorial correction. The marker counts in the PR body
# or in a commit message, the two places scripts/changelog-fragments.py reads
# it, so both checks give the same answer for the same PR. Commit messages cost
# a second API call, made only when the diff edits CHANGELOG.md and the body
# does not already settle it. A failed read leaves the edit undeclared.
edit_marker='<!-- anvil:changelog-edit -->'
undeclared_edit="$edits_changelog"
if [[ "$edits_changelog" -eq 1 ]]; then
  if [[ "$MODE" == "live" ]] && ! grep -qF -- "$edit_marker" <<<"$BODY"; then
    COMMITS="$(gh pr view "$PR" -R "$REPO" --json commits \
      -q '.commits[] | .messageHeadline + "\n" + .messageBody' 2>/dev/null || true)"
  fi
  if grep -qF -- "$edit_marker" <<<"$BODY"$'\n'"$COMMITS"; then
    undeclared_edit=0
  fi
fi
move_hint="         Move the entry into changelog.d/<issue>-<slug>.<category>.md and restore CHANGELOG.md (CLAUDE.md § \"Changelog discipline\" → \"Converting an open PR\")."

# --- 3. What does the PR body claim? -----------------------------------------
# Match the line anywhere in the body, tolerating list-marker and bold prefixes
# (`- CHANGELOG: yes`, `**CHANGELOG:** yes`) the way PR bodies actually get
# written. Take the LAST match so a body that quotes the convention in prose
# before stating its own claim resolves to the real claim.
claim_line="$(printf '%s\n' "$BODY" \
  | grep -iE '^[[:space:]]*[-*]?[[:space:]]*\**CHANGELOG:?\**[[:space:]]*:?[[:space:]]*(yes|no)([^a-zA-Z]|$)' \
  | tail -1)"
claim=""
if [[ -n "$claim_line" ]]; then
  # Safe to take the first yes/no on the line: "changelog" contains neither.
  claim="$(printf '%s' "$claim_line" | tr '[:upper:]' '[:lower:]' | grep -oE 'yes|no' | head -1)"
fi

# --- 4. Verdict ---------------------------------------------------------------
if [[ "$claim" == "yes" && "$has_fragment" -eq 0 ]]; then
  # The contradiction case: claimed but not corroborated by the diff. Same shape
  # (and same severity tier) as a false `TDD: yes`.
  echo "MISSING: PR body claims 'CHANGELOG: yes' but the diff adds no changelog.d/ fragment." >&2
  if [[ "$undeclared_edit" -eq 1 ]]; then
    echo "         The diff edits CHANGELOG.md instead, which PRs no longer write (#1708)." >&2
    echo "$move_hint" >&2
  else
    echo "         Add changelog.d/<issue>-<slug>.<category>.md, or correct the claim to 'CHANGELOG: no — <reason>'." >&2
  fi
  exit 1
fi

if [[ "$has_fragment" -eq 1 ]]; then
  echo "OK: changelog-worthy PR adds its entry as a fragment (read it, and confirm the category fits):"
  while IFS= read -r fragment; do
    echo "  $fragment"
  done <<<"$fragments"
  if [[ "$undeclared_edit" -eq 1 ]]; then
    echo "NOTE: the diff also edits CHANGELOG.md, which PRs no longer write (#1708). 'scripts/changelog-fragments.py check' fails on it in CI unless the edit is declared."
  fi
  exit 0
fi

if [[ "$undeclared_edit" -eq 1 ]]; then
  echo "MISSING: '$TITLE' is changelog-worthy, and its entry is an edit to CHANGELOG.md, which PRs no longer write (#1708)." >&2
  echo "$move_hint" >&2
  echo "         An editorial correction to notes already in CHANGELOG.md is declared with '$edit_marker' in the PR body or a commit message, next to 'CHANGELOG: no — <reason>'." >&2
  exit 1
fi

if [[ "$claim" == "no" ]]; then
  echo "OK: no changelog.d/ fragment in the diff, but the body carries an explicit 'CHANGELOG: no' with a stated reason (advisory — a human/Judge still weighs the reason)."
  exit 0
fi

echo "MISSING: '$TITLE' is changelog-worthy (feat/fix/security) but the diff adds no changelog.d/ fragment and the body carries no 'CHANGELOG:' line." >&2
echo "         Add changelog.d/<issue>-<slug>.<category>.md (see changelog.d/README.md), or state 'CHANGELOG: no — <reason>' in the PR body." >&2
exit 1
