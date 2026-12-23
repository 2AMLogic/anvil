# docs/

Working notes and research spikes that don't belong in a shipped skill or
in the top-level `ROADMAP.md` / `WORK_LOG.md` / `WORK_PLAN.md` trio. Nothing
here is load-bearing for runtime behavior — it's provenance for decisions
made elsewhere.

## Contents

- [`codex-skill-adapter.md`](codex-skill-adapter.md) — research spike for
  #1002 (parent epic #1000) verifying the Codex CLI's skill/plugin
  discovery contract (directory layout, `SKILL.md` frontmatter, manifest
  fields) against official docs and a live install. The spike informed the
  shipped adapter (#1000): `install-anvil.sh` writes
  `.agents/skills/anvil-<skill>/SKILL.md`.
- [`research/919-ai-humanizer-mining.md`](research/919-ai-humanizer-mining.md)
  — corpus-mining report for #919: surveys external AI-writing-detection /
  "de-slopping" rule catalogues against `anvil/lib/rhetoric_lint.py`'s
  `DEFAULT_RHETORIC_RULES`, informing follow-up rule additions.
- [`1198-claim-ledger-design.md`](1198-claim-ledger-design.md) — design
  decision record for #1198 (essay-review cross-version claim ledger):
  resolves the two open placement/relationship-to-`provenance.md`
  questions and is the rationale for the shipped ledger (PR #1317), and reviews what the
  killed `_convictions.md` primitive (#142/#225/#226/#227/#228) got
  wrong so the new design avoids the same structural defects.
- [`research/readerflow-acceptance-20261031.md`](research/readerflow-acceptance-20261031.md)
  — acceptance measurement for #1396 (reader-flow lens, clause 2): three
  geode-fem papers, four fresh-context reads each of the step 4j brief,
  comparing cross-version recurrence against the same-version noise floor.
  Result: clause 2 not met (cross-version R is not clearly below the floor on
  any paper); #1396 stays open.
- [`research/1748-memo-comparison/`](research/1748-memo-comparison/README.md)
  — pre-registered comparison of `anvil:memo` with a bare agent on the
  same briefs (#1748): protocol, scoring, a runner that records every
  call, five invented briefs with references and answer keys, and the
  run ledger. Start at its [README.md](research/1748-memo-comparison/README.md).
  - Method: [protocol.md](research/1748-memo-comparison/protocol.md), [scoring.md](research/1748-memo-comparison/scoring.md).
  - Prompts: [anvil-driver.md](research/1748-memo-comparison/prompts/anvil-driver.md), [bare.md](research/1748-memo-comparison/prompts/bare.md),
    [isolation-probe.md](research/1748-memo-comparison/prompts/isolation-probe.md), [judge.md](research/1748-memo-comparison/prompts/judge.md).
  - b1-harborlite: [BRIEF.md](research/1748-memo-comparison/briefs/b1-harborlite/BRIEF.md), [ANSWER_KEY.md](research/1748-memo-comparison/briefs/b1-harborlite/ANSWER_KEY.md);
    [customer-interview-halewood.md](research/1748-memo-comparison/briefs/b1-harborlite/b1-harborlite/refs/customer-interview-halewood.md), [founder-call-2026-11-04.md](research/1748-memo-comparison/briefs/b1-harborlite/b1-harborlite/refs/founder-call-2026-11-04.md),
    [pipeline-notes.md](research/1748-memo-comparison/briefs/b1-harborlite/b1-harborlite/refs/pipeline-notes.md).
  - b2-kelpwave: [BRIEF.md](research/1748-memo-comparison/briefs/b2-kelpwave/BRIEF.md), [ANSWER_KEY.md](research/1748-memo-comparison/briefs/b2-kelpwave/ANSWER_KEY.md);
    [analyst-note-packaging-market.md](research/1748-memo-comparison/briefs/b2-kelpwave/b2-kelpwave/refs/analyst-note-packaging-market.md), [email-bakery-pilot.md](research/1748-memo-comparison/briefs/b2-kelpwave/b2-kelpwave/refs/email-bakery-pilot.md),
    [press-release-2026-09-18.md](research/1748-memo-comparison/briefs/b2-kelpwave/b2-kelpwave/refs/press-release-2026-09-18.md).
  - b3-ferroline: [BRIEF.md](research/1748-memo-comparison/briefs/b3-ferroline/BRIEF.md), [ANSWER_KEY.md](research/1748-memo-comparison/briefs/b3-ferroline/ANSWER_KEY.md);
    [benchmark-report-excerpt.md](research/1748-memo-comparison/briefs/b3-ferroline/b3-ferroline/refs/benchmark-report-excerpt.md), [competitor-datasheet-note.md](research/1748-memo-comparison/briefs/b3-ferroline/b3-ferroline/refs/competitor-datasheet-note.md),
    [customer-trial-notes.md](research/1748-memo-comparison/briefs/b3-ferroline/b3-ferroline/refs/customer-trial-notes.md).
  - b4-granary-row: [BRIEF.md](research/1748-memo-comparison/briefs/b4-granary-row/BRIEF.md), [ANSWER_KEY.md](research/1748-memo-comparison/briefs/b4-granary-row/ANSWER_KEY.md);
    [capacity-and-logistics.md](research/1748-memo-comparison/briefs/b4-granary-row/b4-granary-row/refs/capacity-and-logistics.md), [pilot-review.md](research/1748-memo-comparison/briefs/b4-granary-row/b4-granary-row/refs/pilot-review.md).
  - b5-tidewater: [BRIEF.md](research/1748-memo-comparison/briefs/b5-tidewater/BRIEF.md), [ANSWER_KEY.md](research/1748-memo-comparison/briefs/b5-tidewater/ANSWER_KEY.md);
    [grant-terms.md](research/1748-memo-comparison/briefs/b5-tidewater/b5-tidewater/refs/grant-terms.md), [schedule-and-battery.md](research/1748-memo-comparison/briefs/b5-tidewater/b5-tidewater/refs/schedule-and-battery.md).

Add new working notes as `docs/<topic>.md` or `docs/research/<issue>-<slug>.md`
and list them here so this directory stays reachable from the repo root.
