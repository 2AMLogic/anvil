#!/usr/bin/env bash
# install-anvil.sh - Install Anvil into a consumer repository
#
# Usage:
#   ./scripts/install-anvil.sh [OPTIONS] <target-repo>
#
# Options:
#   --skills=<a,b,c>  Install only the listed skills (default: all)
#   --force           Overwrite edits to selected skills (default: skip with warning)
#   --dry-run         Print planned actions, write nothing
#   --check-deps      Check renderer dependencies (marp/pdftoppm/mmdc/pdfjam) and exit
#   --no-sync         Skip the post-install `uv sync --project .anvil` step
#                     (useful for offline installs or hosts without uv)
#   --fix-tracked     Untrack (`git rm -r --cached`, index-only) any files under
#                     .anvil/ that a pre-0.8.0 install committed before the
#                     .anvil/.gitignore existed (issue #684). Never commits —
#                     the staged index change is left for you to commit. Without
#                     this flag the installer only prints a remediation hint.
#   --host            Linked-install host mode (issue #1561; INSTALLER-CONTRACT
#                     L1/L2): install this checkout's consumer-independent
#                     payload ONCE PER MACHINE into <root>/anvil/versions/
#                     <version>/ instead of into a consumer repo, and manage
#                     the channel pointers a linked consumer resolves through.
#                     Takes NO <target-repo>; --skills=, --force and
#                     --fix-tracked are refused. Never calls sudo: the link
#                     root must already exist and be writable (the exact
#                     one-time command is printed when it is not). -y alone
#                     never implies --host (C3).
#       --root <dir>        Link root (default /opt/2amlogic)
#       --channel <name>    Also activate <version> on <name> after installing
#                           (or verifying) it. Default none: installing a
#                           version never activates it by itself.
#       --activate <ver>    Repoint --channel <name> at an ALREADY-installed
#                           X.Y.Z version, atomically (rename(2)); installs
#                           nothing. The same command rolls back.
#       --list              Print each installed version and its channel(s)
#       --prune             Remove every version tree no channel points at
#     --dry-run prints the planned tree / channel move / prune list and
#     writes nothing; --no-sync skips the host .venv (core dependencies via uv).
#   --link[=<channel>] Linked-install consumer mode (issue #1562; INSTALLER-
#                     CONTRACT L3-L8): commit a fixed set of directory
#                     symlinks into <target-repo> that resolve Anvil through
#                     <root>/anvil/<channel>/ on this machine instead of
#                     copying the payload in. Default channel stable; --root
#                     defaults to /opt/2amlogic, as for --host. The channel
#                     must already be installed and activated
#                     (`install.sh --host --channel <name>`). Refuses
#                     --skills=, --force, --fix-tracked, --no-sync and the
#                     --host-only flags; -y never implies it.
#   --copy            Switch a linked consumer back to a copied install:
#                     removes the linked payload symlinks, then installs a
#                     pure copy tree. Without it, copy mode refuses a linked
#                     consumer (issue #1560). A plain copy install needs no
#                     flag; --dev-style live-edit links are not --link.
#   --uninstall <consumer>
#                     Remove a LINKED install from <consumer> (issue #1563;
#                     INSTALLER-CONTRACT L7) by dispatching scripts/
#                     uninstall-anvil.sh: the payload symlinks, the linked
#                     manifest, the generated .anvil/pyproject.toml and the
#                     Anvil block in CLAUDE.md / AGENTS.md go; everything
#                     consumer-owned stays; the link root is never touched.
#                     A copy install is refused. Mutually exclusive with
#                     --host, --link and --copy; --skills=, --force,
#                     --fix-tracked and --no-sync are refused; --dry-run
#                     prints the plan.
#   -y, --yes         Non-interactive (skip confirmation prompts; also
#                     auto-enabled when stdin is not a TTY, e.g. CI pipelines
#                     or `install-anvil.sh . </dev/null`)
#   -h, --help        Show this help and exit
#
# Examples:
#   ./scripts/install-anvil.sh /tmp/test-repo
#   ./scripts/install-anvil.sh --skills=memo /tmp/test-repo
#   ./scripts/install-anvil.sh --dry-run --skills=memo /tmp/test-repo
#   ./scripts/install-anvil.sh --force /tmp/test-repo
#   ./scripts/install-anvil.sh --no-sync /tmp/test-repo
#   ./scripts/install-anvil.sh --host --root /opt/2amlogic --channel stable
#   ./scripts/install-anvil.sh --host --root /opt/2amlogic --activate 0.11.58 --channel canary
#   ./scripts/install-anvil.sh --host --root /opt/2amlogic --list
#   ./scripts/install-anvil.sh --link /tmp/test-repo
#   ./scripts/install-anvil.sh --link=canary --root /opt/2amlogic /tmp/test-repo
#   ./scripts/install-anvil.sh --copy /tmp/test-repo
#   ./scripts/install-anvil.sh --uninstall /tmp/test-repo
#
# Layout produced in <target-repo> (issue #230 — uv-runnable consumer install):
#   .anvil/anvil/                      Importable Python package mirror.
#                                      `from anvil.lib.render_gate import gate`
#                                      resolves to .anvil/anvil/lib/render_gate/.
#     anvil/lib/                       Framework Python (was .anvil/lib/ pre-#230).
#     anvil/skills/<name>/lib/         Skill-side Python.
#   .anvil/pyproject.toml              Generated uv project descriptor. Declares
#                                      the core dependencies so a
#                                      `uv sync --project .anvil` from the
#                                      consumer root pulls the framework's
#                                      runtime dependencies without referencing
#                                      the anvil source repo.
#   .anvil/.gitignore                  Self-contained ignore file (issue #674)
#                                      suppressing the Python runtime artifacts
#                                      the .anvil/ footprint generates:
#                                      `__pycache__/`, `*.py[cod]`, the
#                                      `.venv/` created at Stage 10.5, and the
#                                      `*.egg-info/` that same `uv sync`
#                                      materializes via the setuptools editable
#                                      install (issue #877). Written once
#                                      (skip-if-exists), with an append-only
#                                      reconciliation for patterns added to the
#                                      template after a consumer's install; the
#                                      consumer's root .gitignore is left
#                                      untouched.
#   .anvil/roles/                      Generic role definitions (always installed).
#   .anvil/skills/<name>/              Canonical skill bodies (consumer override
#                                      target: SKILL.md, commands/, templates/,
#                                      rubric.md, examples/, etc.). The skill's
#                                      Python `lib/` lives separately under
#                                      .anvil/anvil/skills/<name>/lib/ so the
#                                      import path and the override path are
#                                      explicitly distinct.
#   .anvil/CLAUDE.md                   Full Anvil guide.
#   .anvil/install-metadata.json       TRACKED manifest (anvil_version, commit,
#                                      layout_version, installed_skills,
#                                      skipped_overrides, skill_hashes,
#                                      skill_versions, skill_files, lib_hash).
#                                      Byte-identical across every machine that
#                                      installed the same revision (issue #894).
#   .anvil/.install-local.json         Gitignored, MACHINE-LOCAL sidecar
#                                      (anvil_source absolute path, install_date;
#                                      issue #894 — mirrors Loom's
#                                      .loom/loom-source-path and Repo Skills'
#                                      .claude/skills/repo/.install-local.json).
#   .anvil/scripts/resync-installed.sh  Consumer-side resync (issue #894): a
#                                      thin delegator that re-invokes the
#                                      recorded source's own install-anvil.sh
#                                      with the currently-installed skill set
#                                      and no --force — the non-destructive
#                                      refresh IS a bare re-install.
#   .claude/skills/anvil-<name>/SKILL.md  Thin Claude registration shim
#                                         (depth 1: Claude Code only discovers
#                                         SKILL.md at .claude/skills/<name>/.)
#   .agents/skills/anvil-<name>/SKILL.md  Thin Antigravity / Codex CLI registration
#                                         shim (issue #1003, #1589; depth 1:
#                                         Codex and Antigravity CLI scan
#                                         repo-root .agents/skills/<name>/ for
#                                         SKILL.md). Same minimal
#                                         name+description frontmatter contract
#                                         as Claude's shim, same
#                                         "canonical body stays under .anvil/"
#                                         thin-pointer content plus compact
#                                         direct phase-routing pointers to
#                                         .anvil/skills/<name>/commands/*.md,
#                                         same anvil-<name> naming). Written and
#                                         pruned 1:1 alongside the Claude shim
#                                         above -- no wrapping plugin manifest.
#   .claude/agents/anvil-<skill>-<phase>.md  Per-skill-phase subagent
#                                            registrations (issue #377).
#                                            Mirrors loom-* agent files.
#                                            Pattern-matched copy so the
#                                            installer never disturbs
#                                            non-anvil agents under
#                                            .claude/agents/ (e.g. loom-*).
#   CLAUDE.md                          Updated with additive <!-- BEGIN ANVIL --> block.
#   AGENTS.md                          Updated with additive <!-- BEGIN ANVIL --> block
#                                      (issue #1004; Codex CLI's always-on
#                                      repo-instructions entry point, the
#                                      direct analog of CLAUDE.md for Claude
#                                      Code). Same create / replace-in-place /
#                                      append semantics as the CLAUDE.md
#                                      merge -- the runtime-neutral block
#                                      prose is shared between the two files;
#                                      only the invocation-adapter line
#                                      differs (`/anvil:<skill>` for Claude
#                                      vs. the `.agents/skills/anvil-<skill>/`
#                                      registration path for Codex).
#
# Anvil is forge-optional: git is not required in the target.
# Coexists with Loom: CLAUDE.md / AGENTS.md merges are additive and marker-bounded.
#
# v0 distribution model: installs from a local checkout (this script's parent dir).
# A future "fetch from release" branch can be added when Anvil ships via package
# managers; out of scope for the v0 implementation.
#
# Layout note (issue #230): Prior installs shipped framework Python at
# `.anvil/lib/` and skill Python at `.anvil/skills/<name>/lib/`. That layout
# was NOT importable as `anvil.lib.*` because there was no `anvil/` package
# root and no `pyproject.toml`. From this version the install ships an
# uv-runnable `.anvil/anvil/` package mirror + `.anvil/pyproject.toml`, and
# `uv run --project .anvil python -c "from anvil.lib.render_gate import gate"`
# works from the consumer root with no manual `uv add` or symlink shims.
# The pre-#230 `.anvil/lib/` location is detected on upgrade and a one-line
# migration warning surfaces (we don't auto-delete to avoid surprising
# consumers who hand-edited override files there).
#
# Host (linked) mode layout, `--host` (issue #1561): copy mode stays the
# default. Linked mode installs the payload once per machine and lets
# consumers point at it through a channel; this installer implements its host
# half (`L1` host install, `L2` channels, `L4` consumer-independent payload of
# 2AMLogic/repo's INSTALLER-CONTRACT.md; the consumer half, `--link`, is
# #1562). Produced under the link root:
#   <root>/anvil/versions/<version>/   One immutable install of one release:
#                                      VERSION, layout_version (4), CLAUDE.md
#                                      (date-free), pyproject.toml, the
#                                      importable `anvil/` mirror (copy mode's
#                                      Stage 5 + 7 shape), `skills/<name>/`
#                                      for every shipped skill with its
#                                      `lib/` (the #743 direct-invocation
#                                      path), `roles/`, `scripts/`, the
#                                      pre-rendered `claude-skills/` and
#                                      `codex-skills/` shims, `agents/`, and
#                                      (unless --no-sync) a relocatable
#                                      `.venv/` whose `anvil.pth` names this
#                                      tree's final path.
#   <root>/anvil/<channel>             Symlink to versions/<version>; swapped
#                                      with rename(2) so it is never missing.
# A version tree is never rewritten in place: a re-run either verifies it
# byte-identical (staging under ${TMPDIR:-/tmp}, never under <root>) or
# refuses. Nothing under it is rendered for one consumer.
#
# Linked layout produced in <target-repo> by `--link` (issue #1562, #1589):
# the same on every machine, so it is committed. 54 directory symlinks as of
# layout_version 4 (six fixed + two per shipped skill; the count is 2x the
# number of claude-skills/anvil-* directories the channel ships plus six):
#   .anvil/anvil, .anvil/skills, .anvil/roles, .anvil/scripts, .anvil/.venv,
#   .claude/agents/anvil
#                                      -> <root>/anvil/<channel>/<subdir>
#   .claude/skills/anvil-<name>        -> <root>/anvil/<channel>/claude-skills/anvil-<name>
#   .agents/skills/anvil-<name>        -> <root>/anvil/<channel>/codex-skills/anvil-<name>
#                                         (one per shipped skill on both
#                                         harnesses: Claude Code and
#                                         Antigravity CLI find skills only
#                                         directly under .claude/skills/ and
#                                         .agents/skills/ at depth 1).
# Never a per-file symlink, never a copy of the payload (L3). What stays in
# the consumer and is consumer-owned (L8): .anvil/pyproject.toml (version-
# free), .anvil/.gitignore, .anvil/install-metadata.json (mode: linked, no
# version or commit -- the channel decides), .anvil/themes/, .anvil/voice/,
# the root .gitignore additions and the version-free Anvil block in CLAUDE.md
# / AGENTS.md. `uv run --project .anvil` resolves the channel's .venv and
# writes nothing under the link root (L4).

set -euo pipefail

# ----- ANSI colors -----------------------------------------------------------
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

error() { echo "${RED}error: $*${NC}" >&2; exit 1; }
info()  { echo "${BLUE}> $*${NC}"; }
ok()    { echo "${GREEN}  ok: $*${NC}"; }
warn()  { echo "${YELLOW}  warn: $*${NC}"; }
note()  { echo "${CYAN}  note: $*${NC}"; }

# True when $TARGET is inside a git work tree. A plain `-d "$TARGET/.git"` test
# is wrong for a linked worktree, where `.git` is a regular file (`gitdir: ...`)
# rather than a directory (#1456). Requires `git` on PATH (forge-optional).
is_git_worktree() {
  command -v git >/dev/null 2>&1 \
    && git -C "$TARGET" rev-parse --is-inside-work-tree >/dev/null 2>&1
}

# ----- Symlinked-destination refusal (issue #1560, #1559 AC3) ----------------
# Copy mode never replaces, deletes, or writes through a symlinked managed
# destination. A consumer that had linked `.anvil/skills`, `.anvil/roles`, a
# `.claude/skills/anvil-<skill>/` shim, or any other payload path to a shared
# tree (the linked-mode layout #1559 specifies) and then ran this installer
# used to get the link silently swapped for a copy -- or, worse, the shared
# tree written into or deleted through the link. Two layers, both backed by
# the helpers below:
#
#   * Stage 4.5 preflights every managed destination BEFORE the confirmation
#     prompt and before the first mutating stage, so a refusal leaves the
#     consumer tree byte-identical instead of half-installed (the late-stage
#     destinations -- .anvil/scripts at 8.7, the manifest at 9, .venv at
#     10.5 -- are covered by the same pass as the early ones).
#   * Every low-level copy / replace / prune helper and every registration
#     write site (skill shims, agent shims, the resync script) re-asserts on
#     its own destination, so a symlink the preflight could not foresee (a
#     removed skill's shim dir, computed from the prior manifest at Stage 7.6)
#     is still refused at the point of action. The fixed single-file writers
#     under .anvil/ (write_guide, write_manifest, write_install_local_sidecar,
#     write_consumer_pyproject, write_anvil_gitignore) carry no per-call
#     guard: the preflight enumerates their destinations, and write_guide is
#     sourced in isolation, by name, by the guide-strips-foreign-blocks test
#     suite -- a cross-helper call there would break it.
#
# Scope of a check: `$path` itself and every ancestor STRICTLY between `$path`
# and `$root`. `$root` and everything above it are never inspected -- $TARGET's
# own path may legitimately contain symlinks (macOS `/tmp -> /private/tmp`,
# `/var -> /private/var`, a symlinked repo parent), so a `realpath`-style
# canonicalisation would refuse honest installs. Only `-L` is consulted, never
# `-e`/`-d`: a dangling symlink is still a symlink, and `-d` follows links
# (which is how Stage 3 mistakes one for an upgrade). Interior symlinks INSIDE
# a managed tree are out of scope -- the shipped memo skill carries a test-
# fixture symlink that a normal install copies through.
#
# Print the first symlink found walking `$2` up to `$1` (exclusive) and return
# 0; print nothing and return 1 when neither `$2` nor any ancestor strictly
# below `$1` is a symlink. Pure string path arithmetic (no canonicalisation,
# no forks), so the path printed is exactly the one the caller built under
# $TARGET and the error can name it verbatim.
find_symlink_below() {
  local root="$1" p="$2"
  root="${root%/}"
  p="${p%/}"
  while [[ -n "$p" && "$p" != "/" && "$p" != "$root" ]]; do
    if [[ -L "$p" ]]; then printf '%s' "$p"; return 0; fi
    p="${p%/*}"
    [[ -n "$p" ]] || p="/"
  done
  return 1
}

# Refuse (exit 1, error on stderr naming the symlink) when `$path` or an
# ancestor of it below `$root` is a symlink. The per-call guard for every
# write site under $TARGET.
#
# Copy mode only. The helpers that carry it (copy_tree, write_shim, ...) are
# shared with --host (issue #1561), which has no $TARGET: it writes to its own
# staging tree and the link root, and either may legitimately sit behind a
# symlink (macOS routes $TMPDIR through the /var symlink). Under --host the
# walk would run with an empty root -- inspecting every ancestor up to / --
# and refuse the install for a symlink that is not a managed destination.
assert_no_symlink_target() {
  local root="$1" path="$2" found
  [[ "$HOST_MODE" == true ]] && return 0
  if found="$(find_symlink_below "$root" "$path")"; then
    error "symlinked destination refused: $found -> $(readlink "$found" 2>/dev/null || echo '?') (copy mode never replaces, deletes, or writes through a symlinked destination; issue #1560)"
  fi
}

# Refuse (exit 1, error on stderr) when any of the given managed
# destinations, or an ancestor of one below $TARGET, is a symlink. Every
# offender is reported -- deduplicated, in argument order -- so a linked-mode
# consumer sees the whole layout at once instead of one link per re-run.
#
# Under --copy the offenders that are exactly the linked layout's own payload
# links are not a refusal: that is the linked install the flag exists to
# switch back. They are collected into COPY_SWITCH_LINKS for removal after
# the confirmation prompt, and only a symlink that is NOT part of the layout
# still refuses -- so an unexpected link can never slip through a switch.
refuse_symlinked_destinations() {
  local p found b seen rel
  local -a bad=()
  for p in "$@"; do
    if found="$(find_symlink_below "$TARGET" "$p")"; then
      seen=false
      for b in ${bad[@]+"${bad[@]}"}; do
        if [[ "$b" == "$found" ]]; then seen=true; break; fi
      done
      $seen || bad+=("$found")
    fi
  done
  if (( ${#bad[@]} == 0 )); then return 0; fi
  if [[ "$COPY_SWITCH" == true ]]; then
    local -a unknown=()
    for b in "${bad[@]}"; do
      rel="${b#"$TARGET"/}"
      if copy_switch_is_linked_link "$rel"; then COPY_SWITCH_LINKS+=("$b"); else unknown+=("$b"); fi
    done
    if (( ${#unknown[@]} == 0 )); then
      note "linked install detected: ${#COPY_SWITCH_LINKS[@]} payload symlink(s) will be removed before the copy install (--copy)"
      return 0
    fi
    bad=("${unknown[@]}")
  fi
  if (( ${#bad[@]} > 0 )); then
    echo "${RED}error: refusing to install: symlinked managed destination(s) under $TARGET${NC}" >&2
    for b in "${bad[@]}"; do
      echo "         $b -> $(readlink "$b" 2>/dev/null || echo '?')" >&2
    done
    echo "         Copy mode never replaces, deletes, or writes through a symlinked destination" >&2
    echo "         (issue #1560). A symlink at one of these paths usually means the tree was set" >&2
    echo "         up as a linked install, which copy mode cannot manage. To switch it back to a" >&2
    echo "         copied install, re-run with --copy; otherwise remove the symlink(s) before" >&2
    echo "         re-running the installer." >&2
    exit 1
  fi
}

link_manifest_is_linked() {
  local mode
  [[ -f "$1" ]] || return 1
  mode="$(read_linked_manifest_field "$1" mode)" || error "cannot read manifest at $1"
  [[ "$mode" == linked. ]]
}

# The writer records the normalized root. Preserve its spelling even for
# "/", where the link text starts with "//".
host_tool_dir() { printf '%s/anvil' "$1"; }

# Decode a string scalar ($2) from install-metadata.json ($1). Append a
# sentinel so command substitution cannot strip newlines from the value.
# A missing, non-string or NUL-containing value gives no ownership evidence.
read_linked_manifest_field() {
  command -v python3 >/dev/null 2>&1 || error "python3 is required to read the linked manifest"
  python3 "$ANVIL_ROOT/scripts/read-linked-manifest.py" "$1" "$2"
}

# True when $1 (a path relative to $TARGET) is one of the directory symlinks
# --link writes: the fixed links, one Claude and one Antigravity/Codex shim per
# skill shipped by this checkout, a legacy layout-3 `.agents/skills/anvil` link,
# or -- for a channel that ships a skill this checkout no longer carries -- a
# depth-1 `.claude/skills/anvil-*` / `.agents/skills/anvil-*` symlink pointing
# directly into the linked manifest's `<link_root>/anvil/<channel>/` directory.
# COPY_SWITCH removes exactly these and nothing else.
copy_switch_is_linked_link() {
  local rel="$1" entry skill shim link_target
  for entry in "${LINK_FIXED_DIRS[@]}"; do
    [[ "$rel" == "${entry%%:*}" ]] && return 0
  done
  [[ "$rel" == ".agents/skills/anvil" ]] && return 0
  for skill in "${ALL_SKILLS[@]}"; do
    [[ "$rel" == ".claude/skills/anvil-$skill" || "$rel" == ".agents/skills/anvil-$skill" ]] && return 0
  done
  if [[ -n "${COPY_SWITCH_CHANNEL_DIR:-}" && "$rel" == .claude/skills/anvil-* && "$rel" != .claude/skills/*/* ]]; then
    shim="${rel#.claude/skills/}"
    link_target="$(readlink "$TARGET/$rel" 2>/dev/null || true)"
    [[ "$link_target" == "$COPY_SWITCH_CHANNEL_DIR/claude-skills/$shim" ]] && return 0
  fi
  if [[ -n "${COPY_SWITCH_CHANNEL_DIR:-}" && "$rel" == .agents/skills/anvil-* && "$rel" != .agents/skills/*/* ]]; then
    shim="${rel#.agents/skills/}"
    link_target="$(readlink "$TARGET/$rel" 2>/dev/null || true)"
    [[ "$link_target" == "$COPY_SWITCH_CHANNEL_DIR/codex-skills/$shim" ]] && return 0
  fi
  return 1
}

usage() {
  # The Usage / Options / Examples block lives in the header comment. The
  # range covers through the "Layout produced" header line so --help shows
  # the operator-facing surface (flags + examples + brief layout summary)
  # without dumping the long architectural notes that follow.
  sed -n '2,114p' "$0" | sed 's/^# \{0,1\}//'
  exit 0
}

# ----- CLAUDE.md / AGENTS.md marker + adapter constants ---------------------
# ANVIL_MARK_BEGIN/END and ANVIL_POINTER are the shared, runtime-neutral
# content written into BOTH CLAUDE.md (Claude Code's always-on repo
# instructions) and AGENTS.md (Codex CLI's equivalent, issue #1004) -- one
# generated source, not two independently hand-maintained templates. The
# only per-runtime difference is the invocation-adapter line: Claude Code
# discovers a skill via the `/anvil:<skill>` slash command, Codex CLI via
# the `.agents/skills/anvil-<skill>/SKILL.md` registration written by
# write_codex_shim() (issue #1003) -- that Claude-specific slash-command
# syntax is deliberately isolated into ANVIL_ADAPTER_CLAUDE rather than
# leaking into the shared ANVIL_POINTER prose.
ANVIL_MARK_BEGIN='<!-- BEGIN ANVIL -->'
ANVIL_MARK_END='<!-- END ANVIL -->'
ANVIL_POINTER='This repository uses [Anvil](https://github.com/2AMLogic/anvil) for AI-powered artifact creation. See `.anvil/CLAUDE.md` for the full guide (skills, rubric, state machine). To upgrade Anvil, re-run `install-anvil.sh .` from the anvil checkout without `--skills=` to pick up newly-shipped skills; pass `--skills=...` only to install a strict subset.'
ANVIL_ADAPTER_CLAUDE='In Claude Code, invoke an installed skill via `/anvil:<skill>` (e.g. `/anvil:paper-draft <slug>`) -- the per-skill registration shim lives at `.claude/skills/anvil-<skill>/`.'
ANVIL_ADAPTER_CODEX='In Antigravity CLI (`agy`), invoke an installed skill via `/anvil-<skill> [<phase>] [<slug>]` (e.g. `/anvil-paper draft <slug>`); in Codex CLI, invoke `$anvil-<skill>` from the skill picker -- in both harnesses the registration shim lives at `.agents/skills/anvil-<skill>/SKILL.md` and points back to the canonical body under `.anvil/skills/<skill>/`.'

# ----- Argument parsing ------------------------------------------------------
SKILLS_FILTER=""
FORCE=false
DRY_RUN=false
CHECK_DEPS_ONLY=false
NON_INTERACTIVE=false
NO_SYNC=false
FIX_TRACKED=false
TARGET=""
# --host (linked-install host mode, issue #1561) and its sub-flags.
HOST_MODE=false
HOST_ROOT=""
HOST_CHANNEL=""
HOST_ACTIVATE=""
HOST_LIST=false
HOST_PRUNE=false
# --link (linked-install consumer mode, issue #1562) and --copy, the explicit
# switch back from a linked install to a copied one.
LINK_MODE=false
LINK_CHANNEL=""
COPY_SWITCH=false
# --uninstall: remove a linked install (issue #1563, L7) by dispatching
# scripts/uninstall-anvil.sh.
UNINSTALL_MODE=false
# Linked payload symlinks Stage 4.5 found and --copy will remove (filled by
# refuse_symlinked_destinations).
COPY_SWITCH_LINKS=()

# ----- The linked layout (issue #1562, #1589; INSTALLER-CONTRACT L3) ----------
# The directory symlinks --link writes into a consumer, as `relative path
# <colon> channel subdirectory`. The set IS the layout: it changes only with a
# layout_version bump, never because a release added or renamed a file. Both
# per-skill Claude shims (`.claude/skills/anvil-<skill>`) and per-skill
# Antigravity / Codex shims (`.agents/skills/anvil-<skill>`) are appended by
# link_layout_paths(), since Claude Code and Antigravity CLI (`agy`) only scan
# skills at depth 1. Defined here, ahead of every mode, because Stage 4.5
# (--copy) and --link both read this one list.
LINK_FIXED_DIRS=(
  ".anvil/anvil:anvil"
  ".anvil/skills:skills"
  ".anvil/roles:roles"
  ".anvil/scripts:scripts"
  ".anvil/.venv:.venv"
  ".claude/agents/anvil:agents"
)
# What a channel tree must carry before anything is linked. .venv is among
# them on purpose: a tree installed with --no-sync must fail the preflight
# rather than leave a linked consumer with a dangling .anvil/.venv.
LINK_REQUIRED_SUBDIRS=(anvil skills roles scripts .venv codex-skills claude-skills agents)
# The channel --link uses when none is named.
LINK_DEFAULT_CHANNEL="stable"

# Print `relative path<TAB>channel subdirectory` for every link of the layout,
# given the shim directory names (anvil-<skill>) the channel ships.
link_layout_paths() {
  local entry shim
  for entry in "${LINK_FIXED_DIRS[@]}"; do
    printf '%s\t%s\n' "${entry%%:*}" "${entry##*:}"
  done
  for shim in "$@"; do
    printf '%s\t%s\n' ".claude/skills/$shim" "claude-skills/$shim"
    printf '%s\t%s\n' ".agents/skills/$shim" "codex-skills/$shim"
  done
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --skills=*) SKILLS_FILTER="${1#--skills=}"; [[ -z "$SKILLS_FILTER" ]] && error "--skills requires a comma-separated list"; shift ;;
    --skills)   shift; SKILLS_FILTER="${1:-}"; [[ -z "$SKILLS_FILTER" ]] && error "--skills requires a comma-separated list"; shift ;;
    --force)    FORCE=true; shift ;;
    --dry-run)  DRY_RUN=true; shift ;;
    --check-deps) CHECK_DEPS_ONLY=true; shift ;;
    --no-sync)  NO_SYNC=true; shift ;;
    --fix-tracked) FIX_TRACKED=true; shift ;;
    --host)     HOST_MODE=true; shift ;;
    --link)     LINK_MODE=true; shift ;;
    --link=*)   LINK_MODE=true; LINK_CHANNEL="${1#--link=}"; [[ -z "$LINK_CHANNEL" ]] && error "--link= requires a channel name (e.g. --link=stable)"; shift ;;
    --copy)     COPY_SWITCH=true; shift ;;
    --uninstall) UNINSTALL_MODE=true; shift ;;
    --root)     shift; HOST_ROOT="${1:-}"; [[ -z "$HOST_ROOT" ]] && error "--root requires a directory"; shift ;;
    --root=*)   HOST_ROOT="${1#--root=}"; [[ -z "$HOST_ROOT" ]] && error "--root requires a directory"; shift ;;
    --channel)  shift; HOST_CHANNEL="${1:-}"; [[ -z "$HOST_CHANNEL" ]] && error "--channel requires a name (e.g. stable, canary)"; shift ;;
    --channel=*) HOST_CHANNEL="${1#--channel=}"; [[ -z "$HOST_CHANNEL" ]] && error "--channel requires a name (e.g. stable, canary)"; shift ;;
    --activate) shift; HOST_ACTIVATE="${1:-}"; [[ -z "$HOST_ACTIVATE" ]] && error "--activate requires an X.Y.Z version"; shift ;;
    --activate=*) HOST_ACTIVATE="${1#--activate=}"; [[ -z "$HOST_ACTIVATE" ]] && error "--activate requires an X.Y.Z version"; shift ;;
    --list)     HOST_LIST=true; shift ;;
    --prune)    HOST_PRUNE=true; shift ;;
    -y|--yes)   NON_INTERACTIVE=true; shift ;;
    -h|--help)  usage ;;
    --*)        error "unknown option: $1 (run with --help to see usage)" ;;
    *)
      if [[ -n "$TARGET" ]]; then
        error "unexpected extra argument: $1 (target already set to: $TARGET)"
      fi
      TARGET="$1"
      shift
      ;;
  esac
done

# ----- Mode flag validation ---------------------------------------------------
# Runs before anything else so a misused invocation is refused before a single
# line of install output, let alone a write. `--host` writes outside any
# consumer, so by C3 it is its own explicit flag: -y never implies it, and the
# host sub-flags are meaningless (and refused) without it. Consumer-scoped
# flags are refused under it: the version tree carries every shipped skill,
# knows no consumer overrides, and is immutable, so --skills=, --force and
# --fix-tracked have nothing to act on. `--link` is likewise its own explicit
# flag (it rewrites the consumer's layout) and takes no copy-only flag: a
# linked consumer resolves every skill the channel ships, the payload is
# immutable, and the venv is the host's. `--uninstall` is likewise its own
# explicit flag (it removes a consumer's whole linked install) and takes no
# host flag and no copy-only flag: there is no skill selection to uninstall.
host_validate_channel_name() {
  [[ "$1" =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ && "$1" != "versions" ]] \
    || error "invalid channel name: '$1' (letters, digits, '.', '_' or '-' only, and not 'versions'; e.g. stable, canary)"
}

uninstall_validate_flags() {
  [[ -n "$TARGET" ]] \
    || error "--uninstall requires the consumer repository to uninstall from (got none)"
  [[ -n "$SKILLS_FILTER" ]] \
    && error "--skills= is a copy-mode flag and is not valid with --uninstall: a linked uninstall removes every skill link the consumer holds"
  [[ "$FORCE" == true ]] \
    && error "--force is a copy-mode flag and is not valid with --uninstall: a linked consumer holds no copies to overwrite"
  [[ "$FIX_TRACKED" == true ]] \
    && error "--fix-tracked is a copy-mode flag and is not valid with --uninstall"
  [[ "$NO_SYNC" == true ]] \
    && error "--no-sync is a copy-mode flag and is not valid with --uninstall: nothing is installed"
  return 0
}

link_validate_flags() {
  [[ -n "$SKILLS_FILTER" ]] \
    && error "--skills= is a copy-mode flag and is not valid with --link: a linked consumer resolves every skill the channel ships (INSTALLER-CONTRACT L3)"
  [[ "$FORCE" == true ]] \
    && error "--force is a copy-mode flag and is not valid with --link: a linked consumer holds no copies to overwrite; --link refuses a consumer-modified copy install and names the files"
  [[ "$FIX_TRACKED" == true ]] \
    && error "--fix-tracked is a copy-mode flag and is not valid with --link"
  [[ "$NO_SYNC" == true ]] \
    && error "--no-sync is a copy-mode flag and is not valid with --link: a linked consumer uses the channel's own .venv"
  [[ -n "$HOST_CHANNEL" ]] && error "--channel requires --host; with --link pass the channel as --link=<name>"
  [[ -n "$HOST_ACTIVATE" ]] && error "--activate requires --host"
  [[ "$HOST_LIST" == true ]] && error "--list requires --host"
  [[ "$HOST_PRUNE" == true ]] && error "--prune requires --host"
  LINK_CHANNEL="${LINK_CHANNEL:-$LINK_DEFAULT_CHANNEL}"
  host_validate_channel_name "$LINK_CHANNEL"
}

host_validate_flags() {
  local actions=0
  local modes=0
  [[ "$HOST_MODE" == true ]] && modes=$((modes + 1))
  [[ "$LINK_MODE" == true ]] && modes=$((modes + 1))
  [[ "$COPY_SWITCH" == true ]] && modes=$((modes + 1))
  [[ "$UNINSTALL_MODE" == true ]] && modes=$((modes + 1))
  [[ "$modes" -le 1 ]] || error "--host, --link, --copy and --uninstall are mutually exclusive"
  if [[ "$LINK_MODE" == true ]]; then
    link_validate_flags
    return 0
  fi
  if [[ "$HOST_MODE" != true ]]; then
    [[ -n "$HOST_ROOT" ]] && error "--root requires --host or --link"
    [[ -n "$HOST_CHANNEL" ]] && error "--channel requires --host"
    [[ -n "$HOST_ACTIVATE" ]] && error "--activate requires --host"
    [[ "$HOST_LIST" == true ]] && error "--list requires --host"
    [[ "$HOST_PRUNE" == true ]] && error "--prune requires --host"
    if [[ "$UNINSTALL_MODE" == true ]]; then
      uninstall_validate_flags
    fi
    return 0
  fi
  [[ -n "$TARGET" ]] \
    && error "--host takes no consumer repository argument (got: $TARGET); it installs into <root>/anvil/versions/<version>/ -- relocate it with --root <dir>"
  [[ -n "$SKILLS_FILTER" ]] \
    && error "--skills= is a copy-mode flag and is not valid with --host: a version tree always carries every shipped skill (INSTALLER-CONTRACT L4)"
  [[ "$FORCE" == true ]] \
    && error "--force is a copy-mode flag and is not valid with --host: a version tree is immutable once published (L1); install the new version and --prune the old one"
  [[ "$FIX_TRACKED" == true ]] \
    && error "--fix-tracked is a copy-mode flag and is not valid with --host"
  [[ "$HOST_LIST" == true ]] && actions=$((actions + 1))
  [[ "$HOST_PRUNE" == true ]] && actions=$((actions + 1))
  [[ -n "$HOST_ACTIVATE" ]] && actions=$((actions + 1))
  [[ "$actions" -le 1 ]] || error "--list, --prune and --activate are mutually exclusive"
  if [[ -n "$HOST_ACTIVATE" ]]; then
    [[ -n "$HOST_CHANNEL" ]] || error "--activate requires --channel <name>"
    [[ "$HOST_ACTIVATE" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] \
      || error "--activate requires an installed X.Y.Z version (got: '$HOST_ACTIVATE')"
  fi
  if [[ -n "$HOST_CHANNEL" ]]; then
    [[ "$HOST_LIST" == true || "$HOST_PRUNE" == true ]] \
      && error "--channel is not valid with --list or --prune (channels are only moved by an install or --activate)"
    host_validate_channel_name "$HOST_CHANNEL"
  fi
  return 0
}
host_validate_flags

# Auto-detect non-interactive mode when stdin is not a TTY (agent shells,
# CI pipelines, `install-anvil.sh . </dev/null`). Without this, the
# confirmation prompt below hits EOF on `read`, which under `set -euo
# pipefail` (see line 77 above) silently aborts the script with exit 1 and
# no diagnostic. Mirrors install-loom.sh:285-293. The explicit `--yes` flag
# is still honored on a TTY; the note below only prints when the auto-detect
# is what flipped the flag.
if [[ "$NON_INTERACTIVE" != true ]] && [[ ! -t 0 ]]; then
  NON_INTERACTIVE=true
  note "stdin is not a TTY — proceeding non-interactively (use --yes explicitly to suppress this note)"
fi

# ----- --uninstall: dispatch to scripts/uninstall-anvil.sh (issue #1563) -----
# Nothing of the install pipeline below applies: no source skill enumeration,
# no renderer check, no staging. The uninstaller is a zero-dependency script
# shipped beside this one (and into every host version tree's scripts/ by
# host_build_payload), so it runs from this checkout and its exit code is
# relayed as is: 0 removed (or previewed), 1 refused (a copy install, or a
# path that is not one of Anvil's links), 2 nothing to uninstall.
if [[ "$UNINSTALL_MODE" == true ]]; then
  UNINSTALLER="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/uninstall-anvil.sh"
  [[ -f "$UNINSTALLER" ]] \
    || error "source checkout missing scripts/uninstall-anvil.sh -- cannot uninstall"
  TARGET="${TARGET/#\~/$HOME}"
  UNINSTALL_ARGS=()
  if [[ "$DRY_RUN" == true ]]; then UNINSTALL_ARGS+=(--dry-run); fi
  # Non-interactive here means no prompt there; on a terminal the uninstaller
  # asks before it removes anything, as --link and the copy switch do.
  if [[ "$NON_INTERACTIVE" == true ]]; then UNINSTALL_ARGS+=(--yes); fi
  bash "$UNINSTALLER" ${UNINSTALL_ARGS[@]+"${UNINSTALL_ARGS[@]}"} "$TARGET"
  exit $?
fi

# ----- Renderer dependency check --------------------------------------------
# Renderer binaries the presentation skills (deck/slides) shell out to. The
# install itself only copies files, so a fresh install can report success while
# a core renderer is absent — this check surfaces that up front. `mmdc` is
# REQUIRED for any deck with a diagram (inline ```mermaid does NOT render in the
# canonical `marp --pdf` output; verified, issue #65), so a missing `mmdc` is a
# warning, not a silent omission.
#
# Returns the number of missing dependencies (0 = all present).
check_renderer_deps() {
  local missing=0
  info "Renderer dependency check (presentation skills: deck/slides)"

  if command -v marp >/dev/null 2>&1; then
    ok "marp present ($(command -v marp))"
  else
    warn "marp MISSING (required for deck/slides PDF render). Install: npm install -g @marp-team/marp-cli"
    missing=$((missing + 1))
  fi

  if command -v pdftoppm >/dev/null 2>&1; then
    ok "pdftoppm present ($(command -v pdftoppm))"
  else
    warn "pdftoppm MISSING (poppler; used by the deck-design vision critic). Install: brew install poppler / apt-get install poppler-utils"
    missing=$((missing + 1))
  fi

  # Mermaid CLI releases the shared renderer's sizing flags were verified
  # against (#1769): CLI 12 replaced `--width` / `--height` with `--size`,
  # and the renderer picks the flag set from `mmdc --version`. Keep this
  # list in sync with MMDC_VERIFIED_VERSIONS in anvil/lib/render.py.
  local mmdc_verified="11.17.1 12.2.0"
  if command -v mmdc >/dev/null 2>&1; then
    local mmdc_path mmdc_version
    mmdc_path="$(command -v mmdc)"
    mmdc_version="$(mmdc --version 2>/dev/null | head -n1)"
    if [[ -z "$mmdc_version" ]]; then
      ok "mmdc present ($mmdc_path; --version printed nothing)"
    elif [[ " $mmdc_verified " == *" $mmdc_version "* ]]; then
      ok "mmdc present ($mmdc_path, v$mmdc_version — verified release)"
    else
      warn "mmdc present ($mmdc_path, v$mmdc_version — not a verified release; verified: 11.17.1, 12.2.0). The renderer supports the 11.x and 12.x flag sets; report problems with other releases"
    fi
  else
    warn "mmdc MISSING (REQUIRED for any deck with a diagram — inline mermaid does NOT render in the PDF). Install: npm install -g @mermaid-js/mermaid-cli (verified releases: 11.17.1 and 12.2.0)"
    note "mmdc pulls Puppeteer + a ~300MB+ headless Chromium; in CI/containers pass --puppeteerConfigFile with {\"args\":[\"--no-sandbox\"]}."
    missing=$((missing + 1))
  fi

  # pdfjam is OPTIONAL (not REQUIRED): only `slides-handout --4-up` and
  # `--2-up` need it for the N-up post-process. The default `--notes-below`
  # handout path renders via Marp's native `--pdf-notes` mode and has zero
  # pdfjam dependency. Marp cannot natively express N-up (verified, issue
  # #85: Marp's rendering model is one-section-per-page; no CLI flag or CSS
  # injection combines N sections onto a single rendered page), so a
  # post-process is the only N-up path. Counted in `missing` so the summary
  # line surfaces it.
  if command -v pdfjam >/dev/null 2>&1; then
    ok "pdfjam present ($(command -v pdfjam))"
  else
    warn "pdfjam MISSING (OPTIONAL — only required for \`slides-handout --4-up\` and \`--2-up\` N-up layouts; the default \`--notes-below\` handout does NOT need it). Install: tlmgr install pdfjam / apt-get install texlive-extra-utils / brew install --cask mactex-no-gui"
    note "TeX Live is a multi-GB install; if you only need the notes-below handout layout, this warning can be safely ignored."
    missing=$((missing + 1))
  fi

  if [[ "$missing" -eq 0 ]]; then
    ok "all renderer dependencies present"
  else
    warn "$missing renderer dependenc$([[ "$missing" -eq 1 ]] && echo y || echo ies) missing (see above)"
  fi
  return "$missing"
}

# --check-deps: report renderer dependencies and exit (no install, no target
# required). Independent of #21's install-script surface.
if [[ "$CHECK_DEPS_ONLY" == true ]]; then
  check_renderer_deps || true
  exit 0
fi

# --host installs into the link root, not a consumer, so it takes no target;
# its dispatch sits after the shared helpers are defined (search "Host (linked)
# mode"). Copy mode requires the target.
if [[ "$HOST_MODE" != true ]]; then
  [[ -z "$TARGET" ]] && error "target repository path required (run with --help to see usage)"
fi

# ----- Stage 1: resolve ANVIL_ROOT ------------------------------------------
info "Stage 1: resolve ANVIL_ROOT"
ANVIL_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
[[ -d "$ANVIL_ROOT/anvil" ]] || error "ANVIL_ROOT does not look like an anvil checkout (missing anvil/): $ANVIL_ROOT"
[[ -f "$ANVIL_ROOT/CLAUDE.md" ]] || error "ANVIL_ROOT missing CLAUDE.md: $ANVIL_ROOT"
ok "ANVIL_ROOT=$ANVIL_ROOT"

# Read the version from the root VERSION file (issue #894 — single source of
# truth). Previously this grep-scraped the `**Anvil Version**: X.Y.Z` line out
# of CLAUDE.md prose, so a purely cosmetic doc edit (rewording, re-bolding,
# moving the line) broke the installer outright. VERSION is a plain X.Y.Z
# string kept in sync with CLAUDE.md/pyproject.toml/README.md by
# `scripts/version.sh` (see its VERSION_FILES array) — a version-bearing file
# with exactly one job, immune to prose churn.
[[ -f "$ANVIL_ROOT/VERSION" ]] || error "ANVIL_ROOT missing VERSION: $ANVIL_ROOT"
ANVIL_VERSION="$(tr -d '[:space:]' < "$ANVIL_ROOT/VERSION")"
[[ "$ANVIL_VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || error "VERSION at $ANVIL_ROOT/VERSION does not contain a valid X.Y.Z version string (got: '$ANVIL_VERSION')"
ok "ANVIL_VERSION=$ANVIL_VERSION"

# Commit of the source checkout, recorded in the tracked manifest as install
# provenance (issue #894 — replaces the machine-local `anvil_source` field,
# which moves to a gitignored sidecar below). "unknown" when ANVIL_ROOT isn't
# a git checkout (e.g. a tarball/vendored copy) rather than failing the install.
ANVIL_COMMIT="$(git -C "$ANVIL_ROOT" rev-parse --short HEAD 2>/dev/null || echo "unknown")"

INSTALL_DATE="$(date +%Y-%m-%d)"

# ----- Stage 2: resolve and validate TARGET ---------------------------------
# Stages 2, 3 and the confirmation prompt are consumer-scoped and have no
# meaning under --host (no TARGET); the source-side Stage 1 and Stage 4
# enumerations run for both modes.
if [[ "$HOST_MODE" != true ]]; then
  info "Stage 2: resolve and validate TARGET"
  # Expand tilde
  TARGET="${TARGET/#\~/$HOME}"
  [[ -d "$TARGET" ]] || error "target directory does not exist: $TARGET"
  TARGET="$(cd "$TARGET" && pwd)"
  ok "TARGET=$TARGET"

  if [[ "$TARGET" == "$ANVIL_ROOT" ]]; then
    error "refusing to install anvil into its own source checkout ($ANVIL_ROOT)"
  fi

  if ! is_git_worktree; then
    note "target is not a git repository (anvil is forge-optional; proceeding)"
  fi

  # ----- Stage 3: active-install guard (lightweight) --------------------------
  info "Stage 3: active-install guard"
  if [[ -d "$TARGET/.anvil" ]]; then
    note "existing .anvil/ detected -- treating as upgrade"
    UPGRADE=true
  else
    note "fresh install"
    UPGRADE=false
  fi
fi

# ----- Stage 4: read source manifest, filter by --skills= -------------------
info "Stage 4: enumerate source skills"
ALL_SKILLS=()
if [[ -d "$ANVIL_ROOT/anvil/skills" ]]; then
  # Each subdir of anvil/skills/ that contains a SKILL.md is a skill.
  # Sort the extracted skill NAMES (bytewise, C locale), not the SKILL.md
  # paths: path-wise sorting compares a name's `-` (0x2D) against the `/`
  # (0x2F) before `SKILL.md`, which mis-orders a skill whose name is a
  # hyphenated extension of a sibling's (`ip-uspto-provisional` would sort
  # before `ip-uspto`). Name-wise C-locale sort matches Python's
  # `sorted()` and keeps the Stage-11.5 drift note deterministic.
  while IFS= read -r -d '' skill_name; do
    ALL_SKILLS+=("$skill_name")
  done < <(
    find "$ANVIL_ROOT/anvil/skills" -mindepth 2 -maxdepth 2 -name 'SKILL.md' -print0 \
      | while IFS= read -r -d '' skill_md; do
          printf '%s\0' "$(basename "$(dirname "$skill_md")")"
        done \
      | LC_ALL=C sort -z
  )
fi
[[ ${#ALL_SKILLS[@]} -gt 0 ]] || error "no skills found under $ANVIL_ROOT/anvil/skills/*/SKILL.md"
note "available skills: ${ALL_SKILLS[*]}"

SELECTED_SKILLS=()
if [[ -n "$SKILLS_FILTER" ]]; then
  # Reject lib/roles as skill names (they are framework prerequisites).
  IFS=',' read -r -a REQUESTED <<< "$SKILLS_FILTER"
  for s in "${REQUESTED[@]}"; do
    s="$(echo "$s" | tr -d '[:space:]')"
    [[ -z "$s" ]] && continue
    case "$s" in
      lib|roles)
        error "lib and roles are always installed; use skill names like: ${ALL_SKILLS[*]}"
        ;;
    esac
    # Renamed-skill hint (issue #694): the `pub` skill was renamed to
    # `paper` (hard rename, no forwarding alias). A consumer still
    # invoking `--skills=pub` from a pre-rename runbook gets a clear,
    # actionable redirect instead of the generic unknown-skill error.
    if [[ "$s" == "pub" ]]; then
      error "the 'pub' skill was renamed to 'paper' (issue #694). Re-run with --skills=paper (existing thread dirs are slug-named and unaffected; a BRIEF carrying 'artifact_type: pub' still parses as an input alias)."
    fi
    # Validate against ALL_SKILLS
    found=false
    for avail in "${ALL_SKILLS[@]}"; do
      [[ "$avail" == "$s" ]] && { found=true; break; }
    done
    $found || error "unknown skill: $s; available: ${ALL_SKILLS[*]}"
    SELECTED_SKILLS+=("$s")
  done
  [[ ${#SELECTED_SKILLS[@]} -gt 0 ]] || error "--skills= was empty after filtering"
else
  SELECTED_SKILLS=("${ALL_SKILLS[@]}")
  note "no --skills= flag; installing all (${#SELECTED_SKILLS[@]} skills). Use --skills= to install a subset."
fi

# Always-on carve-out (#728): designated orientation/utility skills are
# installed regardless of --skills= filtering, since they only describe what
# else is installed and are worthless if absent from a filtered install. This
# runs AFTER the --skills= validation above so typo'd requests still error;
# the dedup guard makes it a no-op on full installs (where the skill is
# already present via ALL_SKILLS) and on explicit requests (e.g.
# --skills=help,memo). Kept installer-hardcoded — mirroring the lib/roles
# always-installed precedent — rather than frontmatter-driven; always-on is a
# maintainer decision, not a per-skill authoring opt-in. Scope is `help` only:
# do not widen to project-scout or other broadly-useful utilities without an
# explicit, independently-argued issue.
ALWAYS_ON_SKILLS=("help")
for s in "${ALWAYS_ON_SKILLS[@]}"; do
  # Only union in skills that actually exist in the source tree, so a stale
  # allowlist entry can never inject a phantom skill name into the manifest.
  is_available=false
  for avail in "${ALL_SKILLS[@]}"; do
    [[ "$avail" == "$s" ]] && { is_available=true; break; }
  done
  $is_available || continue
  already_selected=false
  for sel in "${SELECTED_SKILLS[@]}"; do
    [[ "$sel" == "$s" ]] && { already_selected=true; break; }
  done
  $already_selected || SELECTED_SKILLS+=("$s")
done

ok "selected: ${SELECTED_SKILLS[*]}"

# ----- Stage 4.5: refuse symlinked managed destinations (issue #1560) -------
# Copy mode owns every path below by writing it; none may be a symlink, nor
# may any ancestor strictly below $TARGET. Checked here -- before the
# confirmation prompt and before the first mutating stage -- so a refusal
# leaves the consumer tree byte-identical instead of half-installed: the
# late-stage destinations (.anvil/scripts at 8.7, the manifest at 9, .venv at
# 10.5) are covered by the same pass as the early ones. Runs under --dry-run
# too, so the preview never claims a clean copy install over a linked tree.
#
# The destination set is the linked-mode layout of the linked-install epic
# (#1559: the first eight entries -- its seven directory links plus .anvil/
# itself) and every leaf this installer writes. Ancestors are walked by
# find_symlink_below, so listing a leaf also covers its parent chain (.anvil,
# .claude, .claude/skills, .agents, ...). Removed-skill paths (Stage 7.6,
# computed from the prior manifest) are checked separately before pruning.
# Copy mode only: it inspects $TARGET, which --host does not have, and under
# --link the managed destinations are supposed to be symlinks (--link runs its
# own preflight instead; see "Linked (consumer) mode").
if [[ "$HOST_MODE" != true && "$LINK_MODE" != true ]]; then
  info "Stage 4.5: refuse symlinked managed destinations (copy mode)"
  SYMLINK_PREFLIGHT_FIXED=(
    ".anvil"
    ".anvil/anvil"
    ".anvil/skills"
    ".anvil/roles"
    ".anvil/scripts"
    ".anvil/.venv"
    ".agents/skills/anvil"
    ".claude/agents/anvil"
    ".anvil/anvil/lib"
    ".anvil/anvil/skills"
    ".anvil/anvil/__init__.py"
    ".anvil/anvil/skills/__init__.py"
    ".anvil/anvil/templates/voice/vocab.words.txt"
    ".anvil/themes/starter"
    ".anvil/voice/STYLE_GUIDE.md"
    ".anvil/voice/VOCABULARY.md"
    ".anvil/voice/VALUES.local.md"
    ".anvil/voice/VOCABULARY.words.txt"
    ".anvil/CLAUDE.md"
    ".anvil/pyproject.toml"
    ".anvil/.gitignore"
    ".anvil/install-metadata.json"
    ".anvil/.install-local.json"
    ".anvil/scripts/resync-installed.sh"
  )
  SYMLINK_PREFLIGHT_PATHS=()
  for rel in "${SYMLINK_PREFLIGHT_FIXED[@]}"; do
    SYMLINK_PREFLIGHT_PATHS+=("$TARGET/$rel")
  done
  for skill in "${SELECTED_SKILLS[@]}"; do
    SYMLINK_PREFLIGHT_PATHS+=(
      "$TARGET/.anvil/skills/$skill"
      "$TARGET/.anvil/skills/$skill/lib"
      "$TARGET/.anvil/anvil/skills/$skill"
      "$TARGET/.anvil/anvil/skills/$skill/lib"
      "$TARGET/.anvil/anvil/skills/$skill/__init__.py"
      "$TARGET/.claude/skills/anvil-$skill"
      "$TARGET/.claude/skills/anvil-$skill/SKILL.md"
      "$TARGET/.agents/skills/anvil-$skill"
      "$TARGET/.agents/skills/anvil-$skill/SKILL.md"
    )
  done
  # Agent shims are copied and pruned per file under .claude/agents/ (Stage
  # 7.5 / 7.6); guard every anvil-* entry already on disk there. `-e` alone
  # misses a dangling link, hence the `-L` disjunct.
  if [[ -d "$TARGET/.claude/agents" ]]; then
    for entry in "$TARGET"/.claude/agents/anvil-*; do
      if [[ -e "$entry" || -L "$entry" ]]; then SYMLINK_PREFLIGHT_PATHS+=("$entry"); fi
    done
  fi
  # Under --copy, switching a linked consumer back to copy mode must discover
  # EVERY linked Claude skill shim -- even when --skills=<subset> narrows
  # SELECTED_SKILLS or the channel shipped a skill this checkout no longer
  # carries -- so no payload symlink survives to leave a mixed tree. Non-layout
  # symlinks still fail refuse_symlinked_destinations.
  COPY_SWITCH_CHANNEL_DIR=""
  if [[ "$COPY_SWITCH" == true ]]; then
    if link_manifest_is_linked "$TARGET/.anvil/install-metadata.json"; then
      _cs_root="$(read_linked_manifest_field "$TARGET/.anvil/install-metadata.json" "link_root")"
      _cs_chan="$(read_linked_manifest_field "$TARGET/.anvil/install-metadata.json" "channel")"
      _cs_root="${_cs_root%.}"
      _cs_chan="${_cs_chan%.}"
      if [[ -n "$_cs_root" && -n "$_cs_chan" ]]; then
        COPY_SWITCH_CHANNEL_DIR="$(host_tool_dir "$_cs_root")/$_cs_chan"
      fi
    fi
    if [[ -d "$TARGET/.claude/skills" && ! -L "$TARGET/.claude/skills" ]]; then
      for entry in "$TARGET"/.claude/skills/anvil-*; do
        if [[ -L "$entry" ]]; then SYMLINK_PREFLIGHT_PATHS+=("$entry"); fi
      done
    fi
    if [[ -d "$TARGET/.agents/skills" && ! -L "$TARGET/.agents/skills" ]]; then
      for entry in "$TARGET"/.agents/skills/anvil-*; do
        if [[ -L "$entry" ]]; then SYMLINK_PREFLIGHT_PATHS+=("$entry"); fi
      done
    fi
  fi
  refuse_symlinked_destinations "${SYMLINK_PREFLIGHT_PATHS[@]}"
  # Under --copy the only symlinks found were the linked layout's own (now
  # queued in COPY_SWITCH_LINKS), so the clean-tree line would not be true.
  if [[ ${#COPY_SWITCH_LINKS[@]} -eq 0 ]]; then
    ok "no symlinked managed destinations under $TARGET"
  fi
fi

# ----- Helpers --------------------------------------------------------------
# Run a write action, or print it under --dry-run.
do_action() {
  local desc="$1"; shift
  if [[ "$DRY_RUN" == true ]]; then
    echo "  [dry-run] $desc"
  else
    "$@"
  fi
}

# Compute a stable content hash for a skill directory's BODY: every file
# under it except the lib/ subdir. Used to record the "as-installed" snapshot
# at install time (the manifest's `skill_hashes`) and to compare against the
# current destination on re-install, so the installer can tell apart:
#   - consumer never touched the install (dst hash == recorded hash) → safe
#     to auto-upgrade even when the dst now differs from source (source moved
#     forward in a later release)
#   - consumer modified the install (dst hash != recorded hash) → preserve
#     the modifications by skipping unless --force
#
# EXCLUDES the lib/ subdir from the digest so override-detection operates on
# the body-only view (consumers don't override the importable Python under
# the skill's lib/, which always refreshes). `dirs_identical_body_only` is
# the byte-diff over the same view.
#
# Implementation: sorted list of relative file paths, each fed through
# `shasum -a 256`, then the concatenated digests fed through one more
# `shasum -a 256`. `shasum -a 256` is present on macOS and Linux by default;
# no new dependencies (subprocess-only philosophy per pyproject.toml).
#
# Also excludes __pycache__/*.pyc/.DS_Store (issue #818) for the same reason
# as `dirs_identical`: the hash is computed over the SOURCE tree (which may
# carry dev-machine build artifacts) and compared against the installed
# destination (which never does — `copy_skill_body_excluding_lib`'s post-copy
# strip never lets them reach it) — the digest must be invariant to that
# cruft or every "unmodified since install" skill would spuriously read as
# consumer-modified on the very next run.
#
# The whole-directory digest is what a fresh install records. On a re-install
# the comparison is over the files the previous install wrote only
# (`skill_body_file_list` / `hash_body_file_list` / `classify_skill_body`,
# issue #1637), so a file the consumer added is neither hashed nor replaced.
#
# Defined here, ahead of the mode dispatch, because --link reuses it to tell
# a consumer-modified copy install from an untouched one before linking.
dir_hash_body_only() {
  local d="$1"
  [[ -d "$d" ]] || { echo ""; return; }
  skill_body_file_list "$d" | hash_body_file_list "$d"
}

# List a skill directory's BODY files -- the selection `dir_hash_body_only`
# hashes: everything except lib/ and the build cruft -- as NUL-separated paths
# relative to the directory, no leading `./`, in `LC_ALL=C` order. NUL-
# separated so a caller reads it into an array with `read -r -d ''` whatever
# a path contains; `find` runs from inside the directory so a skill path with
# glob characters in it is never read as a `-path` pattern. A missing
# directory lists nothing.
skill_body_file_list() {
  local d="$1"
  [[ -d "$d" ]] || return 0
  ( cd "$d" && find . -type f -not -path "./lib/*" -not -path "./lib" \
      -not -path '*/__pycache__/*' -not -name '*.pyc' -not -name '.DS_Store' -print0 ) \
    | while IFS= read -r -d '' f; do printf '%s\0' "${f#./}"; done \
    | LC_ALL=C sort -z
}

# The body's symlinks, selected and ordered as `skill_body_file_list` selects
# files. Listed apart from them: a link is not hashed or recorded, and is
# Anvil's only when the source has a link with the same target at its path.
skill_body_link_list() {
  local d="$1"
  [[ -d "$d" ]] || return 0
  ( cd "$d" && find . -type l -not -path "./lib/*" -not -path "./lib" \
      -not -path '*/__pycache__/*' -not -name '*.pyc' -not -name '.DS_Store' -print0 ) \
    | while IFS= read -r -d '' f; do printf '%s\0' "${f#./}"; done \
    | LC_ALL=C sort -z
}

# True when the destination link at $3 (under $2) is one Anvil may replace:
# the source ($1) has the same link there; or the source checkout holds the
# link's content in place (a copy that dereferenced it) and the link is a
# relative in-body alias of identical content, so replacing it loses nothing.
owned_body_link() {
  local src="$1" dst="$2" f="$3" target
  target="$(readlink "$dst/$f")"
  if [[ -L "$src/$f" ]]; then
    [[ "$(readlink "$src/$f")" == "$target" ]]
    return
  fi
  [[ "$target" != /* && "$target" != *..* ]] || return 1
  [[ -e "$src/$f" ]] && diff -r -q "$src/$f" "$dst/$f" >/dev/null 2>&1
}

# Hash exactly the body files named on stdin -- NUL-separated paths relative
# to $1, as `skill_body_file_list` emits them -- with `dir_hash_body_only`'s
# two-pass shasum pipeline, so a list that is the whole body digests to the
# same value and a hash recorded before file lists existed still matches. A
# named path that is not a regular file (a symlink included) is left out: a
# shipped file the consumer deleted or swapped for a link drops from the list and so changes the digest. An empty
# selection hashes to "". Reads stdin; writes nothing.
hash_body_file_list() {
  local d="$1" f
  local -a hash_files=()
  [[ -d "$d" ]] || { echo ""; return 0; }
  while IFS= read -r -d '' f; do
    if [[ -f "$d/$f" && ! -L "$d/$f" ]]; then hash_files+=("./$f"); fi
  done
  [[ ${#hash_files[@]} -gt 0 ]] || { echo ""; return 0; }
  ( cd "$d" && printf '%s\0' "${hash_files[@]}" | LC_ALL=C sort -z \
      | xargs -0 shasum -a 256 ) \
    | shasum -a 256 \
    | awk '{print $1}'
}

# `hash_body_file_list` over the files given as arguments.
body_files_hash() {
  local d="$1"
  shift
  [[ $# -gt 0 ]] || { echo ""; return 0; }
  printf '%s\0' "$@" | hash_body_file_list "$d"
}

# True when $1 is one of the remaining arguments. Bash 3.x has no
# associative arrays, and an empty candidate list is simply never a match.
list_contains() {
  local needle="$1" item
  shift
  for item in "$@"; do
    [[ "$item" == "$needle" ]] && return 0
  done
  return 1
}

# Decide what an existing skill body directory holds, for the install or link
# about to replace what Anvil wrote in it (issue #1637). A file the previous
# install wrote is Anvil's: hashed against the recorded hash, replaced on
# upgrade, removed when the source retires it. Anything else in the body is
# the consumer's: never hashed, never removed.
#
#   $1 skill, $2 the source (or channel) skill directory, $3 the destination
#   skill directory, $4 the manifest that recorded the previous install
#
# Reads BODY_SRC_FILES -- the body files of $2, listed by the caller with
# `skill_body_file_list` -- and sets, for the caller:
#
#   BODY_DST_FILES        body files now in $3
#   BODY_PRIOR_FILES      body files the previous install wrote, as far as
#                         the manifest proves them (empty when it proves
#                         nothing)
#   BODY_FOREIGN_FILES    BODY_DST_FILES that are not in BODY_PRIOR_FILES,
#                         and every symlink the source does not ship
#   BODY_COLLIDING_FILES  the foreign entries at paths the source also ships
#   BODY_COLLIDING_LINKS  those of them that are symlinks
#   BODY_BLOCKING_PATHS   consumer content the source's layout cannot be
#                         written around: a link or file where it ships a
#                         directory, or a directory holding consumer content
#                         where it ships a file. --force does not apply.
#   BODY_STATE            unmodified | edited | no-baseline
#
# unmodified: every file the previous install wrote is still as installed.
# edited: one was edited or deleted, or which files those are cannot be
#   established. The consumer's work is preserved.
# no-baseline: no recorded hash, so nothing can be said about the directory.
#
# A collision is reported apart from BODY_STATE: the shipped files may all be
# as installed and the source still ship a path the consumer filled first.
# Writing there would destroy a consumer file, so copy mode counts it as a
# modification and --link refuses it like any other file it cannot hold.
#
# The prior file list is absent from a manifest written before it existed.
# There the recorded whole-directory hash still settles it: if it matches
# the directory, the directory is the as-installed snapshot and every file
# in it is Anvil's; if not, the files the source ships that the destination
# also holds, hashed alone, match it exactly when they ARE the as-installed
# set and everything else was added later. Otherwise nothing is known.
#
# Defined here, ahead of the mode dispatch: Stage 7 and --link's preflight
# both classify a copied body, and must agree on what is Anvil's.
classify_skill_body() {
  local skill="$1" src="$2" dst="$3" manifest="$4"
  local recorded f
  local -a recorded_files=() restricted=() src_entries=()
  BODY_COLLIDING_LINKS=()
  BODY_BLOCKING_PATHS=()
  BODY_DST_FILES=()
  BODY_PRIOR_FILES=()
  BODY_FOREIGN_FILES=()
  BODY_COLLIDING_FILES=()
  BODY_STATE="edited"
  while IFS= read -r -d '' f; do BODY_DST_FILES+=("$f"); done < <(skill_body_file_list "$dst")
  recorded="$(read_recorded_hash "$manifest" "$skill")"
  if [[ -z "$recorded" ]]; then BODY_STATE="no-baseline"; fi
  while IFS= read -r f; do
    if [[ -n "$f" ]]; then recorded_files+=("$f"); fi
  done < <(read_recorded_file_list "$manifest" "$skill")
  if [[ -z "$recorded" ]]; then
    :
  elif [[ ${#recorded_files[@]} -gt 0 ]]; then
    BODY_PRIOR_FILES=("${recorded_files[@]}")
    if [[ "$(body_files_hash "$dst" "${recorded_files[@]}")" == "$recorded" ]]; then
      BODY_STATE="unmodified"
    fi
  elif [[ "$(dir_hash_body_only "$dst")" == "$recorded" ]]; then
    if [[ ${#BODY_DST_FILES[@]} -gt 0 ]]; then BODY_PRIOR_FILES=("${BODY_DST_FILES[@]}"); fi
    BODY_STATE="unmodified"
  else
    for f in ${BODY_SRC_FILES[@]+"${BODY_SRC_FILES[@]}"}; do
      if list_contains "$f" ${BODY_DST_FILES[@]+"${BODY_DST_FILES[@]}"}; then restricted+=("$f"); fi
    done
    if [[ "$(body_files_hash "$dst" ${restricted[@]+"${restricted[@]}"})" == "$recorded" ]]; then
      if [[ ${#restricted[@]} -gt 0 ]]; then BODY_PRIOR_FILES=("${restricted[@]}"); fi
      BODY_STATE="unmodified"
    fi
  fi
  for f in ${BODY_DST_FILES[@]+"${BODY_DST_FILES[@]}"}; do
    if ! list_contains "$f" ${BODY_PRIOR_FILES[@]+"${BODY_PRIOR_FILES[@]}"}; then
      BODY_FOREIGN_FILES+=("$f")
      if list_contains "$f" ${BODY_SRC_FILES[@]+"${BODY_SRC_FILES[@]}"}; then
        BODY_COLLIDING_FILES+=("$f")
      fi
    fi
  done
  while IFS= read -r -d '' f; do src_entries+=("$f"); done < <(skill_body_link_list "$src")
  # A file the consumer put where the source ships a link.
  for f in ${BODY_FOREIGN_FILES[@]+"${BODY_FOREIGN_FILES[@]}"}; do
    if list_contains "$f" ${src_entries[@]+"${src_entries[@]}"}; then BODY_COLLIDING_FILES+=("$f"); fi
  done
  src_entries+=(${BODY_SRC_FILES[@]+"${BODY_SRC_FILES[@]}"})
  while IFS= read -r -d '' f; do
    if owned_body_link "$src" "$dst" "$f"; then continue; fi
    BODY_FOREIGN_FILES+=("$f")
    if list_contains "$f" ${src_entries[@]+"${src_entries[@]}"}; then
      BODY_COLLIDING_FILES+=("$f")
      BODY_COLLIDING_LINKS+=("$f")
    fi
  done < <(skill_body_link_list "$dst")
  find_blocking_body_paths "$dst" ${src_entries[@]+"${src_entries[@]}"}
  return 0
}

# The files the previous install wrote that the source no longer ships and
# that are still in the destination: what this install removes. Echoed one
# per line; only paths that are body files of the destination right now, so
# a manifest entry naming anything else is never acted on.
stale_skill_body_files() {
  local f
  for f in ${BODY_PRIOR_FILES[@]+"${BODY_PRIOR_FILES[@]}"}; do
    if list_contains "$f" ${BODY_DST_FILES[@]+"${BODY_DST_FILES[@]}"} \
      && ! list_contains "$f" ${BODY_SRC_FILES[@]+"${BODY_SRC_FILES[@]}"}; then
      printf '%s\n' "$f"
    fi
  done
}

# Fill BODY_BLOCKING_PATHS for the source paths named after $1 (the
# destination). Reads BODY_DST_FILES / BODY_PRIOR_FILES / BODY_SRC_FILES. A
# file the previous install wrote and the source retired is removed before
# the copy, so it never blocks; nor does a directory left empty without it.
find_blocking_body_paths() {
  local dst="$1" p rest dir part f
  shift
  local -a stale=()
  while IFS= read -r f; do
    if [[ -n "$f" ]]; then stale+=("$f"); fi
  done < <(stale_skill_body_files)
  for p in "$@"; do
    rest="$p"
    dir=""
    while [[ "$rest" == */* ]]; do
      part="${rest%%/*}"
      rest="${rest#*/}"
      dir="${dir:+$dir/}$part"
      if { [[ -L "$dst/$dir" ]] \
        && list_contains "$dir" ${BODY_FOREIGN_FILES[@]+"${BODY_FOREIGN_FILES[@]}"}; } || { [[ -e "$dst/$dir" && ! -d "$dst/$dir" ]] \
        && ! list_contains "$dir" ${stale[@]+"${stale[@]}"}; }; then
        list_contains "$dir" ${BODY_BLOCKING_PATHS[@]+"${BODY_BLOCKING_PATHS[@]}"} \
          || BODY_BLOCKING_PATHS+=("$dir")
        continue 2
      fi
    done
    [[ -d "$dst/$p" && ! -L "$dst/$p" ]] || continue
    while IFS= read -r -d '' f; do
      f="${f#"$dst"/}"
      if ! list_contains "$f" ${stale[@]+"${stale[@]}"}; then
        BODY_BLOCKING_PATHS+=("$p")
        break
      fi
    done < <(find "$dst/$p" \( -name __pycache__ -o -name '*.pyc' -o -name .DS_Store \) -prune -o \
      \( -type f -o -type l \) -print0)
  done
}

# Mirror of `dirs_identical` that treats the lib/ subdir as out-of-scope
# for the consumer-modification check (issue #230 — lib/ moves to the
# importable mirror but the body's override semantics shouldn't churn). Also
# excludes __pycache__/*.pyc/.DS_Store (issue #818), for the same reason as
# `dirs_identical` above.
dirs_identical_body_only() {
  local a="$1" b="$2"
  diff -r -q --exclude=lib --exclude=__pycache__ --exclude='*.pyc' --exclude=.DS_Store "$a" "$b" >/dev/null 2>&1
}

# Resolve an agent filename to the skill it belongs to, using longest-prefix,
# `-`-delimited matching against the given skill names (default: ALL_SKILLS).
# Echoes the resolved skill name, or nothing if the file maps to no known
# skill (a shared/unprefixed agent). Stage 7.5 / 7.6 use it with ALL_SKILLS;
# --link passes the channel's skill names instead.
agent_skill_for() {
  local base="$1"          # e.g. anvil-ip-uspto-provisional-drafter.md
  shift
  local -a names=("$@")
  (( ${#names[@]} > 0 )) || names=("${ALL_SKILLS[@]}")
  local rest="${base#anvil-}"
  rest="${rest%.md}"       # e.g. ip-uspto-provisional-drafter
  local best="" avail
  for avail in "${names[@]}"; do
    if [[ "$rest" == "$avail" || "$rest" == "$avail-"* ]]; then
      # Prefer the longest matching skill name so `ip-uspto-provisional-*`
      # resolves to `ip-uspto-provisional`, not the shorter `ip-uspto`.
      if [[ ${#avail} -gt ${#best} ]]; then
        best="$avail"
      fi
    fi
  done
  printf '%s' "$best"
}

# True when a non-comment line of the given .gitignore covers $2 exactly
# (the same trimmed, verbatim match append_to_gitignore_idempotent applies).
gitignore_file_covers() {
  local raw line
  [[ -f "$1" ]] || return 1
  while IFS= read -r raw || [[ -n "$raw" ]]; do
    line="${raw#"${raw%%[![:space:]]*}"}"   # ltrim
    line="${line%"${line##*[![:space:]]}"}"  # rtrim
    [[ -z "$line" || "$line" == \#* ]] && continue
    if gitignore_covers "$line" "$2"; then return 0; fi
  done < "$1"
  return 1
}

# Generic additive marker-block merge, shared by the CLAUDE.md and AGENTS.md
# writes of copy mode (Stage 8) and of --link.
#   Case 1: target file absent -- create it with just the marker block.
#   Case 2: target has an existing Anvil marker -- replace the block in
#           place, preserving everything else in the file byte-for-byte
#           (including e.g. a pre-existing Loom marker block).
#   Case 3: target exists with no Anvil marker -- append at end, separated
#           by exactly one blank line.
# Pure-bash line-by-line replacement is more portable than awk -v block=<multiline>
# (BSD awk rejects newlines inside -v values).
merge_marker_block() {
  local target_file="$1" block="$2"

  if [[ ! -f "$target_file" ]]; then
    printf '%s\n' "$block" > "$target_file"
    return
  fi

  if grep -qF "$ANVIL_MARK_BEGIN" "$target_file"; then
    local tmp in_block=0
    tmp="$(mktemp)"
    local replaced=0
    while IFS= read -r line || [[ -n "$line" ]]; do
      if [[ "$in_block" -eq 0 ]]; then
        if [[ "$line" == *"$ANVIL_MARK_BEGIN"* ]]; then
          printf '%s\n' "$block" >> "$tmp"
          in_block=1
          replaced=1
        else
          printf '%s\n' "$line" >> "$tmp"
        fi
      else
        if [[ "$line" == *"$ANVIL_MARK_END"* ]]; then
          in_block=0
        fi
        # discard lines inside the old block
      fi
    done < "$target_file"
    if [[ "$replaced" -eq 0 ]]; then
      rm -f "$tmp"
      return 1
    fi
    mv "$tmp" "$target_file"
    return
  fi

  # Case 3: existing file, no Anvil markers -- append at end, separated by blank line.
  # Trim trailing newlines from the existing file, then append "\n\n<block>\n".
  local existing
  existing="$(cat "$target_file")"
  # Remove trailing whitespace/newlines, then add exactly one blank line before block.
  printf '%s\n\n%s\n' "${existing%$'\n'}" "$block" > "$target_file"
}

# Print the planned marker-block action for one target file under --dry-run,
# without writing anything.
report_marker_merge_dry_run() {
  local target_file="$1" label="$2"
  if [[ ! -f "$target_file" ]]; then
    echo "  [dry-run] create $label with Anvil marker block"
  elif grep -qF "$ANVIL_MARK_BEGIN" "$target_file"; then
    echo "  [dry-run] replace existing Anvil block in $label (in place)"
  else
    echo "  [dry-run] append Anvil marker block to $label (preserves all existing content)"
  fi
}

# The .anvil/.gitignore template (issue #674): suppresses the Python runtime
# artifacts the installer's own .anvil/ footprint generates. Copy mode writes
# it once (skip-if-exists, Stage 8.6); --link writes or appends to it. Defined
# here so both modes share the one template.
write_anvil_gitignore() {
  local dst="$1"
  mkdir -p "$(dirname "$dst")"
  cat > "$dst" <<'EOF'
# Anvil-owned .gitignore — suppresses the Python runtime artifacts the anvil
# installer's own .anvil/ footprint generates (bytecode caches under the
# .anvil/anvil/ mirror, the uv venv at .anvil/.venv/, and the setuptools
# egg-info metadata `uv sync`'s editable install materializes) plus the
# machine-local install sidecar (absolute source path + install date —
# meaningless outside the installing machine, issue #894). Patterns are
# relative to this directory. The installer writes this file once
# (skip-if-exists), so any local additions you make here survive re-install.
__pycache__/
*.py[cod]
.venv/
*.egg-info/
.install-local.json
EOF
}

# Compare two directory trees byte-by-byte. Returns 0 if identical, 1 if any
# file differs (or files exist on one side but not the other).
#
# Excludes __pycache__/*.pyc/.DS_Store (issue #818): a dev checkout that has
# run pytest/pip install -e accumulates these under the source tree, but the
# post-copy strip_pycache_artifacts step (see copy_tree et al.) never lets
# them reach the installed destination. Without this exclusion, a dev-machine
# source tree with stray build artifacts would never compare "identical" to
# its own (correctly cruft-free) installed copy.
dirs_identical() {
  local a="$1" b="$2"
  # diff -r exit codes: 0 = identical, 1 = differs, 2 = trouble
  diff -r -q --exclude=__pycache__ --exclude='*.pyc' --exclude=.DS_Store "$a" "$b" >/dev/null 2>&1
}

# Documented consumer-override targets under the lib tree (issue #490). These
# are the asset files the memo README sanctions editing in place
# (`anvil/lib/<skill>/<asset>`). The Stage 5 override-detection / skip-with-
# warning discipline protects ONLY these files; every other file under
# anvil/lib/ — the importable framework code, __init__.py, schema JSON,
# figures, marp config — always upgrades unconditionally so the `anvil.lib.*`
# mirror is never left stale (the carve-out the curator flagged as critical).
#
# Paths are relative to the lib root (anvil/lib/ in source, .anvil/anvil/lib/
# at the destination). Confirmed against `anvil/lib/*/` asset files at
# implementation time: the memo skill ships consumer-brandable template
# assets, and `figures/mermaid-theme.json` is the shared diagram theme
# consumers patch to match their brand palette (issue #634 — the studio
# patches it locally). Adding a new skill-asset override tier means adding
# its files here.
LIB_OVERRIDE_TARGETS=(
  "memo/styles.css"
  "memo/template.html"
  "memo/template.tex"
  "figures/mermaid-theme.json"
)

# Compute a stable content hash over ONLY the lib override-target files
# (LIB_OVERRIDE_TARGETS) that exist under the given lib root. Mirrors
# `dir_hash_body_only`'s two-pass shasum pipeline but restricts the file set
# to the documented override surface, so the recorded baseline doesn't churn
# when unrelated framework code (or a newly-added schema file) moves upstream.
# Emits "" when the lib root is absent or none of the targets exist.
lib_override_hash() {
  local root="$1" t existing=()
  [[ -d "$root" ]] || { echo ""; return; }
  for t in "${LIB_OVERRIDE_TARGETS[@]}"; do
    [[ -f "$root/$t" ]] && existing+=("$t")
  done
  [[ ${#existing[@]} -gt 0 ]] || { echo ""; return; }
  ( cd "$root" && printf '%s\0' "${existing[@]}" | LC_ALL=C sort -z \
    | xargs -0 shasum -a 256 ) \
    | shasum -a 256 \
    | awk '{print $1}'
}

# Read a recorded skill hash from an existing manifest. Returns the empty
# string if the manifest, the `skill_hashes` block, or the requested skill
# entry is absent (which is the "legacy install, no recorded hash" case the
# Stage 7 decision matrix falls back to today's byte-diff behavior for).
#
# Uses pure-bash grep/sed so we don't introduce a jq dependency for a
# single-field read. The schema is hand-emitted by `write_manifest`, so the
# parse target is well-known:
#   "skill_hashes": {
#     "memo": "abc123...",
#     "deck": "def456..."
#   }
#
# We restrict the match to the `skill_hashes` block so that, e.g., a future
# `"memo": "..."` field somewhere else in the manifest can't be misread as
# the skill's hash. Done with awk to keep the parse robust against single-
# line schemas.
read_recorded_hash() {
  local manifest="$1" skill="$2"
  [[ -f "$manifest" ]] || { echo ""; return; }
  # Two-pass extract, pure-bash + tr + grep + sed (no jq dependency):
  #   1. Isolate the `skill_hashes` object body. The schema emitted by
  #      `write_manifest` puts the whole block on one line in the form
  #      `"skill_hashes": {"a": "...", "b": "..."}`; we match the literal
  #      `"skill_hashes": {` opener and grep up to the matching `}`.
  #   2. Inside that body, match `"<skill>": "<hash>"` and emit the hash.
  #
  # Using `tr ',' '\n'` to split entries onto separate lines before grepping
  # keeps the parse independent of whether the JSON is one-line or pretty-
  # printed.
  local block
  block="$(tr '\n' ' ' < "$manifest" \
    | grep -oE '"skill_hashes"[[:space:]]*:[[:space:]]*\{[^}]*\}' \
    | head -n1)" || true
  [[ -n "$block" ]] || { echo ""; return; }
  # `|| true` guards the no-match branch: if the manifest has a
  # `skill_hashes` block but no entry for the queried skill (realistic
  # partial-install scenario — e.g. memo was installed in a prior run, the
  # current invocation queries for deck), `grep -E` returns 1, and under
  # `set -euo pipefail` pipefail propagates it, killing the installer
  # silently mid-Stage-7. The first pipeline above is already protected the
  # same way; this one must mirror it.
  printf '%s' "$block" \
    | tr ',' '\n' \
    | grep -E "\"$skill\"[[:space:]]*:[[:space:]]*\"[a-f0-9]+\"" \
    | head -n1 \
    | sed -E "s/.*\"$skill\"[[:space:]]*:[[:space:]]*\"([a-f0-9]+)\".*/\1/" \
    || true
}

# Read the recorded top-level `lib_hash` scalar from an existing manifest.
# Returns the empty string if the manifest or the `lib_hash` field is absent
# (the "legacy install, no recorded lib hash" case the Stage 5 decision matrix
# falls back to skip-with-warning for). Issue #490 — extends the #152
# hash-tracked upgrade discipline to the Stage 5 lib override-target tier.
#
# Pure-bash grep/sed (no jq dependency), mirroring `read_recorded_hash`. The
# schema is hand-emitted by `write_manifest` as a single top-level field:
#   "lib_hash": "abc123..."
# We flatten newlines first so the parse is independent of one-line vs.
# pretty-printed JSON. `|| true` guards the no-match branch so a legacy
# manifest (no `lib_hash` key) returns "" rather than tripping `pipefail`.
read_recorded_lib_hash() {
  local manifest="$1"
  [[ -f "$manifest" ]] || { echo ""; return; }
  tr '\n' ' ' < "$manifest" \
    | grep -oE '"lib_hash"[[:space:]]*:[[:space:]]*"[a-f0-9]+"' \
    | head -n1 \
    | sed -E 's/.*"lib_hash"[[:space:]]*:[[:space:]]*"([a-f0-9]+)".*/\1/' \
    || true
}

# Read a recorded per-skill install version from an existing manifest. Returns
# the empty string if the manifest, the `skill_versions` block, or the
# requested skill entry is absent (the "legacy manifest, no recorded version"
# case — a pre-#633 install, or a skill installed before this field existed).
# Callers display "unknown" for the empty result. Issue #633.
#
# Mirrors `read_recorded_hash` exactly, but reads the `skill_versions` block
# instead of `skill_hashes` and matches a dotted SemVer value (`0.7.0`) rather
# than a hex digest. Pure-bash grep/sed (no jq dependency); `|| true` guards
# both no-match branches so a missing block/entry returns "" instead of
# tripping `set -euo pipefail`.
#
#   "skill_versions": {"memo": "0.8.0", "deck": "0.4.0"}
read_recorded_version() {
  local manifest="$1" skill="$2"
  [[ -f "$manifest" ]] || { echo ""; return; }
  local block
  block="$(tr '\n' ' ' < "$manifest" \
    | grep -oE '"skill_versions"[[:space:]]*:[[:space:]]*\{[^}]*\}' \
    | head -n1)" || true
  [[ -n "$block" ]] || { echo ""; return; }
  # `|| true` guards the no-match branch: a `skill_versions` block present but
  # missing an entry for the queried skill (partial/legacy manifest) must
  # return "" rather than propagate grep's exit 1 under pipefail — the same
  # guard read_recorded_hash uses for the identical scenario.
  printf '%s' "$block" \
    | tr ',' '\n' \
    | grep -E "\"$skill\"[[:space:]]*:[[:space:]]*\"[0-9][^\"]*\"" \
    | head -n1 \
    | sed -E "s/.*\"$skill\"[[:space:]]*:[[:space:]]*\"([0-9][^\"]*)\".*/\1/" \
    || true
}

# Read the recorded body file list of a skill from an existing manifest: the
# files the installer wrote under .anvil/skills/<skill>/ on the run that last
# installed that skill's body, one per line (issue #1637). A missing manifest,
# a missing `skill_files` block, or no entry for the skill -- a manifest
# written before the list existed -- emits nothing.
#
# Same pure-bash extraction as read_recorded_hash / read_recorded_version,
# with the same limit: entries are split on commas, so a path holding a
# comma, a double quote or a backslash does not read back as itself. It then
# matches no file on disk, which Stage 7 counts as a modification and skips
# -- the conservative side. No shipped path contains any of the three.
#
#   "skill_files": {"memo": ["README.md", "SKILL.md"], "deck": [...]}
read_recorded_file_list() {
  local manifest="$1" skill="$2" block entry
  [[ -f "$manifest" ]] || return 0
  block="$(tr '\n' ' ' < "$manifest" \
    | grep -oE '"skill_files"[[:space:]]*:[[:space:]]*\{[^}]*\}' \
    | head -n1)" || true
  [[ -n "$block" ]] || return 0
  entry="$(printf '%s' "$block" \
    | grep -oE "\"$skill\"[[:space:]]*:[[:space:]]*\[[^]]*\]" \
    | head -n1)" || true
  [[ -n "$entry" ]] || return 0
  # Drop the key and the brackets, so only the entries are split on commas.
  entry="${entry#*:}"
  entry="${entry#[}"
  entry="${entry%]}"
  printf '%s' "$entry" \
    | tr ',' '\n' \
    | grep -oE '"[^"]+"' \
    | sed -E 's/^"(.*)"$/\1/' \
    || true
}

# Emit one skill name per line from a flat manifest array written by
# json_array_from_list. A missing manifest, missing field or empty array
# yields no names. Flatten pretty-printed manifests before selecting the field.
read_recorded_skill_list() {
  local manifest="$1" field="$2"
  [[ -f "$manifest" ]] || return 0
  tr '\n' ' ' < "$manifest" \
    | grep -oE "\"${field}\"[[:space:]]*:[[:space:]]*\[[^]]*\]" \
    | head -n1 \
    | sed -E 's/^[^[]*\[//; s/\]$//' \
    | tr ',' '\n' \
    | grep -oE '"[^"]+"' \
    | sed -E 's/^"(.*)"$/\1/' \
    || true
}

# Strip dev-machine cruft that a bare `cp -R` would otherwise physically copy
# into a consumer install (issue #818): __pycache__/ dirs, *.pyc files (which
# may have been compiled under a different Python version than the
# consumer's), and macOS Finder .DS_Store files. Portable across BSD find
# (macOS) and GNU find (Linux CI runners) — no GNU-only flags.
strip_pycache_artifacts() {
  local dst="$1"
  [[ -d "$dst" ]] || return 0
  find "$dst" -depth \
    \( -type d -name '__pycache__' -o -type f -name '*.pyc' -o -type f -name '.DS_Store' \) \
    -exec rm -rf {} +
}

# Copy a directory tree's CONTENTS (not the wrapper dir) into dest, creating
# dest if needed. `cp -R src/. dest` copies contents while preserving the dest
# directory itself. All paths are passed as bash positional args (no shell
# re-parse), so paths containing shell metacharacters like ' are safe.
copy_tree() {
  local src="$1" dst="$2"
  assert_no_symlink_target "$TARGET" "$dst"
  mkdir -p "$dst" && cp -R "$src/." "$dst/"
  strip_pycache_artifacts "$dst"
}

# Wipe and replace a directory tree's contents from source. Used for skill
# install/recopy where we want a clean slate on the destination.
replace_tree() {
  local src="$1" dst="$2"
  assert_no_symlink_target "$TARGET" "$dst"
  rm -rf "$dst" && mkdir -p "$dst" && cp -R "$src/." "$dst/"
  strip_pycache_artifacts "$dst"
}

# Copy a single file to a destination path, creating intermediate dirs.
# Portable equivalent of `install -D -m 0644 src dst` (the BSD/macOS
# install(1) doesn't support -D, so we open-code the mkdir + cp + chmod
# steps). Used to ship per-package __init__.py files into the importable
# mirror (anvil/__init__.py, anvil/skills/__init__.py, etc.).
copy_file_with_parents() {
  local src="$1" dst="$2"
  assert_no_symlink_target "$TARGET" "$dst"
  mkdir -p "$(dirname "$dst")"
  cp "$src" "$dst"
  chmod 0644 "$dst"
}

# Append a single pattern to a .gitignore file idempotently (issue #577).
#
# Used by the private voice-grounding scaffold (Stage 7.9) to protect a
# gitignored grounding doc (e.g. VALUES.local.md) from accidental commit. This
# is the first installer-side .gitignore *writer* (project-share only ever
# *suggests*); kept as a reusable helper so sibling #578 can consume it.
#
# Contract:
#   * Idempotent: scans existing non-comment lines; if one already covers the
#     pattern (exact match after trimming, or a broader pattern equal to it),
#     it appends nothing and returns. Never duplicates an entry.
#   * Never rewrites or reorders existing lines — it only appends.
#   * Creates the .gitignore if absent, with a leading section comment.
#   * Ensures the file ends with a newline before appending (no line-joining).
#
# Args: $1 = path to .gitignore, $2 = pattern to ensure present,
#       $3 = (optional) header comment used ONLY when creating a fresh file
#            (defaults to the voice-grounding header for backward compat; the
#            vision-PNG stage #738 passes its own so a fresh file reads honestly).
gitignore_covers() {
  # Mirror project-share/lib/apply.py::_gitignore_covers minus the dir-only
  # candidates: here the pattern is matched verbatim against trimmed lines.
  local line="$1" pat="$2"
  [[ "$line" == "$pat" ]]
}

append_to_gitignore_idempotent() {
  local gitignore="$1" pattern="$2"
  local header="${3:-# Anvil private voice-grounding docs (issue #577) — kept local.}"
  if [[ -f "$gitignore" ]]; then
    # Already covered? Scan non-comment, non-blank lines for an exact match.
    local raw line
    while IFS= read -r raw || [[ -n "$raw" ]]; do
      line="${raw#"${raw%%[![:space:]]*}"}"   # ltrim
      line="${line%"${line##*[![:space:]]}"}"  # rtrim
      [[ -z "$line" || "$line" == \#* ]] && continue
      if gitignore_covers "$line" "$pattern"; then
        return 0  # already ignored — no-op
      fi
    done < "$gitignore"
    # Ensure a trailing newline so we never join onto an existing line.
    [[ -n "$(tail -c1 "$gitignore" 2>/dev/null)" ]] && printf '\n' >> "$gitignore"
    printf '%s\n' "$pattern" >> "$gitignore"
  else
    {
      printf '%s\n' "$header"
      printf '%s\n' "$pattern"
    } > "$gitignore"
    chmod 0644 "$gitignore"
  fi
}

# Copy the lib tree from source, then restore (preserve) the consumer-modified
# override-target files from the destination (issue #490). Used by the Stage 5
# skip path: framework code under the lib tree must still upgrade (so the
# importable `anvil.lib.*` mirror never goes stale — the carve-out), but the
# documented override assets the consumer hand-edited (LIB_OVERRIDE_TARGETS)
# are preserved across the upgrade. We snapshot the dst override files to a
# temp dir BEFORE clobbering, recopy the whole tree from source, then restore
# the snapshots over the freshly-copied source assets.
copy_lib_preserving_overrides() {
  local src="$1" dst="$2" t stash
  assert_no_symlink_target "$TARGET" "$dst"
  stash="$(mktemp -d)"
  # Snapshot any existing dst override files (some may not exist yet).
  for t in "${LIB_OVERRIDE_TARGETS[@]}"; do
    if [[ -f "$dst/$t" ]]; then
      mkdir -p "$stash/$(dirname "$t")"
      cp "$dst/$t" "$stash/$t"
    fi
  done
  # Upgrade the whole tree from source (framework code always advances).
  mkdir -p "$dst" && cp -R "$src/." "$dst/"
  # Restore the consumer's override assets over the source defaults.
  for t in "${LIB_OVERRIDE_TARGETS[@]}"; do
    if [[ -f "$stash/$t" ]]; then
      mkdir -p "$dst/$(dirname "$t")"
      cp "$stash/$t" "$dst/$t"
    fi
  done
  rm -rf "$stash"
  # Strip dev-machine __pycache__/*.pyc/.DS_Store cruft (issue #818). Done
  # last so a restored override file is never itself accidentally swept up
  # (in practice override targets never match these patterns anyway).
  strip_pycache_artifacts "$dst"
}

# Write the thin Claude registration shim for a skill. Called from both the
# happy-path (Stage 7 normal install) and the override-skip branch (Stage 7
# consumer-modified skip) -- single helper, two callers.
#
# All substitution happens inside the bash heredoc, so paths containing shell
# metacharacters are safe (no child-shell re-parse).
write_shim() {
  local skill="$1" shim_dir="$2" shim_file="$3"
  assert_no_symlink_target "$TARGET" "$shim_file"
  mkdir -p "$shim_dir"
  cat > "$shim_file" <<SHIMEOF
---
name: anvil-$skill
description: Anvil skill registration for '$skill' (canonical body at .anvil/skills/$skill/SKILL.md)
---

See \`.anvil/skills/$skill/SKILL.md\` for the canonical skill body.

This file is a thin Claude registration shim generated by install-anvil.sh.
The canonical skill body and any consumer overrides live at .anvil/skills/$skill/.
SHIMEOF
}

# Print the `description:` of an installed skill's SKILL.md frontmatter as a
# JSON-style double-quoted string (issue #1389). A JSON string is always a valid
# YAML double-quoted scalar, so colons, quotes, ` #` and leading `*`/`[` in the
# description need no case analysis. Handles plain, single/double-quoted and
# `>` / `|` block scalars (block and plain continuation lines are folded to one
# line with single spaces). Prints nothing when the file or description is
# missing or empty -- the caller falls back to the generic text.
skill_description_json() {
  local skill_md="$1"
  [[ -f "$skill_md" ]] || return 0
  awk '
    function trim(x) { sub(/^[ \t\r]+/, "", x); sub(/[ \t\r]+$/, "", x); return x }
    function emit(x,   out) {
      gsub(/\\/, "\\\\", x); gsub(/"/, "\\\"", x); gsub(/[\t\r]/, " ", x)
      printf "\"%s\"", x
    }
    NR == 1 { if ($0 !~ /^---[ \t\r]*$/) exit; infm = 1; next }
    infm && /^---[ \t\r]*$/ { exit }
    !infm { next }
    indesc {
      if ($0 ~ /^[ \t]/ || $0 ~ /^[ \t\r]*$/) {
        t = trim($0)
        if (t != "") val = (val == "" ? t : val " " t)
        next
      }
      exit
    }
    /^description:/ {
      v = $0; sub(/^description:[ \t]*/, "", v); v = trim(v)
      if (v ~ /^[>|][-+0-9]*$/) { val = ""; indesc = 1; next }
      q = substr(v, 1, 1)
      if (q == "\"") {
        v = substr(v, 2); out = ""
        while (length(v) > 0) {
          c = substr(v, 1, 1)
          if (c == "\\" && length(v) > 1) { out = out substr(v, 2, 1); v = substr(v, 3); continue }
          if (c == "\"") break
          out = out c; v = substr(v, 2)
        }
        val = out; exit
      }
      if (q == "\047") {
        v = substr(v, 2); out = ""
        while (length(v) > 0) {
          c = substr(v, 1, 1)
          if (c == "\047") { if (substr(v, 2, 1) == "\047") { out = out "\047"; v = substr(v, 3); continue } break }
          out = out c; v = substr(v, 2)
        }
        val = out; exit
      }
      sub(/[ \t]+#.*$/, "", v); val = trim(v); indesc = 1; next
    }
    END { val = trim(val); if (val != "") emit(val) }
  ' "$skill_md"
}

# Write the thin Codex CLI registration shim for a skill (issue #1003).
# Structured in parallel to write_shim() above -- same two callers (the
# happy-path Stage 7 install and the override-skip branch), same
# unconditional-regenerate-every-run semantics (the shim is a generated
# pointer, not a consumer-override target, so it is never hash-tracked or
# skip-guarded the way a skill body is).
#
# Format per docs/codex-skill-adapter.md (research spike #1002, closed):
# Codex CLI scans repo-root `.agents/skills/<name>/SKILL.md` (NOT
# `.codex/skills/`), and its minimal SKILL.md frontmatter contract
# (`name` + `description`) is identical to Claude Code's. No wrapping
# `.codex-plugin/plugin.json` is required for discovery. Same anvil-$skill
# naming and one-line pointer back at the canonical body under
# .anvil/skills/$skill/SKILL.md as write_shim(), never a copy of the body.
#
# Unlike write_shim(), the `description:` is the skill's real description
# (issue #1389): Codex uses it for implicit skill selection, so a generic
# "registration for '<skill>'" line made every skill indistinguishable. It is
# read from the *effective installed* $target/.anvil/skills/$skill/SKILL.md --
# the copied source on the happy path, the preserved consumer file on an
# override-skip -- and falls back to the generic text if absent or empty.
# `--host` has no $TARGET: it passes the source checkout's SKILL.md as the
# optional fourth argument instead (issue #1561), so the pre-rendered shims in
# a version tree carry the same real descriptions.
#
# All substitution happens inside the bash heredoc, so paths containing shell
# metacharacters are safe (no child-shell re-parse).
write_codex_shim() {
  local skill="$1" shim_dir="$2" shim_file="$3"
  local skill_md="${4:-$TARGET/.anvil/skills/$skill/SKILL.md}"
  local desc skill_dir commands_dir cmd_file cmd_base phase routing_lines=""
  desc="$(skill_description_json "$skill_md")"
  if [[ -z "$desc" ]]; then
    desc="Anvil skill registration for '$skill' (canonical body at .anvil/skills/$skill/SKILL.md)"
  fi
  skill_dir="$(dirname "$skill_md")"
  commands_dir="$skill_dir/commands"
  if [[ -d "$commands_dir" ]]; then
    while IFS= read -r -d '' cmd_file; do
      cmd_base="$(basename "$cmd_file" .md)"
      if [[ "$cmd_base" == "$skill" ]]; then
        routing_lines+="- \`/anvil-$skill\`: \`.anvil/skills/$skill/commands/$cmd_base.md\`"$'\n'
      elif [[ "$cmd_base" == "$skill"-* ]]; then
        phase="${cmd_base#"$skill"-}"
        routing_lines+="- \`/anvil-$skill $phase\`: \`.anvil/skills/$skill/commands/$cmd_base.md\`"$'\n'
      else
        routing_lines+="- \`$cmd_base\`: \`.anvil/skills/$skill/commands/$cmd_base.md\`"$'\n'
      fi
    done < <(find "$commands_dir" -maxdepth 1 -name '*.md' -type f -print0 | LC_ALL=C sort -z)
  fi
  assert_no_symlink_target "$TARGET" "$shim_file"
  mkdir -p "$shim_dir"
  cat > "$shim_file" <<SHIMEOF
---
name: anvil-$skill
description: $desc
---

See \`.anvil/skills/$skill/SKILL.md\` for the canonical skill body.

This file is a thin Antigravity / Codex CLI registration shim generated by install-anvil.sh.
The canonical skill body and any consumer overrides live at .anvil/skills/$skill/.
SHIMEOF
  if [[ -n "$routing_lines" ]]; then
    {
      echo ""
      echo "## Direct phase routing"
      echo ""
      echo "Read the matching command file directly (skipping the full \`SKILL.md\` when the phase is named):"
      printf '%s' "$routing_lines"
    } >> "$shim_file"
  fi
}

# Copy <src> to stdout, omitting every `<!-- BEGIN <NAME> --> ... <!-- END
# <NAME> -->` block (inclusive). Other tools' installers (Loom, Repo Skills)
# write such blocks into the Anvil SOURCE CLAUDE.md; they describe that repo,
# not the consumer, so they must not reach the consumer's .anvil/CLAUDE.md
# (#1535). Generic over the block name so future tool blocks are covered.
#
# Text on the marker lines but outside the markers is kept (a heading may
# share a line with its BEGIN marker); a line left empty by the removal is
# dropped. An unterminated BEGIN passes the rest of the file through verbatim
# with a stderr warning rather than silently truncating the guide. A source
# with no BEGIN marker is copied with plain `cat`, byte-identical.
#
# Every stripped block is reported on stderr, one line each, naming the block
# and its source line span: `info: stripped foreign block 'NAME' (FILE:A-B)`
# (#1537). The match is positional, so a prose mention of a BEGIN marker would
# pair with the next END and delete everything between; the span makes that
# visible in the install log instead of a silent deletion.
strip_foreign_marker_blocks() {
  local src="$1"
  local srcname
  srcname="$(basename "$src")"
  if ! grep -q '<!-- BEGIN [^>]* -->' "$src"; then
    cat "$src"
    return
  fi
  awk -v srcname="$srcname" '
    function flush_unterminated() {
      if (in_block) {
        printf "%s", raw
        print "warn: unterminated <!-- BEGIN --> marker in guide source; block passed through" > "/dev/stderr"
      }
    }
    {
      line = $0
      if (in_block) raw = raw $0 "\n"; else raw = $0 "\n"
      touched = in_block
      while (length(line) > 0) {
        if (!in_block) {
          if (match(line, /<!-- BEGIN [^>]* -->/)) {
            carry = carry substr(line, 1, RSTART - 1)
            block_name = substr(line, RSTART, RLENGTH)
            sub(/^<!-- BEGIN /, "", block_name)
            sub(/ -->$/, "", block_name)
            block_start = NR
            line = substr(line, RSTART + RLENGTH)
            in_block = 1
            touched = 1
          } else {
            carry = carry line
            line = ""
          }
        } else if (match(line, /<!-- END [^>]* -->/)) {
          line = substr(line, RSTART + RLENGTH)
          in_block = 0
          printf "info: stripped foreign block '"'"'%s'"'"' (%s:%d-%d)\n", block_name, srcname, block_start, NR > "/dev/stderr"
        } else {
          line = ""
        }
      }
      if (in_block) next
      if (!touched) { print carry; carry = ""; next }
      if (carry != "") print carry
      carry = ""
    }
    END { flush_unterminated() }
  ' "$src"
}

# Write the full Anvil guide to <target>/.anvil/CLAUDE.md, prefixed with a
# generated-by header. Uses bash heredoc + plain `cat` (no child-shell re-parse).
# Foreign tool marker blocks in the source are stripped (#1535).
write_guide() {
  local target_dir="$1" anvil_version="$2" install_date="$3" anvil_src_claude_md="$4" guide_dst="$5"
  mkdir -p "$target_dir/.anvil"
  {
    echo '<!-- Generated by install-anvil.sh -->'
    echo "<!-- Anvil Version: $anvil_version -->"
    echo "<!-- Install Date: $install_date -->"
    echo ''
    if grep -q '^## Working on this repo' "$anvil_src_claude_md"; then
      strip_foreign_marker_blocks "$anvil_src_claude_md" | awk '
        /^## Working on this repo( |$)/ { skip = 1; next }
        skip && /^## / { skip = 0 }
        !skip { print }
      '
    else
      strip_foreign_marker_blocks "$anvil_src_claude_md"
    fi
  } > "$guide_dst"
}

# Write the install manifest JSON. Substitutions happen in the bash heredoc,
# so paths containing shell metacharacters are safe.
#
# The `skill_hashes` block records the per-skill directory hash at install
# time (the "as-installed" snapshot). Subsequent re-installs compare the
# current destination against this baseline to distinguish "consumer never
# touched the install" (auto-upgrade safe) from "consumer modified the
# install" (preserve modifications unless --force). See issue #152.
#
# The `skill_versions` block records, per skill, the `anvil_version` of the run
# that last ACTUALLY installed that skill's body (parallel to `skill_hashes`).
# On a skip run the prior value is carried forward, so the top-level
# `anvil_version` overwrite does not erase a frozen skill's install provenance.
# This lets the next upgrade report "last installed: vX, current: vY" for every
# skipped-override skill instead of a bare skip list. See issue #633.
#
# `layout_version` records which on-disk shape the installer wrote (issue
# #230): 1 = pre-#230 (.anvil/lib + .anvil/skills/<name>/lib),
# 2 = post-#230 (.anvil/anvil/ importable mirror + .anvil/pyproject.toml).
# Consumers reading the manifest can branch on this to pin invocation
# paths; the installer is forward-only (always writes the highest layout
# it knows), so any consumer-side branch should treat the absence of
# `layout_version` as "1" (legacy).
#
# `commit` (issue #894) records the short git commit hash of the source
# checkout that produced the install — "unknown" when ANVIL_ROOT isn't a git
# checkout. It replaces the machine-local `anvil_source` absolute path as the
# TRACKED provenance signal: a commit hash is byte-identical on every machine
# that installed the same revision, unlike a source path (see the sidecar
# note below). Not load-bearing for runtime invocation: the importable
# `anvil/` package lives under .anvil/anvil/ regardless of `commit`.
#
# `anvil_source` (the absolute path of the installing machine's source
# checkout) and `install_date` are MACHINE-LOCAL — meaningless in any other
# checkout — so they are deliberately NOT written here. They live in a
# gitignored sidecar instead (`write_install_local_sidecar`, issue #894),
# mirroring Loom's `.loom/loom-source-path` and Repo Skills'
# `.claude/skills/repo/.install-local.json`. This closes the canary failure
# mode where a tracked absolute path was already wrong on every checkout but
# the one that ran the install (repo#96).
#
# `lib_hash` (issue #490) records the as-installed hash of the Stage 5 lib
# *override-target* files (the documented consumer-override assets under
# `anvil/lib/<skill>/` — styles.css / template.html / template.tex). It is a
# single scalar (parallel to `skill_hashes` but not per-skill) because the
# protected surface is a small, fixed glob, not a per-skill tree. On
# re-install, Stage 5 compares the current override-target hash against this
# baseline to tell apart "consumer hand-edited an override asset" (preserve,
# skip-with-warning unless --force) from "source moved forward" (auto-upgrade).
# The rest of the lib tree (importable framework code + __init__.py) always
# upgrades regardless of this hash — the carve-out that keeps `anvil.lib.*`
# from ever going stale.
#
# `skill_files` (issue #1637) records, per skill, the body files the
# installer wrote -- the set `skill_hashes` is the digest of. On re-install
# only those files are hashed against `skill_hashes` and only those are
# replaced, so a file the consumer added under .anvil/skills/<skill>/ neither
# freezes the skill nor is deleted by an upgrade or --force.
write_manifest() {
  local target_dir="$1" manifest_path="$2"
  local anvil_version="$3" commit="$4"
  local installed_json="$5" skipped_json="$6" hashes_json="$7"
  local versions_json="$8"
  local layout_version="${9:-2}" lib_hash="${10:-}" files_json="${11:-}"
  [[ -n "$files_json" ]] || files_json='{}'
  mkdir -p "$target_dir/.anvil"
  cat > "$manifest_path" <<MANIFEST_EOF
{
  "anvil_version": "$anvil_version",
  "commit": "$commit",
  "layout_version": $layout_version,
  "installed_skills": $installed_json,
  "skipped_overrides": $skipped_json,
  "skill_hashes": $hashes_json,
  "skill_versions": $versions_json,
  "skill_files": $files_json,
  "lib_hash": "$lib_hash"
}
MANIFEST_EOF
}

# Write the machine-local install sidecar (issue #894 — C6). Holds the
# fields that are meaningless outside the installing machine: the absolute
# source checkout path (`anvil_source`) and the install timestamp
# (`install_date`). Gitignored (see .gitignore's Anvil block) so it never
# ships to another checkout; a fresh clone elsewhere legitimately has none.
# Field names deliberately match the pre-#894 inline manifest fields so a
# reader (e.g. `/repo:update-tools`'s sidecar-then-inline fallback) can use
# the same key names regardless of which source it resolved.
write_install_local_sidecar() {
  local target_dir="$1" sidecar_path="$2" anvil_source="$3" install_date="$4"
  mkdir -p "$target_dir/.anvil"
  cat > "$sidecar_path" <<SIDECAR_EOF
{
  "anvil_source": "$anvil_source",
  "install_date": "$install_date"
}
SIDECAR_EOF
}

# Write the consumer-side pyproject.toml that turns <target>/.anvil/ into
# a uv-runnable Python project. Issue #230 — the file declares the same
# base deps as the source repo and points
# setuptools.packages.find at the in-tree `anvil/` directory (the
# importable mirror written by Stage 5 + Stage 7).
#
# The optional-extras mirror is intentionally narrower than the source
# repo's: only `auto_shrink` and `deck_imagegen` are forwarded (the extras
# that are currently wired through `anvil/lib/render.py`'s
# `check_auto_shrink_deps_available` and the `anvil:deck` deck-imagegen
# dispatcher's JPEG/WebP-to-PNG transcode path, issue #564). `dev` is
# omitted — consumers running `uv sync --project .anvil` don't need pytest
# to invoke the framework. New extras added to the source `pyproject.toml`
# (e.g. `image_lint`) are auto-mirrored here only when this function is
# updated — by design, since each extra needs a deliberate "yes, the
# consumer needs this at runtime" decision (issue #947).
#
# Path layout assumption: the consumer's anvil package lives at
# <target>/.anvil/anvil/ (written by Stage 5). The setuptools include
# pattern `anvil*` matches that, with `where = ["."]` rooted at
# <target>/.anvil/ (the directory holding pyproject.toml).
write_consumer_pyproject() {
  local pyproject_path="$1" anvil_version="$2"
  mkdir -p "$(dirname "$pyproject_path")"
  cat > "$pyproject_path" <<PYPROJECT_EOF
# Generated by scripts/install-anvil.sh (issue #230 — uv-runnable consumer
# install). Edit the source repo's pyproject.toml and re-run the installer
# rather than hand-editing this file: the installer overwrites it on every
# run.
#
# Layout: this file lives at <consumer>/.anvil/pyproject.toml and treats
# <consumer>/.anvil/anvil/ as the importable package root. From the
# consumer repo root:
#
#     uv sync --project .anvil
#     uv run --project .anvil python -c "from anvil.lib.render_gate import gate"
#
# pulls the runtime deps + makes \`anvil.*\` importable. No need to clone
# the anvil source repo on the consumer machine.

[build-system]
requires = ["setuptools>=84.2.1", "wheel"]
build-backend = "setuptools.build_meta"

[project]
name = "anvil"
version = "$anvil_version"
description = "AI-orchestrated artifact creation using the filesystem as the coordination layer (consumer-side install)."
requires-python = ">=3.11"
license = { text = "MIT" }

# Runtime dependencies mirror the source repo's \`[project] dependencies\` so a consumer-side
# \`uv sync --project .anvil\` produces a working framework runtime without
# manual \`uv add\` steps.
#   - \`pydantic\` is consumed by \`anvil/lib/review_schema.py\` and the
#     downstream modules (\`critics\`, \`rubric\`, \`cite\`, \`vision\`,
#     \`convergence\`) that build on it.
#   - \`pyyaml\` is consumed by \`anvil/lib/rubric.py\` (top-level
#     \`import yaml\`; the rubric loader uses \`yaml.safe_load\`). Both are
#     transitively required by \`from anvil.lib import ...\` — see issue
#     #231 for the canary reproducer.
#   - \`markdown-it-py\` parses Markdown blocks in legacy critic summaries.
dependencies = [
    "pydantic>=2.14.4",
    "pyyaml>=6.0.4",
    "markdown-it-py>=4.0.0",
]

# Opt-in extras mirrored from the source repo. Each one corresponds to a
# single advanced check that needs a third-party Python library; the
# preflights in \`anvil/lib/render.py\` graceful-skip when the extra is
# missing.
[project.optional-dependencies]
# \`anvil:deck\` silent-Marp-auto-shrink lint (issue #102 / #100b).
# Pillow floor is >=13.0.0 (issues #744, #1429): 13.0.0 clears the open
# Pillow Dependabot alerts but requires Python >=3.11, hence the
# requires-python floor above. Anvil ships no checked-in lockfile, so this
# lower bound is what forces a consumer's \`uv sync --project .anvil\` to
# re-resolve past the vulnerable pin the next time install-anvil.sh runs.
auto_shrink = [
    "Pillow>=13.0.0",
    "numpy>=2.4.6",
]
# \`anvil:deck\` deck-imagegen JPEG/WebP-to-PNG transcode (issue #564).
# Real image backends (Flux, DALL-E, SDXL, etc.) often default to JPEG or
# WebP rather than PNG; the deck-imagegen dispatcher transcodes those to PNG
# via Pillow before writing to disk. PNG-native adapters need no extras —
# this only fires when the adapter actually returns non-PNG bytes. Pillow
# floor matches \`[auto_shrink]\` — see #744.
deck_imagegen = [
    "Pillow>=13.0.0",
]

[tool.uv]

[tool.setuptools.packages.find]
where = ["."]
include = ["anvil*"]
exclude = ["tests*", "*.tests", "*.tests.*", "tests.*"]
PYPROJECT_EOF
}

# ----- Host (linked) mode: --host --------------------------------------------
# Linked install mode, host half (issue #1561, 1 of 4 under #1559). Copy mode
# copies the payload into every consumer; linked mode installs it once per
# machine under a link root and lets consumers resolve it through a channel, so
# an upgrade or a rollback is one pointer move on the machine and nothing in
# any repo. The consumer half (`--link`) is #1562.
#
#   <root>/anvil/versions/<version>/   one immutable install of one release
#   <root>/anvil/<channel>             symlink -> versions/<version>
#
# Requirements implemented here are L1 (host install), L2 (channels) and L4
# (consumer-independent payload) of 2AMLogic/repo's INSTALLER-CONTRACT.md:
#
#   Immutability: a tree is built in <versions>/.tmp-<version>-$$ and published
#   with a single rename(2). A re-run never writes under an installed tree: it
#   stages the payload under ${TMPDIR:-/tmp} -- never under <root>, where even
#   creating and deleting a temp dir moves a directory mtime -- compares it
#   byte for byte, and either reports the tree unchanged or refuses.
#
#   No sudo: <root> is created once by whoever administers the machine. The
#   installer prints that command and exits non-zero when <root> is missing or
#   unwritable.
#
#   Nothing rendered for one consumer (L4): no install date, no manifest, no
#   consumer path. Every shipped skill is present; the registration shims are
#   pre-rendered; the venv resolves `anvil` through a .pth file naming this
#   tree's final path.
HOST_LAYOUT_VERSION=4
# The link root is the same absolute directory on every machine that opens a
# linked consumer (INSTALLER-CONTRACT "link root": default /opt/2amlogic, the
# 2AMLogic/repo operator ruling of 2026-12-01). --host and --link share it.
HOST_DEFAULT_ROOT="/opt/2amlogic"
# HOST_ROOT / HOST_CHANNEL / HOST_ACTIVATE come from the argument parser; the
# derived paths are filled in by host_resolve_root().
HOST_TOOL_DIR=""
HOST_VERSIONS_DIR=""
HOST_VERSION_DIR=""
# The two scratch locations a host run may own; the EXIT trap removes them, so
# an interrupted install never leaves a half-built tree behind. HOST_STAGE_DIR
# is cleared the moment the tree is published.
HOST_SCRATCH_DIR=""
HOST_STAGE_DIR=""

host_cleanup() {
  if [[ -n "$HOST_SCRATCH_DIR" && -d "$HOST_SCRATCH_DIR" ]]; then
    rm -rf "$HOST_SCRATCH_DIR"
  fi
  if [[ -n "$HOST_STAGE_DIR" && "$HOST_STAGE_DIR" == */versions/.tmp-* && -d "$HOST_STAGE_DIR" ]]; then
    rm -rf "$HOST_STAGE_DIR"
  fi
}

# rename(2) through os.replace, portable across Linux and macOS. The obvious
# alternatives are wrong: `ln -sfn` is unlink + symlink, so a reader can see
# the channel missing in between (L2 requires atomic); `mv -T` does not exist
# on BSD mv, and a plain `mv tmp existing-symlink-to-a-directory` moves tmp
# INSIDE the directory the symlink points at.
host_atomic_replace() {
  python3 -c 'import os, sys; os.replace(sys.argv[1], sys.argv[2])' "$1" "$2"
}

host_admin_cmd() {
  echo "sudo mkdir -p $1 && sudo chown $(id -un):$(id -gn) $1"
}

# Echo the first directory on the <root> -> <root>/anvil -> <root>/anvil/versions
# chain that is missing or not writable; return 1 when the chain is usable. The
# tool directories under a writable <root> are created on demand; <root> itself
# is not (L1) and is reported when missing.
host_root_problem() {
  local dir
  for dir in "$HOST_ROOT" "$HOST_TOOL_DIR" "$HOST_VERSIONS_DIR"; do
    if [[ "$dir" == "$HOST_ROOT" && ! -d "$dir" ]]; then
      echo "$dir"
      return 0
    fi
    if [[ -d "$dir" && ( ! -w "$dir" || ! -x "$dir" ) ]]; then
      echo "$dir"
      return 0
    fi
  done
  return 1
}

host_report_root_problem() {
  local problem="$1"
  echo "${YELLOW}  warn: $problem is missing or not writable by $(id -un); --host never runs sudo (L1).${NC}" >&2
  echo "${YELLOW}        Create and own it once, then re-run:${NC}" >&2
  echo "${YELLOW}          $(host_admin_cmd "$problem")${NC}" >&2
}

host_require_writable_root() {
  local problem
  if problem="$(host_root_problem)"; then
    echo "${RED}error: $problem is missing or not writable by $(id -un); --host never runs sudo (L1).${NC}" >&2
    echo "${RED}  Create and own it once, then re-run:${NC}" >&2
    echo "${RED}    $(host_admin_cmd "$problem")${NC}" >&2
    exit 1
  fi
}

host_warn_root() {
  local problem
  if problem="$(host_root_problem)"; then
    host_report_root_problem "$problem"
  fi
}

host_resolve_root() {
  HOST_ROOT="${HOST_ROOT:-$HOST_DEFAULT_ROOT}"
  HOST_ROOT="${HOST_ROOT/#\~/$HOME}"
  # The link root is the same absolute directory on every machine that opens
  # a linked consumer; a relative one would resolve differently per cwd.
  [[ "$HOST_ROOT" == /* ]] \
    || error "--root must be an absolute path (got: '$HOST_ROOT'); e.g. --root $HOST_DEFAULT_ROOT"
  while [[ "$HOST_ROOT" != "/" && "$HOST_ROOT" == */ ]]; do
    HOST_ROOT="${HOST_ROOT%/}"
  done
  HOST_TOOL_DIR="$(host_tool_dir "$HOST_ROOT")"
  HOST_VERSIONS_DIR="$HOST_TOOL_DIR/versions"
  HOST_VERSION_DIR="$HOST_VERSIONS_DIR/$ANVIL_VERSION"
}

# The version tree's guide: same generated-by header and foreign-block
# stripping as copy mode's write_guide(), minus the install date, which would
# make the tree differ between two machines installing the same version.
write_host_guide() {
  local anvil_version="$1" anvil_src_claude_md="$2" guide_dst="$3"
  {
    echo '<!-- Generated by install-anvil.sh -->'
    echo "<!-- Anvil Version: $anvil_version -->"
    echo ''
    if grep -q '^## Working on this repo' "$anvil_src_claude_md"; then
      strip_foreign_marker_blocks "$anvil_src_claude_md" | awk '
        /^## Working on this repo( |$)/ { skip = 1; next }
        skip && /^## / { skip = 0 }
        !skip { print }
      '
    else
      strip_foreign_marker_blocks "$anvil_src_claude_md"
    fi
  } > "$guide_dst"
}

# The version tree's pyproject.toml. Unlike copy mode's, the `anvil` package is
# NOT installed into the venv: an editable install records the directory it was
# built in, and that directory is renamed before anyone imports from it. The
# base deps and the two runtime extras mirror write_consumer_pyproject() (and
# are held to the source pyproject.toml by the same test); `dev` is omitted for
# the same reason copy mode omits it.
write_host_pyproject() {
  local pyproject_path="$1" anvil_version="$2"
  cat > "$pyproject_path" <<PYPROJECT_EOF
# Generated by scripts/install-anvil.sh --host (issue #1561 -- linked install
# mode, host version tree). A published version tree is immutable
# (INSTALLER-CONTRACT L1): to change this file, bump VERSION in the source
# repo and run --host again instead of editing it here.
#
# Layout: this file lives at <root>/anvil/versions/<version>/pyproject.toml.
# \`[tool.uv] package = false\` keeps \`anvil\` out of the venv -- an editable
# install would bake the staging path into its finder module, breaking
# \`import anvil\` once the tree is renamed into place. The installer writes
# \`<site-packages>/anvil.pth\` with this tree's final path instead, so from any
# directory:
#
#     <root>/anvil/versions/<version>/.venv/bin/python -c "from anvil.lib.render_gate import gate"

[project]
name = "anvil-host"
version = "$anvil_version"
description = "AI-orchestrated artifact creation using the filesystem as the coordination layer (host version tree for linked installs)."
requires-python = ">=3.11"
license = { text = "MIT" }

dependencies = [
    "pydantic>=2.14.4",
    "pyyaml>=6.0.4",
    "markdown-it-py>=4.0.0",
]

[project.optional-dependencies]
auto_shrink = [
    "Pillow>=13.0.0",
    "numpy>=2.4.6",
]
deck_imagegen = [
    "Pillow>=13.0.0",
]

[tool.uv]
package = false
PYPROJECT_EOF
}

# Build the consumer-independent payload into $1 (a scratch dir outside the
# link root). Everything here is a verbatim copy of the source checkout or a
# deterministic render of it, so two checkouts at the same VERSION produce the
# same bytes.
host_build_payload() {
  local stage="$1" skill src agent_file
  mkdir -p "$stage"
  printf '%s\n' "$ANVIL_VERSION" > "$stage/VERSION"
  printf '%s\n' "$HOST_LAYOUT_VERSION" > "$stage/layout_version"
  write_host_guide "$ANVIL_VERSION" "$ANVIL_ROOT/CLAUDE.md" "$stage/CLAUDE.md"
  write_host_pyproject "$stage/pyproject.toml" "$ANVIL_VERSION"

  # Importable `anvil/` package mirror in copy mode's Stage 5 + Stage 7 shape.
  copy_tree "$ANVIL_ROOT/anvil/lib" "$stage/anvil/lib"
  if [[ -f "$ANVIL_ROOT/anvil/__init__.py" ]]; then
    copy_file_with_parents "$ANVIL_ROOT/anvil/__init__.py" "$stage/anvil/__init__.py"
  fi
  if [[ -f "$ANVIL_ROOT/anvil/skills/__init__.py" ]]; then
    copy_file_with_parents "$ANVIL_ROOT/anvil/skills/__init__.py" "$stage/anvil/skills/__init__.py"
  fi
  # Package data the shipped default reads (issue #800), as in copy mode.
  if [[ -f "$ANVIL_ROOT/anvil/templates/voice/vocab.words.txt" ]]; then
    copy_file_with_parents "$ANVIL_ROOT/anvil/templates/voice/vocab.words.txt" "$stage/anvil/templates/voice/vocab.words.txt"
  else
    warn "source vocab default word list not found: $ANVIL_ROOT/anvil/templates/voice/vocab.words.txt (skipping)"
  fi

  copy_tree "$ANVIL_ROOT/anvil/roles" "$stage/roles"

  if [[ -f "$ANVIL_ROOT/scripts/resync-installed.sh" ]]; then
    mkdir -p "$stage/scripts"
    cp "$ANVIL_ROOT/scripts/resync-installed.sh" "$stage/scripts/resync-installed.sh"
    chmod 0755 "$stage/scripts/resync-installed.sh"
  else
    warn "source checkout missing scripts/resync-installed.sh -- skipping scripts/"
  fi
  # The linked-mode uninstaller (issue #1563, L7) travels beside it: a linked
  # consumer reaches both through its .anvil/scripts link. Copy-mode consumers
  # do not get it (Stage 8.7 ships the resync script only) -- it refuses a
  # copy install by design.
  if [[ -f "$ANVIL_ROOT/scripts/uninstall-anvil.sh" ]]; then
    mkdir -p "$stage/scripts"
    cp "$ANVIL_ROOT/scripts/uninstall-anvil.sh" "$stage/scripts/uninstall-anvil.sh"
    cp "$ANVIL_ROOT/scripts/read-linked-manifest.py" "$stage/scripts/"
    chmod 0755 "$stage/scripts/uninstall-anvil.sh"
  else
    warn "source checkout missing scripts/uninstall-anvil.sh -- skipping it"
  fi

  mkdir -p "$stage/agents"
  while IFS= read -r -d '' agent_file; do
    cp "$agent_file" "$stage/agents/"
  done < <(find "$ANVIL_ROOT/anvil/agents" -maxdepth 1 -name 'anvil-*.md' -type f -print0 | LC_ALL=C sort -z)

  for skill in "${ALL_SKILLS[@]}"; do
    src="$ANVIL_ROOT/anvil/skills/$skill"
    # The whole skill, lib/ included: `skills/<name>/lib/<script>.py` is the
    # documented direct-invocation path (#743), a linked consumer's
    # .anvil/skills/<name>/ resolves to this directory.
    copy_tree "$src" "$stage/skills/$skill"
    # ... and the importable mirror of the same lib/ (copy mode Stage 7).
    if [[ -d "$src/lib" ]]; then
      copy_tree "$src/lib" "$stage/anvil/skills/$skill/lib"
    fi
    if [[ -f "$src/__init__.py" ]]; then
      copy_file_with_parents "$src/__init__.py" "$stage/anvil/skills/$skill/__init__.py"
    fi
    # Pre-rendered registration shims. A linked consumer links these directories
    # into its own tree; the relative .anvil/skills/<name>/ paths they name
    # still resolve there, so the copy-mode text is reused verbatim.
    write_shim "$skill" "$stage/claude-skills/anvil-$skill" "$stage/claude-skills/anvil-$skill/SKILL.md"
    write_codex_shim "$skill" "$stage/codex-skills/anvil-$skill" "$stage/codex-skills/anvil-$skill/SKILL.md" "$src/SKILL.md"
  done
  strip_pycache_artifacts "$stage"
}

# --dry-run plan (C4). Derived from the same constants the real run uses: the
# skill list, the source tree, and the paths host_resolve_root() computed.
host_print_plan() {
  local agent_count
  agent_count="$(find "$ANVIL_ROOT/anvil/agents" -maxdepth 1 -name 'anvil-*.md' -type f 2>/dev/null | wc -l | tr -d '[:space:]')"
  echo "  [dry-run] host install: Anvil v$ANVIL_VERSION (layout_version $HOST_LAYOUT_VERSION) from $ANVIL_ROOT"
  echo "  [dry-run]   version tree:     $HOST_VERSION_DIR"
  echo "  [dry-run]     VERSION, layout_version, CLAUDE.md, pyproject.toml"
  echo "  [dry-run]     anvil/                    <- anvil/{__init__.py,lib/,templates/voice/vocab.words.txt,skills/__init__.py,skills/<name>/{__init__.py,lib/}}"
  echo "  [dry-run]     skills/<name>/ x ${#ALL_SKILLS[@]}       <- anvil/skills/<name>/ (lib/ included)"
  echo "  [dry-run]     roles/                   <- anvil/roles/"
  echo "  [dry-run]     scripts/resync-installed.sh (0755)"
  echo "  [dry-run]     scripts/uninstall-anvil.sh (0755) and scripts/read-linked-manifest.py"
  echo "  [dry-run]     claude-skills/anvil-<skill>/SKILL.md x ${#ALL_SKILLS[@]}"
  echo "  [dry-run]     codex-skills/anvil-<skill>/SKILL.md x ${#ALL_SKILLS[@]}"
  echo "  [dry-run]     agents/anvil-*.md x $agent_count    <- anvil/agents/"
  if [[ "$NO_SYNC" == true ]]; then
    echo "  [dry-run]     .venv/                   skipped (--no-sync)"
  else
    echo "  [dry-run]     .venv/                   uv sync in <versions>/.tmp-v$ANVIL_VERSION-<pid>, anvil.pth -> $HOST_VERSION_DIR, compileall"
  fi
  echo "  [dry-run]   publish: rename(2) <versions>/.tmp-v$ANVIL_VERSION-<pid> -> $HOST_VERSION_DIR"
  if [[ -e "$HOST_VERSION_DIR" ]]; then
    echo "  [dry-run]   $HOST_VERSION_DIR already exists: a real run verifies it byte-identical and writes nothing (L1), or refuses"
  fi
}

# Byte comparison of the staged payload against an installed tree. `.venv/`,
# `uv.lock` and the pre-compiled bytecode are produced after the payload is
# staged, so they are outside the comparison (and are covered by the .venv
# presence check in host_verify_existing).
host_payload_differs() {
  local staged="$1" installed="$2"
  diff -r -q --exclude=.venv --exclude=uv.lock --exclude=__pycache__ \
    --exclude='*.pyc' --exclude=.DS_Store "$staged" "$installed"
}

host_verify_existing() {
  local staged="$1" have_venv=false differences
  if [[ ! -d "$HOST_VERSION_DIR" || -L "$HOST_VERSION_DIR" ]]; then
    error "$HOST_VERSION_DIR exists but is not a directory; refusing to touch it (L1)"
  fi
  [[ -d "$HOST_VERSION_DIR/.venv" ]] && have_venv=true
  if [[ "$have_venv" == true && "$NO_SYNC" == true ]]; then
    error "installed tree $HOST_VERSION_DIR carries a .venv but this run passed --no-sync; refusing to rewrite it (L1). Re-run without --no-sync, or install a new version."
  fi
  if [[ "$have_venv" != true && "$NO_SYNC" != true ]]; then
    error "installed tree $HOST_VERSION_DIR was built with --no-sync but this run would build a .venv; refusing to rewrite it (L1). Re-run with --no-sync, or install a new version."
  fi
  if differences="$(host_payload_differs "$staged" "$HOST_VERSION_DIR")"; then
    ok "version tree already installed and byte-identical -- left unchanged: $HOST_VERSION_DIR"
  else
    echo "$differences" | head -n 10 | sed 's/^/         /' >&2
    error "installed tree $HOST_VERSION_DIR differs from what this checkout installs for v$ANVIL_VERSION; refusing to rewrite it (L1). Install from the checkout that produced it, or bump VERSION."
  fi
}

# Build the relocatable venv inside the staging tree ($1), for the final path
# $2. The venv is built at one path and renamed to another, which drives all
# three steps:
#   * `package = false` (see write_host_pyproject) plus an `anvil.pth` naming
#     the FINAL path, so `import anvil` resolves from any working directory.
#   * one compileall pass over site-packages, anvil/ and skills/, with -s/-p
#     recording the final path as co_filename: no bytecode file in the tree
#     mentions the staging dir, and a running session writes no .pyc under
#     <root> (L4). uv's own --compile-bytecode is not used because it would
#     record the staging path.
#   * uv writes the venv's path into its activation scripts; they are rewritten
#     to the final path. Nothing else under .venv names it (pyvenv.cfg records
#     the base interpreter; RECORD files are relative).
host_build_venv() {
  local stage="$1" final="$2" site
  if ! UV_PROJECT_ENVIRONMENT="$stage/.venv" uv sync --project "$stage"; then
    error "uv sync failed while building the host venv; nothing was published"
  fi
  site="$("$stage/.venv/bin/python" -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')"
  printf '%s\n' "$final" > "$site/anvil.pth"
  if ! "$stage/.venv/bin/python" -m compileall -q -s "$stage" -p "$final" "$site" "$stage/anvil" "$stage/skills"; then
    warn "bytecode pre-compilation failed for some files; they compile at first import instead"
  fi
  "$stage/.venv/bin/python" - "$stage" "$final" <<'PYEOF'
import os
import sys

stage, final = sys.argv[1], sys.argv[2]
bin_dir = os.path.join(stage, ".venv", "bin")
for name in sorted(os.listdir(bin_dir)):
    path = os.path.join(bin_dir, name)
    if os.path.islink(path) or not os.path.isfile(path):
        continue
    with open(path, "rb") as handle:
        data = handle.read()
    if stage.encode() not in data:
        continue
    with open(path, "wb") as handle:
        handle.write(data.replace(stage.encode(), final.encode()))
PYEOF
}

host_publish() {
  local stage="$1" final="$2"
  if ! host_atomic_replace "$stage" "$final"; then
    error "could not publish $final (rename failed); the staging tree was removed and nothing else was changed"
  fi
  HOST_STAGE_DIR=""
}

host_install() {
  local scratch stage versions_phys reply
  info "host install: Anvil v$ANVIL_VERSION -> $HOST_VERSION_DIR"
  if [[ "$DRY_RUN" == true ]]; then
    host_warn_root
    host_print_plan
    if [[ -n "$HOST_CHANNEL" ]]; then
      host_print_channel_plan "$ANVIL_VERSION" "$HOST_CHANNEL"
    fi
    return 0
  fi
  host_require_writable_root
  command -v python3 >/dev/null 2>&1 \
    || error "python3 is required for --host (publishing a tree and moving a channel both use os.replace)"
  if [[ "$NON_INTERACTIVE" != true ]]; then
    echo ""
    echo "About to install Anvil v$ANVIL_VERSION into: $HOST_VERSION_DIR"
    echo "Mode: host (linked install), venv: $([[ "$NO_SYNC" == true ]] && echo "none (--no-sync)" || echo "built")"
    echo ""
    read -r -p "Proceed? [y/N] " -n 1 reply
    echo ""
    [[ "$reply" =~ ^[Yy]$ ]] || { info "cancelled"; exit 0; }
  fi

  # The payload is always staged outside <root>: on a repeat run nothing at all
  # may be created or deleted under it (L1).
  scratch="$(mktemp -d "${TMPDIR:-/tmp}/anvil-host-payload.XXXXXX")"
  HOST_SCRATCH_DIR="$scratch"
  host_build_payload "$scratch"

  if [[ -e "$HOST_VERSION_DIR" || -L "$HOST_VERSION_DIR" ]]; then
    host_verify_existing "$scratch"
    return 0
  fi

  mkdir -p "$HOST_VERSIONS_DIR"
  # Bytecode and anvil.pth record the physical path, so a link root reached
  # through a symlink (macOS /tmp -> /private/tmp) still imports after the
  # symlink is replaced.
  versions_phys="$(cd "$HOST_VERSIONS_DIR" && pwd -P)"
  stage="$HOST_VERSIONS_DIR/.tmp-$ANVIL_VERSION-$$"
  mkdir "$stage"
  HOST_STAGE_DIR="$stage"
  cp -R "$scratch/." "$stage/"
  if [[ "$NO_SYNC" != true ]]; then
    # Checked here rather than up front: verifying an installed tree needs no
    # uv, so a --no-sync state mismatch below is reported as what it is.
    if ! command -v uv >/dev/null 2>&1; then
      error "uv is not on PATH, so the host .venv cannot be built; install uv (https://docs.astral.sh/uv/) or pass --no-sync"
    fi
    info "building host venv (uv sync + bytecode pre-compilation)"
    host_build_venv "$stage" "$versions_phys/$ANVIL_VERSION"
  fi
  host_publish "$stage" "$HOST_VERSION_DIR"
  ok "installed v$ANVIL_VERSION -> $HOST_VERSION_DIR ($([[ "$NO_SYNC" == true ]] && echo "no venv (--no-sync)" || echo "with .venv"))"
}

# One installed X.Y.Z version per line, numeric order. `.tmp-*` staging dirs
# (another install in flight) are not versions.
host_installed_versions() {
  local dir base
  [[ -d "$HOST_VERSIONS_DIR" ]] || return 0
  while IFS= read -r -d '' dir; do
    base="$(basename "$dir")"
    if [[ "$base" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
      printf '%s\n' "$base"
    fi
  done < <(find "$HOST_VERSIONS_DIR" -mindepth 1 -maxdepth 1 -type d -print0) \
    | sort -t . -k 1,1n -k 2,2n -k 3,3n
}

# Comma-separated names of the channels under <root>/anvil that point at $1.
# The test is the link's resolved identity, not its text: `-ef` follows every
# symlink (the channel itself, a channel to a channel, `.`/`..` segments, a
# link root reached through a symlink) and compares device and inode, so any
# spelling of the same tree counts. Matching `readlink` output against the one
# form host_activate writes missed the rest, and --prune then deleted the tree
# an unrecognised channel pointed at (#1566).
host_channels_for() {
  local version="$1" link tree out=""
  [[ -d "$HOST_TOOL_DIR" ]] || return 0
  tree="$HOST_VERSIONS_DIR/$version"
  while IFS= read -r -d '' link; do
    if [[ "$link" -ef "$tree" ]]; then
      out="${out:+$out, }$(basename "$link")"
    fi
  done < <(find "$HOST_TOOL_DIR" -mindepth 1 -maxdepth 1 -type l -print0 | LC_ALL=C sort -z)
  printf '%s' "$out"
}

host_print_channel_plan() {
  local version="$1" channel="$2" current=""
  if [[ -L "$HOST_TOOL_DIR/$channel" ]]; then
    current="$(readlink "$HOST_TOOL_DIR/$channel")"
  fi
  echo "  [dry-run] channel $channel: ${current:-(none)} -> versions/$version   [$HOST_TOOL_DIR/$channel]"
}

# Repoint <root>/anvil/$2 at the installed version $1 (L2). The new symlink is
# created beside the old one and renamed over it, so a reader sees one target
# or the other, never a missing channel. Verified before anything is created:
# an unknown version, or a channel path that is not a symlink, changes nothing.
host_activate() {
  local version="$1" channel="$2" tree="$HOST_VERSIONS_DIR/$1" link="$HOST_TOOL_DIR/$2" tmp
  info "channel $channel -> versions/$version"
  if [[ ! "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ || ! -d "$tree" ]]; then
    error "version $version is not installed under $HOST_VERSIONS_DIR (installed: $(host_installed_versions | tr '\n' ' ')); no channel was changed"
  fi
  if [[ -e "$link" && ! -L "$link" ]]; then
    error "$link exists and is not a symlink; refusing to replace it (no channel was changed)"
  fi
  if [[ "$DRY_RUN" == true ]]; then
    host_print_channel_plan "$version" "$channel"
    return 0
  fi
  host_require_writable_root
  command -v python3 >/dev/null 2>&1 \
    || error "python3 is required for --activate (the channel swap uses os.replace); no channel was changed"
  tmp="$HOST_TOOL_DIR/.tmp-$channel-$$"
  rm -f "$tmp"
  ln -s "versions/$version" "$tmp"
  if ! host_atomic_replace "$tmp" "$link"; then
    rm -f "$tmp"
    error "could not repoint $link; no channel was changed"
  fi
  ok "channel $channel -> versions/$version ($link)"
}

host_list() {
  local version channels link target
  info "anvil versions under $HOST_VERSIONS_DIR"
  if [[ -z "$(host_installed_versions)" ]]; then
    note "no anvil version is installed"
    return 0
  fi
  while IFS= read -r version; do
    channels="$(host_channels_for "$version")"
    printf '  %-12s %s\n' "$version" "${channels:-(no channel)}"
  done < <(host_installed_versions)
  # A channel left pointing at a tree that is no longer installed cannot
  # resolve; name it instead of silently omitting it from every version's row.
  # `-d` follows the link itself, so a relative and an absolute target are
  # tested the same way (joining an absolute one onto $HOST_TOOL_DIR is how a
  # resolving channel came to be reported missing, #1566).
  while IFS= read -r -d '' link; do
    target="$(readlink "$link")"
    if [[ ! -d "$link" ]]; then
      warn "channel $(basename "$link") points at a version that is not installed: $target"
    fi
  done < <(find "$HOST_TOOL_DIR" -mindepth 1 -maxdepth 1 -type l -print0 | LC_ALL=C sort -z)
  return 0
}

# Remove every version tree no channel points at (L2). Trees a channel points
# at are kept and reported. With no channel at all the run refuses rather than
# delete the entire install: that is an activation away from being intended,
# and `rm` is not undoable.
host_prune() {
  local version channels remove=() keep=()
  info "prune: version trees no channel points at ($HOST_VERSIONS_DIR)"
  if [[ -z "$(host_installed_versions)" ]]; then
    note "no anvil version is installed; nothing to prune"
    return 0
  fi
  while IFS= read -r version; do
    channels="$(host_channels_for "$version")"
    if [[ -n "$channels" ]]; then
      keep+=("$version ($channels)")
    else
      remove+=("$version")
    fi
  done < <(host_installed_versions)
  if [[ ${#keep[@]} -eq 0 ]]; then
    error "refusing to prune: no channel under $HOST_TOOL_DIR points at any version, so every installed version would be removed; activate one first (--host --activate <version> --channel <name>)"
  fi
  for version in "${keep[@]}"; do
    note "keeping v$version -- a channel points at it"
  done
  if [[ ${#remove[@]} -eq 0 ]]; then
    note "nothing to prune: every installed version is referenced by a channel"
    return 0
  fi
  if [[ "$DRY_RUN" == true ]]; then
    for version in "${remove[@]}"; do
      echo "  [dry-run] remove $HOST_VERSIONS_DIR/$version"
    done
    return 0
  fi
  host_require_writable_root
  for version in "${remove[@]}"; do
    rm -rf "${HOST_VERSIONS_DIR:?}/$version"
    ok "removed $HOST_VERSIONS_DIR/$version"
  done
}

host_main() {
  local channels
  host_resolve_root
  trap host_cleanup EXIT
  trap 'exit 130' INT
  trap 'exit 143' TERM
  if [[ "$HOST_LIST" == true ]]; then
    host_list
    return 0
  fi
  if [[ "$HOST_PRUNE" == true ]]; then
    host_prune
    return 0
  fi
  if [[ -n "$HOST_ACTIVATE" ]]; then
    host_activate "$HOST_ACTIVATE" "$HOST_CHANNEL"
    return 0
  fi
  host_install
  # Under --dry-run host_install already printed the channel plan; the real
  # move is the one write a dry run must not make.
  if [[ -n "$HOST_CHANNEL" && "$DRY_RUN" != true ]]; then
    host_activate "$ANVIL_VERSION" "$HOST_CHANNEL"
  fi
  if [[ "$DRY_RUN" == true ]]; then
    warn "DRY-RUN: no files were written"
    return 0
  fi
  channels="$(host_channels_for "$ANVIL_VERSION")"
  echo ""
  echo "  version tree:  $HOST_VERSION_DIR"
  if [[ -d "$HOST_VERSION_DIR/.venv" ]]; then
    echo "  venv:          $HOST_VERSION_DIR/.venv"
  else
    echo "  venv:          none (--no-sync)"
  fi
  echo "  channels:      ${channels:-(none)}"
  echo ""
  ok "Anvil v$ANVIL_VERSION host install complete"
  return 0
}

if [[ "$HOST_MODE" == true ]]; then
  host_main
  exit $?
fi

# ----- Linked (consumer) mode: --link -----------------------------------------
# Linked install mode, consumer half (issue #1562, 3 of 4 under #1559). The
# host half (--host, #1561) installs the payload once per machine; this half
# commits the linked layout (LINK_FIXED_DIRS plus one Claude shim per shipped
# skill, see "The linked layout" above) into a consumer, so the consumer
# resolves that payload through <root>/anvil/<channel>/ and an upgrade or a
# rollback is one pointer move on the machine that changes nothing in any repo.
#
# Requirements implemented here, from 2AMLogic/repo's INSTALLER-CONTRACT.md:
#
#   L3  Directory symlinks only, with absolute targets through the channel.
#       A link never replaces a directory holding anything Anvil did not
#       ship, and --link refuses a consumer-modified copy install (the pin
#       refusal: a fork of a shipped file has no place in a linked directory).
#       Every offender is collected and named before anything is written.
#   L4  Nothing is written under the link root. The consumer's pyproject is
#       empty and version-free, so `uv run --project .anvil` finds the
#       channel's ready-made .venv and every documented invocation works
#       unchanged; the lock file uv writes lands in the consumer's .anvil/.
#   L5  The tracked manifest records mode / link_root / channel /
#       layout_version / min_version and no version or commit: the version in
#       force is whatever the channel points at. No C6 sidecar is written.
#   L7  Running --link again re-links idempotently; copy mode over a linked
#       consumer is refused unless --copy is passed (Stage 4.5 and the --copy
#       switch above). A re-link also retires the per-skill registration
#       links the destination channel no longer ships (issue #1618; see
#       link_collect_retired_links).
#   L8  .anvil/pyproject.toml, .anvil/.gitignore, .anvil/install-metadata.json,
#       .anvil/themes/, .anvil/voice/, the root .gitignore additions and the
#       Anvil marker blocks stay in the consumer. None states the Anvil
#       version, so a channel move changes nothing here.
#
# Why the registrations have this shape (INSTALLER-CONTRACT "Verified so
# far", 2026-12-01): Claude Code finds a skill only directly under
# .claude/skills/, so every shipped skill gets its own linked directory
# there; Codex finds skills one level below a linked parent, so
# .agents/skills/anvil is one link. The subagents are one linked directory:
# Claude Code 2.1.334's agent loader (loadMarkdownFilesFromDir in the shipped
# binary) collects *.md recursively and follows a symlinked directory -- its
# JS walker stats the link and recurses into a directory, and its ripgrep
# path runs with --follow. Read from the binary, not yet seen in a live
# session: #1570 tracks that check and the layout change if it fails.
#
# Every check runs before the first write, so a refusal leaves the consumer
# byte-identical; --dry-run (C4) runs the same checks, prints the plan and
# writes nothing.
# Filled by link_preflight_consumer and read by link_print_plan / link_apply:
# LINK_ACTIONS holds one `action<TAB>relative path<TAB>link target` per link
# of the layout; the REMOVE arrays and LINK_COPY_ONLY_FILES hold the copy-mode
# registration directories / files the linked directories replace, and
# LINK_RETIRED_LINKS and LINK_RETIRED_TARGETS hold matching pairs of paths
# and prior targets for registrations the destination dropped (issue #1618).
LINK_ACTIONS=()
LINK_REMOVE_DIRS=()
LINK_REMOVE_FILES=()
LINK_RETIRED_LINKS=()
LINK_RETIRED_TARGETS=()
LINK_COPY_ONLY_FILES=()
LINK_PROBLEMS=()
LINK_SHIM_DIRS=()
LINK_SKILL_NAMES=()
LINK_PRIOR_SKILLS=()
LINK_REMOVED_SKILLS=()
LINK_MANIFEST="$TARGET/.anvil/install-metadata.json"
LINK_PRIOR_MANIFEST=""
LINK_PRIOR_LINKED=false
# <link_root>/anvil/<channel> as the PRIOR linked manifest records it: where
# the links of the install being re-linked point. Empty when the consumer was
# not linked, or its manifest names no link_root / channel.
LINK_PRIOR_CHANNEL_DIR=""
LINK_CHANNEL_DIR=""
LINK_CHANNEL_TREE=""
LINK_CHANNEL_TREE_ID=""
LINK_CHANNEL_VERSION=""
LINK_CHANNEL_LAYOUT=""
LINK_BLOCK_CLAUDE=""
LINK_BLOCK_AGENTS=""

link_problem() { LINK_PROBLEMS+=("$1"); }

# True when $1 is one of the remaining arguments (no associative arrays on
# the Bash 3.x default; an empty candidate list is simply never a match).
link_in_list() {
  local needle="$1" item
  shift
  for item in "$@"; do
    [[ "$item" == "$needle" ]] && return 0
  done
  return 1
}

# Refuse a symlink at a consumer-owned path or any parent below $TARGET.
link_require_no_symlink() {
  local rel="$1" found
  if found="$(find_symlink_below "$TARGET" "$TARGET/$rel")"; then
    error "symlinked destination refused: $found -> $(readlink "$found" 2>/dev/null || echo '?') (--link requires $rel to be a consumer-owned path and never writes through a symlink; issue #1560)"
  fi
}

# Print every entry below $1 whose relative path exists in none of the
# reference trees $2.., ignoring bytecode caches, egg-info and macOS cruft.
link_foreign_files() {
  local dir="$1" f rel ref found
  shift
  local -a refs=("$@")
  while IFS= read -r -d '' f; do
    rel="${f#"$dir"/}"
    found=false
    for ref in "${refs[@]}"; do
      if [[ -e "$ref/$rel" ]]; then found=true; break; fi
    done
    $found || printf '%s\n' "$rel"
  done < <(find "$dir" -mindepth 1 \
      \( -name __pycache__ -o -name '*.pyc' -o -name .DS_Store -o -name '*.egg-info' \) -prune -o \
      \( -type f -o -type l \) -print0)
}

# Print every entry below $1 other than its top-level SKILL.md (relative to
# $1). A registration directory copy mode writes holds exactly that one file;
# anything else in it would be lost when the linked directory replaces it.
link_extra_shim_files() {
  local d="$1" e
  [[ -d "$d" && ! -L "$d" ]] || return 0
  while IFS= read -r -d '' e; do
    [[ "$e" == "$d/SKILL.md" ]] || printf '%s\n' "${e#"$d"/}"
  done < <(find "$d" -mindepth 1 -print0)
  return 0
}

# Refuse a registration directory ($1, relative to $TARGET) that holds more
# than its generated SKILL.md, naming each extra file. Returns 0 when the
# directory is a pure shim (or absent), 1 otherwise.
link_check_pure_shim() {
  local rel="$1" f extras
  extras="$(link_extra_shim_files "$TARGET/$rel")"
  if [[ -n "$extras" ]]; then
    while IFS= read -r f; do
      link_problem "$rel/$f (a file Anvil did not ship inside a registration directory)"
    done <<< "$extras"
    return 1
  fi
  return 0
}

# Identify the directory behind the channel so an activation during preflight
# or confirmation cannot apply a layout from a different version tree.
link_channel_tree_id() {
  python3 -c 'import os, sys; tree = os.stat(sys.argv[1]); print(f"{tree.st_dev}:{tree.st_ino}")' "$1"
}

# Capture the manifest before reading any fields used to build the plan.
link_manifest_snapshot() {
  link_require_no_symlink ".anvil/install-metadata.json"
  if [[ -f "$LINK_MANIFEST" ]]; then
    python3 -c 'import hashlib, sys; print(hashlib.sha256(sys.stdin.buffer.read()).hexdigest())' < "$LINK_MANIFEST"
  elif [[ -e "$LINK_MANIFEST" ]]; then
    error "expected a regular file at $LINK_MANIFEST"
  else
    echo absent
  fi
}

link_require_current_plan() {
  local current
  if ! current="$(link_channel_tree_id "$LINK_CHANNEL_DIR" 2>/dev/null)" ||
    [[ "$current" != "$LINK_CHANNEL_TREE_ID" ]]; then
    error "channel '$LINK_CHANNEL' changed since preflight started; rerun --link for a fresh plan. No consumer files were written"
  fi
  if ! current="$(link_manifest_snapshot)" || [[ "$current" != "$LINK_PRIOR_MANIFEST" ]]; then
    error "consumer install manifest changed since preflight started; rerun --link for a fresh plan. No consumer files were written"
  fi
}

# Resolve the channel and refuse, naming what is missing and the host command
# that would provide it, when it is not installed, carries no readable VERSION
# or layout_version, or lacks any subdirectory the layout links.
link_verify_channel() {
  local sub legacy_root
  [[ -d "$LINK_CHANNEL_DIR" ]] \
    || error "channel '$LINK_CHANNEL' is not installed under $HOST_TOOL_DIR (nothing at $LINK_CHANNEL_DIR); install and activate it first: install.sh --host --root $HOST_ROOT --channel $LINK_CHANNEL"
  # Read the immutable version tree throughout preflight. Consumer links still
  # point through the channel.
  LINK_CHANNEL_TREE="$(cd -P -- "$LINK_CHANNEL_DIR" && printf '%s.' "$PWD")" \
    || error "cannot resolve channel '$LINK_CHANNEL'; rerun --link for a fresh plan"
  LINK_CHANNEL_TREE="${LINK_CHANNEL_TREE%.}"
  LINK_CHANNEL_TREE_ID="$(link_channel_tree_id "$LINK_CHANNEL_TREE")" \
    || error "cannot identify the version tree for channel '$LINK_CHANNEL'; rerun --link for a fresh plan"
  [[ -r "$LINK_CHANNEL_TREE/VERSION" ]] \
    || error "channel '$LINK_CHANNEL' has no readable VERSION file at $LINK_CHANNEL_DIR/VERSION; re-install it: install.sh --host --root $HOST_ROOT --channel $LINK_CHANNEL"
  LINK_CHANNEL_VERSION="$(tr -d '[:space:]' < "$LINK_CHANNEL_TREE/VERSION")"
  [[ "$LINK_CHANNEL_VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] \
    || error "channel '$LINK_CHANNEL' carries an invalid VERSION at $LINK_CHANNEL_DIR/VERSION (got: '$LINK_CHANNEL_VERSION'); re-install it: install.sh --host --root $HOST_ROOT --channel $LINK_CHANNEL"
  [[ -r "$LINK_CHANNEL_TREE/layout_version" ]] \
    || error "channel '$LINK_CHANNEL' has no readable layout_version file at $LINK_CHANNEL_DIR/layout_version; re-install it: install.sh --host --root $HOST_ROOT --channel $LINK_CHANNEL"
  LINK_CHANNEL_LAYOUT="$(tr -d '[:space:]' < "$LINK_CHANNEL_TREE/layout_version")"
  [[ "$LINK_CHANNEL_LAYOUT" =~ ^[0-9]+$ ]] \
    || error "channel '$LINK_CHANNEL' carries an invalid layout_version at $LINK_CHANNEL_DIR/layout_version (got: '$LINK_CHANNEL_LAYOUT'); re-install it: install.sh --host --root $HOST_ROOT --channel $LINK_CHANNEL"
  for sub in "${LINK_REQUIRED_SUBDIRS[@]}"; do
    [[ -d "$LINK_CHANNEL_TREE/$sub" ]] \
      || error "channel '$LINK_CHANNEL' ($LINK_CHANNEL_DIR) has no $sub/ directory, so a linked consumer could not resolve it$( [[ "$sub" == ".venv" ]] && printf ' -- the version tree was installed with --no-sync; install a venv-bearing tree and point the channel at it' ); nothing was linked. Re-install the channel: install.sh --host --root $HOST_ROOT --channel $LINK_CHANNEL"
  done
  # The consumer runs the destination's uninstaller through .anvil/scripts.
  # Releases before the JSON reader took link_root literally up to the next
  # quote and stripped a trailing slash. Check the manifest we would write.
  if [[ ! -r "$LINK_CHANNEL_TREE/scripts/read-linked-manifest.py" ]]; then
    legacy_root="$(write_linked_manifest | sed -n 's/^  "link_root": "\([^"]*\)".*/\1/p')"
    [[ "${legacy_root%/}" == "$HOST_ROOT" ]] \
      || error "update channel '$LINK_CHANNEL' under $HOST_ROOT before linking: its installed uninstaller cannot read this link root from the new manifest"
  fi
  ok "channel '$LINK_CHANNEL' -> v$LINK_CHANNEL_VERSION (layout_version $LINK_CHANNEL_LAYOUT)"
}

# Both the destination layout and retirement depend on a complete directory
# listing. Only a successful find and sort append the empty end record.
link_list_shims() {
  find "$1" -mindepth 1 -maxdepth 1 -type "$2" -name 'anvil-*' -print0 | LC_ALL=C sort -z && printf '\0'
}

# The link set is derived from the channel, never from this checkout, so a
# consumer links exactly what the channel ships.
link_derive_layout() {
  local dir skill
  while :; do
    IFS= read -r -d '' dir || error "cannot scan $LINK_CHANNEL_DIR/claude-skills for channel registrations"
    [[ -n "$dir" ]] || break
    LINK_SHIM_DIRS+=("${dir##*/}")
  done < <(link_list_shims "$LINK_CHANNEL_TREE/claude-skills" d)
  [[ ${#LINK_SHIM_DIRS[@]} -gt 0 ]] \
    || error "channel '$LINK_CHANNEL' ships no claude-skills/anvil-<skill>/ directory; re-install it: install.sh --host --root $HOST_ROOT --channel $LINK_CHANNEL"
  for dir in "${LINK_SHIM_DIRS[@]}"; do
    skill="${dir#anvil-}"
    [[ -d "$LINK_CHANNEL_TREE/skills/$skill" && -f "$LINK_CHANNEL_TREE/codex-skills/$dir/SKILL.md" ]] \
      || error "channel '$LINK_CHANNEL' is incomplete: $dir has no matching skills/$skill/ or codex-skills/$dir/SKILL.md; re-install it: install.sh --host --root $HOST_ROOT --channel $LINK_CHANNEL"
    LINK_SKILL_NAMES+=("$skill")
  done
  ok "layout: $(( ${#LINK_FIXED_DIRS[@]} + 2 * ${#LINK_SHIM_DIRS[@]} )) links (${#LINK_FIXED_DIRS[@]} fixed + $(( 2 * ${#LINK_SHIM_DIRS[@]} )) skill shims)"
}

# The linked marker blocks (L8). Version-free on purpose -- a channel move
# must leave them byte-identical. They name the channel directory, which is
# the same on every machine, and never a version.
link_build_blocks() {
  local pointer
  pointer="This repository uses [Anvil](https://github.com/2AMLogic/anvil) for AI-powered artifact creation, installed in linked mode: \`.anvil/\` resolves through the Anvil channel \`$LINK_CHANNEL_DIR/\` on this machine, so nothing here is a copy of the payload. See \`$LINK_CHANNEL_DIR/CLAUDE.md\` for the full guide (skills, rubric, state machine). To upgrade or roll back Anvil, move the channel on this machine (\`install.sh --host --activate <version> --channel $LINK_CHANNEL\`) -- nothing in this repo changes. To switch to a copied install, run \`install-anvil.sh --copy .\` from the anvil checkout."
  LINK_BLOCK_CLAUDE="$ANVIL_MARK_BEGIN
$pointer
$ANVIL_ADAPTER_CLAUDE
$ANVIL_MARK_END"
  LINK_BLOCK_AGENTS="$ANVIL_MARK_BEGIN
$pointer
$ANVIL_ADAPTER_CODEX
$ANVIL_MARK_END"
}

# A copied skill body may be replaced by the linked skills/ directory only if
# it is still exactly what Anvil installed: the recorded as-installed body
# hash matches (copy mode's auto-upgrade test), or -- for a legacy install
# with no recorded hash -- the body is byte-identical to the channel's. A
# directory Anvil never installed is foreign. A skill Anvil installed that the
# channel no longer ships goes with the link (copy mode's Stage 7.6 prune).
#
# For a skill the channel still ships, the test covers the files Anvil wrote,
# the same set copy mode hashes (issue #1637). A file the consumer added is
# not a modification there, but a linked directory cannot hold it: it is named
# and refused here, never deleted with the copied directory.
#
# A retired skill with a recorded hash is held to that hash over its whole
# body: the channel has no copy of it, so an edited body would be deleted with
# nothing left to recover it from, and a mismatch blocks the prune (issue
# #1616). A retired body with no recorded hash has nothing to be compared
# with and is pruned.
link_check_skill_bodies() {
  local dir="$TARGET/.anvil/skills" entry name recorded channel f
  [[ -d "$dir" && ! -L "$dir" ]] || return 0
  while IFS= read -r -d '' entry; do
    name="${entry##*/}"
    if link_in_list "$name" ${LINK_SKILL_NAMES[@]+"${LINK_SKILL_NAMES[@]}"}; then
      if [[ ! -d "$entry" || -L "$entry" ]]; then
        link_problem ".anvil/skills/$name (not a skill directory Anvil installed)"
        continue
      fi
      recorded="$(read_recorded_hash "$LINK_MANIFEST" "$name")"
      channel="$LINK_CHANNEL_TREE/skills/$name"
      if [[ -z "$recorded" ]]; then
        dirs_identical_body_only "$channel" "$entry" \
          || link_problem ".anvil/skills/$name (differs from the channel's copy and has no recorded as-installed hash to vouch for it -- treated as consumer-modified)"
        # diff follows links, so identical content does not vouch for one.
        while IFS= read -r -d '' f; do
          owned_body_link "$channel" "$entry" "$f" \
            || link_problem ".anvil/skills/$name/$f (a file Anvil did not ship: a linked skills directory cannot hold it)"
        done < <(skill_body_link_list "$entry")
        continue
      fi
      BODY_SRC_FILES=()
      while IFS= read -r -d '' f; do BODY_SRC_FILES+=("$f"); done < <(skill_body_file_list "$channel")
      classify_skill_body "$name" "$channel" "$entry" "$LINK_MANIFEST"
      if [[ "$BODY_STATE" != "unmodified" ]]; then
        link_problem ".anvil/skills/$name (consumer-modified since install: the recorded as-installed body hash no longer matches)"
        continue
      fi
      for f in ${BODY_FOREIGN_FILES[@]+"${BODY_FOREIGN_FILES[@]}"}; do
        link_problem ".anvil/skills/$name/$f (a file Anvil did not ship: a linked skills directory cannot hold it)"
      done
    elif link_in_list "$name" ${LINK_REMOVED_SKILLS[@]+"${LINK_REMOVED_SKILLS[@]}"}; then
      recorded="$(read_recorded_hash "$LINK_MANIFEST" "$name")"
      [[ -n "$recorded" ]] || continue
      if [[ -L "$entry" || ! -d "$entry" ]]; then
        link_problem ".anvil/skills/$name (not a skill directory Anvil installed)"
      elif [[ "$recorded" != "$(dir_hash_body_only "$entry")" ]]; then
        link_problem ".anvil/skills/$name (consumer-modified since install: the recorded as-installed body hash no longer matches, and channel '$LINK_CHANNEL' no longer ships this skill, so linking would delete your edits)"
      fi
    else
      link_problem ".anvil/skills/$name (a skill directory Anvil did not install)"
    fi
  done < <(find "$dir" -mindepth 1 -maxdepth 1 -print0 | LC_ALL=C sort -z)
}

# The documented lib override assets (LIB_OVERRIDE_TARGETS) may be replaced
# by the linked package mirror only if they are untouched: identical to the
# channel's, or identical to the recorded as-installed hash (source moved).
# Anything else is a consumer override, which a linked directory cannot hold.
link_check_lib_overrides() {
  local dst_lib="$TARGET/.anvil/anvil/lib" src_lib="$LINK_CHANNEL_TREE/anvil/lib"
  local recorded current source t
  [[ -d "$dst_lib" && ! -L "$dst_lib" ]] || return 0
  current="$(lib_override_hash "$dst_lib")"
  [[ -n "$current" ]] || return 0
  source="$(lib_override_hash "$src_lib")"
  [[ "$current" == "$source" ]] && return 0
  recorded="$(read_recorded_lib_hash "$LINK_MANIFEST")"
  [[ -n "$recorded" && "$recorded" == "$current" ]] && return 0
  for t in "${LIB_OVERRIDE_TARGETS[@]}"; do
    if [[ -f "$dst_lib/$t" ]] && ! cmp -s "$dst_lib/$t" "$src_lib/$t"; then
      link_problem ".anvil/anvil/lib/$t (a lib override asset that differs from the channel's: $([[ -n "$recorded" ]] && printf 'consumer-modified since install' || printf 'no recorded lib_hash to vouch for it'))"
    fi
  done
}

# Keep readlink's terminating newline inside the substitution, so trailing
# newlines in the link text remain distinguishable from the output delimiter.
link_points_to() {
  local output
  [[ -L "$1" ]] || return 1
  output="$(readlink "$1" && printf '.')" || error "cannot read link target at $1"
  [[ "$output" == "$2"$'\n.' ]]
}

# Fill LINK_RETIRED_LINKS with the per-skill registration links of the linked
# install being re-linked that the destination channel no longer ships (issue
# #1618). The link set is derived from the destination channel, so without
# this a registration for a skill the new channel dropped would be planned
# for nothing and stay behind -- still resolving through the PREVIOUS channel
# while .anvil/skills had moved on, and refused by the uninstaller as a link
# that is not into the recorded channel.
#
# A link is Anvil's to remove only when it is one --link itself wrote: a
# depth-one `anvil-*` symlink whose text is exactly the target the prior
# manifest's link root and channel give that registration, under the same
# name. Only the link's own text is read, so a dangling one (a pruned or
# moved channel) is recognised the same way. Anything else at those paths --
# a consumer's own symlink, a real directory, a link into the channel under
# another name -- is not provably Anvil's and is left exactly as it is. A
# registration the destination still ships is a LINK_ACTIONS entry instead.
link_collect_retired_links() {
  local pair parent sub entry shim expected
  LINK_RETIRED_LINKS=()
  LINK_RETIRED_TARGETS=()
  [[ -n "$LINK_PRIOR_CHANNEL_DIR" ]] || return 0
  for pair in ".claude/skills:claude-skills" ".agents/skills:codex-skills"; do
    parent="${pair%%:*}"
    sub="${pair##*:}"
    # The layout loop has already recorded any symlinked parent as a problem.
    if find_symlink_below "$TARGET" "$TARGET/$parent" >/dev/null; then continue; fi
    if [[ -d "$TARGET/${parent%/*}" && ! -x "$TARGET/${parent%/*}" ]]; then
      error "cannot scan $parent for retired registrations"
    fi
    [[ -d "$TARGET/$parent" ]] || continue
    [[ -x "$TARGET/$parent" ]] || error "cannot scan $parent for retired registrations"
    while :; do
      IFS= read -r -d '' entry || error "cannot scan $parent for retired registrations"
      [[ -n "$entry" ]] || break
      shim="${entry##*/}"
      link_in_list "$shim" ${LINK_SHIM_DIRS[@]+"${LINK_SHIM_DIRS[@]}"} && continue
      expected="$LINK_PRIOR_CHANNEL_DIR/$sub/$shim"
      link_points_to "$entry" "$expected" || continue
      LINK_RETIRED_LINKS+=("$parent/$shim")
      LINK_RETIRED_TARGETS+=("$expected")
    done < <(link_list_shims "$TARGET/$parent" l)
  done
}

# Everything that must be true before the first write, or --link refuses and
# names every offender. Fills LINK_ACTIONS / LINK_REMOVE_DIRS /
# LINK_REMOVE_FILES / LINK_RETIRED_LINKS / LINK_COPY_ONLY_FILES for the plan
# and the apply.
link_preflight_consumer() {
  local action rel sub target path found line f base owner skill shim
  local prior_root prior_channel
  local replaces_copy=false
  local -a refs=()
  LINK_PROBLEMS=()
  LINK_PRIOR_MANIFEST="$(link_manifest_snapshot)"
  LINK_PRIOR_LINKED=false
  link_manifest_is_linked "$LINK_MANIFEST" && LINK_PRIOR_LINKED=true
  # Where the install being re-linked points, read before anything rewrites
  # the manifest. The prior root was normalized by the link writer.
  LINK_PRIOR_CHANNEL_DIR=""
  if [[ "$LINK_PRIOR_LINKED" == true ]]; then
    prior_root="$(read_linked_manifest_field "$LINK_MANIFEST" "link_root")"
    prior_channel="$(read_linked_manifest_field "$LINK_MANIFEST" "channel")"
    prior_root="${prior_root%.}"
    prior_channel="${prior_channel%.}"
    if [[ -n "$prior_root" && -n "$prior_channel" ]]; then
      LINK_PRIOR_CHANNEL_DIR="$(host_tool_dir "$prior_root")/$prior_channel"
    fi
  fi
  LINK_PRIOR_SKILLS=()
  if [[ -f "$LINK_MANIFEST" && "$LINK_PRIOR_LINKED" != true ]]; then
    while IFS= read -r skill; do
      [[ -n "$skill" ]] && LINK_PRIOR_SKILLS+=("$skill")
    done < <(read_recorded_skill_list "$LINK_MANIFEST" installed_skills)
  fi
  LINK_REMOVED_SKILLS=()
  for skill in ${LINK_PRIOR_SKILLS[@]+"${LINK_PRIOR_SKILLS[@]}"}; do
    link_in_list "$skill" ${LINK_SKILL_NAMES[@]+"${LINK_SKILL_NAMES[@]}"} || LINK_REMOVED_SKILLS+=("$skill")
  done

  # The consumer-owned files --link writes must not be symlinks.
  for rel in .anvil/pyproject.toml .anvil/.gitignore .anvil/install-metadata.json \
             .anvil/themes .anvil/themes/starter .anvil/voice CLAUDE.md AGENTS.md .gitignore; do
    link_require_no_symlink "$rel"
  done

  # What happens to each link of the layout.
  LINK_ACTIONS=()
  while IFS=$'\t' read -r rel sub; do
    path="$TARGET/$rel"
    target="$HOST_TOOL_DIR/$LINK_CHANNEL/$sub"
    found=""
    found="$(find_symlink_below "$TARGET" "$path")" || true
    if [[ -n "$found" && "$found" != "$path" ]]; then
      link_problem "$found -> $(readlink "$found" 2>/dev/null || echo '?') (a symlink above $rel; --link never writes through one)"
      continue
    fi
    if [[ -L "$path" ]]; then
      if link_points_to "$path" "$target"; then action="keep"; else action="re-link"; fi
    elif [[ -d "$path" ]]; then
      action="replace"
    elif [[ -e "$path" ]]; then
      link_problem "$rel (a regular file where the link to $target must go)"
      continue
    else
      action="create"
    fi
    LINK_ACTIONS+=("$action	$rel	$target")
  done < <(link_layout_paths "${LINK_SHIM_DIRS[@]}")

  # A copied payload directory is replaced only if it is still exactly what
  # Anvil installed. .venv is tool-managed (uv's own output) and is replaced
  # without a content check.
  for line in "${LINK_ACTIONS[@]}"; do
    IFS=$'\t' read -r action rel target <<< "$line"
    [[ "$action" == replace ]] || continue
    replaces_copy=true
    path="$TARGET/$rel"
    sub="${target##*/}"
    case "$rel" in
      .anvil/skills) link_check_skill_bodies ;;
      .anvil/anvil)
        link_check_lib_overrides
        refs=("$LINK_CHANNEL_TREE/$sub" "$ANVIL_ROOT/anvil")
        while IFS= read -r f; do
          if [[ "$f" == skills/*/* ]]; then
            skill="${f#skills/}"
            skill="${skill%%/*}"
            link_in_list "$skill" ${LINK_REMOVED_SKILLS[@]+"${LINK_REMOVED_SKILLS[@]}"} && continue
          fi
          link_problem "$rel/$f (a file Anvil did not ship)"
        done < <(link_foreign_files "$path" "${refs[@]}")
        ;;
      .anvil/.venv) ;;
      .anvil/roles)
        refs=("$LINK_CHANNEL_TREE/$sub" "$ANVIL_ROOT/anvil/roles")
        while IFS= read -r f; do link_problem "$rel/$f (a file Anvil did not ship)"; done \
          < <(link_foreign_files "$path" "${refs[@]}")
        ;;
      .anvil/scripts)
        refs=("$LINK_CHANNEL_TREE/$sub" "$ANVIL_ROOT/scripts")
        while IFS= read -r f; do link_problem "$rel/$f (a file Anvil did not ship)"; done \
          < <(link_foreign_files "$path" "${refs[@]}")
        ;;
      .claude/agents/anvil)
        while IFS= read -r f; do link_problem "$rel/$f (a file Anvil did not ship)"; done \
          < <(link_foreign_files "$path" "$LINK_CHANNEL_TREE/$sub")
        ;;
      .claude/skills/anvil-*|.agents/skills/anvil-*)
        link_check_pure_shim "$rel" || true
        ;;
    esac
  done

  # Clean up a legacy layout_version 3 `.agents/skills/anvil` depth-2 link
  # when upgrading/re-linking to layout_version 4 depth-1 `.agents/skills/anvil-*`.
  LINK_REMOVE_DIRS=()
  if [[ -L "$TARGET/.agents/skills/anvil" ]]; then
    case "$(readlink "$TARGET/.agents/skills/anvil")" in
      */codex-skills) LINK_REMOVE_DIRS+=(".agents/skills/anvil") ;;
      *) link_problem ".agents/skills/anvil (a symlink not pointing at an Anvil codex-skills directory)" ;;
    esac
  fi
  for skill in ${LINK_REMOVED_SKILLS[@]+"${LINK_REMOVED_SKILLS[@]}"}; do
    for rel in ".claude/skills/anvil-$skill" ".agents/skills/anvil-$skill"; do
      path="$TARGET/$rel"
      if [[ -L "$path" ]]; then
        link_problem "$rel (a symlink)"
      elif [[ -d "$path" ]]; then
        if link_check_pure_shim "$rel"; then LINK_REMOVE_DIRS+=("$rel"); fi
      fi
    done
  done
  # Re-linking: the registrations the previous channel shipped and this one
  # does not (issue #1618).
  link_collect_retired_links
  LINK_REMOVE_FILES=()
  if [[ -d "$TARGET/.claude/agents" && ! -L "$TARGET/.claude/agents" ]]; then
    while IFS= read -r -d '' f; do
      base="${f##*/}"
      if [[ -f "$LINK_CHANNEL_TREE/agents/$base" ]]; then
        owner="shipped"
      else
        owner="$(agent_skill_for "$base" ${LINK_SKILL_NAMES[@]+"${LINK_SKILL_NAMES[@]}"} ${LINK_REMOVED_SKILLS[@]+"${LINK_REMOVED_SKILLS[@]}"})"
        link_in_list "$owner" ${LINK_REMOVED_SKILLS[@]+"${LINK_REMOVED_SKILLS[@]}"} || owner=""
      fi
      [[ -n "$owner" ]] || continue
      if [[ -L "$f" ]]; then
        link_problem ".claude/agents/$base (a symlink)"
      else
        LINK_REMOVE_FILES+=(".claude/agents/$base")
      fi
    done < <(find "$TARGET/.claude/agents" -mindepth 1 -maxdepth 1 -name 'anvil-*.md' \( -type f -o -type l \) -print0 | LC_ALL=C sort -z)
  fi

  # Copy-only artifacts that have no place in a linked install. uv.lock is
  # among them only when switching from a copy install: uv rewrites it in the
  # consumer on every `uv run --project .anvil`, ignored, ever after.
  LINK_COPY_ONLY_FILES=()
  if [[ "$LINK_PRIOR_LINKED" != true ]]; then
    for rel in .anvil/.install-local.json .anvil/CLAUDE.md .anvil/uv.lock; do
      if [[ -e "$TARGET/$rel" || -L "$TARGET/$rel" ]]; then LINK_COPY_ONLY_FILES+=("$rel"); fi
    done
  fi

  if (( ${#LINK_PROBLEMS[@]} > 0 )); then
    echo "${RED}error: refusing to link $TARGET: it holds files Anvil did not ship, or that changed after install${NC}" >&2
    for line in "${LINK_PROBLEMS[@]}"; do
      echo "         $line" >&2
    done
    echo "         A linked directory has no place for a fork of a shipped file (INSTALLER-CONTRACT L3)," >&2
    echo "         so --link replaces a copied payload directory only when it is exactly what Anvil" >&2
    echo "         installed. Back up anything you want to keep, then either move those files out of" >&2
    echo "         the payload directories or restore the shipped bodies with copy mode (--force) and" >&2
    echo "         re-run --link. Nothing was changed." >&2
    exit 1
  fi
  if [[ "$LINK_PRIOR_LINKED" == true ]]; then
    ok "consumer preflight passed (already linked)"
  elif [[ "$replaces_copy" == true ]]; then
    ok "consumer preflight passed (the copied payload is unmodified)"
  else
    ok "consumer preflight passed"
  fi
}

# The consumer's pyproject (L4 / L8): deliberately empty and version-free.
# `uv run --project .anvil ...` finds the channel's ready-made .venv through
# the .anvil/.venv link, has nothing to install and nothing to remove, and so
# writes nothing under the link root; the one file it does write, the lock
# file, lands in the consumer's own .anvil/ and is gitignored there. The
# version is a placeholder on purpose: this file must not state the Anvil
# version, or it would change per release.
link_consumer_pyproject_text() {
  cat <<'PYPROJECT_EOF'
# Generated by scripts/install-anvil.sh --link (issue #1562 -- linked install
# mode, consumer side). This consumer holds no copy of Anvil: `.anvil/anvil/`,
# `.anvil/skills/` and `.anvil/.venv` are directory symlinks into the channel
# directory named in `.anvil/install-metadata.json`, and the Anvil version in
# force is whatever that channel points at on this machine. Re-run the
# installer with --link rather than hand-editing this file.
#
# The project is deliberately empty: `uv run --project .anvil ...` finds the
# channel's ready-made `.venv` (core dependencies, `anvil` resolved through
# its anvil.pth), so every documented invocation works unchanged and writes
# nothing under the link root. `version = "0.0.0"` is a placeholder, not the
# Anvil version -- this file must not state a version, or it would change per
# release (INSTALLER-CONTRACT L8).

[project]
name = "anvil"
version = "0.0.0"
description = "AI-orchestrated artifact creation using the filesystem as the coordination layer (linked install: the payload resolves through the Anvil channel on this machine)."
requires-python = ">=3.11"

dependencies = []

[tool.uv]
package = false
PYPROJECT_EOF
}

# The L5 manifest: the C5 file of a linked consumer. Records where the links
# point and nothing that a channel move would change -- no version, no commit
# (min_version is the channel's VERSION at link time, the oldest version this
# repo is known to work with), and no machine-local field, so it is
# byte-identical on every machine that links the same channel.
write_linked_manifest() {
  python3 - "$HOST_ROOT" "$LINK_CHANNEL" "$LINK_CHANNEL_LAYOUT" "$LINK_CHANNEL_VERSION" <<'PY'
import json
import sys

# Older channel scripts read literal UTF-8 from this field. Keep their
# spelling on disk while still escaping quotes, backslashes and controls.
sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
json.dump({
    "mode": "linked",
    "link_root": sys.argv[1],
    "channel": sys.argv[2],
    "layout_version": int(sys.argv[3]),
    "min_version": sys.argv[4],
}, sys.stdout, indent=2, ensure_ascii=False)
print()
PY
}

# Each step below takes `plan` (print the action it would take) or `apply`.
link_step_pyproject() {
  local mode="$1" want have=""
  want="$(link_consumer_pyproject_text)"
  [[ -f "$TARGET/.anvil/pyproject.toml" ]] && have="$(cat "$TARGET/.anvil/pyproject.toml")"
  if [[ -n "$have" && "$have" == "$want" ]]; then
    [[ "$mode" == plan ]] && echo "  [dry-run] pyproject.toml: unchanged"
    return 0
  fi
  if [[ "$mode" == plan ]]; then
    echo "  [dry-run] write .anvil/pyproject.toml (version-free; uv run --project .anvil uses the channel's .venv)"
    return 0
  fi
  mkdir -p "$TARGET/.anvil"
  link_consumer_pyproject_text > "$TARGET/.anvil/pyproject.toml"
  ok ".anvil/pyproject.toml written (version-free linked descriptor)"
}

# .anvil/.gitignore keeps the copy-mode template (a .venv/ directory pattern
# still matches nothing here, because git does not treat the .venv symlink as
# a directory -- the link stays committable) and gains uv.lock, which uv
# rewrites in the consumer on every run. Appended to an existing file, never
# rewritten, so a consumer's own lines survive the switch.
link_step_gitignore() {
  local mode="$1" file="$TARGET/.anvil/.gitignore"
  local header="# Anvil linked install: uv run --project .anvil rewrites this lock file locally (issue #1562)."
  if [[ ! -e "$file" ]]; then
    if [[ "$mode" == plan ]]; then
      echo "  [dry-run] write .anvil/.gitignore (runtime artifacts + uv.lock)"
      return 0
    fi
    write_anvil_gitignore "$file"
    append_to_gitignore_idempotent "$file" "uv.lock" "$header"
    ok ".anvil/.gitignore written (uv.lock ignored)"
    return 0
  fi
  if gitignore_file_covers "$file" "uv.lock"; then
    [[ "$mode" == plan ]] && echo "  [dry-run] .anvil/.gitignore: unchanged (already ignores uv.lock)"
    return 0
  fi
  if [[ "$mode" == plan ]]; then
    echo "  [dry-run] append uv.lock to .anvil/.gitignore (uv run --project .anvil rewrites the lock file locally)"
    return 0
  fi
  append_to_gitignore_idempotent "$file" "uv.lock" "$header"
  ok "appended uv.lock to .anvil/.gitignore"
}

link_step_root_gitignore() {
  local mode="$1" pattern="$2" header="$3"
  if gitignore_file_covers "$TARGET/.gitignore" "$pattern"; then
    [[ "$mode" == plan ]] && echo "  [dry-run] .gitignore: already ignores '$pattern'"
    return 0
  fi
  if [[ "$mode" == plan ]]; then
    echo "  [dry-run] append '$pattern' to .gitignore"
    return 0
  fi
  append_to_gitignore_idempotent "$TARGET/.gitignore" "$pattern" "$header"
  ok "'$pattern' added to .gitignore"
}

# The consumer-owned scaffolds copy mode's Stages 7.8 / 7.9 write, skip-if-
# exists and never overwritten, plus the root .gitignore patterns of Stages
# 7.9 / 7.10. Every skill is installed in linked mode, so none is gated.
link_step_scaffolds() {
  local mode="$1" src rel dst pair pattern
  src="$ANVIL_ROOT/anvil/templates/themes/starter"
  rel=".anvil/themes/starter"
  dst="$TARGET/$rel"
  if [[ -e "$dst" ]]; then
    [[ "$mode" == plan ]] && echo "  [dry-run] $rel: preserving existing (consumer-owned; never overwritten)"
  elif [[ ! -d "$src" ]]; then
    note "source starter theme not found: $src (skipping)"
  elif [[ "$mode" == plan ]]; then
    echo "  [dry-run] scaffold $rel (consumer-owned; never overwritten)"
  else
    copy_tree "$src" "$dst"
    ok "starter theme scaffolded"
  fi
  for pair in "STYLE_GUIDE.template.md:STYLE_GUIDE.md" "VOCABULARY.template.md:VOCABULARY.md" "VALUES.template.md:VALUES.local.md" "vocab.words.txt:VOCABULARY.words.txt"; do
    src="$ANVIL_ROOT/anvil/templates/voice/${pair%%:*}"
    rel=".anvil/voice/${pair##*:}"
    dst="$TARGET/$rel"
    if [[ ! -f "$src" ]]; then
      note "source voice template not found: $src (skipping)"
    elif [[ -e "$dst" ]]; then
      [[ "$mode" == plan ]] && echo "  [dry-run] $rel: preserving existing (consumer-owned; never overwritten)"
    elif [[ -e "$TARGET/${pair##*:}" ]]; then
      [[ "$mode" == plan ]] && echo "  [dry-run] $rel: not scaffolded (a root-level ${pair##*:} from a pre-#617 install is preserved at the root)"
    elif [[ "$mode" == plan ]]; then
      echo "  [dry-run] scaffold $rel (consumer-owned starter voice-grounding doc)"
    else
      copy_file_with_parents "$src" "$dst"
      ok "$rel scaffolded"
    fi
  done
  for pattern in "*.local.md" "/.voice/"; do
    link_step_root_gitignore "$mode" "$pattern" "# Anvil private voice-grounding docs (issue #577) — kept local."
  done
  for pattern in "**/*.vision/pages/" "**/*.vision/slides/"; do
    link_step_root_gitignore "$mode" "$pattern" "# Anvil regenerable vision render intermediates (issue #738) — not committed."
  done
}

link_step_marker_blocks() {
  local mode="$1"
  if [[ "$mode" == plan ]]; then
    report_marker_merge_dry_run "$TARGET/CLAUDE.md" "CLAUDE.md"
    report_marker_merge_dry_run "$TARGET/AGENTS.md" "AGENTS.md"
    return 0
  fi
  merge_marker_block "$TARGET/CLAUDE.md" "$LINK_BLOCK_CLAUDE"
  ok "CLAUDE.md updated (version-free linked Anvil block)"
  merge_marker_block "$TARGET/AGENTS.md" "$LINK_BLOCK_AGENTS"
  ok "AGENTS.md updated (version-free linked Anvil block)"
}

link_step_manifest() {
  local mode="$1"
  if [[ "$mode" == plan ]]; then
    echo "  [dry-run] write .anvil/install-metadata.json (mode: linked; link root, channel and layout only -- no version or commit)"
    return 0
  fi
  mkdir -p "$TARGET/.anvil"
  write_linked_manifest > "$LINK_MANIFEST"
  ok ".anvil/install-metadata.json written (mode: linked, channel $LINK_CHANNEL, min_version $LINK_CHANNEL_VERSION)"
}

# --dry-run plan (C4). Printed from the same LINK_ACTIONS / REMOVE arrays the
# apply reads, so the two cannot drift.
link_print_plan() {
  local action rel target line i
  echo "  [dry-run] linked install: channel '$LINK_CHANNEL' -> $LINK_CHANNEL_DIR (Anvil v$LINK_CHANNEL_VERSION, layout_version $LINK_CHANNEL_LAYOUT)"
  echo "  [dry-run] links (${#LINK_ACTIONS[@]}):"
  for line in "${LINK_ACTIONS[@]}"; do
    IFS=$'\t' read -r action rel target <<< "$line"
    case "$action" in
      keep)    echo "  [dry-run]   keep    $rel -> $target" ;;
      create)  echo "  [dry-run]   create  $rel -> $target" ;;
      re-link) echo "  [dry-run]   re-link $rel -> $target (was -> $(readlink "$TARGET/$rel" 2>/dev/null || echo '?'))" ;;
      replace) echo "  [dry-run]   replace $rel -> $target (the copied payload directory is replaced by the link)" ;;
    esac
  done
  for rel in ${LINK_COPY_ONLY_FILES[@]+"${LINK_COPY_ONLY_FILES[@]}"}; do
    echo "  [dry-run] remove $rel (copy-mode artifact)"
  done
  for rel in ${LINK_REMOVE_DIRS[@]+"${LINK_REMOVE_DIRS[@]}"}; do
    echo "  [dry-run] remove $rel/ (flat copy-mode registration; the linked directory replaces it)"
  done
  for rel in ${LINK_REMOVE_FILES[@]+"${LINK_REMOVE_FILES[@]}"}; do
    echo "  [dry-run] remove $rel (flat copy-mode registration; the linked directory replaces it)"
  done
  for i in "${!LINK_RETIRED_LINKS[@]}"; do
    rel="${LINK_RETIRED_LINKS[i]}"
    echo "  [dry-run] remove $rel -> ${LINK_RETIRED_TARGETS[i]} (retired registration: channel '$LINK_CHANNEL' does not ship it)"
  done
  echo "  [dry-run] consumer-owned files:"
  link_step_pyproject plan
  link_step_gitignore plan
  link_step_scaffolds plan
  link_step_marker_blocks plan
  link_step_manifest plan
}

link_apply() {
  local action rel target path line i
  # A parent may have changed while the confirmation prompt was open.
  link_require_no_symlink ".claude/skills"
  link_require_no_symlink ".agents/skills"
  link_require_current_plan
  for rel in ${LINK_COPY_ONLY_FILES[@]+"${LINK_COPY_ONLY_FILES[@]}"}; do
    rm -f "$TARGET/$rel"
    note "removed $rel (copy-mode artifact)"
  done
  for rel in ${LINK_REMOVE_DIRS[@]+"${LINK_REMOVE_DIRS[@]}"}; do
    path="$TARGET/$rel"
    if [[ -L "$path" ]]; then rm -f "$path"; elif [[ -d "$path" ]]; then rm -rf "$path"; fi
    note "removed $rel/ (flat copy-mode registration; the linked directory replaces it)"
  done
  for rel in ${LINK_REMOVE_FILES[@]+"${LINK_REMOVE_FILES[@]}"}; do
    rm -f "$TARGET/$rel"
    note "removed $rel (flat copy-mode registration; the linked directory replaces it)"
  done
  for i in "${!LINK_RETIRED_LINKS[@]}"; do
    rel="${LINK_RETIRED_LINKS[i]}"
    path="$TARGET/$rel"
    link_require_no_symlink "${rel%/*}"
    if link_points_to "$path" "${LINK_RETIRED_TARGETS[i]}"; then
      rm -f "$path"
      note "removed $rel (retired registration: channel '$LINK_CHANNEL' does not ship it)"
    fi
  done
  for line in "${LINK_ACTIONS[@]}"; do
    IFS=$'\t' read -r action rel target <<< "$line"
    [[ "$action" == keep ]] && continue
    path="$TARGET/$rel"
    # A link goes with rm -f (never rm -rf through it); a copied directory
    # is a real directory (the -L test ran first) and goes whole.
    if [[ -L "$path" ]]; then rm -f "$path"; elif [[ -d "$path" ]]; then rm -rf "$path"; fi
    mkdir -p "$(dirname "$path")"
    ln -s "$target" "$path"
    ok "$rel -> $target"
  done
  link_step_pyproject apply
  link_step_gitignore apply
  link_step_scaffolds apply
  link_step_marker_blocks apply
  link_step_manifest apply
}

link_summary() {
  local deps_missing=0
  check_renderer_deps || deps_missing=$?
  echo ""
  echo "  link root:        $HOST_ROOT"
  echo "  channel:          $LINK_CHANNEL -> v$LINK_CHANNEL_VERSION (layout_version $LINK_CHANNEL_LAYOUT)"
  echo "  links:            ${#LINK_ACTIONS[@]} under $TARGET (git records each as mode 120000; commit them)"
  echo "  consumer-owned:   .anvil/pyproject.toml, .anvil/.gitignore, .anvil/install-metadata.json, .anvil/themes/,"
  echo "                    .anvil/voice/, the root .gitignore additions and the Anvil block in CLAUDE.md / AGENTS.md"
  echo "  uv:               uv run --project .anvil resolves $LINK_CHANNEL_DIR/.venv and writes nothing under $HOST_ROOT"
  echo "  upgrade / rollback: install.sh --host --activate <version> --channel $LINK_CHANNEL   (nothing changes in this repo)"
  echo "  switch back:      $ANVIL_ROOT/scripts/install-anvil.sh --copy $TARGET"
  echo ""
  if (( deps_missing > 0 )); then
    warn "$deps_missing renderer dependenc$([[ "$deps_missing" -eq 1 ]] && echo y || echo ies) missing (see above) -- deck/slides rendering will be impaired until installed"
  fi
  if [[ -d "$TARGET/.anvil/lib" ]]; then
    warn "legacy framework dir detected: $TARGET/.anvil/lib (pre-#230 install layout); it is not on any import path -- port any hand-edited override files to .anvil/themes/ and remove it"
  fi
  if [[ -d "$TARGET/.claude/skills/anvil" ]]; then
    warn "legacy shim directory detected: $TARGET/.claude/skills/anvil/ (depth-2 shims are not discoverable by Claude Code, #135); to clean up: rm -rf $TARGET/.claude/skills/anvil"
  fi
  ok "Anvil linked: $TARGET -> $LINK_CHANNEL_DIR (v$LINK_CHANNEL_VERSION)"
}

link_main() {
  local reply
  command -v python3 >/dev/null 2>&1 || error "python3 is required for --link (reading and writing the linked manifest)"
  host_resolve_root
  LINK_CHANNEL_DIR="$HOST_TOOL_DIR/$LINK_CHANNEL"
  info "linked install: channel '$LINK_CHANNEL' under $HOST_ROOT -> $TARGET"
  link_verify_channel
  link_derive_layout
  link_build_blocks
  info "consumer preflight: link targets, consumer-modified files, files Anvil did not ship"
  link_preflight_consumer
  if [[ "$DRY_RUN" == true ]]; then
    link_require_current_plan
    link_print_plan
    warn "DRY-RUN: no files were written"
    return 0
  fi
  if [[ "$NON_INTERACTIVE" != true ]]; then
    echo ""
    echo "About to link $TARGET to Anvil channel '$LINK_CHANNEL':"
    echo "  $LINK_CHANNEL_DIR (v$LINK_CHANNEL_VERSION, layout_version $LINK_CHANNEL_LAYOUT)"
    echo "Mode: $([[ "$LINK_PRIOR_LINKED" == true ]] && echo re-link || echo link)"
    echo ""
    read -r -p "Proceed? [y/N] " -n 1 reply
    echo ""
    [[ "$reply" =~ ^[Yy]$ ]] || { info "cancelled"; exit 0; }
  fi
  link_apply
  link_summary
  return 0
}

if [[ "$LINK_MODE" == true ]]; then
  link_main
  exit $?
fi

# Track override decisions for the manifest.
SKIPPED_OVERRIDES=()
INSTALLED_SKILLS=()
# Issue #490: as-installed hash of the lib override-target files, recorded
# under the manifest's top-level `lib_hash`. Set by Stage 5. Empty until Stage
# 5 runs; Stage 9 writes whatever value Stage 5 computed (fresh/auto-upgrade/
# overwrite all record the new source hash; a consumer-modified skip carries
# the prior recorded hash forward so the next install can still detect drift).
LIB_HASH=""
# Whether Stage 5 preserved consumer-modified lib override assets (skip path).
# Surfaced in the Stage 11 summary, mirroring SKIPPED_OVERRIDES for skills.
SKIPPED_LIB=false
# Per-skill "as-installed" content hashes. Keys are skill names, values are
# hex digests from `dir_hash_body_only`. Recorded under `skill_hashes` in the
# manifest so a subsequent re-install can tell apart "consumer modified the
# install" from "source moved forward in a later release."
#
# Bash 3.x (the macOS default) does not have associative arrays, so we use
# two parallel indexed arrays. The pair is emitted in order at manifest-
# write time.
SKILL_HASH_KEYS=()
SKILL_HASH_VALUES=()

# Append a (skill, hash) entry to the parallel-array hash table. Overwrites
# an existing entry for `skill` if present (the recorded hash should always
# reflect the most recent successful install for that skill).
set_skill_hash() {
  local skill="$1" hash="$2" i
  for ((i = 0; i < ${#SKILL_HASH_KEYS[@]}; i++)); do
    if [[ "${SKILL_HASH_KEYS[$i]}" == "$skill" ]]; then
      SKILL_HASH_VALUES[$i]="$hash"
      return
    fi
  done
  SKILL_HASH_KEYS+=("$skill")
  SKILL_HASH_VALUES+=("$hash")
}

# Per-skill "as-installed" Anvil version. Keys are skill names, values are the
# `ANVIL_VERSION` string of the installer run that last ACTUALLY installed that
# skill's body. Recorded under `skill_versions` in the manifest (parallel to
# `skill_hashes`) so a subsequent re-install that SKIPS a consumer-modified
# skill can report how many releases behind the frozen copy is — the top-level
# `anvil_version` scalar is overwritten every run and cannot answer this for a
# skill that was last installed several releases earlier (issue #633).
#
# Same Bash-3.x parallel-array shape as SKILL_HASH_KEYS/VALUES (no associative
# arrays on the macOS default shell).
SKILL_VERSION_KEYS=()
SKILL_VERSION_VALUES=()

# Append a (skill, version) entry to the parallel-array version table.
# Overwrites an existing entry for `skill` if present (the recorded version
# should reflect the most recent successful install for that skill).
set_skill_version() {
  local skill="$1" version="$2" i
  for ((i = 0; i < ${#SKILL_VERSION_KEYS[@]}; i++)); do
    if [[ "${SKILL_VERSION_KEYS[$i]}" == "$skill" ]]; then
      SKILL_VERSION_VALUES[$i]="$version"
      return
    fi
  done
  SKILL_VERSION_KEYS+=("$skill")
  SKILL_VERSION_VALUES+=("$version")
}

# Look up a skill's recorded "as-installed" version in the parallel-array
# version table. Emits the empty string when the skill has no entry — a
# pre-#633 legacy manifest, or a skill whose only prior install predates the
# `skill_versions` field. Callers render the empty result as "unknown" rather
# than inventing a number (issue #1320).
#
# Read AFTER Stage 9's carry-forward loop this returns the honest per-skill
# content version for BOTH cases: skills installed this run (ANVIL_VERSION) and
# skills skipped this run (the version carried forward from the run that last
# actually installed them). That is exactly what the Stage 11 summary needs to
# answer "is this tree uniformly at $ANVIL_VERSION?".
get_skill_version() {
  local skill="$1" i
  for ((i = 0; i < ${#SKILL_VERSION_KEYS[@]}; i++)); do
    if [[ "${SKILL_VERSION_KEYS[$i]}" == "$skill" ]]; then
      printf '%s' "${SKILL_VERSION_VALUES[$i]}"
      return
    fi
  done
  printf ''
}

# Per-skill list of the body files the installer wrote (issue #1637), as a
# newline-joined string -- no shipped path holds a newline. Recorded under
# `skill_files` in the manifest, beside `skill_hashes`, whose value is the
# digest of exactly these files. On a re-install they are what is hashed and
# what is replaced; anything else under the skill directory is the
# consumer's. Same Bash-3.x parallel-array shape as the hash and version
# tables.
SKILL_FILES_KEYS=()
SKILL_FILES_VALUES=()

set_skill_files() {
  local skill="$1" files="$2" i
  for ((i = 0; i < ${#SKILL_FILES_KEYS[@]}; i++)); do
    if [[ "${SKILL_FILES_KEYS[$i]}" == "$skill" ]]; then
      SKILL_FILES_VALUES[$i]="$files"
      return
    fi
  done
  SKILL_FILES_KEYS+=("$skill")
  SKILL_FILES_VALUES+=("$files")
}

MANIFEST="$TARGET/.anvil/install-metadata.json"
# Machine-local install sidecar (issue #894 — C6): holds anvil_source /
# install_date, gitignored, written alongside the manifest at Stage 9.
INSTALL_LOCAL_SIDECAR="$TARGET/.anvil/.install-local.json"

# Return 0 if $1 is in SELECTED_SKILLS, 1 otherwise.
skill_selected() {
  local needle="$1" s
  for s in "${SELECTED_SKILLS[@]}"; do
    [[ "$s" == "$needle" ]] && return 0
  done
  return 1
}

# Plan Stage 7.6 before any copy-mode write, including the --copy switch.
# A prior manifest entry establishes who installed the skill. Its body hash,
# when available, tells us whether that copy is still safe to remove.
REMOVED_SKILLS=()
for prior_list in installed_skills skipped_overrides; do
  while IFS= read -r prev_skill; do
    [[ -n "$prev_skill" ]] || continue
    skill_selected "$prev_skill" && continue
    recorded_hash="$(read_recorded_hash "$MANIFEST" "$prev_skill")"
    # A skipped override may be a body Anvil never installed. Only a
    # carried-forward install hash establishes ownership in that list.
    [[ "$prior_list" == installed_skills || -n "$recorded_hash" ]] || continue
    REMOVED_SKILLS+=("$prev_skill")
    [[ -n "$recorded_hash" ]] || continue  # Legacy installed skill.
    dst_skill="$TARGET/.anvil/skills/$prev_skill"
    assert_no_symlink_target "$TARGET" "$dst_skill"
    [[ -e "$dst_skill" ]] || continue  # Only stale registrations remain.
    current_hash="$(dir_hash_body_only "$dst_skill")" \
      || error "cannot verify .anvil/skills/$prev_skill before pruning"
    if [[ "$current_hash" != "$recorded_hash" ]]; then
      error "refusing to prune consumer-modified .anvil/skills/$prev_skill. Save your edits, restore the installed body, and rerun the installer."
    fi
  done < <(read_recorded_skill_list "$MANIFEST" "$prior_list")
done

# ----- Confirmation prompt --------------------------------------------------
if [[ "$NON_INTERACTIVE" != true && "$DRY_RUN" != true ]]; then
  echo ""
  echo "About to install Anvil v$ANVIL_VERSION into: $TARGET"
  echo "Skills: ${SELECTED_SKILLS[*]}"
  echo "Mode: $($UPGRADE && echo upgrade || echo fresh)"
  echo ""
  read -r -p "Proceed? [y/N] " -n 1 reply
  echo ""
  [[ "$reply" =~ ^[Yy]$ ]] || { info "cancelled"; exit 0; }
fi

# ----- --copy: switch a linked consumer back to a copied install ------------
# Stage 4.5 collected the linked payload symlinks it would otherwise refuse
# into COPY_SWITCH_LINKS. They come out here -- after the confirmation prompt,
# before the first copying stage -- with `rm -f` on the link itself, never
# `rm -rf` through it, so nothing under the link root is touched. The linked
# manifest and pyproject go with them (Stage 9 and Stage 8.5 write the
# copy-mode ones); the consumer-owned files (.anvil/.gitignore, .anvil/themes/,
# .anvil/voice/, the marker blocks) stay exactly as they are. A symlink that
# is not part of the linked layout was still refused by Stage 4.5.
if [[ "$COPY_SWITCH" == true && ${#COPY_SWITCH_LINKS[@]} -gt 0 ]]; then
  info "--copy: switching $TARGET from a linked install to a copied one"
  linked_manifest_seen=false
  if link_manifest_is_linked "$TARGET/.anvil/install-metadata.json"; then
    linked_manifest_seen=true
  fi
  for link in "${COPY_SWITCH_LINKS[@]}"; do
    do_action "remove linked symlink ${link#"$TARGET"/} -> $(readlink "$link" 2>/dev/null || echo '?')" \
      rm -f "$link"
  done
  if [[ "$linked_manifest_seen" == true ]]; then
    do_action "remove linked .anvil/install-metadata.json (Stage 9 writes the copy-mode manifest)" \
      rm -f "$TARGET/.anvil/install-metadata.json"
  fi
  if [[ "$linked_manifest_seen" == true || ! -e "$TARGET/.anvil/install-metadata.json" ]]; then
    do_action "remove linked .anvil/pyproject.toml (Stage 8.5 writes the copy-mode descriptor)" \
      rm -f "$TARGET/.anvil/pyproject.toml"
  fi
  if [[ "$DRY_RUN" != true ]]; then
    ok "linked payload removed (${#COPY_SWITCH_LINKS[@]} symlink(s)); installing a copied tree"
    note ".anvil/.gitignore is consumer-owned and was left as is: if it still ignores uv.lock from the linked install, remove that line to have the lock file tracked"
  fi
fi

# ----- Stage 5: copy framework code (lib) -----------------------------------
# Pre-#230 layout: framework Python shipped at <target>/.anvil/lib/ — NOT
# importable as `anvil.lib.*` because there was no `anvil/` package root
# and no consumer-side pyproject.toml (issue #230 canary reproducer).
#
# Post-#230 layout: framework Python ships at <target>/.anvil/anvil/lib/.
# Paired with the generated <target>/.anvil/pyproject.toml (Stage 8.5
# below), `uv run --project .anvil python -c "from anvil.lib.render_gate
# import gate"` works from the consumer root with no manual `uv add` or
# symlink shims.
#
# The `anvil/__init__.py` source file is copied through as part of the
# tree (it's the namespace anchor that makes `import anvil` succeed).
#
# Override-detection decision matrix (issue #490) — applies ONLY to the
# documented lib override-target assets (LIB_OVERRIDE_TARGETS, e.g.
# memo/styles.css). Mirrors the Stage 7 skill-body matrix but on a small fixed
# glob, recorded as a single top-level `lib_hash` scalar in the manifest:
#
#   Destination state                          Action
#   ────────────────────────────────────────── ───────────────────────────────
#   DST_LIB does not exist                     Fresh install. Copy tree.
#                                              Record lib_hash.
#   Override assets identical to source        Recopy idempotently. Record
#                                              lib_hash.
#   --force passed                             Overwrite unconditionally
#                                              (warn). Record lib_hash.
#   Override assets differ, recorded lib_hash
#     matches current override hash            Auto-upgrade (consumer hasn't
#                                              modified). Copy tree. Record
#                                              new lib_hash.
#   Override assets differ, NO recorded
#     lib_hash (legacy manifest)               Skip-with-warning: upgrade
#                                              framework code, PRESERVE the
#                                              override assets. Require --force
#                                              to overwrite. One-time cost.
#   Override assets differ, recorded lib_hash
#     present and != current                   Consumer-modified. Upgrade
#                                              framework code, PRESERVE the
#                                              override assets. Require --force.
#
# CARVE-OUT (critical, issue #490): in EVERY branch above — including the two
# skip branches — the rest of the lib tree (importable framework code, the
# schema JSON, figures, marp config) and `anvil/__init__.py` are upgraded
# unconditionally. Only the LIB_OVERRIDE_TARGETS files are ever preserved. A
# consumer can never pin stale framework code by editing an override asset:
# the importable `anvil.lib.*` mirror always advances.
info "Stage 5: copy framework code (anvil/lib -> .anvil/anvil/lib)"
SRC_LIB="$ANVIL_ROOT/anvil/lib"
DST_ANVIL_PKG="$TARGET/.anvil/anvil"
DST_LIB="$DST_ANVIL_PKG/lib"
SRC_ANVIL_INIT="$ANVIL_ROOT/anvil/__init__.py"
if [[ -d "$SRC_LIB" ]]; then
  # Decide the lib override verdict. We compute hashes even under --dry-run
  # because the comparison is read-only; the verdict is woven into the action
  # label so the dry-run preview is honest (issue #81).
  lib_verdict="install fresh"
  lib_copy_fn=copy_tree
  if [[ ! -d "$DST_LIB" ]]; then
    lib_verdict="install fresh"
  elif dirs_identical "$SRC_LIB" "$DST_LIB"; then
    note "framework lib already installed and unchanged (refreshing safely)"
    lib_verdict="recopy (identical to source)"
  elif [[ "$FORCE" == true ]]; then
    warn "overwriting consumer-modified lib override file(s) in .anvil/anvil/lib (--force)"
    lib_verdict="overwrite (--force)"
  else
    recorded_lib_hash="$(read_recorded_lib_hash "$MANIFEST")"
    current_lib_override_hash="$(lib_override_hash "$DST_LIB")"
    src_lib_override_hash="$(lib_override_hash "$SRC_LIB")"
    if [[ "$current_lib_override_hash" == "$src_lib_override_hash" ]]; then
      # The override assets themselves are untouched relative to source — the
      # tree differs only in framework code. Plain upgrade, record new hash.
      note "framework lib override assets unchanged vs source; upgrading framework code"
      lib_verdict="auto-upgrade (override assets match source)"
    elif [[ -n "$recorded_lib_hash" && "$recorded_lib_hash" == "$current_lib_override_hash" ]]; then
      # Override assets differ from source, but match the as-installed
      # baseline → consumer never touched them; source moved forward. Safe.
      note "framework lib is unmodified-since-install (recorded lib_hash matches); auto-upgrading from source"
      lib_verdict="auto-upgrade (unmodified-since-install)"
    elif [[ -z "$recorded_lib_hash" ]]; then
      # Legacy manifest (no lib_hash). Fall back to conservative skip: upgrade
      # framework code but preserve the override assets. One-time --force cost.
      warn "skipped: consumer-modified .anvil/anvil/lib override asset(s) (legacy install, no recorded lib_hash; re-run with --force to overwrite — framework code still upgrades, override assets preserved)"
      lib_verdict="skip override assets (legacy install, no recorded hash)"
      lib_copy_fn=copy_lib_preserving_overrides
      SKIPPED_LIB=true
    else
      # Recorded hash exists and differs → consumer modified an override asset.
      warn "skipped: consumer-modified .anvil/anvil/lib override asset(s) (re-run with --force to overwrite — framework code still upgrades, override assets preserved)"
      lib_verdict="skip override assets (consumer-modified)"
      lib_copy_fn=copy_lib_preserving_overrides
      SKIPPED_LIB=true
    fi
  fi

  # Copy contents (cp -R src/. dest preserves contents, not the wrapper dir).
  # The copy fn is either copy_tree (framework + assets advance) or
  # copy_lib_preserving_overrides (framework advances, override assets kept).
  do_action "install $DST_LIB from $SRC_LIB [$lib_verdict]" "$lib_copy_fn" "$SRC_LIB" "$DST_LIB"

  # Record the lib_hash for the manifest. On a skip we carry the prior recorded
  # hash forward (so a future install still detects the modification); when
  # there is no prior hash (legacy/fresh skip) we fall back to the now-
  # preserved dst override hash so the entry is non-empty. On every non-skip
  # branch we record the source override hash (== the now-installed dst).
  if [[ "$SKIPPED_LIB" == true ]]; then
    prior_lib_hash="$(read_recorded_lib_hash "$MANIFEST")"
    if [[ -n "$prior_lib_hash" ]]; then
      LIB_HASH="$prior_lib_hash"
    else
      LIB_HASH="$(lib_override_hash "$DST_LIB")"
    fi
  else
    LIB_HASH="$(lib_override_hash "$SRC_LIB")"
  fi

  # Copy the anvil package's top-level __init__.py so `import anvil` resolves.
  # ALWAYS unconditional (the namespace anchor must never go stale — carve-out).
  # The skills/ subpackage __init__.py is written in Stage 7 alongside the
  # per-skill lib copies (avoids creating empty skills/ until at least one
  # skill is installed; the source `anvil/skills/__init__.py` is the file
  # being copied through).
  if [[ -f "$SRC_ANVIL_INIT" ]]; then
    do_action "install $DST_ANVIL_PKG/__init__.py from $SRC_ANVIL_INIT" \
      copy_file_with_parents "$SRC_ANVIL_INIT" "$DST_ANVIL_PKG/__init__.py"
  fi

  # Ship the vocab_reminder default word list into the importable mirror
  # (issue #800). `anvil/lib/vocab_reminder.py`'s DEFAULT_WORD_LIST_PATH is
  # computed relative to `__file__` as `<lib>/../templates/voice/vocab.words.txt`
  # — a dev-tree-only assumption. From the installed module's location
  # (.anvil/anvil/lib/vocab_reminder.py) that resolves to
  # .anvil/anvil/templates/voice/vocab.words.txt, which no other stage ever
  # populates: Stage 7.9 below scaffolds the same source file to a DIFFERENT,
  # consumer-owned destination (.anvil/voice/VOCABULARY.words.txt) used only by
  # the sibling-file resolution path, and only when essay/memo is selected.
  # This is a narrow, single-file, unconditional copy (not a whole-tree
  # anvil/templates mirror) — deliberately mirrors the anvil/lib copy's
  # "importable mirror, always refreshed" discipline rather than Stage 7.9's
  # consumer-scaffold (hash-tracked, skill-gated, override-preserving) model,
  # because this file is package data the shipped default reads, not a
  # consumer-editable starter doc.
  SRC_VOCAB_DEFAULT="$ANVIL_ROOT/anvil/templates/voice/vocab.words.txt"
  if [[ -f "$SRC_VOCAB_DEFAULT" ]]; then
    do_action "install $DST_ANVIL_PKG/templates/voice/vocab.words.txt from $SRC_VOCAB_DEFAULT" \
      copy_file_with_parents "$SRC_VOCAB_DEFAULT" "$DST_ANVIL_PKG/templates/voice/vocab.words.txt"
  else
    warn "source vocab default word list not found: $SRC_VOCAB_DEFAULT (skipping)"
  fi

  # Suppress post-action confirmation under --dry-run; the [dry-run] line above
  # is the truthful record (issue #81). Stage 1-4/10 diagnostic ok: lines stay.
  [[ "$DRY_RUN" == true ]] || ok "framework lib installed (importable as anvil.lib.*)"
else
  warn "source lib not found: $SRC_LIB (skipping)"
fi

# Migration warning: pre-#230 installs left .anvil/lib/ on disk (the
# non-importable framework layout). On upgrade, surface its presence so the
# operator can clean it up — we don't auto-delete because consumers may have
# hand-edited override files there (memo styles.css, template.html, etc.).
# The post-#230 runtime resolves these via .anvil/anvil/lib/, so the legacy
# directory is no longer load-bearing for any imported code path.
if [[ -d "$TARGET/.anvil/lib" ]]; then
  warn "legacy framework dir detected: $TARGET/.anvil/lib (pre-#230 install layout)"
  echo "         The post-#230 layout resolves ALL framework code and assets"
  echo "         under .anvil/anvil/lib/ (now installed). Every 'anvil/lib/*'"
  echo "         path in the command specs — snippets/, marp/config.yml,"
  echo "         figures/, and the 'python -m anvil.lib.*' invocations — maps to"
  echo "         .anvil/anvil/lib/ in this repo, NOT the legacy .anvil/lib/."
  echo "         The legacy dir is no longer on any import path; leaving it in"
  echo "         place makes agents/critics rediscover the indirection (issue #624)."
  echo "         If you hand-edited files in .anvil/lib/ (e.g. memo styles.css),"
  echo "         port them to the matching path under .anvil/anvil/lib/ and then"
  echo "         remove .anvil/lib/ to remove the ambiguity."
fi

# ----- Stage 6: copy roles --------------------------------------------------
info "Stage 6: copy roles (anvil/roles -> .anvil/roles)"
SRC_ROLES="$ANVIL_ROOT/anvil/roles"
DST_ROLES="$TARGET/.anvil/roles"
if [[ -d "$SRC_ROLES" ]]; then
  do_action "install $DST_ROLES from $SRC_ROLES" copy_tree "$SRC_ROLES" "$DST_ROLES"
  # Suppress post-action confirmation under --dry-run (issue #81).
  [[ "$DRY_RUN" == true ]] || ok "roles installed"
else
  warn "source roles not found: $SRC_ROLES (skipping)"
fi

# ----- Stage 7: copy each selected skill ------------------------------------
# Per skill (issue #230 split layout):
#   * Skill body (SKILL.md, commands/, templates/, rubric.md, examples/,
#     tests/, assets/, README.md, ...) -> .anvil/skills/<name>/
#       The consumer-override target. Override-detection / hash-tracking
#       (issue #152) operates on this directory.
#   * Skill Python `lib/` subdir (when present) -> .anvil/anvil/skills/<name>/lib/
#       The importable-from-anvil location. Mirrors
#       `from anvil.skills.<name>.lib import ...` in the source repo.
#       Auxiliary `__init__.py` files for the skill package and its lib
#       subpackage are sourced from the source tree (when present) so
#       `anvil.skills.<name>.lib.foo` resolves cleanly.
#   * Skill Python `lib/` subdir (when present) ALSO -> .anvil/skills/<name>/lib/
#       The documented direct-invocation location (issue #743). Every
#       SKILL.md's lifecycle wiring tells the executing agent to run phase
#       CLIs as a filesystem path — `python3 .anvil/skills/<name>/lib/
#       <script>.py ...` — not a Python import. Prior to #743 that path
#       never existed post-install (only the importable mirror above did),
#       silently breaking every documented render-phase invocation. This
#       copy is a sibling of the importable mirror, not a replacement: both
#       land the same bytes, at two paths, for two different callers (an
#       agent running the CLI as a script vs. a critic module importing
#       shared helpers).
#

# Override detection decision matrix (issue #152) — applies to the skill-
# body destination (.anvil/skills/<name>/):
#
#   Destination state                          Action
#   ────────────────────────────────────────── ───────────────────────────────
#   Does not exist                             Fresh install. Record hash.
#   Exists, byte-identical to source           Recopy idempotently. Record
#                                              hash (overwrites stale entry).
#   Exists, differs from source, dst hash
#     matches recorded "as-installed" hash     Auto-upgrade (consumer hasn't
#                                              modified). Record new hash.
#   Exists, differs from source, dst hash
#     does NOT match recorded hash             Consumer-modified. Skip with
#                                              warning unless --force.
#   Exists, differs from source, NO recorded
#     hash in manifest (legacy install)        Fall back to today's
#                                              behavior: skip with warning
#                                              unless --force. Documented as
#                                              one-time migration cost.
#   --force passed                             Overwrite unconditionally.
#                                              Record new hash.
#
# The skill Python `lib/` -> .anvil/anvil/skills/<name>/lib/ copy (and its
# .anvil/skills/<name>/lib/ sibling, #743) is unconditional (it's importable
# / runnable code, not a consumer-override target); consumers extending
# skill behavior do so via siblings under .anvil/skills/<name>/ (commands/,
# templates/, etc.), not by editing either lib/ copy in place. This mirrors
# the framework-lib treatment in Stage 5. Both lib/ copies are excluded from
# the skill body's override-detection hash (dir_hash_body_only /
# dirs_identical_body_only below), so they always refresh — even when the
# body itself is skipped as consumer-modified.
info "Stage 7: copy selected skills"
SRC_SKILLS_INIT="$ANVIL_ROOT/anvil/skills/__init__.py"
DST_PKG_SKILLS="$DST_ANVIL_PKG/skills"
# Write the anvil.skills sub-package __init__.py (single shot — it's the
# same file for every skill iteration, so the source-to-destination copy
# can happen once before the loop).
if [[ -f "$SRC_SKILLS_INIT" ]]; then
  do_action "install $DST_PKG_SKILLS/__init__.py from $SRC_SKILLS_INIT" \
    copy_file_with_parents "$SRC_SKILLS_INIT" "$DST_PKG_SKILLS/__init__.py"
fi

# Helper: split the skill-body copy (consumer override target, hash-tracked)
# from the skill-lib copy (importable Python, unconditional). The body
# excludes `lib/` so the override-detection hash is stable against the
# importable-mirror change (i.e., bumping a skill's lib/foo.py doesn't
# flip its body's override hash).
#
# We can't use `cp -R src/. dst/` with an exclusion natively; instead use
# `find ... | cpio` is overkill. The simpler approach: copy the whole tree
# then remove the lib subdir from the destination. Under --dry-run we just
# print the planned actions and skip both side effects.
#
# The copy lands ON the existing body, it does not replace the directory
# (issue #1637): the files named after $2 -- the ones the previous install
# shipped that the source no longer does -- are removed first, along with the
# directories that held only them (so a retired directory can become a file),
# then the source tree is copied over what is there. A file Anvil did not
# write is never named here, so unless the source ships its path it is left
# exactly as it is. A symlink at a shipped path is removed, never written
# through (Stage 7 only reaches here for a consumer's link under --force).
# `-f` so a read-only leftover at a shipped path is replaced. Any failure
# exits before Stage 9, so the manifest never records a copy that did not
# land.
copy_skill_body_excluding_lib() {
  local src="$1" dst="$2"
  shift 2
  local f dir
  local -a entries=()
  assert_no_symlink_target "$TARGET" "$dst"
  for f in "$@"; do
    rm -f "${dst:?}/$f"
  done
  for f in "$@"; do
    dir="$(dirname "$f")"
    while [[ "$dir" != "." ]]; do
      [[ -d "$dst/$dir" && ! -d "$src/$dir" ]] || break
      [[ -z "$(ls -A "$dst/$dir")" ]] || break
      rmdir "${dst:?}/$dir"
      dir="$(dirname "$dir")"
    done
  done
  while IFS= read -r -d '' f; do entries+=("$f"); done \
    < <(skill_body_file_list "$src"; skill_body_link_list "$src")
  for f in ${entries[@]+"${entries[@]}"}; do
    # An owned link where the source now has a directory (a consumer's would
    # have blocked the skill).
    dir="$f"
    while [[ "$dir" == */* ]]; do
      dir="${dir%/*}"
      if [[ -L "$dst/$dir" ]]; then rm -f "${dst:?}/$dir"; fi
    done
    if [[ -L "$dst/$f" ]]; then
      rm -f "${dst:?}/$f"
    elif [[ -d "$dst/$f" ]]; then
      # Only empty directories and build cruft may be left here; `rmdir`
      # semantics keep anything else.
      find "${dst:?}/$f" -depth \( -name __pycache__ -o -name '*.pyc' -o -name .DS_Store \) \
        -exec rm -rf {} +
      find "${dst:?}/$f" -depth -type d -empty -exec rmdir {} \;
      [[ ! -e "$dst/$f" ]] \
        || error "cannot write $dst/$f: a directory with content is in the way (install manifest not updated)"
    fi
  done
  mkdir -p "$dst" && cp -Rf "$src/." "$dst/" \
    || error "failed to copy $src into $dst (install manifest not updated)"
  rm -rf "${dst:?}/lib"
  strip_pycache_artifacts "$dst"
}

# True when every file named after $2 (paths relative to $1) is in $2's
# tree under the same path and byte-identical to $1's.
body_files_match() {
  local src="$1" dst="$2" f
  shift 2
  for f in "$@"; do
    [[ -f "$dst/$f" ]] || return 1
    cmp -s "$src/$f" "$dst/$f" || return 1
  done
  return 0
}

# dir_hash_body_only / dirs_identical_body_only / classify_skill_body (the
# body-only override view, lib/ excluded) are defined with the shared Helpers
# above: --link reuses them before linking over a copy install.
for skill in "${SELECTED_SKILLS[@]}"; do
  src_skill="$ANVIL_ROOT/anvil/skills/$skill"
  dst_skill="$TARGET/.anvil/skills/$skill"
  src_skill_lib="$src_skill/lib"
  dst_skill_pylib="$DST_PKG_SKILLS/$skill/lib"
  # Documented consumer-invocation path (issue #743): every SKILL.md's
  # lifecycle wiring instructs the executing agent to run phase CLIs as
  # `python3 .anvil/skills/<skill>/lib/<script>.py ...` — a plain filesystem
  # path, not a Python import. That path is a SIBLING of the importable
  # mirror above ($dst_skill_pylib, under .anvil/anvil/skills/<skill>/lib/),
  # not a replacement for it: the mirror stays the canonical
  # `anvil.skills.<name>.lib.*` import target (issue #230), while this copy
  # exists solely so the documented direct-invocation path resolves on disk.
  # Excluded from the body's override-detection hash (dir_hash_body_only /
  # dirs_identical_body_only already prune "lib") so shipping this copy
  # never flips a skill's consumer-modified status.
  dst_skill_bodylib="$dst_skill/lib"
  src_skill_init="$src_skill/__init__.py"
  dst_skill_pyinit="$DST_PKG_SKILLS/$skill/__init__.py"
  # Flatten namespace into the directory name (depth 1). Claude Code's skill
  # discovery only finds SKILL.md at .claude/skills/<name>/SKILL.md; the prior
  # depth-2 path .claude/skills/anvil/<skill>/SKILL.md was silently skipped,
  # leaving slash-command users unable to invoke /anvil-*:* commands (#135).
  shim_dir="$TARGET/.claude/skills/anvil-$skill"
  shim_file="$shim_dir/SKILL.md"
  # Codex CLI counterpart (issue #1003): repo-root .agents/skills/<name>/
  # per docs/codex-skill-adapter.md -- same anvil-$skill naming, tracks the
  # Claude shim 1:1 at every call site below.
  codex_shim_dir="$TARGET/.agents/skills/anvil-$skill"
  codex_shim_file="$codex_shim_dir/SKILL.md"

  # Override detection: if the destination exists, decide between safe
  # auto-upgrade and consumer-modified-skip using the per-skill hash baseline
  # recorded in the manifest at the time of the previous install. The
  # `verdict` string is woven into the dry-run action label so operators can
  # tell apart each per-skill decision in the preview.
  #
  # All comparisons here operate on the body-only view (lib/ excluded) so
  # the importable-mirror split (issue #230) doesn't flip every consumer's
  # override status on the first post-#230 upgrade. Within that body only
  # the files the previous install wrote are compared (issue #1637): the
  # documented way to customize a skill is to add a file under it, and a
  # file Anvil did not write is the consumer's -- not hashed, not replaced,
  # not removed by --force.
  verdict="install fresh"
  kept_suffix=""
  stale_files=()
  BODY_SRC_FILES=()
  while IFS= read -r -d '' f; do BODY_SRC_FILES+=("$f"); done < <(skill_body_file_list "$src_skill")
  if [[ -d "$dst_skill" ]]; then
    # What the destination holds. Computed even under --dry-run because the
    # comparison is read-only, and before the identical-tree shortcut: a
    # consumer file whose bytes match what the source now ships is still the
    # consumer's, and must not become Anvil's (and later be retired) unasked.
    classify_skill_body "$skill" "$src_skill" "$dst_skill" "$MANIFEST"
    # With no recorded hash an identical tree is the only evidence of an
    # install, so its regular files are adopted; links never are.
    adopt_blockers=${#BODY_COLLIDING_FILES[@]}
    if [[ "$BODY_STATE" == "no-baseline" ]]; then adopt_blockers=${#BODY_COLLIDING_LINKS[@]}; fi
    if [[ ${#BODY_BLOCKING_PATHS[@]} -eq 0 && $adopt_blockers -eq 0 ]] \
      && dirs_identical_body_only "$src_skill" "$dst_skill"; then
      note "skill '$skill' already installed and unchanged (refreshing safely)"
      verdict="recopy (identical to source)"
    else
      if [[ ${#BODY_FOREIGN_FILES[@]} -gt 0 ]]; then
        kept_suffix="; keeps ${#BODY_FOREIGN_FILES[@]} consumer-added file(s)"
      fi
      if [[ "$FORCE" == true && ${#BODY_BLOCKING_PATHS[@]} -eq 0 ]]; then
        warn "overwriting consumer-modified file(s) in .anvil/skills/$skill (--force)"
        verdict="overwrite (--force)$kept_suffix"
        while IFS= read -r f; do
          if [[ -n "$f" ]]; then stale_files+=("$f"); fi
        done < <(stale_skill_body_files)
      elif [[ "$BODY_STATE" == "unmodified" && ${#BODY_COLLIDING_FILES[@]} -eq 0 \
        && ${#BODY_BLOCKING_PATHS[@]} -eq 0 ]]; then
        while IFS= read -r f; do
          if [[ -n "$f" ]]; then stale_files+=("$f"); fi
        done < <(stale_skill_body_files)
        if [[ ${#stale_files[@]} -eq 0 ]] \
          && body_files_match "$src_skill" "$dst_skill" ${BODY_SRC_FILES[@]+"${BODY_SRC_FILES[@]}"}; then
          # What Anvil shipped is already exactly what the source ships; the
          # only difference is what the consumer added.
          note "skill '$skill' already installed and unchanged (refreshing safely$kept_suffix)"
          verdict="recopy (identical to source$kept_suffix)"
        else
          # Consumer hasn't touched a shipped file since the last
          # install/upgrade. The dst differs from source only because source
          # moved forward in a later release. Safe to auto-upgrade.
          note "skill '$skill' is unmodified-since-install (recorded hash matches); auto-upgrading from source$kept_suffix"
          verdict="auto-upgrade (unmodified-since-install$kept_suffix)"
        fi
      else
        prior_version="$(read_recorded_version "$MANIFEST" "$skill")"
        if [[ ${#BODY_BLOCKING_PATHS[@]} -gt 0 ]]; then
          warn "skipped: consumer-modified .anvil/skills/$skill (last installed: ${prior_version:-unknown}, current: v$ANVIL_VERSION; consumer content is in the way of this release's layout)"
          for f in "${BODY_BLOCKING_PATHS[@]}"; do
            note ".anvil/skills/$skill/$f blocks a path this release ships; --force does not remove it -- move it and re-run"
          done
        elif [[ "$BODY_STATE" == "no-baseline" ]]; then
          # Legacy install (manifest pre-dates the hash-tracking change, or the
          # manifest is missing entirely). Fall back to today's conservative
          # behavior: assume consumer-modified and require --force.
          warn "skipped: consumer-modified .anvil/skills/$skill (last installed: ${prior_version:-unknown}, current: v$ANVIL_VERSION; legacy install, no recorded hash; re-run with --force to overwrite — future installs will auto-detect)"
        else
          # A file the previous install shipped was edited or deleted, or the
          # source now ships a path the consumer filled first. Preserve their
          # work, and name the paths --force would take from them.
          warn "skipped: consumer-modified .anvil/skills/$skill (last installed: ${prior_version:-unknown}, current: v$ANVIL_VERSION; re-run with --force to overwrite)"
          for f in ${BODY_COLLIDING_FILES[@]+"${BODY_COLLIDING_FILES[@]}"}; do
            note ".anvil/skills/$skill/$f is a file Anvil did not write at a path this release now ships; --force overwrites it"
          done
        fi
        SKIPPED_OVERRIDES+=("$skill")
        # Importable lib mirror is always installed even when the body
        # is skipped — it's unconditional code, not an override target.
        if [[ -d "$src_skill_lib" ]]; then
          do_action "install $dst_skill_pylib from $src_skill_lib (importable mirror)" \
            replace_tree "$src_skill_lib" "$dst_skill_pylib"
          do_action "install $dst_skill_bodylib from $src_skill_lib (documented invocation path, #743)" \
            replace_tree "$src_skill_lib" "$dst_skill_bodylib"
        fi
        if [[ -f "$src_skill_init" ]]; then
          do_action "install $dst_skill_pyinit from $src_skill_init" \
            copy_file_with_parents "$src_skill_init" "$dst_skill_pyinit"
        fi
        do_action "regenerate Claude registration shim at .claude/skills/anvil-$skill/SKILL.md" \
          write_shim "$skill" "$shim_dir" "$shim_file"
        do_action "regenerate Codex registration shim at .agents/skills/anvil-$skill/SKILL.md" \
          write_codex_shim "$skill" "$codex_shim_dir" "$codex_shim_file"
        continue
      fi
    fi
  fi

  # Copy the skill body (everything except lib/) into the consumer-override
  # location, over the body that is there. Under --dry-run this is a no-op
  # described by the action label.
  do_action "install .anvil/skills/$skill from source (body only, lib mirrored separately) [$verdict]" \
    copy_skill_body_excluding_lib "$src_skill" "$dst_skill" ${stale_files[@]+"${stale_files[@]}"}

  # Copy the skill's Python lib subdir into the importable mirror (always —
  # unconditional code, not a consumer-override target).
  if [[ -d "$src_skill_lib" ]]; then
    do_action "install $dst_skill_pylib from $src_skill_lib (importable mirror)" \
      replace_tree "$src_skill_lib" "$dst_skill_pylib"
    # ALSO copy it to the documented direct-invocation path (issue #743):
    # .anvil/skills/<name>/lib/. The body copy above stripped dst/lib (it
    # excludes lib/ by design — the override hash is body-only), so this
    # recreates it fresh every install, same as the importable mirror.
    do_action "install $dst_skill_bodylib from $src_skill_lib (documented invocation path, #743)" \
      replace_tree "$src_skill_lib" "$dst_skill_bodylib"
  fi

  # Copy the skill's package __init__.py into the importable mirror so
  # `import anvil.skills.<name>` resolves.
  if [[ -f "$src_skill_init" ]]; then
    do_action "install $dst_skill_pyinit from $src_skill_init" \
      copy_file_with_parents "$src_skill_init" "$dst_skill_pyinit"
  fi

  # Always regenerate the thin Claude registration shim.
  do_action "write Claude registration shim at .claude/skills/anvil-$skill/SKILL.md" \
    write_shim "$skill" "$shim_dir" "$shim_file"

  # Always regenerate the thin Codex CLI registration shim (issue #1003) --
  # tracks the Claude shim 1:1 at this call site too.
  do_action "write Codex registration shim at .agents/skills/anvil-$skill/SKILL.md" \
    write_codex_shim "$skill" "$codex_shim_dir" "$codex_shim_file"

  INSTALLED_SKILLS+=("$skill")
  # Record the "as-installed" body hash so the next re-install can distinguish
  # consumer-modified from unmodified. Body-only digest (lib/ excluded) so
  # the importable-mirror churn doesn't flip override status. Under --dry-run
  # no copy happens so we hash the source tree (which is what a real run
  # WOULD install); this keeps the dry-run-honesty contract intact (the
  # manifest is not written in dry-run mode either; see Stage 9 do_action
  # wrapper).
  set_skill_hash "$skill" "$(body_files_hash "$src_skill" ${BODY_SRC_FILES[@]+"${BODY_SRC_FILES[@]}"})"
  # Record which body files this install wrote -- the set the hash is the
  # digest of -- so the next re-install compares and replaces exactly those
  # and leaves a file the consumer added alone (issue #1637).
  set_skill_files "$skill" "$(printf '%s\n' ${BODY_SRC_FILES[@]+"${BODY_SRC_FILES[@]}"})"
  # Record the Anvil version this skill was actually installed under, parallel
  # to the hash. On a later skip run this is what read_recorded_version reads
  # back to report staleness ("last installed: vX") — issue #633.
  set_skill_version "$skill" "$ANVIL_VERSION"
  # Suppress post-action confirmation under --dry-run (issue #81). The
  # INSTALLED_SKILLS array is still populated so the Stage 11 summary can
  # accurately report what a real run WOULD install (relabel branch below).
  [[ "$DRY_RUN" == true ]] || ok "skill '$skill' installed"
done

# ----- Stage 7.5: copy Anvil subagent definitions (issue #377) -------------
# Per-skill-phase subagent registrations (anvil-<skill>-<phase>.md) shipped
# under anvil/agents/ in the source repo. Each file mirrors Loom's
# .claude/agents/loom-<role>.md pattern: thin frontmatter (name, description,
# tools) + a short system-prompt body delegating to the canonical command
# under .anvil/skills/<skill>/commands/<command>.md.
#
# Copy mode: per-file copy from source, scoped to SELECTED_SKILLS. Agents are
# NOT consumer-override targets (the canonical body lives in the source command
# file the agent points at; the agent shim only declares registry metadata).
# The `--force` flag is therefore not needed for the agents/ copy — every
# install refreshes the selected agent set. Skills, by contrast, ARE override
# targets (consumers can patch templates/, rubric.md, etc.), which is why
# Stage 7 carries the override-detection decision matrix.
#
# Filter behavior (issue #662): the agents/ copy IS scoped by --skills=. Agent
# filenames follow anvil-<skill>-<phase>.md, and each <skill> matches a
# directory under anvil/skills/ (the same ALL_SKILLS enumeration Stage 4
# builds). A --skills=paper install therefore installs only the 5 anvil-paper-*.md
# shims, not the full 54-file registry — matching the strict-subset framing of
# the flag itself. (A prior comment here claimed the copy was NOT scoped by
# --skills=, on the rationale that a skill-pinned install might spawn agents for
# non-installed skills. The tractatus canary contradicted that: the fan-out
# was real — the canary invoked `--skills=pub` (the skill was renamed `pub` →
# `paper` under #694; the mechanism and rationale are name-independent) — and
# the agent-picker noise from 49 unusable shims is real friction — not a
# "documentation / dev path.")
#
# Longest-prefix-match hazard: `ip-uspto` and `ip-uspto-provisional` share a
# filename prefix, so a naive substring/glob filter would leak
# anvil-ip-uspto-provisional-*.md into an `ip-uspto`-only install. The resolver
# below strips the `anvil-` prefix and `.md` suffix, then finds the LONGEST
# skill name in ALL_SKILLS that is a `-`-delimited prefix of what remains
# (rest == skill || rest starts with "$skill-"). Exact-equality on the
# `-`-delimited segment — never a substring test. (Stage 4's own comment flags
# this same sibling-prefix hazard for sort ordering.)
#
# Shared/unprefixed agents: any agent file whose name does not resolve to a
# known skill prefix is copied UNCONDITIONALLY (with a note), so a future
# shared/framework agent doesn't silently regress into this same filtering bug.
# No such file exists today (all 54 map to one of the 11 artifact-class skills).
#
# Narrowing prune (issue #685): re-running the installer with a *narrower*
# --skills= set after a wider install DOES now prune previously-installed,
# now-out-of-scope agent files under .claude/agents/. The prune pass (below,
# after the copy loop) removes exactly those `anvil-<skill>-*.md` files that
# resolve (via agent_skill_for) to a known skill NOT in the current
# SELECTED_SKILLS. This is safe to do automatically because every such file is
# an installer-owned artifact: every byte originates from anvil/agents/ in the
# source repo and is recopied verbatim on each install — there is no
# consumer-authored content to lose (unlike consumer git state, cf. #684, which
# stays hint-only). Non-anvil files (e.g. a sibling Loom install's loom-*.md
# shims) and shared/unprefixed anvil agents (agent_skill_for -> "") are never
# touched; the prune is per-file, never a directory blow-away. The pass is a
# no-op on a full/unscoped install (SELECTED_SKILLS == ALL_SKILLS) and honors
# --dry-run.
info "Stage 7.5: copy Anvil subagent definitions (anvil/agents -> .claude/agents)"
SRC_AGENTS="$ANVIL_ROOT/anvil/agents"
DST_AGENTS="$TARGET/.claude/agents"
INSTALLED_AGENTS_COUNT=0

# agent_skill_for (longest-prefix, `-`-delimited agent-filename resolution
# against ALL_SKILLS) is defined with the shared Helpers above.
if [[ -d "$SRC_AGENTS" ]]; then
  # Build the filtered file list up front so the action count is honest under
  # --dry-run (issue #81) — computed from the SELECTED_SKILLS-scoped set, not
  # the full glob.
  AGENTS_TO_INSTALL=()
  while IFS= read -r -d '' agent_file; do
    base="$(basename "$agent_file")"
    skill="$(agent_skill_for "$base")"
    if [[ -z "$skill" ]]; then
      # Shared/unprefixed agent: no known skill owns it. Copy unconditionally
      # so a future shared agent doesn't get filtered out. No such file exists
      # today; the note makes the defensive branch observable if one is added.
      note "agent '$base' maps to no known skill; installing unconditionally (shared/framework agent)"
      AGENTS_TO_INSTALL+=("$agent_file")
    elif skill_selected "$skill"; then
      AGENTS_TO_INSTALL+=("$agent_file")
    fi
  done < <(find "$SRC_AGENTS" -maxdepth 1 -name 'anvil-*.md' -type f -print0 | LC_ALL=C sort -z)

  AGENT_COUNT="${#AGENTS_TO_INSTALL[@]}"
  if [[ "$AGENT_COUNT" -gt 0 ]]; then
    if [[ "$DRY_RUN" == true ]]; then
      # Dry-run: no side effects on disk. Only the planned action line is
      # surfaced so the operator sees what a real run would copy.
      echo "  [dry-run] copy $AGENT_COUNT agent files from $SRC_AGENTS to $DST_AGENTS"
    else
      # Per-file copy (not replace_tree) so we don't blow away any non-anvil
      # agents the consumer has added under .claude/agents/ (e.g., loom-*
      # agents from a sibling Loom install), or anvil agents for skills the
      # consumer selected in a previous (wider) install (see out-of-scope note
      # above). Refuse before creating anything if the directory or any shim
      # slot is a symlink (issue #1560): `cp` writes through a linked file.
      assert_no_symlink_target "$TARGET" "$DST_AGENTS"
      for agent_file in "${AGENTS_TO_INSTALL[@]}"; do
        assert_no_symlink_target "$TARGET" "$DST_AGENTS/${agent_file##*/}"
      done
      mkdir -p "$DST_AGENTS"
      for agent_file in "${AGENTS_TO_INSTALL[@]}"; do
        cp "$agent_file" "$DST_AGENTS/"
        INSTALLED_AGENTS_COUNT=$((INSTALLED_AGENTS_COUNT + 1))
      done
      ok "$INSTALLED_AGENTS_COUNT subagent registration(s) installed at $DST_AGENTS"
    fi
  else
    note "no anvil-*.md files matched the selected skills under $SRC_AGENTS (skipping)"
  fi
else
  note "source agents dir not found: $SRC_AGENTS (skipping; pre-#377 source checkout?)"
fi

# Prune stale agent files (issue #685): remove anything under $DST_AGENTS
# matching anvil-*.md that resolves (via agent_skill_for) to a KNOWN skill NOT
# in SELECTED_SKILLS — leftovers from a prior, wider install. Skip entirely on a
# full/unscoped install (SELECTED_SKILLS == ALL_SKILLS): there is no "unselected
# skill" concept then, so the pass is a no-op in the common case. The guard
# mirrors the Stage 9 drift-detection guard (only matters on a narrower-than-full
# selection). Non-anvil files and shared/unprefixed anvil agents
# (agent_skill_for -> "") are never touched; removal is per-file, never a
# directory blow-away.
if [[ -d "$DST_AGENTS" && ${#SELECTED_SKILLS[@]} -lt ${#ALL_SKILLS[@]} ]]; then
  STALE_AGENTS=()
  while IFS= read -r -d '' existing_file; do
    ebase="$(basename "$existing_file")"
    eskill="$(agent_skill_for "$ebase")"
    if [[ -n "$eskill" ]] && ! skill_selected "$eskill"; then
      STALE_AGENTS+=("$existing_file")
    fi
  done < <(find "$DST_AGENTS" -maxdepth 1 -name 'anvil-*.md' -type f -print0 | LC_ALL=C sort -z)

  if [[ ${#STALE_AGENTS[@]} -gt 0 ]]; then
    if [[ "$DRY_RUN" == true ]]; then
      echo "  [dry-run] would remove ${#STALE_AGENTS[@]} stale agent file(s) for unselected skills"
    else
      # A symlinked shim slot is a linked layout, not a stale copy: refuse
      # before removing anything (issue #1560).
      for stale in "${STALE_AGENTS[@]}"; do
        assert_no_symlink_target "$TARGET" "$stale"
      done
      for stale in "${STALE_AGENTS[@]}"; do
        rm -f "$stale"
      done
      note "removed ${#STALE_AGENTS[@]} stale agent file(s) from a prior wider install (skills not in current selection)"
    fi
  fi
fi

# ----- Stage 7.6: prune skills removed from the registry (issue #716) --------
# The Stage 7.5 agent prune above fires only on a `--skills=` NARROWING
# (SELECTED_SKILLS < ALL_SKILLS). It is a no-op on a full/default install by
# construction — which is exactly the gap this stage closes: when a skill is
# renamed or removed UPSTREAM (e.g. `pub` -> `paper`, dropped from the shipped
# set in #694), a consumer doing a plain `install-anvil.sh <repo>` (no
# --skills=) never narrows from their own flag's perspective, so nothing prunes
# the departed skill's on-disk footprint. The manifest correctly drops the
# skill from `installed_skills`, but the four on-disk path families survive —
# including dispatchable `anvil-<name>-*.md` agent shims pointing at command
# files with no supported skill behind them (the worst part of the split-brain).
#
# The copy preflight plans this list from the prior manifest before any write.
# It includes deselected installed_skills and skipped_overrides with a carried
# install hash. A skipped name alone does not establish ownership of the body.
#
# For each removed name, all five installer-owned path families are removed
# (directory blow-away for the four dir families, glob removal for the agent
# shims — the same agent leg the Stage 7.5 loop uses):
#   * .anvil/skills/<name>/            (consumer-override skill body)
#   * .anvil/anvil/skills/<name>/      (importable Python mirror)
#   * .claude/skills/anvil-<name>/     (Claude registration shim)
#   * .agents/skills/anvil-<name>/     (Codex registration shim, issue #1003)
#   * .claude/agents/anvil-<name>-*.md (per-phase agent shims)
#
# Guards: skip entirely on a fresh install (no prior $MANIFEST — nothing to
# reconcile) or when REMOVED_SKILLS is empty (the common case). Runs by default
# (no opt-in flag), same rationale as #685/#688's flagless auto-prune:
# installer-owned content only, provenance-checked. Honors --dry-run (reports
# the names/count that WOULD be pruned, mutates nothing).
info "Stage 7.6: prune skills removed from the registry since the last install"
if [[ ${#REMOVED_SKILLS[@]} -gt 0 ]]; then
  if [[ "$DRY_RUN" == true ]]; then
    echo "  [dry-run] would prune ${#REMOVED_SKILLS[@]} removed skill(s) not in the current registry: ${REMOVED_SKILLS[*]}"
    for removed in "${REMOVED_SKILLS[@]}"; do
      echo "  [dry-run]   remove .anvil/skills/$removed/, .anvil/anvil/skills/$removed/, .claude/skills/anvil-$removed/, .agents/skills/anvil-$removed/, .claude/agents/anvil-$removed-*.md"
    done
  else
    # Refuse before removing anything if any family path is a symlink
    # (issue #1560): a linked destination must never be deleted through.
    # Stage 4.5 checks selected skills. Guard the removal paths here.
    for removed in "${REMOVED_SKILLS[@]}"; do
      assert_no_symlink_target "$TARGET" "$TARGET/.anvil/skills/$removed"
      assert_no_symlink_target "$TARGET" "$TARGET/.anvil/anvil/skills/$removed"
      assert_no_symlink_target "$TARGET" "$TARGET/.claude/skills/anvil-$removed"
      assert_no_symlink_target "$TARGET" "$TARGET/.agents/skills/anvil-$removed"
    done
    for removed in "${REMOVED_SKILLS[@]}"; do
      # The copy preflight checked this skill against the prior manifest.
      rm -rf "$TARGET/.anvil/skills/$removed"
      rm -rf "$TARGET/.anvil/anvil/skills/$removed"
      rm -rf "$TARGET/.claude/skills/anvil-$removed"
      rm -rf "$TARGET/.agents/skills/anvil-$removed"
    done
    # Agent-shim family — resolve each on-disk anvil-*.md back to its owning
    # skill by LONGEST-PREFIX match, then remove only those whose owner is in
    # REMOVED_SKILLS. Resolving (rather than a bare `anvil-$removed-*.md`
    # glob) closes the sibling-prefix hazard: a removed `ip-uspto` must NOT
    # take out a still-installed `anvil-ip-uspto-provisional-*.md` shim. We
    # match against the UNION of ALL_SKILLS (still-shipped names) and
    # REMOVED_SKILLS, so `ip-uspto-provisional-drafter` resolves to the longer
    # `ip-uspto-provisional` (still shipped) and is spared, while a genuine
    # `ip-uspto-drafter` resolves to the removed `ip-uspto` and is pruned.
    # (`agent_skill_for` alone can't be reused verbatim here: it matches only
    # against ALL_SKILLS, and a removed-upstream skill is by definition absent
    # from ALL_SKILLS.) Resolved first into a list, THEN symlink-checked as a
    # whole, THEN removed (issue #1560), so a refusal never leaves the leg
    # half-done.
    if [[ -d "$DST_AGENTS" ]]; then
      RESOLVE_NAMES=("${ALL_SKILLS[@]}" "${REMOVED_SKILLS[@]}")
      REMOVED_AGENT_FILES=()
      for existing_file in "$DST_AGENTS"/anvil-*.md; do
        [[ -e "$existing_file" ]] || continue
        ebase="$(basename "$existing_file")"
        rest="${ebase#anvil-}"; rest="${rest%.md}"
        owner=""
        for cand in "${RESOLVE_NAMES[@]}"; do
          if [[ "$rest" == "$cand" || "$rest" == "$cand-"* ]]; then
            if [[ ${#cand} -gt ${#owner} ]]; then owner="$cand"; fi
          fi
        done
        # Remove only when the resolved owner is one of the removed skills.
        if [[ -n "$owner" ]]; then
          for removed in "${REMOVED_SKILLS[@]}"; do
            if [[ "$owner" == "$removed" ]]; then REMOVED_AGENT_FILES+=("$existing_file"); break; fi
          done
        fi
      done
      for existing_file in ${REMOVED_AGENT_FILES[@]+"${REMOVED_AGENT_FILES[@]}"}; do
        assert_no_symlink_target "$TARGET" "$existing_file"
      done
      for existing_file in ${REMOVED_AGENT_FILES[@]+"${REMOVED_AGENT_FILES[@]}"}; do
        rm -f "$existing_file"
      done
    fi
    note "pruned ${#REMOVED_SKILLS[@]} skill(s) removed from the registry since the last install: ${REMOVED_SKILLS[*]} (all five path families removed)"
  fi
fi

# ----- Stage 7.8: scaffold starter theme (issue #471) ------------------------
# The framework memo CSS is deliberately minimal by maintainer policy, so a
# fresh consumer's first rendered memo looks unstyled ("did the render
# break?"). Seed a consumer-owned starter theme at <target>/.anvil/themes/
# starter/ — the theme tier is the only consumer-owned path the installer
# never touches on upgrade, so the scaffold survives every re-install
# (including --force), unlike the Stage 5 lib copy which is overwritten
# unconditionally.
#
# Contract:
#   * Gated on `memo` being in SELECTED_SKILLS (the scaffold is memo-side).
#   * Skip-if-exists: if .anvil/themes/starter/ already exists (in any
#     state), the installer leaves it alone — NEVER overwrite anything
#     under .anvil/themes/. Sibling themes are untouched by construction
#     (we only ever write the starter/ subdir, and only when absent).
#   * Scaffolding alone is inert: the theme tier activates only when a
#     project BRIEF declares `theme: starter`. The Stage 11 summary prints
#     the enable step so the operator (or agent) sees the one-liner.
#   * --dry-run reports the would-scaffold action and writes nothing
#     (issue #81 honesty discipline).
info "Stage 7.8: scaffold starter theme (anvil/templates/themes/starter -> .anvil/themes/starter)"
SRC_STARTER_THEME="$ANVIL_ROOT/anvil/templates/themes/starter"
DST_STARTER_THEME="$TARGET/.anvil/themes/starter"
MEMO_SELECTED=false
for s in "${SELECTED_SKILLS[@]}"; do
  if [[ "$s" == "memo" ]]; then MEMO_SELECTED=true; break; fi
done
if [[ "$MEMO_SELECTED" != true ]]; then
  note "memo not in selected skills; skipping starter theme scaffold"
elif [[ ! -d "$SRC_STARTER_THEME" ]]; then
  note "source starter theme not found: $SRC_STARTER_THEME (skipping)"
elif [[ -e "$DST_STARTER_THEME" ]]; then
  note "existing .anvil/themes/starter detected — preserving (the installer never overwrites files under .anvil/themes/)"
else
  do_action "scaffold starter theme at .anvil/themes/starter (consumer-owned; never overwritten on upgrade)" \
    copy_tree "$SRC_STARTER_THEME" "$DST_STARTER_THEME"
  # Suppress post-action confirmation under --dry-run (issue #81).
  [[ "$DRY_RUN" == true ]] || ok "starter theme scaffolded (enable per project with 'theme: starter' in BRIEF.md)"
fi

# ----- Stage 7.9: scaffold starter voice-grounding docs (issue #576) ---------
# Anvil documents the voice-grounding contract (issue #461;
# anvil/lib/snippets/voice_grounding.md) but a consumer adopting it faced a
# blank page — anvil shipped zero starter grounding documents. Stage 7.9 drops
# the two ship-now, de-personalized templates
# (anvil/templates/voice/STYLE_GUIDE.template.md and VOCABULARY.template.md)
# under .anvil/voice/ as .anvil/voice/STYLE_GUIDE.md / .anvil/voice/VOCABULARY.md
# (stripping the `.template` infix). Issue #617 relocated the scaffold
# destination from the CONSUMER ROOT to the `.anvil/voice/` hierarchy so the
# voice docs stop cluttering the repo root (a root-level STYLE_GUIDE.md reads
# as *code* style guidance to a contributor who does not know Anvil) and live
# alongside every other Anvil-owned file (.anvil/themes/, .anvil/skills/,
# .anvil/CLAUDE.md). resolve_voice_docs is fully path-agnostic — its
# consumer-root fallback resolves a declared `.anvil/voice/STYLE_GUIDE.md`
# exactly as it resolved the old root path — so only the installer default and
# the docs change; no library or skill-command edits are required.
#
# Contract (mirrors Stage 7.8; the idempotent skip-if-exists model):
#   * Gated on a voice-consuming skill (`essay` or `memo`) being in
#     SELECTED_SKILLS — the docs are only useful to a skill that grounds in
#     them.
#   * Per-file skip-if-exists checks BOTH the new .anvil/voice/ location AND
#     the pre-#617 root location: if .anvil/voice/STYLE_GUIDE.md (or an old
#     root STYLE_GUIDE.md left by a pre-#617 install) already exists, it is
#     PRESERVED untouched and the stage notes the skip — per file, not
#     all-or-nothing. The dual check keeps an upgrade from scaffolding a
#     confusing duplicate beside a user-edited root doc. A hand-authored
#     STYLE_GUIDE.md does not block VOCABULARY.md from scaffolding.
#   * NEVER overwrites an existing grounding doc (warn-and-skip). The
#     scaffold is inert until a project BRIEF declares the `voice:` block;
#     the stage prints the exact YAML to paste rather than auto-editing a
#     hand-authored BRIEF.
#   * --dry-run reports the would-scaffold action and writes nothing
#     (issue #81 honesty discipline).
#
# Reuses the existing `voice:` grammar (anvil/lib/project_brief/models.py::VoiceDocs /
# resolve_voice_docs) — no new declaration mechanism.
#
# Private voice-grounding protection (issue #577): the personal layer of voice
# grounding (VALUES.md-class stances) is the half a consumer often will NOT want
# committed. Anvil makes private grounding a designed posture — the documented
# convention is the `*.local.md` suffix (default) or a `.voice/` locus
# (alternative). resolve_voice_docs resolves a gitignored declared doc
# identically to a committed one (it never consults git status), so the only
# work is to PROTECT the private path from accidental commit. This stage appends
# those patterns to the consumer's .gitignore idempotently
# (append_to_gitignore_idempotent above) so a private VALUES.local.md never gets
# committed by mistake. VALUES.md's own template/schema is #578, a downstream
# consumer of this already-shipped private path.
info "Stage 7.9: scaffold starter voice-grounding docs (anvil/templates/voice -> .anvil/voice/)"
SRC_VOICE_DIR="$ANVIL_ROOT/anvil/templates/voice"
VOICE_SKILL_SELECTED=false
for s in "${SELECTED_SKILLS[@]}"; do
  if [[ "$s" == "essay" || "$s" == "memo" ]]; then VOICE_SKILL_SELECTED=true; break; fi
done
if [[ "$VOICE_SKILL_SELECTED" != true ]]; then
  note "no voice-consuming skill (essay/memo) selected; skipping voice-grounding scaffold"
elif [[ ! -d "$SRC_VOICE_DIR" ]]; then
  note "source voice templates dir not found: $SRC_VOICE_DIR (skipping)"
else
  # Map each shipped template to its de-infixed destination filename.
  # VALUES is PRIVATE BY DEFAULT (issue #578): it scaffolds to a
  # VALUES.local.md (NOT a committed VALUES.md) so the `*.local.md` gitignore
  # line appended below keeps the first-person stances/anti-stances/standing
  # out of commits. resolve_voice_docs resolves a gitignored declared doc
  # identically to a committed one — privacy is where the file lives in git,
  # not how anvil reads it.
  # The vocab.words.txt:VOCABULARY.words.txt pair (issue #602) seeds the
  # sibling word list that anvil/lib/vocab_reminder.py::resolve_word_list()
  # picks up automatically: it resolves a `<stem>.words.txt` next to the
  # declared voice.vocabulary doc (VOCABULARY.words.txt beside VOCABULARY.md),
  # falling back to the shipped package default only when no sibling exists.
  # Scaffolding it here means the consumer owns and grows the list with zero
  # BRIEF changes. Unlike VALUES.local.md this is COMMITTED by design — a word
  # list carries no first-person stances, so it matches VOCABULARY.md's
  # committed posture and needs no gitignore pattern below. The source ships
  # without a `.template.` infix (it is a real starter list, not a fill-in
  # scaffold), so the pair is `vocab.words.txt:VOCABULARY.words.txt`.
  for voice_pair in "STYLE_GUIDE.template.md:STYLE_GUIDE.md" "VOCABULARY.template.md:VOCABULARY.md" "VALUES.template.md:VALUES.local.md" "vocab.words.txt:VOCABULARY.words.txt"; do
    voice_src_name="${voice_pair%%:*}"
    voice_dst_name="${voice_pair##*:}"
    voice_src="$SRC_VOICE_DIR/$voice_src_name"
    # Canonical post-#617 destination lives under .anvil/voice/. The relative
    # form (voice_dst_rel) is what the operator sees in action lines / skip
    # notes / the pasteable BRIEF snippet, so it matches what they declare.
    voice_dst_rel=".anvil/voice/$voice_dst_name"
    voice_dst="$TARGET/$voice_dst_rel"
    # Pre-#617 installs scaffolded to the consumer root. A root-level doc there
    # may be user-edited — the migration guard preserves it and suppresses the
    # new-location scaffold so an upgrade never drops a confusing duplicate.
    voice_dst_old="$TARGET/$voice_dst_name"
    if [[ ! -f "$voice_src" ]]; then
      note "source voice template not found: $voice_src (skipping)"
    elif [[ -e "$voice_dst" ]]; then
      note "existing $voice_dst_rel detected — preserving (the installer never overwrites a grounding doc)"
    elif [[ -e "$voice_dst_old" ]]; then
      note "existing root-level $voice_dst_name detected (pre-#617 install) — preserving at root, not re-scaffolding to $voice_dst_rel"
    else
      do_action "scaffold voice-grounding doc at $voice_dst_rel (consumer-owned; tune the <!-- replace me --> placeholders)" \
        copy_file_with_parents "$voice_src" "$voice_dst"
      [[ "$DRY_RUN" == true ]] || ok "$voice_dst_rel scaffolded"
    fi
  done

  # Protect the private voice-grounding paths (issue #577). The documented
  # convention is `*.local.md` (default) and a `.voice/` locus (alternative);
  # we gitignore BOTH patterns so a consumer adopting EITHER is covered, and a
  # private VALUES.local.md (or .voice/VALUES.md) is never committed by
  # accident. Idempotent (re-install never duplicates) and never rewrites
  # unrelated lines (append_to_gitignore_idempotent). This is a DISTINCT
  # do_action from the file copy so --dry-run output and skip-notes read
  # clearly. The append covers both new and pre-existing .gitignore files.
  VOICE_GITIGNORE="$TARGET/.gitignore"
  for voice_pattern in "*.local.md" "/.voice/"; do
    # Determine whether the pattern is already covered, so the note reads
    # honestly under both --dry-run and a real re-run.
    voice_pat_covered=false
    if [[ -f "$VOICE_GITIGNORE" ]]; then
      while IFS= read -r voice_raw || [[ -n "$voice_raw" ]]; do
        voice_line="${voice_raw#"${voice_raw%%[![:space:]]*}"}"
        voice_line="${voice_line%"${voice_line##*[![:space:]]}"}"
        [[ -z "$voice_line" || "$voice_line" == \#* ]] && continue
        if [[ "$voice_line" == "$voice_pattern" ]]; then voice_pat_covered=true; break; fi
      done < "$VOICE_GITIGNORE"
    fi
    if [[ "$voice_pat_covered" == true ]]; then
      note ".gitignore already ignores '$voice_pattern' (private voice grounding) — skipping append"
    else
      do_action "append '$voice_pattern' to .gitignore (protect private voice-grounding docs from commit)" \
        append_to_gitignore_idempotent "$VOICE_GITIGNORE" "$voice_pattern"
      [[ "$DRY_RUN" == true ]] || ok "'$voice_pattern' added to .gitignore (private voice grounding stays local)"
    fi
  done
fi

# ----- Stage 7.10: gitignore regenerable vision render intermediates (#738) --
#
# The four vision critics (paper, report, deck, slides) render per-page/per-slide
# PNGs INTO their committed critic sibling dir: `<thread>.{N}.vision/pages/`
# (paper, report) or `<thread>.{N}.vision/slides/` (deck, slides). Unlike every
# other critic sibling (`.review`, `.audit`) which carries only ~8 KB of
# markdown/JSON, the vision sibling co-locates megabytes of PNGs (the geode-fem
# repro: 6.5 MB of `pages/*.png` alongside an 8 KB manifest). Those PNGs are pure
# render output of `render_pdf_to_pngs(pdf, out_dir, dpi)` from a PDF that is
# itself regenerable from source — nothing in them is canonical (the canonical
# committed critic output is the three top-level JSONs). A consumer who `git
# add`s the whole `*.vision/` dir during a hygiene pass pulls in the bloat.
#
# Seed a root-`.gitignore` rule so the regenerable PNG subdirs are never
# committed by accident. Two globs cover all four critics and BOTH sibling
# layouts: `**/*.vision/pages/` (paper/report, flat) and `**/*.vision/slides/`
# (deck/slides, nested `<thread>/<thread>.{N}.vision/slides/`) — the leading
# `**` matches wherever the consumer runs the skill (e.g. `papers/…`), so this
# is the consumer ROOT `.gitignore`, NOT the `.anvil/.gitignore` (Stage 8.6),
# because the PNGs live outside `.anvil/`. This is the exact rule geode-fem PR
# #666 worked around locally.
#
# Same mechanism as the Stage 7.9 voice append (append_to_gitignore_idempotent):
# idempotent (re-install never duplicates), never rewrites unrelated lines, and
# a DISTINCT do_action so --dry-run output and re-run skip-notes read honestly.
# Gated on at least one vision-capable skill being selected, mirroring how Stage
# 7.9 gates the voice append on essay/memo. Zero change to the render path, the
# VLM read path, the staged-sidecar atomicity contract, or the stale-PNG
# re-render cache (the PNGs stay co-located — gitignore only affects `git add`).
info "Stage 7.10: gitignore regenerable vision render intermediates (issue #738)"
VISION_SKILL_SELECTED=false
for s in "${SELECTED_SKILLS[@]}"; do
  if [[ "$s" == "paper" || "$s" == "report" || "$s" == "deck" || "$s" == "slides" ]]; then
    VISION_SKILL_SELECTED=true; break
  fi
done
if [[ "$VISION_SKILL_SELECTED" != true ]]; then
  note "no vision-capable skill (paper/report/deck/slides) selected; skipping vision-PNG gitignore"
else
  VISION_GITIGNORE="$TARGET/.gitignore"
  for vision_pattern in "**/*.vision/pages/" "**/*.vision/slides/"; do
    # Determine whether the pattern is already covered, so the note reads
    # honestly under both --dry-run and a real re-run.
    vision_pat_covered=false
    if [[ -f "$VISION_GITIGNORE" ]]; then
      while IFS= read -r vision_raw || [[ -n "$vision_raw" ]]; do
        vision_line="${vision_raw#"${vision_raw%%[![:space:]]*}"}"
        vision_line="${vision_line%"${vision_line##*[![:space:]]}"}"
        [[ -z "$vision_line" || "$vision_line" == \#* ]] && continue
        if [[ "$vision_line" == "$vision_pattern" ]]; then vision_pat_covered=true; break; fi
      done < "$VISION_GITIGNORE"
    fi
    if [[ "$vision_pat_covered" == true ]]; then
      note ".gitignore already ignores '$vision_pattern' (regenerable vision render intermediates) — skipping append"
    else
      do_action "append '$vision_pattern' to .gitignore (keep regenerable vision PNGs out of commits)" \
        append_to_gitignore_idempotent "$VISION_GITIGNORE" "$vision_pattern" \
          "# Anvil regenerable vision render intermediates (issue #738) — not committed."
      [[ "$DRY_RUN" == true ]] || ok "'$vision_pattern' added to .gitignore (regenerable vision render intermediates stay uncommitted)"
    fi
  done
fi

# ----- Stage 8: CLAUDE.md + AGENTS.md additive merge -------------------------
# Both files get the identical marker-bounded merge mechanics (create /
# replace-in-place / append) via the shared merge_marker_block() helper --
# only the target path and the per-runtime block content differ. See the
# "CLAUDE.md / AGENTS.md marker + adapter constants" comment above for why
# ANVIL_POINTER is shared and ANVIL_ADAPTER_CLAUDE / ANVIL_ADAPTER_CODEX are
# not (issue #1004).
info "Stage 8: CLAUDE.md + AGENTS.md additive merge"
CLAUDE_MD="$TARGET/CLAUDE.md"
AGENTS_MD="$TARGET/AGENTS.md"
NEW_BLOCK_CLAUDE="$ANVIL_MARK_BEGIN
$ANVIL_POINTER
$ANVIL_ADAPTER_CLAUDE
$ANVIL_MARK_END"
NEW_BLOCK_AGENTS="$ANVIL_MARK_BEGIN
$ANVIL_POINTER
$ANVIL_ADAPTER_CODEX
$ANVIL_MARK_END"

# merge_marker_block / report_marker_merge_dry_run (the additive marker-block
# merge and its --dry-run report) are defined with the shared Helpers above:
# --link reuses them for the version-free linked block.

if [[ "$DRY_RUN" == true ]]; then
  report_marker_merge_dry_run "$CLAUDE_MD" "CLAUDE.md"
  report_marker_merge_dry_run "$AGENTS_MD" "AGENTS.md"
else
  merge_marker_block "$CLAUDE_MD" "$NEW_BLOCK_CLAUDE"
  ok "CLAUDE.md updated"
  merge_marker_block "$AGENTS_MD" "$NEW_BLOCK_AGENTS"
  ok "AGENTS.md updated"
fi

# Write the full Anvil guide to <target>/.anvil/CLAUDE.md (with version + date
# substituted). The source CLAUDE.md already carries the canonical version line;
# write_guide just adds an install-date metadata header on top.
ANVIL_GUIDE_DST="$TARGET/.anvil/CLAUDE.md"
do_action "write Anvil guide to .anvil/CLAUDE.md" \
  write_guide "$TARGET" "$ANVIL_VERSION" "$INSTALL_DATE" "$ANVIL_ROOT/CLAUDE.md" "$ANVIL_GUIDE_DST"

# ----- Stage 8.5: write consumer-side pyproject.toml -----------------------
# Issue #230 — generate <target>/.anvil/pyproject.toml so the install is
# uv-runnable from the consumer root without the anvil source repo present.
# This is unconditional: the file is rewritten on every install so it
# tracks any base-dep churn in the source pyproject.toml (consumers should
# not hand-edit it — the installer overwrites in-place).
info "Stage 8.5: write consumer-side pyproject.toml"
CONSUMER_PYPROJECT="$TARGET/.anvil/pyproject.toml"
do_action "write $CONSUMER_PYPROJECT (declares core dependencies; anvil/ package)" \
  write_consumer_pyproject "$CONSUMER_PYPROJECT" "$ANVIL_VERSION"

# ----- Stage 8.6: write .anvil/.gitignore (issue #674) ----------------------
# The installer owns a Python mirror under .anvil/anvil/ and (absent --no-sync)
# a venv at .anvil/.venv/. Any consumer command that runs `uv run --project
# .anvil ...` (every critic importing anvil.lib.*) leaves `__pycache__/*.pyc`
# bytecode caches under .anvil/anvil/**, dirtying `git status` in every
# worktree, every time. Ship a self-contained .anvil/.gitignore so those
# runtime artifacts are suppressed.
#
# Contract:
#   * Self-contained under .anvil/ — NOT an append to the consumer's root
#     .gitignore. The patterns cover the installer's own .anvil/ Python
#     footprint (bytecode caches + the venv), which has nothing to do with the
#     consumer's project layout; they are closer in spirit to Stage 8.5's
#     .anvil/pyproject.toml than to the voice-grounding root-.gitignore append.
#     Relative patterns inside a tracked nested .gitignore resolve against its
#     own directory, so `__pycache__/` and `.venv/` here suppress
#     .anvil/anvil/**/__pycache__/*.pyc and .anvil/.venv/* without touching the
#     consumer's root .gitignore at all.
#   * Unconditional — fires on every install regardless of --skills= selection
#     (unlike the skill-gated Stage 7.9 voice patterns), since every install
#     creates the .anvil/anvil/ mirror and (absent --no-sync) the .anvil/.venv/.
#   * Skip-if-exists — matching the Stage 7.8 starter-theme convention: an
#     installer-owned generated file is written once and left alone if the
#     consumer has since hand-edited it. The file is never rewritten.
#   * Append-only reconciliation on the skip path (issue #877) — never-clobber
#     also means a *corrected* template never reaches an existing install, so a
#     pattern added to the template after that install shipped would be missing
#     forever. ANVIL_GITIGNORE_UPGRADE_PATTERNS lists exactly those
#     later-added patterns; each is appended iff no existing line already covers
#     it, via append_to_gitignore_idempotent(). Nothing is rewritten or
#     reordered, so hand-edits survive verbatim and a consumer who already added
#     the pattern themselves gets no duplicate line.
#   * --dry-run reports the would-write / would-append action and writes
#     nothing (issue #81).
#
# Stage 8.6b (issue #684) then detects the upgrade-path gap this write cannot
# close on its own: .gitignore has no effect on paths git ALREADY tracks. A
# pre-0.8.0 install (before #674/#683 shipped .anvil/.gitignore) may have
# committed .anvil/anvil/**/__pycache__/*.pyc or .anvil/.venv/* — those keep
# showing as "modified" in git status on every critic run regardless of the
# ignore file written above. Detect + hint by default (consumer git state is
# consumer-owned; anvil has never made a git commit on the consumer's behalf
# and this fix does not start). --fix-tracked performs the `git rm --cached`
# (index-only; never commits, never touches the working-tree files).
info "Stage 8.6: write .anvil/.gitignore (suppress __pycache__ + .venv + egg-info runtime artifacts)"
ANVIL_GITIGNORE="$TARGET/.anvil/.gitignore"

# write_anvil_gitignore (the template below) is defined with the shared
# Helpers above: --link writes or appends to the same file.

# Patterns added to the template after the initial #674/#683 release.
# Because the write is skip-if-exists, an install predating a given addition
# would otherwise never receive it — so each entry here is reconciled onto an
# existing file by append-if-missing (see the Contract note above). Only
# later-added patterns belong here; the original three shipped with the file.
ANVIL_GITIGNORE_UPGRADE_PATTERNS=(
  '*.egg-info/'          # issue #877 — `uv sync --project .anvil` editable install
  '.install-local.json'  # issue #894 — machine-local install sidecar (C6)
)

# Echo (one per line) the entries of ANVIL_GITIGNORE_UPGRADE_PATTERNS that the
# given .gitignore does NOT already cover. Line-scanning mirrors
# append_to_gitignore_idempotent()'s own coverage test (trimmed, comments and
# blanks skipped, exact match via gitignore_covers) so the "would append" report
# under --dry-run can never disagree with what a real run actually appends.
anvil_gitignore_missing_patterns() {
  local file="$1" pat raw line found
  for pat in "${ANVIL_GITIGNORE_UPGRADE_PATTERNS[@]}"; do
    found=false
    while IFS= read -r raw || [[ -n "$raw" ]]; do
      line="${raw#"${raw%%[![:space:]]*}"}"   # ltrim
      line="${line%"${line##*[![:space:]]}"}"  # rtrim
      [[ -z "$line" || "$line" == \#* ]] && continue
      if gitignore_covers "$line" "$pat"; then
        found=true
        break
      fi
    done < "$file"
    [[ "$found" == false ]] && printf '%s\n' "$pat"
  done
  return 0
}

if [[ -e "$ANVIL_GITIGNORE" ]]; then
  note "existing .anvil/.gitignore detected — preserving (the installer writes it once, never clobbers a hand-edit)"
  MISSING_ANVIL_IGNORES=()
  while IFS= read -r missing_pattern; do
    [[ -n "$missing_pattern" ]] && MISSING_ANVIL_IGNORES+=("$missing_pattern")
  done < <(anvil_gitignore_missing_patterns "$ANVIL_GITIGNORE")
  for missing_pattern in ${MISSING_ANVIL_IGNORES[@]+"${MISSING_ANVIL_IGNORES[@]}"}; do
    do_action "append $missing_pattern to existing .anvil/.gitignore (pattern added to the template after this install)" \
      append_to_gitignore_idempotent "$ANVIL_GITIGNORE" "$missing_pattern"
    [[ "$DRY_RUN" == true ]] || \
      ok "appended $missing_pattern to .anvil/.gitignore (append-only — existing lines untouched)"
  done
else
  do_action "write .anvil/.gitignore (ignore __pycache__/, .venv/ and *.egg-info/ runtime artifacts)" \
    write_anvil_gitignore "$ANVIL_GITIGNORE"
  [[ "$DRY_RUN" == true ]] || ok ".anvil/.gitignore written (runtime bytecode, venv and egg-info stay out of git status)"
fi

# ----- Stage 8.6b: detect + hint on already-tracked ignored files (#684) -----
# Detection is derived from the just-written .anvil/.gitignore's OWN content:
# we list every path git already tracks under .anvil/, then ask git itself
# (via `git check-ignore --stdin`) which of those the current ignore rules
# would suppress. This deliberately avoids a second hard-coded pattern list
# that could drift from write_anvil_gitignore above — the file on disk is the
# single source of truth, so if a future issue adds a pattern (e.g.
# *.egg-info/), detection tracks it for free. `--no-index` avoids requiring a
# clean index state to run the check.
#
# Forge-optional (see the `.git` note around Stage 1): if the target has no
# .git or `git` is not on PATH, this pass is SKIPPED entirely (not
# attempted-and-caught) so a non-git install never surfaces a git error.
if is_git_worktree; then
  TRACKED_IGNORED=()
  while IFS= read -r tracked_path; do
    [[ -n "$tracked_path" ]] && TRACKED_IGNORED+=("$tracked_path")
  done < <(git -C "$TARGET" ls-files -- .anvil 2>/dev/null \
             | git -C "$TARGET" check-ignore --stdin --no-index 2>/dev/null || true)

  if [[ ${#TRACKED_IGNORED[@]} -gt 0 ]]; then
    if [[ "$FIX_TRACKED" == true ]]; then
      if [[ "$DRY_RUN" == true ]]; then
        echo "  [dry-run] git rm -r --cached -- ${#TRACKED_IGNORED[@]} tracked file(s) under .anvil/ (index only, no commit)"
      else
        git -C "$TARGET" rm -r --cached --quiet -- "${TRACKED_IGNORED[@]}"
        ok "untracked ${#TRACKED_IGNORED[@]} already-committed .anvil/ runtime artifact(s) (index only — review \`git status\` and commit yourself; anvil never commits on your behalf)"
      fi
    else
      warn "${#TRACKED_IGNORED[@]} tracked file(s) under .anvil/ match the new .gitignore patterns (a pre-0.8.0 install committed them before #674/#683 shipped .anvil/.gitignore)"
      note "these keep showing as modified in git status on every critic run until untracked. Fix:"
      hint_list="${TRACKED_IGNORED[*]:0:5}"
      [[ ${#TRACKED_IGNORED[@]} -gt 5 ]] && hint_list="$hint_list ... (${#TRACKED_IGNORED[@]} total)"
      note "    git rm -r --cached -- $hint_list"
      note "    git commit -m 'chore: untrack .anvil runtime artifacts'"
      note "or re-run install-anvil.sh with --fix-tracked to perform the git rm --cached automatically (the commit is still left to you)."
    fi
  fi
fi

# ----- Stage 8.7: install .anvil/scripts/resync-installed.sh (issue #894) ---
# Ships the consumer-side resync script (C7) that closes the "a fix merged to
# Anvil's main does not reach an already-installed consumer" gap. It is
# framework-owned (not a consumer-override target — mirrors the
# unconditional Stage 8.5 pyproject.toml write, not the skip-if-exists
# skill-body contract), so it is always refreshed to the source's current
# copy, unlike a skill body.
info "Stage 8.7: write .anvil/scripts/resync-installed.sh"
RESYNC_SCRIPT_SRC="$ANVIL_ROOT/scripts/resync-installed.sh"
RESYNC_SCRIPT_DST="$TARGET/.anvil/scripts/resync-installed.sh"

install_resync_script() {
  local src="$1" dst="$2"
  assert_no_symlink_target "$TARGET" "$dst"
  mkdir -p "$(dirname "$dst")"
  cp "$src" "$dst"
  chmod 0755 "$dst"
}

if [[ -f "$RESYNC_SCRIPT_SRC" ]]; then
  do_action "write .anvil/scripts/resync-installed.sh (consumer-side resync, #894)" \
    install_resync_script "$RESYNC_SCRIPT_SRC" "$RESYNC_SCRIPT_DST"
else
  # Defensive only — scripts/resync-installed.sh ships in the same source
  # tree as this installer; absence would mean a corrupted/partial checkout.
  warn "source checkout missing scripts/resync-installed.sh -- skipping .anvil/scripts/resync-installed.sh"
fi

# ----- Stage 9: install manifest --------------------------------------------
info "Stage 9: write install manifest"
# MANIFEST is defined earlier (above Stage 5) because Stage 7 also reads it
# for the recorded-hash lookup.

# Build JSON arrays for installed skills and skipped overrides.
json_array_from_list() {
  local first=true
  printf '['
  for item in "$@"; do
    if $first; then first=false; else printf ', '; fi
    printf '"%s"' "$item"
  done
  printf ']'
}

# Build the `skill_hashes` JSON object from the parallel-array hash table.
# Order matches the order skills were processed in Stage 7. Empty hash table
# emits `{}`.
#
# Preservation rule (issue #152): the hash table at this point contains only
# the entries set by Stage 7 — newly-installed skills. Skills that were
# skipped (consumer-modified) need their PREVIOUSLY-RECORDED hash carried
# forward into the new manifest, or the next re-install would see "no
# recorded hash" and fall back to the legacy-install warning indefinitely.
# That carry-forward happens here so the merge is reflected in the final
# JSON.
for skipped in ${SKIPPED_OVERRIDES[@]+"${SKIPPED_OVERRIDES[@]}"}; do
  prior="$(read_recorded_hash "$MANIFEST" "$skipped")"
  if [[ -n "$prior" ]]; then
    set_skill_hash "$skipped" "$prior"
  fi
  # Carry forward the prior install version too (issue #633). A skipped skill
  # was NOT re-installed this run, so its version must stay pinned to the run
  # that last actually installed it — otherwise the next upgrade loses the
  # staleness baseline and reports "last installed: unknown".
  prior_ver="$(read_recorded_version "$MANIFEST" "$skipped")"
  if [[ -n "$prior_ver" ]]; then
    set_skill_version "$skipped" "$prior_ver"
  fi
  # The recorded file list travels with the hash (issue #1637): it is what
  # tells a consumer file from a shipped one on the next install, and a
  # skipped skill keeps the body -- and so the list -- of the install before.
  prior_files="$(read_recorded_file_list "$MANIFEST" "$skipped")"
  if [[ -n "$prior_files" ]]; then
    set_skill_files "$skipped" "$prior_files"
  fi
done

json_object_from_skill_hashes() {
  local first=true i
  printf '{'
  for ((i = 0; i < ${#SKILL_HASH_KEYS[@]}; i++)); do
    if $first; then first=false; else printf ', '; fi
    printf '"%s": "%s"' "${SKILL_HASH_KEYS[$i]}" "${SKILL_HASH_VALUES[$i]}"
  done
  printf '}'
}

# Build the `skill_versions` JSON object from the parallel-array version table.
# Mirrors json_object_from_skill_hashes; empty table emits `{}`. Issue #633.
json_object_from_skill_versions() {
  local first=true i
  printf '{'
  for ((i = 0; i < ${#SKILL_VERSION_KEYS[@]}; i++)); do
    if $first; then first=false; else printf ', '; fi
    printf '"%s": "%s"' "${SKILL_VERSION_KEYS[$i]}" "${SKILL_VERSION_VALUES[$i]}"
  done
  printf '}'
}

# Build the `skill_files` JSON object from the parallel-array file table: one
# skill per line, each a JSON array of the body files its last install wrote.
# Empty table emits `{}`. Issue #633's shape, #1637's field.
json_object_from_skill_files() {
  local first=true second i p
  printf '{'
  for ((i = 0; i < ${#SKILL_FILES_KEYS[@]}; i++)); do
    if $first; then first=false; else printf ','; fi
    printf '\n    "%s": [' "${SKILL_FILES_KEYS[$i]}"
    second=true
    while IFS= read -r p; do
      [[ -n "$p" ]] || continue
      # JSON string escapes, so the manifest stays parseable whatever a path
      # holds. No shipped path needs them; see read_recorded_file_list.
      p="${p//\\/\\\\}"
      p="${p//\"/\\\"}"
      if $second; then second=false; else printf ', '; fi
      printf '"%s"' "$p"
    done <<< "${SKILL_FILES_VALUES[$i]}"
    printf ']'
  done
  printf '\n  }'
}

INSTALLED_JSON="$(json_array_from_list ${INSTALLED_SKILLS[@]+"${INSTALLED_SKILLS[@]}"})"
SKIPPED_JSON="$(json_array_from_list ${SKIPPED_OVERRIDES[@]+"${SKIPPED_OVERRIDES[@]}"})"
HASHES_JSON="$(json_object_from_skill_hashes)"
VERSIONS_JSON="$(json_object_from_skill_versions)"
FILES_JSON="$(json_object_from_skill_files)"

do_action "write $MANIFEST" \
  write_manifest "$TARGET" "$MANIFEST" "$ANVIL_VERSION" "$ANVIL_COMMIT" \
                 "$INSTALLED_JSON" "$SKIPPED_JSON" "$HASHES_JSON" "$VERSIONS_JSON" "2" "$LIB_HASH" \
                 "$FILES_JSON"

# Machine-local sidecar (issue #894 — C6): anvil_source / install_date never
# land in the tracked manifest above. Written unconditionally alongside it
# (not skip-if-exists) so a re-install always re-stamps the current
# machine's source path + date, same posture as the manifest itself.
do_action "write $INSTALL_LOCAL_SIDECAR" \
  write_install_local_sidecar "$TARGET" "$INSTALL_LOCAL_SIDECAR" "$ANVIL_ROOT" "$INSTALL_DATE"

# ----- Stage 10: renderer dependency check ----------------------------------
# Report which renderer binaries are present so a fresh install does not claim
# unqualified success while a core renderer (esp. mmdc) is absent. Scope: this
# is the dependency-CHECK addition owned by #65; the path-injection/dry-run
# items are #21's surface and are untouched here.
info "Stage 10: renderer dependency check"
DEPS_MISSING=0
check_renderer_deps || DEPS_MISSING=$?

# ----- Stage 10.5: uv sync (issue #230) -------------------------------------
# Pull the framework's runtime Python deps into a venv rooted at
# <target>/.anvil/. The pyproject.toml written in Stage 8.5 declares
# the core dependencies; `uv sync --project .anvil` materializes
# them so `uv run --project .anvil python -c "from anvil.lib.render_gate
# import gate"` works from the consumer root with no follow-up `uv add`.
#
# Skipped under:
#   * --no-sync — offline installs, hosts without uv, or callers that
#     manage their own venv lifecycle.
#   * --dry-run — by definition no writes; the planned command is printed
#     instead so the operator sees what a real run would do.
# If uv is absent the stage falls back to printing the install hint
# rather than aborting (the install itself succeeded; the sync is a
# convenience, not a requirement).
info "Stage 10.5: uv sync (consumer venv)"
if [[ "$NO_SYNC" == true ]]; then
  note "skipping uv sync (--no-sync requested)"
  note "to materialize the consumer venv later:  uv sync --project $TARGET/.anvil"
elif [[ "$DRY_RUN" == true ]]; then
  echo "  [dry-run] uv sync --project $TARGET/.anvil"
elif ! command -v uv >/dev/null 2>&1; then
  warn "uv not on PATH — install uv (https://docs.astral.sh/uv/) and run 'uv sync --project .anvil' from the consumer root."
else
  info "running uv sync --project $TARGET/.anvil"
  if uv sync --project "$TARGET/.anvil"; then
    ok "consumer venv synced ($TARGET/.anvil/.venv)"
  else
    warn "uv sync exited non-zero — consumer venv may be incomplete. Run 'uv sync --project .anvil' from the consumer root to retry."
  fi
fi

# ----- Stage 11: summary ----------------------------------------------------
# Issue #1320: the skip-on-consumer-modified behavior is correct and stays, but
# the summary used to list skipped skill NAMES ONLY and then close with a bare
# "ok: Anvil vX installed" — so a run that delivered none of the new skill
# bodies read, to a human, exactly like a run that delivered all of them. The
# per-file `last installed: vX, current: vY` warning (#633) carries the real
# data but scrolls past mid-run; the summary is what an operator actually reads.
#
# Both read sites below now fold in the per-skill `skill_versions` table
# (populated in Stage 7 for installed skills, carried forward in Stage 9 for
# skipped ones) so the summary can never claim uniform currency it did not
# deliver.

# Render the skipped-override list with per-skill version context, e.g.
#   memo (frozen at 0.10.1), deck (frozen at an unknown version)
# A skill with no recorded version (pre-#633 manifest) degrades to the
# "unknown version" wording rather than being dropped or given a made-up
# number. Emits "" for an empty skip list so callers can fall back to "(none)".
format_skipped_with_versions() {
  local out="" skill ver
  for skill in ${SKIPPED_OVERRIDES[@]+"${SKIPPED_OVERRIDES[@]}"}; do
    ver="$(get_skill_version "$skill")"
    [[ -n "$out" ]] && out+=", "
    if [[ -n "$ver" ]]; then
      out+="$skill (frozen at $ver)"
    else
      out+="$skill (frozen at an unknown version)"
    fi
  done
  printf '%s' "$out"
}

# The plain-language caveat block. Printed only when at least one skill was
# skipped. `$1` is `dry` under --dry-run (nothing was written, so the wording
# shifts to the conditional) and `real` otherwise.
print_frozen_skill_caveat() {
  local mode="$1" skill ver total skipped_n headline
  skipped_n=${#SKIPPED_OVERRIDES[@]}
  total=$((${#INSTALLED_SKILLS[@]} + skipped_n))
  if [[ "$mode" == "dry" ]]; then
    headline="the installed skill tree would NOT be uniformly at v$ANVIL_VERSION: $skipped_n of $total skill(s) would stay pinned to an older version"
  else
    headline="the installed skill tree is NOT uniformly at v$ANVIL_VERSION: $skipped_n of $total skill(s) are pinned to an older version"
  fi
  warn "$headline"
  for skill in ${SKIPPED_OVERRIDES[@]+"${SKIPPED_OVERRIDES[@]}"}; do
    ver="$(get_skill_version "$skill")"
    printf '         %-24s frozen at %s (installer run: v%s)\n' \
      "$skill" "${ver:-unknown version}" "$ANVIL_VERSION"
  done
  echo "         Those skills' bodies are whatever was last installed into"
  echo "         $TARGET/.anvil/skills/ — only the importable anvil.lib mirror and the"
  echo "         registration shims are refreshed for them. The recorded"
  echo "         anvil_version in .anvil/install-metadata.json is the INSTALLER-RUN"
  echo "         version; per-skill content versions live in its skill_versions block."
  echo "         To bring them to v$ANVIL_VERSION (OVERWRITES your local edits to those skills):"
  echo "             $ANVIL_ROOT/scripts/install-anvil.sh --force $TARGET"
  echo "         To see what would change first:"
  echo "             diff -ru $ANVIL_ROOT/anvil/skills/<name> $TARGET/.anvil/skills/<name>"
}

info "Stage 11: summary"
echo ""
SKIPPED_WITH_VERSIONS="$(format_skipped_with_versions)"
if [[ "$DRY_RUN" == true ]]; then
  # Under --dry-run, relabel the summary so the operator sees WHAT a real run
  # would install (load-bearing info — the point of --dry-run) without the
  # lying "installed skills:" framing (issue #81).
  echo "  would install:       ${INSTALLED_SKILLS[*]:-(none -- all were consumer-modified)}"
  echo "  would skip:          ${SKIPPED_WITH_VERSIONS:-(none)}"
  echo "  would skip lib:      $([[ "$SKIPPED_LIB" == true ]] && echo "override assets preserved (framework code upgrades)" || echo "(none)")"
  echo "  would target:        $TARGET/.anvil"
else
  echo "  installed skills:    ${INSTALLED_SKILLS[*]:-(none -- all were consumer-modified)}"
  echo "  skipped overrides:   ${SKIPPED_WITH_VERSIONS:-(none)}"
  echo "  skipped lib:         $([[ "$SKIPPED_LIB" == true ]] && echo "override assets preserved (framework code upgrades)" || echo "(none)")"
  echo "  target:              $TARGET/.anvil"
fi
echo "  renderer deps:       $([[ "$DEPS_MISSING" -eq 0 ]] && echo "all present" || echo "$DEPS_MISSING missing -- re-run with --check-deps for detail")"
echo ""

# ----- Drift-detection note (issue #239) ------------------------------------
# When SELECTED_SKILLS is a strict subset of ALL_SKILLS the installer has just
# been steered toward installing fewer than the available source-side skills.
# Surface the gap so the operator can tell apart "I deliberately pinned a
# subset" from "I'm copy-pasting an old --skills= from my docs and missing
# upstream additions." The signal is computed against the active selection
# (SELECTED_SKILLS) vs the source enumeration (ALL_SKILLS), NOT against the
# manifest's installed_skills (which exhibits the same staleness as the docs).
# Fires under both real-install and --dry-run paths -- the drift signal is
# part of the operator UX even on dry-run pre-flight.
if [[ ${#SELECTED_SKILLS[@]} -lt ${#ALL_SKILLS[@]} ]]; then
  MISSING_SKILLS=()
  for avail in "${ALL_SKILLS[@]}"; do
    selected=false
    for sel in "${SELECTED_SKILLS[@]}"; do
      if [[ "$sel" == "$avail" ]]; then selected=true; break; fi
    done
    $selected || MISSING_SKILLS+=("$avail")
  done
  if [[ ${#MISSING_SKILLS[@]} -gt 0 ]]; then
    # ALL_SKILLS is already alpha-sorted via Stage 4's `sort -z`, and we
    # iterate it in order to build MISSING_SKILLS -- so the listing here is
    # deterministically alpha-ordered without an extra sort pass.
    note "${#MISSING_SKILLS[@]} anvil skills available beyond your selection:"
    note "      ${MISSING_SKILLS[*]}"
    note "to install all available skills, re-run without --skills= (recommended for upgrades)."
    echo ""
  fi
fi

if [[ "$DRY_RUN" == true ]]; then
  warn "DRY-RUN: no files were written"
  if [[ ${#SKIPPED_OVERRIDES[@]} -gt 0 ]]; then
    print_frozen_skill_caveat "dry"
  fi
else
  # Issue #1320: the closing line must never make an unqualified currency claim
  # the run did not deliver. When any skill was skipped the install still
  # SUCCEEDED (exit 0 — the skip is the documented, correct behavior), but the
  # tree is a mix of versions, so the line says so and the caveat block spells
  # out which skills and how far behind.
  if [[ ${#SKIPPED_OVERRIDES[@]} -gt 0 ]]; then
    if [[ ${#INSTALLED_SKILLS[@]} -eq 0 ]]; then
      ok "Anvil v$ANVIL_VERSION install run complete for $TARGET -- PARTIAL: no skill bodies were installed (all ${#SKIPPED_OVERRIDES[@]} were consumer-modified)"
    else
      ok "Anvil v$ANVIL_VERSION install run complete for $TARGET -- PARTIAL: ${#SKIPPED_OVERRIDES[@]} skill(s) are NOT at v$ANVIL_VERSION"
    fi
    print_frozen_skill_caveat "real"
  else
    ok "Anvil v$ANVIL_VERSION installed into $TARGET"
  fi
  # Memo styling hint (issue #471): the framework default CSS is deliberately
  # minimal (black-on-white, no accents) — first-time consumers read that as
  # "the styling failed." Print the correct post-#230 override paths and the
  # one-line theme enable step so the operator (or an agent with no aesthetic
  # intuition) knows where styling lives. Paths per
  # anvil/skills/memo/lib/theme_resolver.py::resolve_memo_asset.
  if [[ "$MEMO_SELECTED" == true ]]; then
    echo ""
    note "memo styling: the framework default CSS is deliberately minimal."
    echo "         A starter theme is scaffolded at .anvil/themes/starter/ (consumer-"
    echo "         owned; the installer never overwrites files under .anvil/themes/)."
    echo "         Enable it per project in the project BRIEF.md frontmatter:"
    echo "             theme: starter"
    echo "         Override paths (resolution order):"
    echo "           durable (theme tier):  .anvil/themes/<theme>/memo/styles.css"
    echo "           in-place (lib copy):   .anvil/anvil/lib/memo/styles.css"
    echo "             CAUTION: the in-place copy is overwritten on every re-install/"
    echo "             upgrade — prefer the theme tier for durable overrides."
  fi
  # Voice-grounding hint (issue #576): the scaffolded voice docs are inert
  # until a project BRIEF declares the `voice:` block. We deliberately do NOT
  # auto-edit the consumer's BRIEF — print the exact YAML snippet to paste so
  # the wiring stays explicit. Paths use the .anvil/voice/ prefix (issue #617).
  if [[ "$VOICE_SKILL_SELECTED" == true ]]; then
    echo ""
    note "voice grounding: starter STYLE_GUIDE.md / VOCABULARY.md / VALUES.local.md scaffolded under .anvil/voice/."
    echo "         They ship as templates — fill in the <!-- replace me --> placeholders with"
    echo "         examples (and your own first-person stances, for VALUES) before relying on"
    echo "         them, then activate per project by adding this to the project BRIEF.md"
    echo "         frontmatter:"
    echo "             voice:"
    echo "               style_guide: .anvil/voice/STYLE_GUIDE.md"
    echo "               vocabulary: .anvil/voice/VOCABULARY.md"
    echo "               values: .anvil/voice/VALUES.local.md   # private — resolves, never committed"
    echo "         An existing .anvil/voice/STYLE_GUIDE.md / VOCABULARY.md / VALUES.local.md is"
    echo "         never overwritten (per-file skip; a pre-#617 root-level doc is likewise"
    echo "         preserved and suppresses the new scaffold). See"
    echo "         anvil/templates/voice/README.md for the four-doc taxonomy."
    echo ""
    echo "         Starter word list scaffolded at .anvil/voice/VOCABULARY.words.txt (sibling"
    echo "         of .anvil/voice/VOCABULARY.md). 'python -m anvil.lib.vocab_reminder' resolves"
    echo "         it automatically; grow or replace the list with your own precision words."
    echo ""
    echo "         Private grounding (issues #577, #578): VALUES carries first-person stances"
    echo "         most authors do NOT want committed, so it scaffolds PRIVATE BY DEFAULT to a"
    echo "         gitignored VALUES.local.md (NOT a committed VALUES.md). The '*.local.md'"
    echo "         and '.voice/' patterns were added to your .gitignore, and anvil's git-sync"
    echo "         hook never commits them. A gitignored doc resolves identically to a"
    echo "         committed one."
    echo "         NOTE: this is not encryption and does not stop 'git add -f' — it keeps"
    echo "         the private source out of anvil's own commits, not out of every tool."
  fi
  if [[ "$DEPS_MISSING" -gt 0 ]]; then
    warn "install complete, but $DEPS_MISSING renderer dependenc$([[ "$DEPS_MISSING" -eq 1 ]] && echo y || echo ies) missing (see above) -- deck/slides rendering will be impaired until installed"
  fi
  # Migration note (#135): pre-fix installs wrote shims to depth-2
  # .claude/skills/anvil/<skill>/SKILL.md, which Claude Code's depth-1
  # discovery contract silently skipped. The depth-1 shims at
  # .claude/skills/anvil-<skill>/ are now the canonical install target.
  # If the stale directory is present, recommend manual removal -- we
  # don't auto-delete to avoid surprising consumers who may have hand-
  # edited files in there.
  if [[ -d "$TARGET/.claude/skills/anvil" ]]; then
    warn "legacy shim directory detected: $TARGET/.claude/skills/anvil/"
    echo "         These depth-2 shims are not discoverable by Claude Code (#135)."
    echo "         Anvil now installs depth-1 shims at .claude/skills/anvil-<skill>/."
    echo "         To clean up:  rm -rf $TARGET/.claude/skills/anvil"
  fi
fi
