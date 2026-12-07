---
name: deck-review
description: General reviewer command for the deck skill. Scores rubric dimensions 2, 5, 6, 10 (problem clarity, traction/proof, team credibility, business-model & unit-economics credibility) and emits the full critic-sibling schema plus a verdict.md. The verdict aggregates sibling critic outputs against the /49 rubric (≥43 advance threshold).
---

# deck-review — General reviewer

**Role**: general reviewer (owns dims 2, 5, 6, plus dim 10 fallback when `deck-economics` is skipped; 19/49 total) and canonical verdict aggregator.
**Reads**: latest `<thread>/<thread>.{N}/` (`deck.md`, `speaker-notes.md`, `figures/`), `<thread>/BRIEF.md`, sibling critics at `N`.
**Writes**: `<thread>/<thread>.{N}.review/` (`verdict.md`, `scoring.md`, `comments.md`, `_summary.md`, `findings.md`, `_meta.json`, `_progress.json`; read-only once written).

Reference appendix (load on demand): [references/review-lints-and-templates.md](../references/review-lints-and-templates.md) (`.anvil/skills/deck/references/review-lints-and-templates.md`) — Non-Python-driver fallback, rescore-mode details, lint internals (steps 5b–5f), and `findings.md` / rubric-transition templates.

## Owned rubric dimensions

- **2 — Problem clarity** (5), **5 — Traction / proof** (5), **6 — Team credibility** (4), **10 — Business-model & unit-economics credibility** (5; primary owner is `deck-economics` per `rubric.md`, `deck-review` acts as fallback when `deck-economics` is skipped; aggregator takes mean of non-null contributions).
- Other dims scored by specialists (`deck-narrative` 1/7/9 — including dim 9 plain-language teaching vs padding per `plain_language.md`; `deck-market` 3/4; `deck-design` 8; `deck-economics` 10).

## Inputs

- **Thread slug** (positional argument) and latest `<thread>.{N}/deck.md`.
- **Rubric**: `anvil/skills/deck/rubric.md` (10 dims, /49, ≥43/49 threshold, five critical flags) + `.anvil/skills/deck/rubric.overrides.md`.
- **Optional per-doc `rubric_overrides`** (issue #393): on `documents:` in the project-level `BRIEF.md` (parent of the thread root), loaded via `anvil/lib/project_brief/loader.py::load_rubric_overrides_for_slug`.
- **Sibling critics at `N`**: `.narrative/`, `.market/`, `.design/`, `.economics/` `_summary.md` files.
- **Optional `--rescore-mode <rescore-id>` flag** (issue #368): re-routes `staged_sidecar` to `<thread>.{N}.review.rescore-<rescore-id>/`, reads prior rubric from `<thread>.{N}.review/_meta.json` (NOT `<thread>.{N-1}.review/`), and stamps `_meta.json` with `rescore_state: "completed"` + `rescore_id` (specialists not rescored in v0; byte-identical when unset).

## Outputs

```
<thread>.{N}.review/
  verdict.md       Aggregated decision + total /49 + critical flags + priorities
  scoring.md       Per-dimension score (owned dims) + 1–3 sentence justifications
  comments.md      Slide-level comments keyed to deck.md slides
  _summary.md      10-dim partial scorecard + `rubric`, `lint`, `rubric_overrides`, critical flags
  findings.md      Itemized findings + lint subsections + conditional ## Rubric version transition
  _meta.json       { critic: "review", role: "deck-review.md", started, finished, model, scorecard_kind: "human-verdict",
                     rubric_id: "anvil-deck-v3", rubric_total: 49, advance_threshold: 43 }
  _progress.json   Phase state (phase: review)
```

**Atomicity** (issues #350, #376): write all required files (`verdict.md`, `scoring.md`, `comments.md`, `_summary.md`, `findings.md`, `_meta.json`, `_progress.json`) via `anvil/lib/sidecar.py::staged_sidecar` into leading-dot `.<thread>.{N}.review.tmp/`, atomically renamed (`Path.rename`) to `<thread>.{N}.review/`.

## Procedure

1. **Discover state**: find highest `N` with `<thread>.{N}/deck.md`. Sweep stale staging via `anvil/lib/sidecar.py::cleanup_one_staging(<thread>.{N}.review)` (parallel-safe, issue #376). If `<thread>.{N}.review/` exists, exit early unless a sibling `_summary.md` or BRIEF `rubric_overrides` changed — in which case run `python -m anvil.lib.sidecar supersede <thread>.{N}.review` (issue #1450) first to archive to `.prior-<k>/` before re-staging.
2. **Resume check**: step 1 already cleared any partial `.tmp/`; if a legacy pre-#350 `<thread>.{N}.review/` lacks `verdict.md`, delete and re-review.
3. **Open the staged sidecar**: invoke `anvil/lib/sidecar.py::staged_sidecar(final_dir=<thread>.{N}.review, required_files=["verdict.md", "scoring.md", "comments.md", "_summary.md", "findings.md", "_meta.json", "_progress.json"])`. Write all outputs inside staging (`_progress.json` last). Initialize `_progress.json` (`phases.review.state = in_progress`, `started = <ISO>`).
   - **Non-Python-driver ordering (fail-open, issue #645)**: (1) Primary CLI shim: `(uv run --project .anvil )python -m anvil.lib.sidecar stage|commit|cleanup <thread>.{N}.review` (pass `--required verdict.md,scoring.md,comments.md,_summary.md,findings.md,_meta.json,_progress.json` on `commit`). (2) Last resort when `python`/`uv` is unavailable: `rm -rf .<thread>.{N}.review.tmp/`, `mkdir`, write all files (`_progress.json` last), verify count via `ls -1`, atomic `mv`, and stamp `"atomicity_fallback": "manual-mv"` in `_meta.json`. If a harness rejects output filenames on Write, use the Bash-heredoc fallback per `anvil/lib/snippets/critics.md` §"Orchestrator output-file guard collisions" (`references/review-lints-and-templates.md`).
4. **Initialize `_meta.json`**: `critic: "review"`, `role: "deck-review.md"`, `started`, `model`, `scorecard_kind: "human-verdict"`, `rubric_id: "anvil-deck-v3"`, `rubric_total: 49`, `advance_threshold: 43`. Cache `prior_rubric_id` from `<thread>.{N-1}.review/_meta.json` if present (else `None`).
   - **When `--rescore-mode <rescore-id>` is set (issue #368)**: re-derive `final_dir` to `<thread>.{N}.review.rescore-<rescore-id>`, re-target prior lookup to `<thread>.{N}.review/_meta.json` (NOT `<thread>.{N-1}.review/`), and stamp `rescore_state: "completed"` + `rescore_id: "<rescore-id>"` without mutating `<thread>.{N}.review/`.
5. **Read inputs**: `<thread>.{N}/deck.md`, `speaker-notes.md`, `<thread>/BRIEF.md`, `figures/`, and sibling `_summary.md` files at `N`.
5b. **Run pre-flight overflow lint (source-side)**: for non-default themes resolve capacity geometry via `anvil.lib.marp_lint.geometry_from_theme_contract` (`brand-theme-porting.md`); invoke `uv run --project .anvil python -c "from anvil.lib.marp_lint import lint_deck; print(lint_deck('<thread>.{N}/deck.md'))"` (sizing-aware for `bg`/`h:`/`w:`, #562; `<!-- anvil-lint-disable: slide-content-overflow -->` escape hatch). On `ImportError`, log `lint=unavailable` and `lint.ran = false` (#375). Cache `LintResult` and `lint.errors > 0`.
5c. **Run silent-Marp-auto-shrink lint (post-render, optional, #102/#562/#965)**: invoke `anvil.skills.deck.lib.auto_shrink_detector::detect_auto_shrink(<thread>.{N}/deck.pdf, <thread>.{N}/deck.md)` (2-of-3 peer-class composite; skips singleton classes by design per `TestF3_SingletonClassNeverFlagged` — cross-checking against peer medians avoids tautology; an absolute-margin floor for singletons like `justify-content: center` or `bg right:` was considered and rejected). If step 5b flagged `slide-content-overflow` on a skipped class (`skipped_classes`), compute `uncrosscheckable_singletons` (NOT a new gate) and route resolution to `deck-vision` v1 `vertical_overflow` + `anvil-lint-disable: slide-content-overflow` via `deck-revise.md` step 7c (NOT a manual look at the rendered PDF — never hand-confirm against the PDF yourself). Graceful-skip on missing `[auto_shrink]` deps or missing `deck.pdf` (appending unverified error count if step 5b had errors, #622); on `ImportError`, log `module not importable` / `lint=unavailable`.
5d. **Run deck↔memo parity lint (Phase A, warning-only, #200/#553/#623/#914)**: discover highest `M` of sibling `<memo-thread>/<memo-thread>.{M}/memo.md` under project root (else `None` → graceful skip) and invoke `anvil.skills.deck.lib.parity_lint::lint_deck_memo_parity`. Warning-only in v0 (never sets `lint_critical_flag`; escape hatch `<!-- anvil-lint-disable: deck_memo_parity -->`). Promotes economic tokens (`ECONOMIC_CONTEXT_VOCABULARY`) to `only_in_memo_economic` unless matched in `figures/src/*.csv` (`_extract_figure_corpus`, `_strip_token_numeric`, #623) or project BRIEF `quarantine:` (`only_in_memo_quarantined`; deck occurrences emit `quarantine_violation`, #914; literal tokens only — derived forms need manual check).
5e. **Load `rubric_overrides` (issue #393)**: invoke `anvil/lib/project_brief/loader.py::load_rubric_overrides_for_slug(<project_dir>, <slug>)` where `<project_dir>` is the parent of the thread root. An empty `RubricOverrides` (missing/malformed BRIEF or no `rubric_overrides:`) is byte-identical to pre-#393. Cache `calibrations` (`dim_N_calibration`), `waivers` (`dim_N_waiver`, non-empty rationale mandatory), and `unknown_keys`.
5f. **Run post-render text-layer-completeness lint (post-render, #983)**: invoke `anvil.skills.deck.lib.text_layer_completeness::check_text_layer_completeness(<thread>.{N}/deck.pdf, <thread>.{N}/deck.md)` via `pdftotext` (`error` blocks advance; escape hatch `<!-- anvil-lint-disable: text-layer-completeness -->`; graceful-skips on missing `pdftotext` or `deck.pdf`; on `ImportError` log `module not importable`). ORs into `lint_critical_flag = (lint.errors > 0) or (lint.auto_shrink.errors > 0) or (lint.text_layer_completeness.errors > 0)`.
6. **Score owned dimensions** (2, 5, 6, 10):
   - **Quoted-evidence requirement (issue #464 / #475)**: each owned dimension's justification MUST embed ≥1 **verbatim quote from `deck.md`** in inline `"..."` + location anchor (`("..." — §2.1)`), per `anvil/lib/snippets/rubric.md` §"Dimension scoring guidance" rule 1 (`no instance of <X> found` allowed at full weight; **Elision with `...` / `…` is permitted** within `ELISION_WINDOW_CHARS`).
   - **Dim 2 — Problem clarity** (0–5) & **Dim 5 — Traction / proof** (0–5): Cross-check every number against `BRIEF.md` (unattested → `Fabricated traction`).
   - **Dim 6 — Team credibility** (0–4): Cross-check every bio against `BRIEF.md` (unattested → `Fabricated team credentials`).
   - **Dim 10 — Business-model & unit-economics credibility** (0–5): verify concrete revenue mechanic, pricing basis, unit margin, counterparty CAC/sales cycle, sensitivity, and check `Incoherent or absent business model` (`incoherent_or_absent_business_model`; `deck-economics` primary, `deck-review` fallback). **Perspective substrate**: cited `candidates.md` pricing/margin/rev-share entries yield a substrate-backed ceiling lift; absent perspective sibling skips gracefully with **no new deduction** (`rubric.md` §"Perspective substrate (dims 3, 4, 10)").
   - **Dim 5 + Dim 6 refs back-check sub-step (issue #166)**: binds to dim 5 (traction-bearing) and dim 6 (team-bearing); enumerate `<thread>/refs/` source-of-truth materials (`SKILL.md` §"Source-of-truth materials"). Back-check at least one claim per on-topic source-of-truth refs-document type present in `comments.md` (`VERIFIED` / `UNVERIFIED` [-1 pt] / `CONTRADICTED` [-2 pts + critical-flag candidate: `Fabricated traction` / `Fabricated team credentials`] / `NOT-IN-REFS`); inactive (falls back to BRIEF-only) when none present. **Finding hygiene (#749)**: applying the same refs back-check discipline, look up every `refs/<file>` location before citing it (`deck-revise` relies on it).
7. **Identify critical flags**: `Fabricated traction`, `Fabricated team credentials`, `Incoherent or absent business model` (`incoherent_or_absent_business_model`; `deck-economics` primary, `deck-review` fallback), plus open-ended investor-disqualifier (and lint errors). **Critical flags are NOT waivable** (waivers remove scoring weight only; e.g. a fabricated bio on waived dim 6 still raises `Fabricated team credentials`).
8. **Write `scoring.md`**: markdown table `# | Dimension | Weight | Score | Justification` for owned dims 2, 5, 6, 10. Before writing, apply `dim_N_calibration` suffixes via `anvil/lib/rubric_overrides_suffix.py::apply_calibration_to_justification` (`"calibration applied: <verbatim override text>"`); waived dims are still scored observationally and noted.
8b. **Validate quoted evidence (deterministic, write-time self-check, issue #464 / #475)**: invoke `uv run --project .anvil python -m anvil.lib.evidence_check <thread>.{N}/ --scoring <staging dir>/scoring.md`. Unowned `null`/`n/a` rows are skipped. Fix any `missing_evidence` or `fabricated_evidence` findings before exiting staging. Advisory self-check only; never alters existing review dirs.
9. **Write `_summary.md`** (JSON-in-markdown with `rubric`, `dimensions`, `lint`, `rubric_overrides`, `critical_flag`, `critical_flag_notes`):

   ```markdown
   # Review summary

   ```json
   {
     "critic": "review",
     "for_version": <N>,
     "rubric": {
       "id": "anvil-deck-v3",
       "total": 49,
       "advance_threshold": 43,
       "dimensions": 10,
       "prior_rubric_id": "anvil-deck-v2"
     },
     "dimensions": {
       "1_narrative_arc": null,
       "2_problem_clarity": { "score": 4, "weight": 5 },
       "3_market_size_credibility": null,
       "4_solution_differentiation": null,
       "5_traction_proof": { "score": 3, "weight": 5 },
       "6_team_credibility": { "score": 3, "weight": 4 },
       "7_ask_specificity": null,
       "8_design_polish": null,
       "9_rhetorical_economy": null,
       "10_business_model_economics": { "score": 3, "weight": 5 }
     },
     "lint": {
       "ran": true,
       "errors": 0,
       "warnings": 0,
       "errors_by_slide": [],
       "warnings_by_slide": [],
       "auto_shrink": {
         "ran": true,
         "skipped": false,
         "reason": null,
         "errors": 0,
         "warnings": 0,
         "infos": 0,
         "findings": [],
         "per_class_medians": {},
         "skipped_classes": {},
         "uncrosscheckable_singletons": [
           { "slide": 1, "layout": "title-hero", "source_side_rule": "slide-content-overflow" }
         ]
       },
       "deck_memo_parity": {
         "ran": false,
         "memo_sibling": null,
         "reason": "no memo sibling found at portfolio root; parity check inactive",
         "warnings": 0,
         "infos": 0,
         "only_in_memo": [],
         "only_in_deck": [],
         "only_in_memo_economic": [],
         "only_in_memo_quarantined": [],
         "quarantine_violations": [],
         "warnings_by_token": [],
         "infos_by_token": []
       },
       "text_layer_completeness": {
         "ran": true,
         "skipped": false,
         "reason": null,
         "errors": 0,
         "warnings": 0,
         "infos": 0,
         "findings": []
       }
     },
     "rubric_overrides": {
       "ran": true,
       "calibrations_applied": [],
       "waivers": [],
       "waived_weight": 0,
       "unknown_keys": []
     },
     "critical_flag": false,
     "critical_flag_notes": []
   }
   ```
   ```

   (`prior_rubric_inferred: "/40-legacy"` when `prior_rubric_id == null` and prior sibling exists; omit `prior_rubric_id` on iteration 1. `lint.errors > 0` sets `critical_flag: true` with `slide_overflow_lint` / `auto_shrink_fit_compression` / `text_layer_incompleteness`; `deck_memo_parity` is observational only, and the `rubric_overrides` block does NOT participate in `critical_flag`.)
10. **Write slide-level `comments.md`**: grouped by severity (`blocker`/`major`/`minor`/`nit`), keyed to slide number + heading.
11. **Write `findings.md`**: `## Findings`, `## Lint findings`, `## Auto-shrink lint findings (post-render, optional)` (plus conditional `## Singleton-class overflow errors` naming `"refuted"`, `"CONFIRMED"`, `"not available"` outcomes for `deck-revise.md` step 7c), `## Text-layer-completeness findings (post-render, optional)`, and `## Parity-lint findings (deck↔memo, optional)` (`### Economic substance dropped from deck (load-bearing subset — issue #553)` + `### only_in_memo (full set — drift signal)`). See `references/review-lints-and-templates.md`.
12. **Aggregate verdict**: glob `<thread>.{N}.*/_summary.md`, compute mean of non-null scores per dim, take logical OR of critical flags (including 5b/5c/5f lint errors; excluding 5d `deck_memo_parity`).
    - **Waiver normalization (issue #393)**: exclude waived dims from BOTH the numerator and the denominator (`total_over_remaining = sum(non-waived dims)`, `normalized_threshold = 43 × (49 − waived_weight) / 49` via `anvil/lib/rubric_overrides_suffix.py::normalized_advance_threshold` and `meets_normalized_threshold` — exact fraction, do NOT round, e.g. `43 × 45/49 = 1935/49 ≈ 39.49`). **`_meta.json` stamping stays NOMINAL** (`rubric_total: 49`, `advance_threshold: 43`). Critical flags remain unwaivable.
    - `advance = (total_over_remaining >= normalized_threshold) AND (no critical flag)`.
    - **Append `score_history` row (issue #346)**: `{iteration: <N>, total: <aggregated-total>, threshold: 43, rubric_id: "anvil-deck-v3"}` in `<thread>.{N}/_progress.json.metadata.score_history`.
12b. **Emit `## Rubric version transition` in `findings.md` (issue #346)**: when `prior_rubric_id` differs from `"anvil-deck-v3"` or prior sibling lacks `rubric_id` (`/40-legacy`), append `## Rubric version transition` (`references/review-lints-and-templates.md`); omit when matching or on iteration 1.
13. **Write `verdict.md`**: `Total: XX / 49`, `Decision: advance: true|false`, critical flags, dimension summary table (naming `economics (primary) / review (fallback)` on dim 10), top revision priorities. When waivers apply, emit waiver-normalized header + `## Waived dimensions` quoting each waiver rationale verbatim.
14. **Update `_meta.json`**: `finished: <ISO>`.
15. **Update `_progress.json` and commit sidecar**: write `phases.review.state = done`, `completed = <ISO>` last in staging, then exit `staged_sidecar` (verifies manifest and atomically renames `.<thread>.{N}.review.tmp/` → `<thread>.{N}.review/`).
16. **Report**: one-line status with `<thread>.{N}.review/`, owned/aggregated totals, `advance`, and critical flags.

## Idempotence and resumability

Completed review is never re-run in place (use `sidecar supersede` if siblings or `rubric_overrides` changed); crashed runs recover via step 1 cleanup.

## Notes for the reviewer agent

Be honest (`"would I take a meeting based on this?"`), cross-check every traction/bio claim against `BRIEF.md`, reserve critical flags for disqualifiers, write actionable slide comments, and never resolve overflow errors by looking at the PDF yourself (route singleton-class errors to `deck-vision` v1 `vertical_overflow`).

## `_progress.json` snippet (review sibling)

Per `anvil/lib/snippets/progress.md` and `scorecard_kind.md` (`"scorecard_kind": "human-verdict"`):

```json
{
  "version": 1,
  "thread": "<slug>",
  "for_version": <N>,
  "phases": {
    "review": { "state": "done", "started": "<ISO>", "completed": "<ISO>" }
  }
}
```

## Git sync (opt-in, off by default)

Per `anvil/lib/snippets/git_sync.md` (`.anvil/anvil/lib/snippets/git_sync.md` in an installed consumer repo): if `.anvil/config.json` exists and `git.commit_per_phase` is `true`, end this phase: stage only the dirs this phase wrote, commit as `anvil(<skill>/<phase>): <thread>.{N} [<state>]`, push if `git.push` is `true`. Git failures warn and continue — never fail the phase. When the config or knob is absent, skip this step entirely (default off).

This phase's specifics:
- **Ordering**: after the staged-sidecar atomic rename (issue #350) lands `<thread>.{N}.review/`.
- **Staging target**: ONLY `<thread>.{N}.review/`.
- **Commit**: `anvil(deck/review): <thread>.{N} [REVIEWED]`.
