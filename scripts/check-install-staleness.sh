#!/usr/bin/env bash
# check-install-staleness.sh - "Is this consumer's .anvil/ tree actually at the
# version its manifest claims?" (issue #1320)
#
# Why this exists: `install-anvil.sh` records the INSTALLER-RUN version in
# `.anvil/install-metadata.json`'s top-level `anvil_version`, and correctly
# declines to overwrite consumer-modified skill bodies (the documented `--force`
# skip). Those two facts together mean a single unqualified read of
# `anvil_version` can report a tree as current when most of its skill bodies are
# several releases behind — which is exactly what #1320 hit upgrading a consumer
# from 0.10.1 to 0.11.6 (467 files differed while the manifest read `0.11.6`).
#
# The correct per-skill data already exists: `skill_versions.<name>` (#633/#635)
# records the version of the run that last ACTUALLY installed each skill's body,
# and `skipped_overrides` names the skills a run declined to overwrite. Nothing
# consumed it at the two places a human or tool asks "am I current" — the
# end-of-install summary (fixed in `install-anvil.sh` Stage 11) and
# `/repo:update-tools`. This script is the read side for the second one.
#
# Copy manifests and plain linked fields need only standard shell tools. For
# escaped linked fields, use the installer's JSON reader when available.
#
# A LINKED consumer (issue #1562 / #1563) records no version at all: its
# manifest is `mode: "linked"` plus link_root / channel / layout_version /
# min_version, and the channel under the link root decides the version. For
# that manifest this script reads <link_root>/anvil/<channel>/VERSION and
# layout_version and judges the consumer against them; the per-skill
# frozen-skill report below has no meaning there (a linked consumer holds no
# copies), so the two modes report separately and share the exit codes.
#
# STRICTLY READ-ONLY: it opens the manifest (and, for a linked consumer, the
# channel's two files) and writes nothing, anywhere.
#
# Usage:
#   check-install-staleness.sh [<target-repo>] [--json] [--quiet]
#
#   <target-repo>   repo root containing .anvil/ (default: cwd)
#   --json          machine-readable output instead of the human report
#   --quiet         suppress the report; use the exit code only
#
# Exit codes (mirroring check-changelog-entry.sh / check-surface-version-bump.sh):
#   0 = uniformly current: every installed skill's body is at `anvil_version`
#       (linked: the channel carries this repo's layout_version and its
#       VERSION >= min_version)
#   1 = partial: one or more skills are frozen behind `anvil_version`
#       (linked: the layout_version differs, or the channel's VERSION is
#       below min_version)
#   2 = could not evaluate (no manifest, unreadable, not an anvil install, or
#       a linked consumer whose channel is missing / dangling)
#
# Advisory by design: it reports, it never installs, forces, or mutates.
set -uo pipefail

usage() {
  cat >&2 <<'EOF'
usage: check-install-staleness.sh [<target-repo>] [--json] [--quiet]

exit: 0 = uniformly current, 1 = N skill(s) frozen behind, 2 = could not evaluate
EOF
}

TARGET="."
JSON=false
QUIET=false

while [[ $# -gt 0 ]]; do
  case "$1" in
    --json)     JSON=true; shift ;;
    --quiet|-q) QUIET=true; shift ;;
    -h|--help)  usage; exit 0 ;;
    -*)         echo "unknown option: $1" >&2; usage; exit 2 ;;
    *)          TARGET="$1"; shift ;;
  esac
done

MANIFEST="$TARGET/.anvil/install-metadata.json"
could_not_evaluate() {
  $QUIET || echo "could not evaluate: $*" >&2
  exit 2
}
if [[ ! -f "$MANIFEST" ]]; then
  $QUIET || echo "could not evaluate: no anvil install manifest at $MANIFEST" >&2
  exit 2
fi

# Flatten newlines so every parse below is independent of one-line vs.
# pretty-printed JSON (a consumer or a tool may have reformatted the manifest).
FLAT="$(tr '\n' ' ' < "$MANIFEST")" || { echo "could not read $MANIFEST" >&2; exit 2; }

# Read a top-level string scalar (`anvil_version`, `commit`). Empty when absent.
read_scalar() {
  local key="$1"
  printf '%s' "$FLAT" \
    | grep -oE "\"$key\"[[:space:]]*:[[:space:]]*\"[^\"]*\"" \
    | head -n1 \
    | sed -E "s/.*\"$key\"[[:space:]]*:[[:space:]]*\"([^\"]*)\".*/\1/" \
    || true
}

# Older installs can still be inspected with shell tools alone. The current
# installer ships a reader that can distinguish escaped and legacy raw roots.
# Assign the field to $2 so shell substitution cannot strip trailing newlines.
read_linked_string() {
  local key="$1" raw reader
  raw="$(read_scalar "$key")"
  reader="$(dirname "${BASH_SOURCE[0]}")/read-linked-manifest.py"
  if [[ "$key" == link_root || "$raw" == *'\'* ]] && [[ -f "$reader" ]] && command -v python3 >/dev/null; then
    raw="$(python3 "$reader" "$MANIFEST" "$key" 2>/dev/null)" || return 1
    raw="${raw%.}"
  fi
  printf -v "$2" '%s' "$raw"
}

# Read a top-level unquoted integer scalar (a linked manifest's
# `layout_version`, written by install-anvil.sh's write_linked_manifest).
# Empty when absent. `read_scalar` matches quoted strings only.
read_integer() {
  local key="$1"
  printf '%s' "$FLAT" \
    | grep -oE "\"$key\"[[:space:]]*:[[:space:]]*-?[0-9]+" \
    | head -n1 \
    | sed -E "s/.*\"$key\"[[:space:]]*:[[:space:]]*(-?[0-9]+).*/\1/" \
    || true
}

# Read a top-level JSON array of strings as whitespace-separated words. Empty
# when the key is absent (a pre-#152 manifest) or the array is `[]`.
read_string_array() {
  local key="$1" block
  block="$(printf '%s' "$FLAT" \
    | grep -oE "\"$key\"[[:space:]]*:[[:space:]]*\[[^]]*\]" \
    | head -n1)" || true
  [[ -n "$block" ]] || return 0
  printf '%s' "$block" \
    | tr ',' '\n' \
    | grep -oE '"[^"]+"' \
    | sed -E 's/^"(.*)"$/\1/' \
    | grep -v -x -e "$key" \
    || true
}

# Read `skill_versions.<skill>`. Empty for a pre-#633 manifest, or for a skill
# with no recorded entry — callers render that as "unknown", never as a guess.
read_skill_version() {
  local skill="$1" block
  block="$(printf '%s' "$FLAT" \
    | grep -oE '"skill_versions"[[:space:]]*:[[:space:]]*\{[^}]*\}' \
    | head -n1)" || true
  [[ -n "$block" ]] || return 0
  printf '%s' "$block" \
    | tr ',' '\n' \
    | grep -E "\"$skill\"[[:space:]]*:[[:space:]]*\"[0-9][^\"]*\"" \
    | head -n1 \
    | sed -E "s/.*\"$skill\"[[:space:]]*:[[:space:]]*\"([0-9][^\"]*)\".*/\1/" \
    || true
}

# ----- Linked mode (issue #1563): the channel decides the version -------------
# True when $1 >= $2 as X.Y.Z versions. `sort -V` orders them numerically per
# component, as scripts/check-surface-version-bump.sh compares VERSIONs; a
# plain string comparison would rank 0.11.9 above 0.11.10.
version_ge() {
  [[ "$1" == "$2" ]] && return 0
  [[ "$(printf '%s\n%s\n' "$2" "$1" | sort -V | tail -n 1)" == "$1" ]]
}

# Resolve the channel a linked manifest names and fill ANVIL_VERSION (the
# channel's VERSION) and LINK_* for the report. Every way the channel cannot
# be read is a `could not evaluate` (exit 2): this script never guesses.
linked_evaluate() {
  local missing=()
  read_linked_string link_root LINK_ROOT || could_not_evaluate "cannot read link_root at $MANIFEST"
  read_linked_string channel LINK_CHANNEL || could_not_evaluate "cannot read channel at $MANIFEST"
  LINK_LAYOUT="$(read_integer layout_version)"
  read_linked_string min_version LINK_MIN_VERSION || could_not_evaluate "cannot read min_version at $MANIFEST"
  [[ -n "$LINK_ROOT" ]] || missing+=(link_root)
  [[ -n "$LINK_CHANNEL" ]] || missing+=(channel)
  [[ -n "$LINK_LAYOUT" ]] || missing+=(layout_version)
  [[ -n "$LINK_MIN_VERSION" ]] || missing+=(min_version)
  if [[ ${#missing[@]} -gt 0 ]]; then
    could_not_evaluate "$MANIFEST is a linked manifest but lacks: ${missing[*]} (re-link it: install.sh --link=<channel> <repo>)"
  fi
  CHANNEL_DIR="${LINK_ROOT%/}/anvil/$LINK_CHANNEL"
  if [[ ! -d "$CHANNEL_DIR" ]]; then
    could_not_evaluate "linked channel '$LINK_CHANNEL' is missing or dangling at $CHANNEL_DIR (install it: install.sh --host --root $LINK_ROOT --channel $LINK_CHANNEL; or re-link: install.sh --link=<channel> <repo>)"
  fi
  if [[ ! -r "$CHANNEL_DIR/VERSION" || ! -r "$CHANNEL_DIR/layout_version" ]]; then
    could_not_evaluate "channel '$LINK_CHANNEL' at $CHANNEL_DIR has no readable VERSION / layout_version file (re-install it: install.sh --host --root $LINK_ROOT --channel $LINK_CHANNEL)"
  fi
  ANVIL_VERSION="$(tr -d '[:space:]' < "$CHANNEL_DIR/VERSION")"
  LINK_CHANNEL_LAYOUT="$(tr -d '[:space:]' < "$CHANNEL_DIR/layout_version")"
  if [[ ! "$ANVIL_VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ || ! "$LINK_CHANNEL_LAYOUT" =~ ^[0-9]+$ ]]; then
    could_not_evaluate "channel '$LINK_CHANNEL' at $CHANNEL_DIR carries an invalid VERSION ('$ANVIL_VERSION') or layout_version ('$LINK_CHANNEL_LAYOUT') (re-install it: install.sh --host --root $LINK_ROOT --channel $LINK_CHANNEL)"
  fi
  LINK_PROBLEMS=()
  if [[ "$LINK_CHANNEL_LAYOUT" != "$LINK_LAYOUT" ]]; then
    LINK_PROBLEMS+=("layout_version differs: this repo was linked at $LINK_LAYOUT, channel '$LINK_CHANNEL' carries $LINK_CHANNEL_LAYOUT -- re-install a current channel (install.sh --host --root $LINK_ROOT --channel $LINK_CHANNEL) or re-link this repo to it (install.sh --link=$LINK_CHANNEL <repo>)")
  fi
  if ! version_ge "$ANVIL_VERSION" "$LINK_MIN_VERSION"; then
    LINK_PROBLEMS+=("min_version not met: channel '$LINK_CHANNEL' is at v$ANVIL_VERSION, below this repo's min_version v$LINK_MIN_VERSION -- move the channel to v$LINK_MIN_VERSION or later (install.sh --host --activate <version> --channel $LINK_CHANNEL)")
  fi
}

json_escape_string() {
  local j="$1" c ch
  j="${j//\\/\\\\}"
  j="${j//\"/\\\"}"
  j="${j//$'\b'/\\b}"
  j="${j//$'\f'/\\f}"
  j="${j//$'\n'/\\n}"
  j="${j//$'\r'/\\r}"
  j="${j//$'\t'/\\t}"
  for c in 01 02 03 04 05 06 07 0b 0e 0f 10 11 12 13 14 15 16 17 18 19 1a 1b 1c 1d 1e 1f; do
    printf -v ch "\\x$c"
    j="${j//"$ch"/\\u00$c}"
  done
  printf '%s' "$j"
}

linked_report() {
  local problem first=true
  if $JSON; then
    printf '{\n'
    printf '  "manifest": "%s",\n' "$(json_escape_string "$MANIFEST")"
    printf '  "mode": "linked",\n'
    printf '  "anvil_version": "%s",\n' "$ANVIL_VERSION"
    printf '  "channel": "%s",\n' "$(json_escape_string "$LINK_CHANNEL")"
    printf '  "link_root": "%s",\n' "$(json_escape_string "$LINK_ROOT")"
    printf '  "layout_version": %s,\n' "$LINK_LAYOUT"
    printf '  "channel_layout_version": %s,\n' "$LINK_CHANNEL_LAYOUT"
    printf '  "min_version": "%s",\n' "$(json_escape_string "$LINK_MIN_VERSION")"
    printf '  "uniformly_current": %s,\n' "$([[ ${#LINK_PROBLEMS[@]} -eq 0 ]] && echo true || echo false)"
    printf '  "problems": ['
    for problem in ${LINK_PROBLEMS[@]+"${LINK_PROBLEMS[@]}"}; do
      $first && first=false || printf ','
      printf '\n    "%s"' "$(json_escape_string "$problem")"
    done
    [[ ${#LINK_PROBLEMS[@]} -gt 0 ]] && printf '\n  '
    printf ']\n}\n'
  elif ! $QUIET; then
    echo "anvil $ANVIL_VERSION (linked: channel '$LINK_CHANNEL' at $CHANNEL_DIR; layout_version $LINK_CHANNEL_LAYOUT, min_version $LINK_MIN_VERSION)"
    if [[ ${#LINK_PROBLEMS[@]} -eq 0 ]]; then
      echo "  current: the channel decides the version, and it satisfies this repo"
    else
      echo "  NOT current:"
      for problem in ${LINK_PROBLEMS[@]+"${LINK_PROBLEMS[@]}"}; do
        echo "    $problem"
      done
    fi
  fi
}

mode=""
read_linked_string mode mode || could_not_evaluate "cannot read mode at $MANIFEST"
if [[ "$mode" == "linked" ]]; then
  linked_evaluate
  linked_report
  [[ ${#LINK_PROBLEMS[@]} -eq 0 ]] && exit 0
  exit 1
fi

ANVIL_VERSION="$(read_scalar anvil_version)"
COMMIT="$(read_scalar commit)"
if [[ -z "$ANVIL_VERSION" ]]; then
  $QUIET || echo "could not evaluate: $MANIFEST has no anvil_version field" >&2
  exit 2
fi

SKIPPED=()
while IFS= read -r line; do
  [[ -n "$line" ]] && SKIPPED+=("$line")
done < <(read_string_array skipped_overrides)

INSTALLED=()
while IFS= read -r line; do
  [[ -n "$line" ]] && INSTALLED+=("$line")
done < <(read_string_array installed_skills)

SKIPPED_N=${#SKIPPED[@]}
TOTAL_N=$((${#INSTALLED[@]} + SKIPPED_N))

if $JSON; then
  printf '{\n'
  printf '  "manifest": "%s",\n' "$MANIFEST"
  printf '  "anvil_version": "%s",\n' "$ANVIL_VERSION"
  printf '  "commit": "%s",\n' "$COMMIT"
  printf '  "skill_count": %s,\n' "$TOTAL_N"
  printf '  "frozen_count": %s,\n' "$SKIPPED_N"
  printf '  "uniformly_current": %s,\n' "$([[ $SKIPPED_N -eq 0 ]] && echo true || echo false)"
  printf '  "frozen_skills": ['
  first=true
  for skill in ${SKIPPED[@]+"${SKIPPED[@]}"}; do
    $first && first=false || printf ','
    ver="$(read_skill_version "$skill")"
    printf '\n    {"skill": "%s", "frozen_at": "%s"}' "$skill" "${ver:-unknown}"
  done
  [[ $SKIPPED_N -gt 0 ]] && printf '\n  '
  printf ']\n}\n'
elif ! $QUIET; then
  if [[ $SKIPPED_N -eq 0 ]]; then
    echo "anvil $ANVIL_VERSION (commit ${COMMIT:-unknown}) — all $TOTAL_N installed skill(s) at $ANVIL_VERSION"
  else
    echo "anvil $ANVIL_VERSION (commit ${COMMIT:-unknown}) — NOT uniformly current:"
    echo "  $SKIPPED_N of $TOTAL_N installed skill(s) are frozen behind the recorded anvil_version."
    for skill in ${SKIPPED[@]+"${SKIPPED[@]}"}; do
      ver="$(read_skill_version "$skill")"
      printf '    %-24s frozen at %s\n' "$skill" "${ver:-unknown}"
    done
    echo "  Those bodies were preserved because they are consumer-modified (the documented"
    echo "  install-anvil.sh skip). Re-run the installer with --force to overwrite them."
  fi
fi

[[ $SKIPPED_N -eq 0 ]] && exit 0
exit 1
