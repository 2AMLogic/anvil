# scripts/

Operational scripts for anvil maintenance and installation.

## Scripts

| Script | Status | Purpose |
|---|---|---|
| `version.sh` | working | Show / check / set the anvil version across all version-bearing files |
| `install-anvil.sh` | working | Install anvil into a consumer repo (`./install-anvil.sh /path/to/repo`, or the root `install.sh` shim); linked mode via `--host` / `--link` / `--copy` |
| `check-changelog-entry.sh` | working | Deterministic pre-flight: does a `feat`/`fix`/`security` PR add a `changelog.d/` fragment, or state an exemption? (`<pr-number>` live, or `--title/--body-file/--files-file` offline with `git diff --name-status --no-renames` output; exit 0/1/2 — issues #1037, #1708, contract in `CLAUDE.md` § "Changelog discipline") |
| `resync-installed.sh` | working | Ships into a consumer at `.anvil/scripts/resync-installed.sh`; refreshes an existing install from its recorded source, non-destructively (issue #894) |
| `check-surface-version-bump.sh` | working | Deterministic pre-flight: a PR must not change the version; reports whether its installed-surface change earns a post-merge bump or carries the `<!-- loom:no-surface-change -->` marker (`--base`/`--head`/`--list-paths`; `--classify` prints `none`/`exempt`/`bump` for the post-merge writer; `--pr <number>` checks a live PR right before a merge, with `--repo`/`--remote` and a `GH_BIN` override for offline tests; `--tip` is accepted and ignored; exit 0/1/2 — issues #1152, #1708, contract in `CLAUDE.md` § "Installed-surface VERSION discipline") |
| `changelog-fragments.py` | working | Changelog fragments (`changelog.d/<slug>.<category>.md`): `check --base <ref>` fails a PR that edits `CHANGELOG.md` directly, turns it into anything but a regular file, changes a pending entry, or adds a malformed fragment, `collate` moves pending fragments under `[Unreleased]` and deletes them (and refuses a `CHANGELOG.md` that is not a regular file, leaving every fragment in place), `list` prints the pending ones (stdlib only; exit 0/1/2 — issue #1708) |
| `version-commit.sh` | working | Resolve the first-parent commit that introduced the version at a branch tip, or validate an explicit backfill SHA against that history (`tag-on-version.yml` does, for a `sha` it is dispatched with) |
| `post-merge-release.sh` | working | The one writer of `VERSION` and `CHANGELOG.md`, run on `main` by `.github/workflows/post-merge-release.yml`: bumps the patch version for merged installed-surface changes, collates pending fragments, pushes one commit without force and rebuilds it if `main` moved, then reports the current version commit for tagging (`--dry-run`, `--repo`; exit 0/2 — issue #1708) |
| `check-install-staleness.sh` | working | Strictly read-only: is a consumer's `.anvil/` tree *actually* at the `anvil_version` its manifest claims, or are skills frozen behind it? (`[<target-repo>] [--json] [--quiet]`; exit 0 = uniformly current / 1 = N frozen / 2 = could not evaluate — issue #1320) |
| `generate-anvil-agents.py` | working | Regenerate the checked-in `anvil/agents/` per-(skill, phase) agent definitions from each skill's command list |
| `new-skill.sh` | planned | Scaffold a new skill from `anvil/templates/` |

## Install design

`install-anvil.sh [OPTIONS] <target-repo>` performs an additive, idempotent install
that coexists with Loom in the same consumer repo.

### Flags

| Flag | Purpose |
|---|---|
| `--skills=<a,b,c>` | Install only the listed skills (default: all). Validates names before writing. |
| `--force` | Overwrite edits to selected skills (default: skip with warning). |
| `--dry-run` | Print planned actions, write nothing. |
| `--check-deps` | Check renderer dependencies (marp/pdftoppm/mmdc/pdfjam) and exit. |
| `--no-sync` | Skip the post-install `uv sync --project .anvil` step. |
| `--fix-tracked` | Untrack (`git rm -r --cached`, index-only) already-tracked files the installer now ignores. |
| `--host` | Linked-install **host** mode: install the payload once per machine under `<root>/anvil/versions/<version>/` and manage the channels a linked consumer resolves through. Takes no `<target-repo>`. See [Linked install mode](#linked-install-mode). |
| `--link[=<channel>]` | Linked-install **consumer** mode: commit a fixed set of directory symlinks into `<target-repo>` that resolve Anvil through `<root>/anvil/<channel>/`. Default channel `stable`. See [Linked install mode](#linked-install-mode). |
| `--copy` | Switch a linked consumer back to a copied install (removes the linked payload symlinks, then installs a pure copy tree). |
| `--root <dir>` | Link root for `--host` and `--link` (default `/opt/2amlogic`). Absolute path. |
| `--channel <name>` / `--activate <ver>` / `--list` / `--prune` | `--host` sub-flags: activate the installed version on a channel; repoint a channel at an installed version; list versions and channels; remove unreferenced version trees. |
| `-y`, `--yes` | Non-interactive (skip confirmation prompts). |
| `-h`, `--help` | Show help and exit. |

### Stages

1. Resolve `ANVIL_ROOT` from the script's parent directory and read `ANVIL_VERSION` from the root
   `VERSION` file (issue #894 — single source of truth, kept in sync with `CLAUDE.md` /
   `pyproject.toml` / `README.md` by `version.sh`; the installer no longer scrapes `CLAUDE.md` prose).
2. Resolve and validate `TARGET` (expand `~`, `cd && pwd`); git is **not** required (anvil is forge-optional).
3. Active-install guard: existing `.anvil/` triggers upgrade mode; otherwise fresh install.
4. Read source skill manifest from `anvil/skills/*/SKILL.md`; filter by `--skills=`; validate fast.
5. Copy `anvil/lib/` -> `.anvil/anvil/lib/` (always-overwrite framework code).
6. Copy `anvil/roles/` -> `.anvil/roles/` (always-overwrite framework code).
7. For each selected skill: byte-diff against source; skip if a file Anvil shipped was consumer-modified
   (unless `--force`); otherwise install canonical body at `.anvil/skills/<name>/` — over the body that
   is there, leaving a file the consumer added in place — and regenerate the thin Claude
   registration shim at `.claude/skills/anvil-<name>/SKILL.md` (depth 1 — required by Claude
   Code's skill-discovery contract).
8. CLAUDE.md additive merge using `<!-- BEGIN ANVIL --> / <!-- END ANVIL -->` markers (mirrors
   Loom's `<!-- BEGIN LOOM ORCHESTRATION -->` pattern so the two installers coexist); also ships
   `.anvil/scripts/resync-installed.sh` (issue #894 — the consumer-side resync entry point).
9. Write `.anvil/install-metadata.json` (TRACKED: `anvil_version`, `commit`, `layout_version`,
   installed skills, skipped overrides, per-skill `skill_hashes` baseline and `skill_files` list for
   next re-install) and
   `.anvil/.install-local.json` (gitignored sidecar: `anvil_source` absolute path, `install_date` —
   machine-local fields moved out of the tracked manifest in issue #894).
11. Print summary (installer Stage 11; Stage 10 is the renderer dependency check, 10.5 the `uv sync`). When any skill landed in `skipped_overrides`, the summary states plainly that the
    tree is **not** uniformly at `ANVIL_VERSION`, names each frozen skill and the version its body is
    actually at (from `skill_versions`), and closes with a `PARTIAL` qualifier instead of a bare
    "installed" (issue #1320 — the per-file skip warning scrolls past; the summary is what a human
    reads). `scripts/check-install-staleness.sh` answers the same question after the fact, without
    re-running an install.

### Resyncing an existing install (issue #894)

A fix merged to this repo's `main` does not automatically reach an already-installed consumer —
`install-anvil.sh` only runs at install time. `.anvil/scripts/resync-installed.sh` (shipped into
every install by Stage 8) closes that gap from the consumer side:

```bash
./.anvil/scripts/resync-installed.sh              # refresh from the recorded source
./.anvil/scripts/resync-installed.sh --dry-run     # preview only, writes nothing
./.anvil/scripts/resync-installed.sh --quiet       # summary + errors only
```

It resolves the recorded source checkout (the gitignored `.anvil/.install-local.json` sidecar
first, falling back to a legacy pre-#894 install's inline `anvil_source` field in
`install-metadata.json`), reads the manifest's `installed_skills` **and** `skipped_overrides`
together — a consumer-modified skill the installer preserved (#152) is still on disk, so it stays
in the set; the installer re-evaluates it, skips it again while it is still edited, and carries its
hash and version forward (#1666) — and re-invokes that source's own `install-anvil.sh` with
exactly that skill set and no `--force` — the existing hash-tracked "preserve consumer edits,
auto-upgrade unmodified files" contract *is* the non-destructive refresh, and passing back the
unchanged on-disk skill selection means the installer's removed-skill prune can never fire
(resync never uninstalls).

### Install layout convention (resolved per issue #1)

Anvil-shipped skills land at `.anvil/skills/<name>/` (canonical bodies) with thin registration
at `.claude/skills/anvil-<name>/SKILL.md` (depth 1, namespace flattened into the directory
name — Claude Code only discovers `SKILL.md` at `.claude/skills/<name>/SKILL.md`). This mirrors
Loom's `.loom/` separation between framework code and Claude registration, and preserves
consumer-override semantics: edits to a shipped file under `.anvil/skills/<name>/` are detected
on re-install and preserved by default, and a file you add there is yours to keep — see
"Override semantics" below.

### CLAUDE.md merge semantics

| Existing target state | Installer behavior |
|---|---|
| No `CLAUDE.md` | Create with just the marker block. |
| Has Anvil markers | Replace block in place (preserves all other content, including any Loom block). |
| Has other content, no Anvil markers | Append marker block at end, separated by a blank line. |

Running the installer twice produces a byte-identical `CLAUDE.md`.

### Override semantics

For each selected skill, a copy install compares the current `.anvil/skills/<name>/`
against what the previous install recorded **at the time it ran** in
`install-metadata.json`: the body files it wrote, under `skill_files`, and under
`skill_hashes` a hash of exactly those files (SHA-256, shelled out to `shasum -a 256`).
Only the files Anvil wrote take part. A file the consumer added under the skill —
`voice.md`, `rubric.overrides.md`, a venue rubric, a theme — is the consumer's: it is
not hashed, it does not freeze the skill, and no install path removes it, `--force`
included. The hash pins the "as-installed" snapshot of the shipped files, so re-installs
can tell apart two cases that look identical to a naive source-vs-destination diff:

| Re-install case | Detection | Default behavior |
|---|---|---|
| Destination missing | n/a | Fresh install; record hash and file list. |
| Destination byte-identical to source | byte-diff against source | Recopy idempotently; record hash and file list. |
| Shipped files match the recorded hash, source moved forward | hash of the recorded files vs. `skill_hashes[<name>]` | Auto-upgrade (consumer didn't modify): write the files the source ships, remove the ones the previous install shipped and the source retired, leave everything else; record hash and file list. |
| A shipped file was edited or deleted | same comparison | Skip with warning; record skill in `skipped_overrides`; carry the recorded hash, version and file list forward. |
| The source now ships a path the consumer already filled | recorded file list vs. source file list | Skip with the same warning, naming the path. `--force` overwrites it. |
| No recorded hash (legacy install) | manifest predates this feature, or manifest absent | Skip with warning. Re-run with `--force` once to overwrite; the subsequent install records a hash and never hits this branch again. |
| Recorded hash, no file list (installed before #1637) | whole-directory hash vs. `skill_hashes[<name>]`; failing that, the destination's files at the source's paths, hashed alone | If either matches, auto-upgrade and record the list. Otherwise skip with warning; `--force` then overwrites the paths the source ships and keeps every other path. |
| `--force` passed | n/a | Overwrite the paths the source ships and remove the retired shipped files; record hash and file list. A file Anvil did not write stays unless the source ships its path. |

A consumer file at a shipped path counts even when its bytes equal the release's: the
installer takes ownership only under `--force` (a tree with no recorded hash that is
identical to the source is still adopted). A consumer symlink is never written through;
`--force` replaces one at a shipped file path and leaves its target alone. A directory
symlink or file where the release ships a directory, or a directory holding consumer
content where it ships a file, skips the skill even under `--force`: move it and re-run.
A failed body copy exits non-zero without updating the manifest.

The `--dry-run` action line carries a per-skill verdict suffix
(`[install fresh]`, `[recopy (identical to source)]`, `[auto-upgrade (unmodified-since-install)]`,
`[overwrite (--force)]`), plus `; keeps N consumer-added file(s)` when the directory holds
consumer files the install leaves alone, so the operator can tell which branch each skill
would take.

When a copy install would remove a previously installed skill, either because the selection
narrowed or the new release retired it, the installer first checks the skill body against
its recorded hash. If the body has changed, both `--dry-run` and the real install stop and
name its path before changing any files. Save your edits outside the skill directory,
restore the installed body, and rerun. This check also applies with `--force`.
This includes skills that a previous reinstall listed in `skipped_overrides` with a
carried-forward hash. Without a recorded hash, legacy `installed_skills` entries still
qualify for cleanup, and skipped override bodies stay in place.

**One-time migration cost for legacy installs**: manifests written before this change have
no `skill_hashes` block. The first re-install after upgrading the installer will treat every
existing skill destination as consumer-modified (the conservative fallback) and require
`--force` to advance — even if the consumer never touched the skill. After that single
`--force` (or after a fresh install of any new skill), the manifest carries `skill_hashes`
and subsequent installs auto-distinguish modified from unmodified.

Manifests written before #1637 carry `skill_hashes` but no `skill_files`. No `--force` is
needed there: when the recorded hash still matches the whole directory, or matches the
destination's files at the source's paths hashed alone, the skill upgrades and the list is
recorded from then on.

Claude resolves `anvil-<name>` via the registration shim at `.claude/skills/anvil-<name>/`,
which points at the canonical `.anvil/skills/<name>/` path. The single location is both the
install target and the override target -- there is no separate "shipped vs. override" path.
Slash commands surface as `/anvil-<name>:<command>` (e.g. `/anvil-memo:memo-draft`); the
`anvil-` directory-name prefix matches the frontmatter `name:` field that `write_shim`
emits, and the depth-1 placement satisfies Claude Code's discovery contract.

### Linked install mode

Copy mode (the default, everything above) copies the payload into every consumer. Linked
mode (issues #1561 and #1562, the `L1`–`L8` requirements of `2AMLogic/repo`'s
`INSTALLER-CONTRACT.md`) installs it **once per machine** and lets consumers resolve it
through a channel, so an upgrade or a rollback is one pointer move on the machine and
nothing in any repo. Copy mode stays the default: it is the only mode that works with no
host install.

| Command | What it does |
|---|---|
| `install.sh --host [--root <dir>] [--channel <name>]` | Build the payload into `<root>/anvil/versions/<version>/` (immutable once published) and, with `--channel`, point `<root>/anvil/<channel>` at it. |
| `install.sh --host --activate <version> --channel <name>` | Repoint a channel at an already-installed version, atomically. The same command rolls back. |
| `install.sh --host --list` / `--host --prune` | List each version with its channels / remove the trees no channel points at. |
| `install.sh --link[=<channel>] [--root <dir>] <consumer>` | Commit the linked layout into a consumer. Default channel `stable`, default root `/opt/2amlogic` (the same default as `--host`). |
| `install.sh --copy <consumer>` | Switch a linked consumer back to a copied install. |

The **link root** is the same absolute directory on every machine that will open a linked
consumer (default `/opt/2amlogic`). `--host` never runs `sudo`: it prints the one-time
`mkdir`/`chown` command when the root is missing or unwritable. On a hosted CI runner with
no link root the committed links dangle, which is harmless unless a job walks them.
`--host`, `--link`, switching a linked install back with `--copy`, and uninstalling
a linked consumer require `python3`. The linked manifest is read and written as JSON
so Unicode, quotes and backslashes in the recorded root retain their meaning.
The writer leaves Unicode in UTF-8 for older channel scripts. If the destination
channel's uninstaller would misread the root (for example, a path containing a
literal backslash), both preview and apply stop before changing the consumer.
Update the channel named in the error, then run `--link` again.
For roots containing a quote or backslash, use a staleness checker that decodes
JSON escapes as well.
When a previous installer wrote a path verbatim and its JSON spelling is ambiguous or invalid,
the installer and uninstaller check the fixed payload symlinks under `.anvil/`
for the original path, including when valid JSON has been reformatted. Missing or
conflicting evidence stops the operation before it changes the consumer.

#### The linked layout (`layout_version = 4`)

`--link` writes **directory symlinks only** — never a per-file symlink, never a copy of the
payload — with absolute targets through the channel. The set of links *is* the layout:
adding, renaming or removing a shipped file never changes it; a release that needs a new
link bumps `layout_version`. As of layout 4 a consumer carries **54 links**: 6 fixed plus
two per shipped skill (24 under `.claude/skills/` + 24 under `.agents/skills/`). The link
set is derived from the channel, so a consumer links exactly what the channel ships.

| Link in the consumer | Resolves through |
|---|---|
| `.anvil/anvil`, `.anvil/skills`, `.anvil/roles`, `.anvil/scripts`, `.anvil/.venv` | `<root>/anvil/<channel>/<same name>` |
| `.claude/skills/anvil-<skill>` (one per shipped skill) | `<root>/anvil/<channel>/claude-skills/anvil-<skill>` |
| `.agents/skills/anvil-<skill>` (one per shipped skill) | `<root>/anvil/<channel>/codex-skills/anvil-<skill>` |
| `.claude/agents/anvil` | `<root>/anvil/<channel>/agents` |

Why this shape: Claude Code and Antigravity CLI (`agy`) find skills only directly under
`.claude/skills/` and `.agents/skills/` at depth 1 (respectively), so every shipped skill
gets its own depth-1 linked directory in both places (matching copy mode). The 72 subagent
registrations are one linked directory because Claude Code 2.1.334's
agent loader (`loadMarkdownFilesFromDir` in the shipped binary) collects `*.md` recursively
and follows a symlinked directory — read from the binary's code, not yet confirmed in a
live session (tracked in #1570). Git records each link as mode `120000`; commit them.

#### What stays in the consumer (`L8`)

These files are consumer-owned and are written at link time. **None states the Anvil
version**, so a channel move leaves every one of them byte-identical:

- `.anvil/pyproject.toml` — version-free (`version = "0.0.0"`, `dependencies = []`,
  `[tool.uv] package = false`). `uv run --project .anvil ...` finds the channel's
  ready-made `.venv` through the `.anvil/.venv` link, so all documented invocations work
  unchanged and **write nothing under the link root**, even against a read-only tree. The
  one file `uv` does write, `uv.lock`, lands in the consumer's own `.anvil/` and is ignored
  there.
- `.anvil/.gitignore` — copy mode's template plus `uv.lock`. A `.venv/` directory pattern
  does not match the `.venv` *symlink*, so the link stays committable.
- `.anvil/install-metadata.json` — `mode: "linked"`, `link_root`, `channel`,
  `layout_version` (read from the channel) and `min_version` (the channel's `VERSION`). It
  records **no `anvil_version`, `version` or `commit`**: the version in force is whatever
  the channel points at. No `.anvil/.install-local.json` sidecar is written.
- `.anvil/themes/`, `.anvil/voice/`, the root `.gitignore` additions and the Anvil block
  in `CLAUDE.md` / `AGENTS.md` — same content and semantics as in copy mode, never
  overwritten on link or re-link.

#### Mode switching (`L7`)

- **copy → linked:** `--link` replaces the copied payload directories (including the flat
  `.agents/skills/anvil-*` and `.claude/skills/anvil-*` shims) with links and
  removes the copy-only artifacts (`.anvil/.install-local.json`, `.anvil/CLAUDE.md`,
  `.anvil/uv.lock`, and the flat `.claude/agents/anvil-*.md` files), leaving no mix of
  copied and linked payload.
- **linked → linked:** `--link` is idempotent and re-links to the requested channel and
  root without erroring on its own existing links. A re-link also **retires** the
  per-skill registrations the destination channel does not ship (#1618): a depth-one
  `.claude/skills/anvil-<skill>` or `.agents/skills/anvil-<skill>` symlink is removed when
  its target is exactly the one the *previous* manifest's `link_root` and `channel` give
  that registration. Only the link's own text is read and it goes with `rm -f` on the
  link, so a dangling one (a pruned channel, or a channel that moved to a version without
  the skill) is retired the same way and neither link root is touched. For names the
  destination dropped, a consumer symlink or real directory stays in place. Registrations
  the destination still ships are re-linked to that channel. A previous manifest that
  names no `link_root` or `channel` retires nothing. If the destination channel moves
  or another install changes the consumer manifest during preflight or confirmation,
  the installer asks you to rerun `--link` with a fresh plan. If an interrupted switch
  leaves the spelling of a legacy `link_root` ambiguous, check the original root and
  record it as a properly escaped JSON string in the manifest before retrying.
- **linked → copy:** copy mode (with or without `--force`) refuses a linked consumer — the
  issue #1560 rule; `--force` is about consumer-edited *files*, not the layout — and names
  `--copy`. `--copy` removes the linked payload symlinks, the linked manifest and the linked
  `pyproject.toml` (`rm -f` on the link, never through it; the link root is never touched)
  and installs a pure copy tree. Consumer-owned files are left as they are.

#### Refusals

`--link` checks everything before the first write, so a refusal leaves the consumer
byte-identical. It refuses, naming every offender, when:

- the channel is not installed under the root, or lacks a readable `VERSION` /
  `layout_version` or any directory the layout links (a `--no-sync` tree has no `.venv`);
  the message names the `install.sh --host --channel <name>` command that provides it;
- a copied skill body was modified after install (recorded as-installed hash differs; a
  legacy install with no recorded hash must be byte-identical to the channel's copy) or a
  documented lib override asset (`LIB_OVERRIDE_TARGETS`) differs from the channel's — a
  linked directory has no place for a fork of a shipped file; the answer is the theme tier
  (`.anvil/themes/`), not an edited payload file. The recorded-hash test also applies to a
  skill the channel no longer ships: `--link` prunes its copied body and registrations, so
  an edited body is refused first, while an untouched one is pruned (as is one with no
  recorded hash, which has nothing to be compared with);
- a directory the layout replaces holds a file Anvil did not ship (consumer-authored files
  under `.anvil/roles/`, extra files inside a registration shim directory, a foreign
  `.anvil/skills/<name>/`, a file the consumer added inside a copied `.anvil/skills/<name>/`
  — copy mode leaves such a file alone, but a linked directory has no place for it).

`--dry-run` (C4) runs the same checks, prints every link, removal and write it would make,
and exits `0` having written nothing — for `--link` and for `--copy`.

### v0 distribution model

The installer copies from a local checkout (the script's parent directory). A future "fetch
from release" branch can be added when anvil ships via package managers; out of scope for v0.
