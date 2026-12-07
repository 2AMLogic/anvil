---
name: deck
description: Draft, review, and revise pitch decks (fundraising and business pitches) using the standard anvil lifecycle plus deck-specific brief intake and four parallel critics (narrative, market, design, economics).
domain: deck
type: skill
user-invocable: false
---

# anvil:deck — Pitch decks

The `deck` skill produces **pitch decks** (fundraising, partnership, board updates closing with an explicit ask), distinct from `anvil:slides` (talk-format conference slides).

Reference appendix (load on demand): [references/skill-details.md](references/skill-details.md) (`.anvil/skills/deck/references/skill-details.md`) — `.latest` symlinks, source-of-truth taxonomy, lint internals, Marp tradeoff table, and `imagegen` module layout.

## Artifact contract

Threads live nested under a project root carrying a project-level `BRIEF.md` (`documents:` list, issues #295/#296/#382):

```
<project>/                     Project root (project-level BRIEF.md)
  research/                    Optional shared evidence pool
  <thread>/                    Thread root
    BRIEF.md                   Thread-level brief (intake output)
    refs/                      Reference material + source-of-truth materials
    assets/                    Consumer-provided imagery
    <thread>.0/                Brief-intake output (BRIEF.md + _progress.json)
    <thread>.0.perspective/    Optional pre-draft external-substrate sibling (read-only)
      notes.md                 Narrative synthesis: market positioning + gaps
      candidates.md            Structured candidates with source URLs
      _meta.json               { critic: perspective, scorecard_kind: human-verdict, search_params }
      _progress.json           Phase state (phase: perspective)
    <thread>.1/                Drafted version (deck.md retained — Marp source, speaker-notes.md, figures/, deck.pdf, _progress.json)
    <thread>.1.review/         General reviewer (verdict.md, scoring.md, comments.md, _summary.md, findings.md, _meta.json)
    <thread>.1.narrative/      Narrative critic (dims 1, 7, 9)
    <thread>.1.market/         Market critic (dims 3, 4)
    <thread>.1.design/         Design critic (dim 8; renders slides/ PNGs)
    <thread>.1.economics/      Economics critic (dim 10)
    <thread>.2/                Revised version (_revision-log.md)
    ...
    <thread>.{N}/              Terminal version (READY)
    <thread>.{N}.audit/        Optional auditor
```

Version dirs and critic siblings are **immutable once `_progress.json` records `done`**.

### Source-of-truth materials

`<thread>/refs/` coexists with generic `refs/` and `assets/` as the home for **source-of-truth materials**, disambiguated by filename + extension (see `references/skill-details.md` for full list: `cv.pdf`/`cv.md`, `founder-bio.md`, `transcript-*.md`, `filing-*.pdf`, `paper-*.pdf`, `loi-*.md`, `quote-*.md`, `image-*.{png,jpg}`). Text-readable files (`.md`, `.txt`, `.json`) are read directly; PDFs and images are **presence-only** in v0. **Brief precedence** is unchanged: only numbers, names, and assets attested in `BRIEF.md` may appear on slides; `refs/` is back-check substrate. See `commands/deck-draft.md` step 5, `commands/deck-review.md` step 6, and `rubric.md` §"Refs back-check (dims 5, 6)".

### `BRIEF.md` frontmatter reference

Full schema in `commands/deck-brief.md` §"BRIEF.md schema":

| Field | Type | Default | Consumed by | Notes |
|---|---|---|---|---|
| `company` / `sector` / `round_target` / `target_close` / `target_investors` | string / list | — | informational / drafter | Title fallback, `_progress.json` metadata, ask slide |
| `stage` | enum | — | `deck-review` | `pre-seed | seed | series-a | series-b | growth | partnership | board-update` |
| `imagery_policy` | enum | `deterministic-only` | `deck-draft`, `deck-imagegen` (#131) | `generative-eligible | consumer-provided | deterministic-only` (unrecognized warns + falls back to `deterministic-only`) |
| `imagery_style` | string | — | `deck-imagegen` (#131) | Style preset key when `generative-eligible` |

### Sibling-critic convention

Deck implements the layered scorecard pattern (`anvil/lib/snippets/scorecard_kind.md`):
- **Specialist critics** (`deck-narrative`, `deck-market`, `deck-design`, `deck-economics`) emit `machine-summary` (`_summary.md`, `findings.md`, `_meta.json` with `"scorecard_kind": "machine-summary"`), filling only owned dims (others `null`).
- **Aggregator critic** (`deck-review`) emits BOTH `human-verdict` (`verdict.md`, `scoring.md`, `comments.md`) and `machine-summary` (`_summary.md`, `findings.md`), with `"scorecard_kind": "human-verdict"`. Scores combine as mean of non-null scores; critical flags combine as logical OR (`anvil/lib/snippets/critics.md`).
- **Default critic set for deck**: `review + narrative + market + design + economics`. Discovery glob: `<thread>.{N}.*/`.

## State machine

```
EMPTY → BRIEF_DONE → OUTLINED → DRAFTED → REVIEWED → REVISED → … → READY → AUDITED
                     ↑
                     (optional .0.perspective/ may exist before OUTLINED / DRAFTED; non-gating)
```

`.0.perspective/` / `.{N}.perspective/` and `.0.outline/` are **non-gating** (`anvil/lib/snippets/perspective.md`; `<thread>.0.outline/` indexes as `.0` with `_progress.json.for_version: 0`).

| State | Evidence |
|---|---|
| `EMPTY` | No `<thread>.{N}/` and no `<thread>/BRIEF.md` |
| `BRIEF_DONE` | `<thread>/BRIEF.md` exists; no `<thread>.{N}/deck.md` or `<thread>.0.outline/outline.md` |
| `OUTLINED` | `<thread>.0.outline/outline.md` exists (`outline.state == done`); no `<thread>.1/` |
| `DRAFTED` | Latest `<thread>.{N}/deck.md` (`draft.state == done`); no sibling review at `N` |
| `REVIEWED` | `<thread>.{N}.review/verdict.md` exists for latest `N` |
| `REVISED` | `<thread>.{N+1}/` exists after `<thread>.{N}.review/` |
| `READY` | `<thread>.{N}.review/verdict.md` records `advance: true` AND zero unresolved critical flags |
| `AUDITED` | `<thread>.{N}.audit/` exists alongside a `READY` version |

**Thresholds**: **≥43/49** advances to `READY`; **<43/49** requires revision; **any critical flag short-circuits**. The **five deck-specific critical flags** (five critical-flag conditions):
1. **Fabricated traction** — traction number/logo not in brief or refs.
2. **Fabricated team credentials** — bio claim not in brief or refs.
3. **Market-math error** — broken TAM/SAM/SOM arithmetic or top-down-only sizing.
4. **Absent ask** — missing round size, use of funds, or runway-to-milestone framing.
5. **Incoherent or absent business model** (`incoherent_or_absent_business_model`) — no revenue mechanic, contradictory unit economics, or counterparty-rejecting terms (`deck-economics` primary, `deck-review` fallback).

**Iteration cap & per-thread override contract**: default `max_iterations: 4` (reviser refuses `<thread>.{N+1}/` when `N + 1 > effective_max_iterations` → `BLOCKED`). Configurable in `<thread>/.anvil.json` with a **required** non-empty `iteration_cap_rationale` (validated like `_read_anvil_json`): missing/empty rationale or `max_iterations < 4` falls back to default `4` with a warning; missing/malformed JSON degrades gracefully. Per-version overrides are deferred in v0.

## Command dispatch

| Command | Role | Reads | Writes |
|---|---|---|---|
| `deck` | orchestrator | `<thread>.*` dirs | (none; reports state + next command) |
| `deck-brief <thread>` | intake | `<thread>/refs/**` | `<thread>/BRIEF.md` / `<thread>/<thread>.0/` |
| `deck-outline <thread>` | outliner (optional) | `<thread>/BRIEF.md`, `refs/**`, `.0.perspective/` | `<thread>.0.outline/outline.md` |
| `deck-perspective <thread>` | substrate critic (optional) | `BRIEF.md`, `refs/**`, latest `deck.md` | `<thread>.0.perspective/` or `<thread>.{N}.perspective/` |
| `deck-draft <thread>` | drafter | `BRIEF.md`, `refs/**`, `assets/**`, `.0.outline/`, `.0.perspective/` | `<thread>.{N+1}/` (`deck.md`, `speaker-notes.md`, `figures/`, `_progress.json`) |
| `deck-review <thread>` | general reviewer | latest `<thread>.{N}/` | `<thread>.{N}.review/` (+ pre-flight overflow lint) |
| `deck-narrative <thread>` | narrative critic | `<thread>.{N}/deck.md` | `<thread>.{N}.narrative/` (dims 1, 7, 9) |
| `deck-market <thread>` | market critic | `<thread>.{N}/deck.md`, `figures/src/*.csv` | `<thread>.{N}.market/` (dims 3, 4) |
| `deck-design <thread>` | design critic | `<thread>.{N}/deck.pdf` → PNGs | `<thread>.{N}.design/` (dim 8) |
| `deck-economics <thread>` | economics critic | `<thread>.{N}/deck.md`, `figures/src/*.csv`, `.perspective/candidates.md` | `<thread>.{N}.economics/` (dim 10) |
| `deck-vision <thread>` | vision critic | `<thread>.{N}/deck.pdf` → PNGs | `<thread>.{N}.vision/` (`kind=vision`, `anvil/lib/vision.py`) |
| `deck-revise <thread>` | reviser | `<thread>.{N}/` + all `<thread>.{N}.*/` | `<thread>.{N+1}/` + `_revision-log.md` |
| `deck-audit <thread>` | auditor | `<thread>.{N}/`, `BRIEF.md`, `refs/**` | `<thread>.{N}.audit/` |
| `deck-figures <thread>` | figurer | `<thread>.{N}/deck.md`, `figures/src/` | `<thread>.{N}/figures/` + `deck.pdf` |
| `deck-imagegen <thread>` | generative imagery | `deck.md`, `speaker-notes.md`, `BRIEF.md`, `.anvil/config.json` | `<thread>.{N}/assets/generated/` + `_prompts.json` |

## Skill-specific phases

- **Brief intake** (`deck-brief`) & **Outline** (`deck-outline`): structure real traction/team/market inputs and narrative spine (driving argument, per-slide beats, evidence mapping) before drafting (`<thread>.0.outline/outline.md`, **read-only once written**; skippable if `BRIEF.md` already has a structured outline).
- **Four parallel critics** (`deck-narrative` dims 1/7/9; `deck-market` dims 3/4; `deck-design` dim 8 against PNGs; `deck-economics` dim 10 on four pillars + perspective substrate) run alongside `deck-review`.
- **Audit** (`deck-audit`) & **Figures** (`deck-figures`).

### Pre-flight overflow lint
`deck-review` runs `uv run --project .anvil python -c "from anvil.lib.marp_lint import lint_deck"`. `severity: error` blocks advance (`Slide overflow (lint)`); `<!-- anvil-lint-disable: slide-content-overflow -->` downgrades to `info` (`references/skill-details.md`).

### Post-render auto-shrink detector (optional extra)
`anvil.skills.deck.lib.auto_shrink_detector` (requires `uv pip install -e .[auto_shrink]`) checks 2-of-3 peer-class margin/area signals; graceful-skips when extras or `deck.pdf` are missing.

### Post-render text-layer-completeness gate (issue #983)
`anvil.skills.deck.lib.text_layer_completeness` verifies via `pdftotext` that each slide's last checkable source line appears on its rendered PDF page (works on singletons; escape hatch `<!-- anvil-lint-disable: text-layer-completeness -->`).

## Asset generation — hybrid policy

Deterministic paths (`mmdc` Mermaid, Matplotlib, `<thread>/assets/`) are default (`deterministic-only`). Generative imagery is **opt-in** via `imagery_policy: generative-eligible` (or `.anvil/config.json` `deck.imagegen.default_policy`): `deck-imagegen` (`commands/deck-imagegen.md`) invokes a consumer adapter (`commands/deck-imagegen-adapter.md`), writes `<thread>.{N}/assets/generated/` + `_prompts.json`, and `deck-design` checks additive-ness (#547).

### Fabrication-attribution contract (generative-eligible only — non-waivable)
Every `assets/generated/<slot>.png` reference requires attribution in alt-text (`concept render`, `aspirational mockup`, `illustrative scene`), forbids documentary-truth claims (`product screenshot`, `actual photo`, etc.), and requires visible on-slide attribution for load-bearing slides (`commands/deck-draft.md`, `anvil/skills/deck/lib/imagegen_phrases.py`, enforced in `deck-audit` Phase 3G / #188). The contract is non-waivable even when `default_policy` is set.

## Output format

Primary source: **Marp markdown** (`deck.md`, `speaker-notes.md`, `deck.pdf`, optional `deck.pptx`, theme `assets/anvil-deck.css`, presets `assets/imagery-style-presets.md`; see `references/skill-details.md` for comparison table).

### Math and inline HTML
`templates/deck.md.j2` and `anvil/lib/marp/config.yml` pin `math: mathjax` and `html: true`. Diagrams must pre-render to PNG via `mmdc` (`assets/marp-renderer.md`).

## Progress tracking

Per `anvil/lib/snippets/progress.md` (shallow merge, file-existence validation):

```json
{
  "version": 1,
  "thread": "<thread>",
  "phases": {
    "draft":   { "state": "done", "started": "<ISO>", "completed": "<ISO>" },
    "figures": { "state": "done", "started": "<ISO>", "completed": "<ISO>" }
  },
  "metadata": {
    "iteration": 1,
    "max_iterations": 4,
    "iteration_cap_rationale": null
  }
}
```

## Rubric

See `rubric.md` for the 10-dimension /49 schema, ≥43 threshold, and five critical-flag conditions.

## Defaults and overrides

Override via `.anvil/skills/deck/`: `voice.md`, `rubric.overrides.md`, `templates/<their-theme>.css` (porting guide at `anvil/lib/snippets/brand-theme-porting.md`, starter `anvil/lib/marp/brand-theme-starter.css`, capacity comment `/* @anvil-capacity ... */` for step 5b), and `commands/deck-imagegen*.md`.

## Per CLAUDE.md

Inline helpers are acceptable; shared multi-skill logic lives in `anvil/lib/`. Convenience `.latest` symlinks (e.g. `deck.latest` per `anvil/lib/snippets/version_layout.md`) are invisible to digit-`N` enumeration (`anvil/lib/snippets/thread_state.md`).

## Git sync hook (opt-in, off by default)

Per `anvil/lib/snippets/git_sync.md` (`.anvil/anvil/lib/snippets/git_sync.md` in installed repos): when `.anvil/config.json` sets `git.commit_per_phase: true`, all 12 write-bearing deck commands stage only their own written dirs and commit `anvil(deck/<phase>): <thread>.{N} [<state>]` (exempt: `deck`, `deck-imagegen-adapter`, `deck-imagegen-onboarding`). Default off.
