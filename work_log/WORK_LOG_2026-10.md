# Work Log Archive — 2026-10

Sections moved byte-for-byte from [WORK_LOG.md](../WORK_LOG.md) by `loom-daemon work-docs archive`.

### 2026-10-26

- **PR #1415**: chore(deps): update pydantic requirement from >=2.13.5 to >=2.14.1

### 2026-10-24

- **PR #1412**: fix: parse float_proximity aux entries without hyperref label group
- **Issue #1408** (closed): float_proximity: docstring claims lof/lot parsing works without hyperref, but the regex needs hyperref's 4th group
- **PR #1403**: feat(paper): add float-proximity pre-flight from compiled PDF/aux
- **Issue #1398** (closed): paper: float-proximity check from compiled PDF/aux
- **PR #1410**: fix(install): pin pydantic>=2.13.5 in consumer pyproject and derive test pins from source
- **PR #1407**: feat(numeric_consistency): flag quoted-number variants and unbridged headline pairs
- **PR #1406**: feat(paper): add reader_flow_lint define-before-use and roadmap-order lint
- **PR #1404**: feat(paper-revise): numeral-multiset invariant and reworded-caveats list
- **PR #1402**: feat(paper): add fresh-context reader-flow lens to paper-review
- **Issue #1409** (closed): install-anvil.sh pins pydantic>=2.13.4 in consumer pyproject; Anvil itself requires >=2.13.5
- **Issue #1401** (closed): paper: define-before-use and roadmap-order lint (reader_flow_lint)
- **Issue #1400** (closed): paper-revise: numeral-multiset pin + reworded-caveats list
- **Issue #1399** (closed): numeric_consistency: quoted-number variant check
- **Issue #1397** (closed): paper-review: reader-flow lens subagent + dim 7 checks

### 2026-10-21

- **PR #1394**: Bump Repo Skills 0.24.3 -> 0.24.7

### 2026-10-20

- **PR #1390**: fix: carry real skill description in Codex registration shims
- **Issue #1389** (closed): Preserve skill purpose descriptions in generated Codex registrations

### 2026-10-16

- **PR #1378**: feat(slides): honor BRIEF editorial_overrides in review and vision critics
- **Issue #1373** (closed): slides: BRIEF editorial_overrides so critics report operator-overridden findings as info instead of re-flagging
- **PR #1375**: feat(slides): add --polish/--reject paths to slides-revise
- **Issue #1369** (closed): slides-revise: port memo's operator-directed paths (`--polish` / `--reject`) and record operator overrides so critics stop re-flagging them
- **PR #1386**: Bump Repo Skills 0.24.1 -> 0.24.3

### 2026-10-15

- **PR #1382**: test(slides): add poppler-gated real-binary test for slides-import
- **PR #1379**: feat(slides): add slides-import for externally-authored PDF decks
- **PR #1377**: feat(slides): add rehearse script mode and cap D8 without timing evidence
- **PR #1376**: fix(vision): add score anchors, palette consistency fallback, agent-as-VLM mode
- **PR #1374**: fix(slides): separate on-slide disclosure from provenance and add talk_genre
- **PR #1366**: Bump Repo Skills 0.21.6 -> 0.24.1
- **Issue #1372** (closed): Vision critic without an API key: agent-as-VLM works but drifts, and palette_adherence assumes the anvil theme
- **Issue #1371** (closed): Time-budget realism (D8) is scored inconsistently without a rehearsal, and rehearse can't time script-style notes
- **Issue #1370** (closed): Critics over-apply disclosure and hedging; slides rubric assumes a technical lecture
- **Issue #1368** (closed): slides: no import path for a deck authored outside anvil (PDF / Keynote / code-built)

### 2026-10-13

- **PR #1363**: Remove Renovate config: Dependabot takes over
- **PR #1364**: chore(deps): update pydantic requirement from >=2.13.4 to >=2.13.5
- **PR #1362**: Dependabot: render dependabot.yml from the org policy

### 2026-10-09

- **PR #1357**: fix(deps): update dependency weasyprint to >=60.2 [security]

### 2026-10-08

- **PR #1319**: Adopt Renovate dependency security policy (14-day quarantine)
- **PR #1352**: fix: split sentences after terminator plus closing quote in rhetoric_lint
- **Issue #1348** (closed): rhetoric_lint: sentence splitter inflates long-sentence density
- **PR #1351**: feat(essay): define one canonical word-count method for the length envelope
- **Issue #1349** (closed): essay: define one canonical word-count method for the length envelope

