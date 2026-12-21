# Work Plan

Prioritized roadmap generated from current GitHub label state. Maintained by the Guide triage agent.

---

<!-- guide:plan-body:start -->
_Generated: 2026-12-21T21:59:14Z (snapshot; compare against live labels)_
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
- **#1634**: Check included TeX sections before clearing paper dependencies or comparing quoted numbers
- **#1646**: Read included LaTeX auxiliary files in the paper float-proximity check
- **#1649**: version-bump-gate false FAIL when a PR branch is behind pull_request.base.sha
- **#1661**: List only packaged PDFs in the project-share export index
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
- **#1634**: Check included TeX sections before clearing paper dependencies or comparing quoted numbers
- **#1637**: install-anvil.sh: a file a consumer adds under .anvil/skills/<skill>/ freezes that skill, and --force deletes the file
- **#1639**: Call the unreachable-citation detector from report-audit step 10: the rule is restated in prose there, and ANVIL_FETCH_TOOL reaches no audit run
- **#1644**: Remove four never-read module constants: two list chart prefixes the report grounding critic does not accept
- **#1645**: Show the selected revision’s review in the version diff
- **#1646**: Read included LaTeX auxiliary files in the paper float-proximity check
- **#1648**: Select the artifact body before comparing deck revisions
- **#1649**: version-bump-gate false FAIL when a PR branch is behind pull_request.base.sha
- **#1651**: Anchor diff review notes to the file named in the evidence span
- **#1654**: Require a PDF before the render gate reports a successful compile
- **#1661**: List only packaged PDFs in the project-share export index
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

- **#1623**: fix(install): retire dropped skill registrations when re-linking
- **#1624**: fix: refuse --link over an edited body of a channel-retired skill
- **#1643**: fix(diff): refuse --out destinations that are inputs of the diff
- **#1655**: fix: scan included TeX sections in pending and numeric preflights
- **#1657**: fix(report): call the unreachable-citation detector from report-audit step 10
- **#1676**: fix(project-share): list only packaged PDFs in the export index
- **#1685**: fix(deslop): give same-named inputs separate scratch threads
- **#1688**: perf(diff): skip predecessor scan when --from names the left revision
- **#1689**: fix(diff): compare a TeX paper revision over its whole include tree
- **#1692**: fix: read ip-uspto-intake feature bullets in ip-search briefs
- **#1695**: fix: keep report.md when migrating report threads
- **#1696**: fix: keep consumer-modified skills in the resync set and anvil:help
- **#1698**: fix: load audit siblings in the shared review loader as unscored reviews
- **#1699**: fix: compare installed-surface changes from the PR merge base
- **#1700**: fix(spec): constant gate ignores commented-out markers and macros
- **#1702**: fix(lib): resolve thread-named .tex bodies in version-dir checks

## Approved (Awaiting Merge)

PRs that passed review (`loom:pr`); unmarked PRs are queued for Champion auto-merge, PRs marked `*(held …)*` are not (the hold decides).

- **#1665**: fix(diff): place review notes by the file their evidence span names — closes #1651
- **#1684**: fix: fail the render gate when a compile produces no PDF — closes #1654
- **#1701**: fix(critics): use provisional rubric weights for legacy null dimensions

## Proposed

Issues carrying `loom:curated`.

- **#1396**: paper-review: add a reader-flow lens (define-before-use, one name per concept, body order vs intro roadmap, figure proximity) *(curated)* *(held)*
- **#1441**: paper-review reader-flow lens: clause-2 recurrence not clearly below noise floor (antenna, transmon, motor) *(curated)* *(held)*
- **#1649**: version-bump-gate false FAIL when a PR branch is behind pull_request.base.sha *(curated)*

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
| Important | 7 |
| Ready (`loom:issue`, net of holds/building/open-linked-PRs) | 1 |
| In Progress (`loom:building`) | 27 |
| Held, no other bucket | 3 |
| PRs awaiting review | 16 |
| Approved PRs awaiting merge | 3 |
| Curated | 3 |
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
