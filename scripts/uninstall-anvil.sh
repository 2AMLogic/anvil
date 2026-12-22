#!/usr/bin/env bash
# uninstall-anvil.sh - Remove a LINKED Anvil install from a consumer repository
# (issue #1563 -- linked install mode 4 of 4, INSTALLER-CONTRACT L7).
#
# A linked consumer (`install.sh --link`, issue #1562, #1589) holds no copy
# of the Anvil payload: `.anvil/anvil`, `.anvil/skills`, `.anvil/roles`,
# `.anvil/scripts`, `.anvil/.venv`, `.claude/agents/anvil`, one
# `.claude/skills/anvil-<skill>` per shipped skill, and one
# `.agents/skills/anvil-<skill>` per shipped skill (or legacy layout-3
# `.agents/skills/anvil`) are directory symlinks into
# `<link-root>/anvil/<channel>/`. Uninstalling is removing those links and the
# installer-written files around them -- never a tree of copied payload.
#
# Removed:
#   .anvil/anvil .anvil/skills .anvil/roles .anvil/scripts .anvil/.venv
#   .claude/agents/anvil .claude/skills/anvil-<skill>
#   .agents/skills/anvil-<skill> (and legacy .agents/skills/anvil)
#                          the payload symlinks: rm -f on the link itself, so
#                          a symlink is never followed, and a dangling one
#                          (a pruned channel) goes the same way
#   .anvil/install-metadata.json   the linked manifest
#   .anvil/pyproject.toml .anvil/uv.lock
#                          installer-generated and version-free
#   <!-- BEGIN ANVIL --> .. <!-- END ANVIL -->
#                          the Anvil block in CLAUDE.md / AGENTS.md; a file
#                          that held nothing else is removed
#   .claude/skills .claude/agents .agents/skills .agents .anvil .claude
#                          only when the above left them empty
#
# Kept (consumer-owned, L8): .anvil/themes/, .anvil/voice/, .anvil/.gitignore,
# the root .gitignore, every other section of CLAUDE.md / AGENTS.md, and every
# skill or agent that is not a link into the channel.
#
# NEVER touches <link-root>: the channel is only looked at (is it there?) to
# report a dangling one; nothing under it is read, written or removed, so a
# read-only or pruned link root makes no difference.
#
# Refused, before anything is removed (exit 1): a COPY install -- a copied
# payload may hold consumer edits that `--force` would have overwritten, but an
# uninstaller must not delete (copy-mode uninstall is out of scope); a path
# the linked layout gives to a symlink that is a real directory or file, or a
# symlink somewhere else; and a merged file whose Anvil block is never closed.
#
# Usage:
#   ./scripts/uninstall-anvil.sh [<target-repo>] [--dry-run] [--yes]
#   ./.anvil/scripts/uninstall-anvil.sh [--dry-run]
#
#   <target-repo>   consumer repo root; resolved as below when omitted
#   --dry-run       print the planned removals; write nothing
#   --yes, -y       no confirmation prompt
#   --help          show this usage
#
# The consumer root is resolved (INSTALLER-CONTRACT L4, the same order as
# resync-installed.sh): an explicit <target-repo>; else $CLAUDE_PROJECT_DIR
# when it holds .anvil/; else the logical directory this script was invoked
# from (cd -L / pwd -L) when that is <root>/.anvil/scripts -- the consumer's
# own symlinked copy; else the git toplevel when it holds .anvil/; else the
# current directory. On a terminal it asks before removing anything.
#
# Exit codes:
#   0 - Removed (or --dry-run: planned, nothing written; or the prompt was
#       declined, nothing removed).
#   1 - Refused (see above), an unknown argument, or a removal that failed.
#   2 - Nothing to uninstall: no .anvil/, no manifest, or a linked manifest
#       that does not name its link root and channel.
set -euo pipefail

if [[ -t 1 ]]; then
  RED=$'\033[0;31m'
  GREEN=$'\033[0;32m'
  BLUE=$'\033[0;34m'
  YELLOW=$'\033[1;33m'
  CYAN=$'\033[0;36m'
  NC=$'\033[0m'
else
  RED=""; GREEN=""; BLUE=""; YELLOW=""; CYAN=""; NC=""
fi

err()  { echo "${RED}error: $*${NC}" >&2; }
info() { echo "${BLUE}> $*${NC}"; }
ok()   { echo "${GREEN}  ok: $*${NC}"; }
warn() { echo "${YELLOW}  warn: $*${NC}"; }
note() { echo "${CYAN}  note: $*${NC}"; }

usage() {
  awk 'NR==1 { next } /^#/ { sub(/^# ?/, ""); print; next } { exit }' "$0"
  exit 0
}

ANVIL_MARK_BEGIN='<!-- BEGIN ANVIL -->'
ANVIL_MARK_END='<!-- END ANVIL -->'

DRY_RUN=false
ASSUME_YES=false
TARGET=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --dry-run)  DRY_RUN=true; shift ;;
    -y|--yes)   ASSUME_YES=true; shift ;;
    -h|--help)  usage ;;
    -*)         err "unknown argument: $1 (try --help)"; exit 1 ;;
    *)
      if [[ -n "$TARGET" ]]; then
        err "unexpected extra argument: $1 (target already set to: $TARGET)"
        exit 1
      fi
      TARGET="$1"
      shift
      ;;
  esac
done

# ----- resolve the consumer repo root (L4) -----------------------------------
resolve_root() {
  local script_dir git_top
  if [[ -n "$TARGET" ]]; then
    REPO_ROOT="$TARGET"
  elif [[ -n "${CLAUDE_PROJECT_DIR:-}" && -d "$CLAUDE_PROJECT_DIR/.anvil" ]]; then
    REPO_ROOT="$CLAUDE_PROJECT_DIR"
  else
    # Logical on purpose (cd -L / pwd -L): a linked consumer's .anvil/scripts
    # is a symlink into the channel, and its physical path names the channel
    # tree, not the consumer.
    script_dir="$(cd -L "$(dirname "${BASH_SOURCE[0]}")" && pwd -L)"
    if [[ "$(basename "$script_dir")" == "scripts" && "$(basename "$(dirname "$script_dir")")" == ".anvil" ]]; then
      REPO_ROOT="$(dirname "$(dirname "$script_dir")")"
    elif git_top="$(git rev-parse --show-toplevel 2>/dev/null)" && [[ -d "$git_top/.anvil" ]]; then
      REPO_ROOT="$git_top"
    else
      REPO_ROOT="$(pwd)"
    fi
  fi
}
resolve_root
if [[ ! -d "$REPO_ROOT" ]]; then
  err "target directory does not exist: $REPO_ROOT -- nothing to uninstall"
  exit 2
fi
# Absolute and without a trailing slash, so every path built from it below
# is spelled one way. Logical (pwd's default), like the resolution above.
REPO_ROOT="$(cd "$REPO_ROOT" && pwd)"

MANIFEST="$REPO_ROOT/.anvil/install-metadata.json"
[[ -d "$REPO_ROOT/.anvil" ]] || { err "no .anvil/ found at $REPO_ROOT -- nothing to uninstall"; exit 2; }
[[ -f "$MANIFEST" ]] || { err "no .anvil/install-metadata.json found at $REPO_ROOT -- nothing to uninstall"; exit 2; }

# ----- what is being uninstalled ---------------------------------------------
read_manifest_field() {
  # Decode the value with the same rules as the linked installer, including
  # the sentinel that preserves trailing newlines in command substitution.
  python3 - "$MANIFEST" "$1" <<'PY'
import json
import sys

with open(sys.argv[1], encoding="utf-8") as manifest:
    value = json.load(manifest).get(sys.argv[2])
if not isinstance(value, str) or "\0" in value:
    value = ""
sys.stdout.write(value + ".")
PY
}

command -v python3 >/dev/null 2>&1 || { err "python3 is required to read the linked manifest"; exit 1; }
mode="$(read_manifest_field mode)" || { err "cannot read manifest at $MANIFEST"; exit 1; }
if [[ "$mode" != "linked." ]]; then
  err "refusing to uninstall $REPO_ROOT: it is a copy install, and this script removes linked installs only"
  err "a copied payload under .anvil/ may hold consumer edits that install-anvil.sh --force would have overwritten"
  err "nothing was removed; copy-mode uninstall is out of scope -- remove what you no longer want by hand"
  exit 1
fi

LINK_ROOT="$(read_manifest_field link_root)"
CHANNEL="$(read_manifest_field channel)"
LINK_ROOT="${LINK_ROOT%.}"
CHANNEL="${CHANNEL%.}"
if [[ -z "$LINK_ROOT" || -z "$CHANNEL" ]]; then
  err "nothing to uninstall: the linked manifest at $MANIFEST does not name its link_root and channel"
  err "so no symlink can be told from one of your own; remove the install by hand"
  exit 2
fi
# The installer records a normalized root and writes this exact spelling,
# including the double slash for --root=/.
CHANNEL_DIR="$LINK_ROOT/anvil/$CHANNEL"

info "linked install: $REPO_ROOT -> channel '$CHANNEL' ($CHANNEL_DIR)"

# ----- preflight: decide every removal before the first one -------------------
# Pure string path arithmetic (no canonicalisation, no forks), as
# install-anvil.sh's find_symlink_below: the consumer root's own path may
# legitimately contain symlinks, so only directories strictly below it count.
symlink_above() {
  # $1 = path relative to $REPO_ROOT. Prints the first symlinked directory
  # strictly between $REPO_ROOT and $1, and returns 0; returns 1 when there is
  # none. Removing <symlinked dir>/x would reach through the link.
  local p
  p="$(dirname "$1")"
  while [[ "$p" != "." ]]; do
    if [[ -L "$REPO_ROOT/$p" ]]; then printf '%s' "$p"; return 0; fi
    p="$(dirname "$p")"
  done
  return 1
}

# True when every Anvil block in $1 is closed, each <!-- BEGIN ANVIL --> line
# followed by an <!-- END ANVIL --> line before the next BEGIN. Read with the
# same line rules as without_anvil_block below, so what it would drop is
# exactly what this accepts.
anvil_blocks_closed() {
  awk -v begin="$ANVIL_MARK_BEGIN" -v end="$ANVIL_MARK_END" '
    index($0, begin) { if (open) exit 1; open = 1; next }
    open && index($0, end) { open = 0; next }
    END { if (open) exit 1 }
  ' "$1"
}

# Print $1 without its Anvil blocks and without trailing blank lines, so a
# file the merge appended the block to comes back as it was.
without_anvil_block() {
  awk -v begin="$ANVIL_MARK_BEGIN" -v end="$ANVIL_MARK_END" '
    index($0, begin) { open = 1; next }
    open && index($0, end) { open = 0; next }
    open { next }
    { lines[++n] = $0 }
    END {
      while (n > 0 && lines[n] ~ /^[[:space:]]*$/) n--
      for (i = 1; i <= n; i++) print lines[i]
    }
  ' "$1"
}

REMOVE_LINKS=()
REMOVE_FILES=()
REMOVE_MERGED=()
STRIP_BLOCKS=()
PROBLEMS=()
problem() { PROBLEMS+=("$1"); }

# Rewrite $1 (a merged file) without its Anvil block, in place (cat > file),
# so the consumer's file keeps its mode and owner; the replacement is produced
# beside it first, and the file is not touched until that succeeded. Checked
# by hand rather than left to set -e: the caller runs this in a `||` list,
# where errexit is suspended.
strip_anvil_block() {
  local file="$1" tmp
  tmp="$(mktemp "$file.anvil-uninstall.XXXXXX")" || return 1
  if ! without_anvil_block "$file" > "$tmp"; then rm -f "$tmp"; return 1; fi
  cat "$tmp" > "$file" || { rm -f "$tmp"; return 1; }
  rm -f "$tmp"
}

# The fixed links of layout_version 4 plus every per-skill Claude and
# Antigravity/Codex shim on disk (and legacy layout-3 `.agents/skills/anvil`
# when present): the channel decides which skills exist, so they are globbed
# rather than derived from a checkout. An absent path is fine
# (.claude/agents/anvil is optional; a skill may have gone); a present one must
# be a symlink into the channel this manifest names -- which holds for a
# dangling one, since only the link's own text is read.
LINK_PATHS=(.anvil/anvil .anvil/skills .anvil/roles .anvil/scripts .anvil/.venv .claude/agents/anvil)
if [[ -e "$REPO_ROOT/.agents/skills/anvil" || -L "$REPO_ROOT/.agents/skills/anvil" ]]; then
  LINK_PATHS+=(.agents/skills/anvil)
fi
for shim in "$REPO_ROOT"/.claude/skills/anvil-* "$REPO_ROOT"/.agents/skills/anvil-*; do
  if [[ -e "$shim" || -L "$shim" ]]; then LINK_PATHS+=("${shim#"$REPO_ROOT"/}"); fi
done

for rel in "${LINK_PATHS[@]}"; do
  path="$REPO_ROOT/$rel"
  if found="$(symlink_above "$rel")"; then
    problem "$rel (reached through the symlinked directory $found -> $(readlink "$REPO_ROOT/$found" 2>/dev/null || echo '?'); this script never removes anything through a symlink)"
  elif [[ -L "$path" ]]; then
    target="$(readlink "$path")"
    case "$target" in
      "$CHANNEL_DIR"/*) REMOVE_LINKS+=("$rel") ;;
      *) problem "$rel -> $target (a symlink, but not into channel '$CHANNEL' at $CHANNEL_DIR, so --link did not write it; nothing was removed -- remove it by hand)" ;;
    esac
  elif [[ -d "$path" ]]; then
    problem "$rel (a real directory where the linked layout has a symlink; it may hold consumer edits -- nothing was removed; move it away or delete it by hand and re-run)"
  elif [[ -e "$path" ]]; then
    problem "$rel (a regular file where the linked layout has a symlink -- nothing was removed; move it away or delete it by hand and re-run)"
  fi
done

# The files --link writes in the consumer (L8) that state nothing a consumer
# authored: the manifest, the version-free pyproject, and the lock file uv
# writes beside it.
for rel in .anvil/install-metadata.json .anvil/pyproject.toml .anvil/uv.lock; do
  path="$REPO_ROOT/$rel"
  if [[ -L "$path" ]]; then
    problem "$rel (a symlink where --link writes a regular file, so --link did not write it; nothing was removed -- remove it by hand)"
  elif [[ -e "$path" ]]; then
    REMOVE_FILES+=("$rel")
  fi
done

# The merged files keep everything that is not the Anvil block; one that held
# nothing else goes entirely.
for name in CLAUDE.md AGENTS.md; do
  file="$REPO_ROOT/$name"
  if [[ -L "$file" ]]; then
    problem "$name (a symlink; this script never rewrites through one -- remove the Anvil block by hand)"
  elif [[ -f "$file" ]] && grep -qF "$ANVIL_MARK_BEGIN" "$file"; then
    if ! anvil_blocks_closed "$file"; then
      problem "$name (an Anvil block that is never closed: $ANVIL_MARK_BEGIN without $ANVIL_MARK_END; nothing was removed -- close or remove the block by hand)"
    elif [[ -n "$(without_anvil_block "$file")" ]]; then
      STRIP_BLOCKS+=("$name")
    else
      REMOVE_MERGED+=("$name")
    fi
  fi
done

if (( ${#PROBLEMS[@]} > 0 )); then
  err "refusing to uninstall $REPO_ROOT: it is not the linked install its manifest describes"
  for line in "${PROBLEMS[@]}"; do
    echo "         $line" >&2
  done
  echo "         Nothing was removed. A linked consumer holds symlinks into channel '$CHANNEL' and the" >&2
  echo "         files --link wrote; anything else at those paths is yours to deal with first." >&2
  exit 1
fi

# ----- the plan, printed by --dry-run and by the confirmation prompt ----------
PLAN=()
for rel in ${REMOVE_LINKS[@]+"${REMOVE_LINKS[@]}"}; do
  PLAN+=("remove $rel -> $(readlink "$REPO_ROOT/$rel")")
done
for rel in ${REMOVE_FILES[@]+"${REMOVE_FILES[@]}"}; do
  PLAN+=("remove $rel")
done
for name in ${REMOVE_MERGED[@]+"${REMOVE_MERGED[@]}"}; do
  PLAN+=("remove $name (nothing but the Anvil block)")
done
for name in ${STRIP_BLOCKS[@]+"${STRIP_BLOCKS[@]}"}; do
  PLAN+=("strip the Anvil block from $name (everything else in it is kept)")
done
PLAN+=("keep .anvil/themes/, .anvil/voice/, .anvil/.gitignore and every other CLAUDE.md / AGENTS.md section (consumer-owned)")

print_plan() {
  local line
  for line in "${PLAN[@]}"; do echo "$1$line"; done
}

if [[ "$DRY_RUN" == true ]]; then
  echo "  [dry-run] uninstall: $REPO_ROOT (linked to channel '$CHANNEL' at $CHANNEL_DIR)"
  print_plan "  [dry-run] "
  warn "DRY-RUN: no files were written"
  exit 0
fi

if [[ "$ASSUME_YES" != true && -t 0 ]]; then
  echo ""
  echo "About to unlink $REPO_ROOT from Anvil channel '$CHANNEL' ($CHANNEL_DIR):"
  print_plan "  "
  read -r -p "Proceed? [y/N] " -n 1 reply || reply=""
  echo ""
  [[ "$reply" =~ ^[Yy]$ ]] || { info "cancelled -- nothing was removed"; exit 0; }
fi

# ----- remove ----------------------------------------------------------------
for rel in ${REMOVE_LINKS[@]+"${REMOVE_LINKS[@]}"}; do
  rm -f "$REPO_ROOT/$rel"
done
for rel in ${REMOVE_FILES[@]+"${REMOVE_FILES[@]}"}; do
  rm -f "$REPO_ROOT/$rel"
done
for name in ${REMOVE_MERGED[@]+"${REMOVE_MERGED[@]}"}; do
  rm -f "$REPO_ROOT/$name"
done
for name in ${STRIP_BLOCKS[@]+"${STRIP_BLOCKS[@]}"}; do
  strip_anvil_block "$REPO_ROOT/$name" || { err "could not strip the Anvil block from $name"; exit 1; }
done

# Directories that only held what was removed; rmdir refuses a non-empty one.
for d in .claude/skills .claude/agents .claude .agents/skills .agents .anvil; do
  rmdir "$REPO_ROOT/$d" 2>/dev/null || true
done

# ----- report ----------------------------------------------------------------
echo ""
echo "  unlinked:    $REPO_ROOT (was linked to channel '$CHANNEL' at $CHANNEL_DIR)"
echo "  removed:     ${#REMOVE_LINKS[@]} symlink(s), ${#REMOVE_FILES[@]} installer-written file(s),"
echo "               the Anvil block in ${#REMOVE_MERGED[@]} file(s) removed and ${#STRIP_BLOCKS[@]} stripped"
echo "  kept:        .anvil/themes/, .anvil/voice/, .anvil/.gitignore and every other CLAUDE.md / AGENTS.md section"
echo "  link root:   $LINK_ROOT untouched (a linked uninstall removes only this repo's own symlinks)"
if [[ ! -d "$CHANNEL_DIR" ]]; then
  note "channel '$CHANNEL' is dangling or gone at $CHANNEL_DIR; its links were removed all the same"
fi
ok "Anvil uninstalled from $REPO_ROOT"
exit 0
