# Work Plan

Prioritized roadmap generated from current GitHub label state. Maintained by the Guide triage agent.

---

<!-- guide:plan-body:start -->
_Generated: 2026-12-21T23:44:07Z (snapshot; compare against live labels)_
## Operator Attention: Merge-Risk-Hold Pileup

Judge-approved PRs under a hold (`loom:blocked` or `loom:operator`) — a human merge decision, or the prerequisite shown, is missing.

_None._

## Very Important

`loom:very-important` (one counts per workspace); every stage takes these first.

- **#1628**: Protect diff inputs when exporting HTML
- **#1637**: install-anvil.sh: a file a consumer adds under .anvil/skills/<skill>/ freezes that skill, and --force deletes the file

## Important

`loom:important`; taken before unlabelled work.

- **#1396**: paper-review: add a reader-flow lens (define-before-use, one name per concept, body order vs intro roadmap, figure proximity) *(held)*
- **#1441**: paper-review reader-flow lens: clause-2 recurrence not clearly below noise floor (antenna, transmon, motor) *(held)*
- **#1694**: anvil:diff --out can still overwrite an unselected version dir of the same thread *(held)*

## Ready

Human-approved issues (`loom:issue`) ready for implementation — excluding held (`loom:blocked`/`loom:operator`/`loom:frozen`), `loom:building`, and issues with an open linked PR (native admission `OPEN_PR`; listed under Issues with Open PRs).

- **#1680**: Derive a chapter's state from its review and audit siblings in the project-book report: the audited memoir example reads DRAFTED

## Issues with Open PRs (Not Dispatchable)

`loom:issue` issues an open linked PR already holds — native admission would refuse them (`OPEN_PR`); listed with the PR and its stage, not counted above.

_None._

## In Progress

Issues currently being built (`loom:building`).

- **#1616**: Protect edited skill bodies when switching a copy install to a channel that retired the skill
- **#1617**: Resume a memoir audit from whichever audit sibling is missing
- **#1618**: Remove obsolete skill registrations when re-linking a consumer to another channel
- **#1628**: Protect diff inputs when exporting HTML
- **#1630**: Use the stated advance threshold when reading a prose scorecard
- **#1637**: install-anvil.sh: a file a consumer adds under .anvil/skills/<skill>/ freezes that skill, and --force deletes the file
- **#1644**: Remove four never-read module constants: two list chart prefixes the report grounding critic does not accept
- **#1645**: Show the selected revision’s review in the version diff
- **#1648**: Select the artifact body before comparing deck revisions
- **#1651**: Anchor diff review notes to the file named in the evidence span
- **#1654**: Require a PDF before the render gate reports a successful compile
- **#1662**: Detect two reference files mapped to the same project-share destination
- **#1663**: Show edits to included TeX sections when comparing paper revisions
- **#1666**: Keep consumer-modified skills in the set resync refreshes and anvil:help lists
- **#1667**: Find the thread-named TeX body when spec-review checks quoted evidence
- **#1668**: Read inventive features from a BRIEF written by ip-uspto-intake when ip-search derives its queries
- **#1669**: Keep report.md when migrating a report thread, and stop project-scout calling adopted report projects legacy
- **#1670**: Make the deslop changes.diff apply when the source or cleaned text has no final newline or uses CRLF
- **#1671**: Skip the predecessor scan when anvil:diff receives an explicit --from revision
- **#1672**: Ignore commented-out markers and macros in the spec constant gate: the shipped template fails it
- **#1674**: Give each deslop input its own scratch thread: two files with the same name overwrite each other's output
- **#1677**: Read audit siblings in the shared review loader: every example audit fails to load today

## PRs Awaiting Review

PRs waiting on Judge (`loom:review-requested`).

- **#1624**: fix: refuse --link over an edited body of a channel-retired skill
- **#1643**: fix(diff): refuse --out destinations that are inputs of the diff
- **#1664**: fix(diff): prefer fixed body names over file size in versions diff
- **#1665**: fix(diff): place review notes by the file their evidence span names
- **#1684**: fix: fail the render gate when a compile produces no PDF
- **#1685**: fix(deslop): give same-named inputs separate scratch threads
- **#1689**: fix(diff): compare a TeX paper revision over its whole include tree
- **#1695**: fix: keep report.md when migrating report threads
- **#1697**: refactor: remove never-read module constants
- **#1698**: fix: load audit siblings in the shared review loader as unscored reviews
- **#1700**: fix(spec): constant gate ignores commented-out markers and macros

## Approved (Awaiting Merge)

PRs that passed review (`loom:pr`); unmarked PRs are queued for Champion auto-merge, PRs marked `*(held …)*` are not (the hold decides).

_None._

## Proposed

Issues carrying `loom:curated`.

- **#1396**: paper-review: add a reader-flow lens (define-before-use, one name per concept, body order vs intro roadmap, figure proximity) *(curated)* *(held)*
- **#1441**: paper-review reader-flow lens: clause-2 recurrence not clearly below noise floor (antenna, transmon, motor) *(curated)* *(held)*

## Proposed (Architect / Hermit)

- **#1613**: Remove staged-chapter placeholder scan from project-book compile: contradicts its own comment and the build-does-not-block contract *(hermit)* *(held)*
- **#1619**: Remove the pdf2image fallback from render_pdf_to_pngs: it runs only when pdftoppm is missing, and pdf2image needs pdftoppm *(hermit)* *(held)*
- **#1620**: Remove the deck and slides marp_lint.py re-export shims: no importer outside their own identity tests *(hermit)* *(held)*
- **#1631**: Remove two unread ip-uspto asset templates: each says a command consumes it, and neither command ever has *(hermit)* *(held)*
- **#1656**: Remove the hand-rolled YAML fallback from the two project detectors: pyyaml cannot be missing, and it runs only on invalid YAML *(hermit)* *(held)*
- **#1659**: Remove apply_overrides from the slides editorial-overrides helper: nothing calls it, and the vision review schema rejects its output *(hermit)* *(held)*
- **#1673**: Remove the html extra from pyproject.toml: no code imports weasyprint, and neither generated install declares the extra *(hermit)* *(held)*
- **#1681**: Remove the shared XeLaTeX render path (latex_render.py, anvil-doc.cls): no command calls it, and the BRIEF schema has no pdf_output key *(hermit)* *(held)*

## Epics

_None._

## Backlog Balance

| Bucket | Count |
|------|-------|
| Operator merge-risk holds | 0 |
| Very important | 2 |
| Important | 3 |
| Ready (`loom:issue`, net of holds/building/open-linked-PRs) | 1 |
| In Progress (`loom:building`) | 22 |
| Held, no other bucket | 3 |
| PRs awaiting review | 11 |
| Approved PRs awaiting merge | 0 |
| Curated | 2 |
| Architect / Hermit proposals | 8 |
| Active epics | 0 |
<!-- guide:plan-body:end -->

## How this file is maintained

The Guide triage agent should refresh this file when:

- A new issue enters `loom:triage` (add to triage queue with notes).
- An issue is promoted to `loom:issue` (move to "Ready for Work").
- A builder claims an issue (`loom:issue` → `loom:building`; move to "In Progress").
- A PR merges and the issue closes (remove from this file; add to `WORK_LOG.md`).
- The operator adds or removes `loom:operator-priority` (Guide only reads it).
- Stale issues need re-prioritization.

If the file is more than a week stale and the open-issues backlog has changed, regenerate from current label state. Freshness is recorded by git history, not an in-file stamp.
