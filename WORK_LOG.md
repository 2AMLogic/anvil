# Work Log

Chronological record of merged PRs and closed issues. Maintained by the Guide triage agent.

---

## Archives

- [2026-10](work_log/WORK_LOG_2026-10.md)
- [2026-09](work_log/WORK_LOG_2026-09.md)
- [2026-08](work_log/WORK_LOG_2026-08.md)
- [2026-07](work_log/WORK_LOG_2026-07.md)
- [2026-06](work_log/WORK_LOG_2026-06.md)
- [2026-05](work_log/WORK_LOG_2026-05.md)

## Entries

### 2026-12-28

- **PR #1781**: Update markdown-it-py requirement from >=4.0.0 to >=4.3.0
- **PR #1780**: Update pyfakefs requirement from >=6.0 to >=6.3.2
- **PR #1770**: ci: run renderer and optional dependency tests weekly
- **Issue #1763** (closed): Run the renderer and optional-extra tests on a weekly schedule: no workflow runs them today

### 2026-12-27

- **PR #1776**: feat: datasheet page-layout pre-flight; drop forced section breaks
- **PR #1774**: fix: stop rubric-block and pandoc-citation regexes from hanging
- **Issue #1775** (closed): datasheet: check page layout for stranded captions and headings, and half-empty pages
- **Issue #1773** (closed): Two regular expressions hang on malformed rubrics and memo citations

### 2026-12-26

- **PR #1771**: fix: send Mermaid CLI 12 the sizing flags it accepts
- **Issue #1769** (closed): Mermaid CLI 12 rejects the width and height options used to render diagrams

### 2026-12-25

- **PR #1623**: fix(install): retire dropped skill registrations when re-linking
- **PR #1696**: fix: keep consumer-modified skills in the resync set and anvil:help
- **PR #1706**: fix: hash and replace only the files Anvil wrote in a skill body
- **Issue #1637** (closed): install-anvil.sh: a file a consumer adds under .anvil/skills/<skill>/ freezes that skill, and --force deletes the file
- **Issue #1618** (closed): Remove obsolete skill registrations when re-linking a consumer to another channel
- **Issue #1666** (closed): Keep consumer-modified skills in the set resync refreshes and anvil:help lists
- **Issue #1747** (closed): Pilot the short Loom role prompts (promptProfile "auto")

### 2026-12-24

- **PR #1760**: fix(ip-search): require every USPTO term, report query outcomes
- **Issue #1757** (closed): ip-search: USPTO queries match any word, so results are unrelated or wrongly reported as none

### 2026-12-23

- **PR #1754**: fix: gate memo READY on the advance threshold, not advance alone
- **Issue #1752** (closed): memo: memo-revise and critics.py disagree when advance is true but the total is below threshold
- **PR #1750**: docs(research): add memo skill vs bare agent comparison harness
- **PR #1743**: feat: bump VERSION and collate changelog fragments after the merge, not in the PR
- **Issue #1708** (closed): Concurrent installed-surface PRs starve: single monotonic VERSION + one-anchor CHANGELOG serialize every surface PR
- **PR #1728**: fix(ip-search): pick the brief grammar by content, not by heading
- **Issue #1722** (closed): ip-search reads the intake bullet inventory only under a heading containing "Key"

### 2026-12-22

- **PR #1741**: refactor: remove the unused shared XeLaTeX renderer
- **Issue #1681** (closed): Remove the shared XeLaTeX render path (latex_render.py, anvil-doc.cls): no command calls it, and the BRIEF schema has no pdf_output key
- **PR #1742**: refactor(slides): remove unused editorial override helpers
- **PR #1740**: fix: reject malformed BRIEF YAML in project detectors
- **PR #1739**: refactor: remove two unread ip-uspto asset templates
- **PR #1738**: chore: remove the source-only html extra
- **PR #1734**: fix: raise RenderError for a missing pdftoppm instead of trying pdf2image
- **Issue #1659** (closed): Remove apply_overrides from the slides editorial-overrides helper: nothing calls it, and the vision review schema rejects its output
- **Issue #1656** (closed): Remove the hand-rolled YAML fallback from the two project detectors: pyyaml cannot be missing, and it runs only on invalid YAML
- **Issue #1631** (closed): Remove two unread ip-uspto asset templates: each says a command consumes it, and neither command ever has
- **Issue #1673** (closed): Remove the html extra from pyproject.toml: no code imports weasyprint, and neither generated install declares the extra
- **Issue #1619** (closed): Remove the pdf2image fallback from render_pdf_to_pngs: it runs only when pdftoppm is missing, and pdf2image needs pdftoppm
- **PR #1735**: refactor: remove deck and slides marp_lint re-export shims
- **PR #1733**: fix: stop project-book from placeholder-scanning staged chapters
- **Issue #1620** (closed): Remove the deck and slides marp_lint.py re-export shims: no importer outside their own identity tests
- **Issue #1613** (closed): Remove staged-chapter placeholder scan from project-book compile: contradicts its own comment and the build-does-not-block contract
- **PR #1731**: fix: stop audit threshold stamps from setting the composite gate
- **PR #1698**: fix: load audit siblings in the shared review loader as unscored reviews
- **Issue #1726** (closed): Decide threshold precedence when an unscored audit and a scoring review disagree
- **Issue #1677** (closed): Read audit siblings in the shared review loader: every example audit fails to load today
- **PR #1724**: docs(spec): correct constant-marker placement rule in template
- **PR #1692**: fix: read ip-uspto-intake feature bullets in ip-search briefs
- **PR #1719**: fix: refuse anvil:diff --out inside unselected version dirs
- **PR #1721**: fix: ignore per-dimension bars as legacy advance thresholds
- **PR #1700**: fix(spec): constant gate ignores commented-out markers and macros
- **Issue #1713** (closed): spec template still says "everything before the % is ignored" after the #1672 gate fix
- **Issue #1725** (closed): Consolidate the ip-search feature-section ID/measurement heuristic into one classification
- **Issue #1668** (closed): Read inventive features from a BRIEF written by ip-uspto-intake when ip-search derives its queries
- **Issue #1694** (closed): anvil:diff --out can still overwrite an unselected version dir of the same thread
- **Issue #1715** (closed): A per-dimension bar annotating the total reads as the artifact's advance threshold
- **Issue #1672** (closed): Ignore commented-out markers and macros in the spec constant gate: the shipped template fails it
- **PR #1653**: fix: read a prose scorecard against its stated advance threshold
- **PR #1718**: fix(project-book): derive a chapter's state from its critic siblings
- **Issue #1691** (closed): Legacy adapter can read a non-advance 'threshold ≥ N' as the advance cutoff
- **Issue #1630** (closed): Use the stated advance threshold when reading a prose scorecard
- **Issue #1680** (closed): Derive a chapter's state from its review and audit siblings in the project-book report: the audited memoir example reads DRAFTED
- **PR #1626**: fix(memoir): resume only missing audits for a chapter version
- **PR #1643**: fix(diff): refuse --out destinations that are inputs of the diff
- **PR #1664**: fix(diff): prefer fixed body names over file size in versions diff
- **Issue #1617** (closed): Resume a memoir audit from whichever audit sibling is missing
- **Issue #1628** (closed): Protect diff inputs when exporting HTML
- **Issue #1648** (closed): Select the artifact body before comparing deck revisions
- **PR #1697**: refactor: remove never-read module constants
- **PR #1712**: fix(diff): report an unreadable TeX section as unavailable, not added
- **PR #1684**: fix: fail the render gate when a compile produces no PDF
- **Issue #1644** (closed): Remove four never-read module constants: two list chart prefixes the report grounding critic does not accept
- **Issue #1709** (closed): Diff reports an unreadable TeX section as added or removed
- **Issue #1654** (closed): Require a PDF before the render gate reports a successful compile
- **PR #1688**: perf(diff): skip predecessor scan when --from names the left revision
- **PR #1689**: fix(diff): compare a TeX paper revision over its whole include tree
- **PR #1685**: fix(deslop): give same-named inputs separate scratch threads
- **PR #1695**: fix: keep report.md when migrating report threads
- **PR #1703**: fix(deslop): emit changes.diff that applies with CRLF or no final LF
- **PR #1687**: fix(diff): show the selected revision's review in the versions diff
- **PR #1624**: fix: refuse --link over an edited body of a channel-retired skill
- **PR #1702**: fix(lib): resolve thread-named .tex bodies in version-dir checks
- **PR #1690**: fix(project-share): refuse two source files mapped to one export path
- **Issue #1671** (closed): Skip the predecessor scan when anvil:diff receives an explicit --from revision
- **Issue #1663** (closed): Show edits to included TeX sections when comparing paper revisions
- **Issue #1674** (closed): Give each deslop input its own scratch thread: two files with the same name overwrite each other's output
- **Issue #1669** (closed): Keep report.md when migrating a report thread, and stop project-scout calling adopted report projects legacy
- **Issue #1670** (closed): Make the deslop changes.diff apply when the source or cleaned text has no final newline or uses CRLF
- **Issue #1645** (closed): Show the selected revision’s review in the version diff
- **Issue #1616** (closed): Protect edited skill bodies when switching a copy install to a channel that retired the skill
- **Issue #1667** (closed): Find the thread-named TeX body when spec-review checks quoted evidence
- **Issue #1662** (closed): Detect two reference files mapped to the same project-share destination

### 2026-12-21

- **PR #1665**: fix(diff): place review notes by the file their evidence span names
- **Issue #1651** (closed): Anchor diff review notes to the file named in the evidence span
- **PR #1699**: fix: compare installed-surface changes from the PR merge base
- **Issue #1649** (closed): version-bump-gate false FAIL when a PR branch is behind pull_request.base.sha
- **PR #1655**: fix: scan included TeX sections in pending and numeric preflights
- **Issue #1634** (closed): Check included TeX sections before clearing paper dependencies or comparing quoted numbers
- **PR #1657**: fix(report): call the unreachable-citation detector from report-audit step 10
- **Issue #1639** (closed): Call the unreachable-citation detector from report-audit step 10: the rule is restated in prose there, and ANVIL_FETCH_TOOL reaches no audit run
- **PR #1676**: fix(project-share): list only packaged PDFs in the export index
- **Issue #1661** (closed): List only packaged PDFs in the project-share export index
- **PR #1686**: fix: read included LaTeX aux files in the float-proximity check
- **Issue #1646** (closed): Read included LaTeX auxiliary files in the paper float-proximity check
- **PR #1701**: fix(critics): use provisional rubric weights for legacy null dimensions
- **PR #1704**: fix: skip "not raised" bullets when parsing legacy critical flags
- **Issue #1650** (closed): Legacy adapter counts "not raised" critical-flag bullets as raised flags
- **PR #1678**: fix: reject project-share cover paths inside the output directory
- **Issue #1652** (closed): Reject a cover note stored in the directory project-share will rebuild
- **PR #1640**: fix(project-book): tie a chapter's score and audit to the staged version
- **Issue #1629** (closed): Tie a chapter’s audited state to the version staged by project-book
- **PR #1693**: refactor(render-gate): import memo theme resolver by package path
- **Issue #1679** (closed): Remove the sys.path insert from the memo render gate: the theme resolver imports by package path, and CI cannot see a wrong path walk
- **PR #1683**: test: guard installed markdown against Antigravity read ceiling
- **Issue #1658** (closed): Add a test that keeps installed docs under Antigravity's 46,080-byte / 800-line read ceiling: nothing checks it, and deck-revise.md is 1,005 bytes below
- **PR #1682**: ci: run the uv-gated installer tests in the pytest job
- **Issue #1635** (closed): CI's pytest job has no uv, so 145 installer tests are skipped on every PR
- **PR #1675**: fix: preserve edited skill bodies before copy installs prune them
- **Issue #1647** (closed): Check for consumer edits before pruning a deselected skill in copy installs
- **PR #1641**: fix(paper): ship the measured reader-flow brief as a pinned file
- **Issue #1632** (closed): Restore the measured reader-flow lens brief in paper-review step 4j
- **PR #1660**: docs: refresh ROADMAP Next, Blocked and Done against the tracker
- **Issue #1638** (closed): Refresh ROADMAP.md Next and Blocked: three listed issues are closed and Next item 2 is done
- **PR #1642**: test(install): check the default-root dry run leaves the link root unchanged
- **Issue #1633** (closed): test_host_and_link_share_the_default_root fails wherever /opt/2amlogic exists: it asserts the link root is absent
- **PR #1622**: fix: build essay claim-ledger parsing on shared provenance parser
- **Issue #1615** (closed): Remove claim_ledger.py's copy of the provenance-table parser: build parse_claim_ledger on anvil.lib.provenance_anchor
- **PR #1627**: refactor: parse anvil-lint-disable in one shared lib module
- **Issue #1614** (closed): Consolidate anvil-lint-disable suppression parsing into one anvil/lib helper (7 identical regex copies, 8 copied functions)
- **PR #1625**: refactor(installer): remove uncalled dir_hash, repoint its comments
- **Issue #1621** (closed): Remove dead dir_hash() from install-anvil.sh: uncalled since #269, and live comments still cite it as the source of skill_hashes
- **PR #1611**: feat(paper): add multi-read union helper for reader-flow recurrence

### 2026-12-19

- **Issue #1599** (closed): Tag a release (v<VERSION>) for each version bump, so linked installs can fetch it

### 2026-12-17

- **PR #1605**: chore: bump Repo Skills from 0.26.1 to 0.29.20

### 2026-12-09

- **PR #1601**: ci(release): tag v<VERSION> on main when VERSION changes

### 2026-12-08

- **PR #1602**: docs(readme): add 2AM Logic Rig sibling table and update Loom links
- **Issue #1598** (closed): Guide docs tick hand-applied the WORK_PLAN plan-body region and hand-typed the WORK_PLAN check receipt (never-list #16436), costing the #15220 fast path
- **PR #1594**: feat(agy): add Gemini VLM/imagegen, non-blocking diff, and timeouts
- **Issue #1590** (closed): feat(agy): add Gemini/agentic VLM & imagegen backends, non-blocking diff, and render timeouts

### 2026-12-07

- **PR #1595**: refactor(skills): split 12 oversized Anvil docs below 46KB read cap
- **Issue #1591** (closed): refactor(skills): split 12 oversized Anvil skill/command/rubric files below Antigravity read cap
- **PR #1592**: feat(install): depth-1 .agents/skills links and Antigravity routing
- **Issue #1589** (closed): feat(install): use depth-1 .agents/skills links, phase-routing shims, and Antigravity command hints
- **PR #1587**: chore(deps): update pyyaml requirement from >=6.0.3 to >=6.0.4
- **PR #1586**: chore(deps): update pydantic requirement from >=2.14.3 to >=2.14.4
- **Issue #1582** (closed): slides import: every imported deck starts with an empty Marp slide
- **Issue #1559** (closed): Linked install mode: decide the override and environment model, then build it

### 2026-12-06

- **PR #1583**: fix(slides): drop the empty leading Marp slide in imported decks
- **Issue #1381** (closed): Follow-on from PR #1379: verify slides-import against real poppler output
- **Issue #1570** (closed): Live check: Claude Code subagent discovery through a linked .claude/agents/anvil directory (linked layout, #1562)

### 2026-12-05

- **PR #1580**: fix(scripts): stop pipefail grep -q races; add shellcheck guard test
- **PR #1579**: docs: refresh ROADMAP Now/Next/Blocked as of 8ab33563 and correct the audit-command migration note
- **Issue #1578** (closed): Refresh ROADMAP.md Now/Next/Blocked and correct the audit-command migration note in anvil/lib/README.md
- **Issue #1577** (closed): Fix shellcheck warnings in scripts/ (two pipefail grep -q races) and add a shellcheck guard test

### 2026-12-04

- **PR #1572**: feat: linked-mode resync, uninstall, staleness check and anvil:help
- **Issue #1563** (closed): Linked install mode (4/4): resync, uninstall, staleness check, and anvil:help support (L5/L6/L7)

### 2026-12-03

- **PR #1574**: feat: add --pr merge-time re-check to check-surface-version-bump.sh
- **Issue #1540** (closed): VERSION-bump collisions keep costing a Doctor round-trip: decide whether to close the residual --tip race

### 2026-12-02

- **PR #1571**: feat: add linked-install consumer mode (install.sh --link) and --copy switch back
- **Issue #1562** (closed): Linked install mode (3/4): consumer linking, layout_version 3, and mode switching (install.sh --link, L3/L4/L5/L8)
- **PR #1567**: fix: match host channels by resolved tree so --prune keeps every spelling
- **PR #1565**: feat: add install.sh --host with immutable version trees and atomic channels
- **PR #1564**: fix: refuse symlinked managed destinations in the copy-mode installer
- **Issue #1568** (closed): install.sh --host --list: a channel resolving outside versions/ is now entirely silent
- **Issue #1566** (closed): install.sh --host --prune can delete a version tree a channel points at (non-canonical symlink spelling)
- **Issue #1561** (closed): Linked install mode (2/4): host version-tree install and atomic channels (install.sh --host, L1/L2)
- **Issue #1560** (closed): Linked install mode (1/4): refuse symlinked destinations in copy-mode installer

### 2026-11-29

- **Issue #1557** (closed): Guide docs tick emits a non-machine-rendered 'WORK_PLAN check:' receipt, costing the docs-only fast path (#15220)

### 2026-11-28

- **PR #1554**: chore: resync installed Loom surfaces

### 2026-11-24

- **PR #1552**: fix: redact home paths in report figure-adapter FAILED-stub Command line
- **Issue #1550** (closed): report figure-adapter *.FAILED.md stub still leaks $HOME via its **Command**: line
- **PR #1549**: fix: redact home-directory paths in *-FAILED.md failure-stub output
- **Issue #1546** (closed): Failure-stub writers (deck/slides/report) can land absolute home paths in tracked version dirs — the capture class #1534 did not cover
- **PR #1548**: fix: set max_print_line=10000 on LaTeX engine invocations
- **Issue #1545** (closed): Home-path redaction (#1534) misses wrap-split paths: pdflatex logs wrap at 79 cols and max_print_line is never set
- **PR #1544**: fix: redact home-directory paths from compile logs landed via sidecar copy
- **Issue #1534** (closed): paper-audit: compile-log.txt commits absolute home-directory paths
- **PR #1543**: fix: point anvil-owned links at 2AMLogic/anvil instead of rjwalters/anvil
- **Issue #1533** (closed): Installed docs still link to the pre-move rjwalters/* GitHub owner
- **PR #1532**: chore(deps): update pydantic requirement from >=2.14.2 to >=2.14.3

### 2026-11-23

- **PR #1538**: fix: log each foreign block stripped from the installed .anvil/CLAUDE.md
- **Issue #1537** (closed): install-anvil: strip_foreign_marker_blocks removes guide content silently (no record of what was stripped)
- **PR #1536**: fix: strip foreign BEGIN/END blocks from the installed .anvil/CLAUDE.md
- **Issue #1535** (closed): Consumer .anvil/CLAUDE.md ships the source repo's own Loom and Repo Skills blocks

### 2026-11-18

- **PR #1530**: docs: name the script's tip-ref check as the gate's empty-base_ref guard, pin with test
- **Issue #1529** (closed): version-bump-gate: the empty-`merge_group.base_ref` guard named in the comments is not the one that fires
- **PR #1528**: ci: source merge-group tip from the event payload, scope commits API to the PR body
- **Issue #1527** (closed): ci: merge-group gate recovers the target branch via an unverified commits-API association when the event payload already carries it
- **PR #1526**: ci: make pytest an unfiltered required gate on PRs and merge groups
- **Issue #1525** (closed): ci: pytest's path filter hides regressions and leaves the merge-queue combined tree untested
- **PR #1524**: ci: run version-bump-gate on merge-group events (checks_requested)
- **Issue #1523** (closed): ci: qualify PR checks for GitHub merge queues

### 2026-11-17

- **PR #1521**: docs: drop unrefreshable Last-updated stamp from WORK_PLAN.md
- **Issue #1520** (closed): WORK_PLAN.md 'Last updated' stamp is never refreshed by Guide's regeneration (3 weeks / ~10 regenerations stale)
- **PR #1517**: docs: correct _tokenize docstring — digit runs become whitespace, not SENTINEL
- **Issue #1515** (closed): numeral_names.py: _tokenize docstring says digit runs become SENTINEL tokens; they become whitespace
- **PR #1516**: fix: point ip-uspto-provisional audit Check 9 at <thread>/refs/**
- **Issue #1506** (closed): ip-uspto-provisional audit Check 9 has no reachable input: no BRIEF.md field records a related-application text path
- **PR #1505**: feat(ip-uspto-provisional): one-name-per-refnum check and related-application term attribution
- **Issue #1500** (closed): ip-uspto-provisional-audit: check one name per reference numeral, and verify terms attributed to related applications
- **PR #1504**: feat: add advisory claim-chart critic to ip-uspto-provisional
- **Issue #1497** (closed): ip-uspto-provisional: add an advisory claim-chart critic (independents against built/simulated/preferred arrangements)
- **PR #1507**: feat(ip-uspto-provisional): calibrate full weight against open findings
- **Issue #1501** (closed): ip-uspto-provisional-review: calibrate "full weight" when minors are open
- **PR #1511**: fix: version-bump-gate compares VERSION against the base branch tip
- **Issue #1508** (closed): version-bump-gate is blind to a concurrent VERSION bump landing on main
- **PR #1509**: fix(ip-uspto-provisional): confine scratch/build/render work to a fresh private subdirectory
- **Issue #1499** (closed): ip-uspto-provisional-audit: confine scratch work to a private subdirectory
- **PR #1503**: feat: add python -m anvil.lib.critics aggregate-report CLI
- **Issue #1498** (closed): ip-uspto-provisional: print the aggregated /45 total; critic subtotals double-count the shared dimension 9
- **PR #1492**: chore(deps): update pydantic requirement from >=2.14.1 to >=2.14.2

### 2026-11-16

- **PR #1494**: chore(deps): bump actions/setup-python from 6 to 7 in the github-actions group across 1 directory
- **PR #1493**: chore(deps-dev): update pytest requirement from >=9.1.1 to >=9.2.0

### 2026-11-14

- **PR #1490**: fix: deck prompt journal importable on Python 3.11; pytest CI gates both test trees
- **PR #1487**: ci: run the pytest suite on pull requests
- **PR #1486**: fix: mirror setuptools>=84.2.1 floor in installer's consumer pyproject
- **PR #1483**: docs: index float_proximity, numeral_multiset and reader-flow note, guard both indexes
- **PR #1479**: docs: roadmap as of 2026-11-13
- **Issue #1488** (closed): pytest CI job collects only tests/ — 9 skills' entire test suites never run on a PR
- **Issue #1485** (closed): ci: no workflow runs the pytest suite, so test-based guards only fire for whoever runs them by hand
- **Issue #1481** (closed): docs: list float_proximity, numeral_multiset and the reader-flow acceptance record in their indexes, and guard both indexes
- **Issue #1480** (closed): install-anvil.sh: mirror setuptools>=84.2.1 into the consumer pyproject (test fails on main)

### 2026-11-12

- **PR #1477**: Bump Repo Skills 0.25.10 -> 0.26.1

### 2026-11-09

- **PR #1475**: chore(deps-dev): update setuptools requirement from >=84.0.0 to >=84.2.1

### 2026-11-07

- **PR #1473**: docs: mark claim ledger and Codex adapter as shipped; drop dead branch pointer
- **Issue #1472** (closed): docs/: mark the #1198 claim ledger and #1000 Codex adapter as shipped; drop dead branch pointer
- **PR #1470**: Bump Repo Skills 0.25.1 -> 0.25.10

### 2026-11-06

- **Issue #1347** (closed): Auditor Capability Request: Python runtime unavailable for Anvil validation
- **PR #1467**: test: update agent registry count and numpy pin in script tests
- **Issue #1466** (closed): test: two scripts tests fail on main (agent registry count 72 vs 71; consumer auto_shrink numpy pin)
- **PR #1462**: fix(installer): mirror numpy>=2.4.6 in consumer auto_shrink extra and guard extras against source drift
- **Issue #1461** (closed): install-anvil.sh: mirror numpy>=2.4.6 into consumer extras and guard extra pins against source

### 2026-11-04

- **PR #1458**: fix(install): detect linked git worktrees via rev-parse
- **Issue #1456** (closed): resync-installed.sh reports 'target is not a git repository' for a linked worktree

### 2026-11-02

- **PR #1453**: fix: accept dim 10 rubric overrides for deck and warn on invalid BRIEF
- **Issue #1449** (closed): project_brief: rubric_overrides rejects dim_10 keys (MAX_DIM = 9) and the lenient loader swallows the error, so deck dim 10 waivers silently never apply
- **PR #1451**: fix(sidecar): add supersede path so deck-review can re-run after sibling critics
- **Issue #1450** (closed): deck-review: no sanctioned re-run path once <thread>.{N}.review/ exists
- **PR #1447**: chore(deps-dev): update numpy requirement from >=2.2.6 to >=2.4.6

### 2026-11-01

- **PR #1444**: Bump Repo Skills 0.24.7 -> 0.25.1

### 2026-10-31

- **PR #1442**: docs: record reader-flow lens acceptance measurement (clause 2 not met)
- **PR #1438**: fix: make reader-flow lens brief source-led
- **Issue #1437** (closed): reader-flow lens: the dual-input brief (#1434) misses 5/15 external findings where a source-only read misses 1/15

### 2026-10-30

- **PR #1434**: fix(paper): brief reader-flow lens with PDF and source, add referent/baseline sub-rule
- **Issue #1432** (closed): reader-flow lens: recall splits by input mode (source read misses float placement, PDF read misses define-before-use); the abstract-baseline item is never surfaced
- **Issue #1419** (closed): paper-review reader-flow lens: finding count does not fall on flow-revised versions; define a recurrence-based measure
- **Issue #1418** (closed): paper-review reader-flow lens: recall gaps on #1396 acceptance (glossary→finding, narrative-placement class)

### 2026-10-28

- **PR #1430**: fix: require Python 3.11 and Pillow>=13.0.0 to clear consumer Pillow alerts
- **Issue #1429** (closed): Raise requires-python to >=3.11 so the lockfile can take Pillow 13 (open Pillow advisories)

### 2026-10-27

- **PR #1425**: feat(paper): add recurrence measure for reader-flow lens findings
- **PR #1424**: fix(numeric_consistency): compare headline decimals by value to catch ranges and re-pairings
- **Issue #1420** (closed): numeric_consistency: unbridged_headline_pair misses range-form and re-paired headline values (motor 2.68–4.10 vs 2.70/4.11)
- **PR #1422**: feat(paper): tie reader-flow glossary to class-1 findings and add class 9
- **PR #1421**: fix(float_proximity): use .aux section order and skip in-float and wrapped mentions
- **Issue #1417** (closed): float_proximity: tune section-of-float, in-float mentions and line-initial mentions (live-run misfires from #1405)
- **Issue #1405** (closed): Run float_proximity on a real compiled paper thread (live verification follow-up to #1403)

### 2026-06-15 (epic close)

- **Epic #575 (tunable & private voice grounding) — epic-close pass**: all four child issues are merged and closed; this PR closes the coordination anchor itself with a single-line WORK_LOG entry and the `Closes #575` syntax on the PR. No code or doc changes beyond this entry — the epic's substance shipped across PRs #580 (closes #576, starter `STYLE_GUIDE.md` / `VOCABULARY.md` templates + idempotent scaffolder under `anvil/templates/voice/`), #581 (closes #577, the load-bearing new feature — `.gitignored` private voice grounding as a designed/protected posture: documented locus, auto-gitignore on scaffold, git-sync hook exclusion, committed-base + private-overlay layering), #582 (closes #578, de-personalized `VALUES.md` schema template + report dim-8 voice calibration broadening voice-grounding consumers beyond essay/memo), and #584 (closes #579, the `vocab` precision-vocabulary reminder tool wired to the essay drafter as a *reminder*, not an injector). The curator deliberately declined to promote this issue to `loom:curated` (per the issue comment: "Promoting this issue to `loom:curated` would mislead the Builder into attempting a multi-PR scope in a single pass"); the operator force-promoted it to `loom:issue` for the epic-close pass once #584 landed. Out-of-scope follow-ons sketched in the epic body (rhetoric-lint reopening, judgment-side `voice:` contract redefinition) remain out of scope and are NOT addressed here. Two structural wins shipped under the epic worth flagging for future canary signal: (1) the privacy posture (private grounding documented + scaffolded + protected from auto-commit, not merely "happens to work because the filesystem doesn't care about .gitignore"), and (2) the schema-not-content discipline (`VALUES.md` ships as instructive placeholders + shape, never one author's actual beliefs — the de-personalization is the load-bearing example for future personal-stance-shaped grounding docs).
  - **Touched**: MODIFIED this `WORK_LOG.md` entry. Zero `anvil/` changes, zero schema changes, zero new tests (epic-close-only PR; the substance shipped under #580/#581/#582/#584).

### Earlier (skills v0 implementation phase)

- **PR #20** → closed #4: implement `anvil:ip-uspto` skill
- **PR #19** → closed #6: implement `anvil:deck` skill (Marp)
- **PR #18** → closed #7: implement `anvil:slides` skill (Marp)
- **PR #17** → closed #8: implement `anvil:report` skill
- **PR #16** → closed #5: implement `anvil:pub` skill
- **PR #15** → closed #11: implement `scripts/install-anvil.sh`
- **PR #13** → closed #3: implement `anvil:memo` skill
- Initial commit + scaffolding

---

## Maintenance notes

- **PR #40 (canary-introduced regression)**: this PR shipped #32's inline-mermaid-as-default design. The studio canary's 12-deck render wave (resolved #65/#72) proved the claim false — inline mermaid leaks as raw code in the rendered PDF; `mmdc → PNG` is the only working diagram path. Both smoke tests at the time only checked "non-empty PDF + exit 0", which is why it slipped through review. Lesson recorded in #70: *"renders to a non-empty PDF" ≠ "renders correctly"*.
- **Decomposition pattern**: Three umbrellas were decomposed during this period (#21 → 9 issues; #51 → 2; #100 → 2). Decomposition is preferred over bundled umbrellas when items have different risk profiles or touch independent files.
- **Curator-skip pattern**: For one-line / mechanically-checkable fixes, we skipped the curator phase and built directly from the issue body (#77, #82, #87, #88). Same for direct-verify in lieu of a judge agent (#77, #87, #97, #98, #103). Reserve agent dispatch for substantive code review.
- **#105 introduced Anvil's first `pyproject.toml`**. The deps philosophy is documented in its top comment: subprocess-only by default; Python deps are optional extras with preflight + remediation.
