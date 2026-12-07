# deck-review — Pre-Flight Lints, Sidecar Fallbacks & Output Templates

Detailed lint contracts, Non-Python-driver sidecar fallbacks, `--rescore-mode` details, and `findings.md` / `verdict.md` templates for `deck-review`. The primary execution procedure lives in [commands/deck-review.md](../commands/deck-review.md).

## Non-Python-driver sidecar fallback & `--rescore-mode` details (steps 3–4)

### CLI shim & manual `mv` fallback (issue #645)
1. **Primary — `python -m anvil.lib.sidecar` CLI shim** (prefix `uv run --project .anvil` in installed repos):
   - `cleanup <thread>.{N}.review` — parallel-safe `.tmp` sweep (step 1, issue #376).
   - `supersede <thread>.{N}.review` — archives stale review to `.review.prior-<k>/` when sibling `_summary.md` or BRIEF `rubric_overrides` changed (issue #1450).
   - `stage <thread>.{N}.review` → write all 7 required files (`verdict.md`, `scoring.md`, `comments.md`, `_summary.md`, `findings.md`, `_meta.json`, `_progress.json`) into staging → `commit <thread>.{N}.review --required verdict.md,scoring.md,comments.md,_summary.md,findings.md,_meta.json,_progress.json`.
2. **Last resort — manual `mv`-based staging** (when `python`/`uv` is unavailable):
   - Sweep leftover `rm -rf .<thread>.{N}.review.tmp/`.
   - `mkdir .<thread>.{N}.review.tmp/`, write all required files (`_progress.json` last), verify file count via `[ "$(ls -1 .<staging-dir> | wc -l)" -eq 7 ]`, atomically `mv .<thread>.{N}.review.tmp <thread>.{N}.review`, and stamp `_meta.json` with `"atomicity_fallback": "manual-mv"`.
   - (If an orchestrator harness blocks `Write` on `verdict.md`/`scoring.md`/`comments.md`/`findings.md`, use a Bash heredoc into staging per `anvil/lib/snippets/critics.md`.)

### `--rescore-mode <rescore-id>` details (issue #368)
- Re-derives `final_dir` to `<thread>.{N}.review.rescore-<rescore-id>` (`staging_path_for` yields `.<thread>.{N}.review.rescore-<rescore-id>.tmp/`).
- Reads `prior_rubric_id` from `<thread>.{N}.review/_meta.json` (falling back to `--legacy-rubric` when pre-#346).
- Stamps `_meta.json` with `rescore_state: "completed"`, `rescore_id: "<rescore-id>"` (overwriting `"scheduled"`), and preserves/adds `rescore_source: "anvil:rubric-rebackport"`.
- Specialist siblings are read for aggregation but NOT rescored in v0; `<thread>.{N}.review/` is never mutated.

## Pre-flight & post-render lint details (steps 5b–5f)

- **Step 5b (`marp_lint`)**: for non-default themes, call `geometry_from_theme_contract('.anvil/skills/deck/templates/<theme>.css')` (`brand-theme-porting.md`); absence/malformed block falls back to default `Geometry()`, and `contract.warnings` logs as info in `findings.md`. Sizing-aware (`bg`, `h:NNNpx`, `h:N%`, `w:N`, #562). Escape hatch: `<!-- anvil-lint-disable: slide-content-overflow -->`. On `ImportError`, log `lint=unavailable (module not importable: <msg>)` and `lint.ran = false`.
- **Step 5c (`auto_shrink_detector`, #102/#562/#965)**: 2-of-3 composite over peer-class bottom margin (>1.5× median & >0.18), top margin (>1.5× & >0.10), content area (<0.75× median). Singleton classes are skipped by design (`min_peers_per_class=3`; absolute floor rejected in #965 because `section.title`/`section.ask` center vertically and background images saturate `_content_bbox`). Compute `uncrosscheckable_singletons` (`{slide, class_name, source_side_rule}`) when step 5b flagged an error on a skipped singleton class; route resolution to `deck-vision` v1 `vertical_overflow` (never manual PDF inspection). Missing `[auto_shrink]` deps or missing `deck.pdf` graceful-skips; if step 5b had `N > 0` errors, append `" N source-side overflow error(s) are unverified — the post-render check that would confirm or refute them did not run."` (#622).
- **Step 5d (`parity_lint`, #200/#553/#623/#914)**: discovers highest `M` of `<memo-thread>/<memo-thread>.{M}/memo.md` under project root (else `None` → graceful skip). Phase A ships at `warning` severity (never sets `lint_critical_flag`). Escape hatch: `<!-- anvil-lint-disable: deck_memo_parity -->`. Promotes `money`/`percent`/`unit_int` within ±3 lines of `ECONOMIC_CONTEXT_VOCABULARY` to `only_in_memo_economic` (additive over `only_in_memo`), skipping tokens whose `_strip_token_numeric` appears in `figures/src/*.csv` (`_extract_figure_corpus`, #623) or project BRIEF `quarantine:` (`_extract_quarantine_corpus` → `only_in_memo_quarantined`, #914). Any quarantined token in `deck.md` raises `quarantine_violation` (literal tokens only; derived forms need manual check).
- **Step 5f (`text_layer_completeness`, #983)**: runs `pdftotext <deck.pdf> -`, normalizes Unicode `Zs` spaces, and checks each slide's last checkable line appears on its rendered page (`error` severity, blocks advance; works on singletons). Escape hatch: `<!-- anvil-lint-disable: text-layer-completeness -->`. Graceful-skips on missing `pdftotext` or `deck.pdf`; logs `lint=unavailable` on `ImportError`.

## `findings.md` subsection templates (steps 11, 12b)

Always emit `## Lint findings`, `## Auto-shrink lint findings (post-render, optional)`, `## Text-layer-completeness findings (post-render, optional)`, and `## Parity-lint findings (deck↔memo, optional)` (with `_No ... findings._` or `_Skipped: <reason>._` when clean/skipped). Emit `## Singleton-class overflow errors (uncrosscheckable by the post-render detector)` when `uncrosscheckable_singletons` is non-empty:
- Vision sibling v1 clean → `Vision cross-check: <thread>.{N}.vision/_review.json — v1 vertical_overflow reports no finding on Slide S (source-side error refuted; escape hatch justified for deck-revise).`
- Vision sibling v1 finding → `Vision cross-check: <thread>.{N}.vision/_review.json — v1 vertical_overflow reports "<finding text>" on Slide S (source-side error CONFIRMED; fix the slide, escape hatch NOT justified).`
- Vision sibling absent → `Vision cross-check: not available — no <thread>.{N}.vision/ sibling at this version. Run deck-vision on <thread>.{N} before the next deck-revise, or fix the slide per the source-side lint. The escape hatch is NOT justified without a rendered-side cross-check.`

Under `## Parity-lint findings (deck↔memo, optional)`, include `### Economic substance dropped from deck (load-bearing subset — issue #553)` (`only_in_memo_economic`) and `### only_in_memo (full set — drift signal)`.

### `## Rubric version transition` templates (step 12b, issue #346)
Emit in `findings.md` when `prior_rubric_id` differs from `"anvil-deck-v3"` or prior sibling lacks `rubric_id` (`/40-legacy`); omit when matching or on iteration 1:
- **`anvil-deck-v2` → `anvil-deck-v3`**: note `/44 (≥39) → /49 (≥43)` (dim 10 *Business-model & unit-economics credibility*, weight 5, added); treat prior score as advisory and re-anchor on `≥43/49`.
- **`anvil-deck-v1` → `anvil-deck-v3`**: note `/40 (≥35) → /49 (≥43)` (dim 9 + dim 10 added).
- **Legacy pre-#346 (`/40-legacy`)**: note unstamped `/40-legacy → /49 (≥43)`.
