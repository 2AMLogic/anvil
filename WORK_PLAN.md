# Work Plan

Prioritized roadmap generated from current GitHub label state. Maintained by the Guide triage agent.

---

<!-- guide:plan-body:start -->
_Generated: 2026-12-25T01:18:59Z (snapshot; compare against live labels)_
## Operator Attention: Merge-Risk-Hold Pileup

Judge-approved PRs under a hold (`loom:blocked` or `loom:operator`) — a human merge decision, or the prerequisite shown, is missing.

- **#1623**: fix(install): retire dropped skill registrations when re-linking *(held: champion merge-risk hold)*
- **#1696**: fix: keep consumer-modified skills in the resync set and anvil:help *(held: champion merge-risk hold)*

## Very Important

`loom:very-important` (one counts per workspace); every stage takes these first.

- **#1637**: install-anvil.sh: a file a consumer adds under .anvil/skills/<skill>/ freezes that skill, and --force deletes the file

## Important

`loom:important`; taken before unlabelled work.

- **#1396**: paper-review: add a reader-flow lens (define-before-use, one name per concept, body order vs intro roadmap, figure proximity) *(held)*
- **#1441**: paper-review reader-flow lens: clause-2 recurrence not clearly below noise floor (antenna, transmon, motor) *(held)*

## Ready

Human-approved issues (`loom:issue`) ready for implementation — excluding held (`loom:blocked`/`loom:operator`/`loom:frozen`), `loom:building`, and issues with an open linked PR (native admission `OPEN_PR`; listed under Issues with Open PRs).

_None._

## Issues with Open PRs (Not Dispatchable)

`loom:issue` issues an open linked PR already holds — native admission would refuse them (`OPEN_PR`); listed with the PR and its stage, not counted above.

_None._

## In Progress

Issues currently being built (`loom:building`).

- **#1618**: Remove obsolete skill registrations when re-linking a consumer to another channel
- **#1637**: install-anvil.sh: a file a consumer adds under .anvil/skills/<skill>/ freezes that skill, and --force deletes the file
- **#1666**: Keep consumer-modified skills in the set resync refreshes and anvil:help lists

## PRs Awaiting Review

PRs waiting on Judge (`loom:review-requested`).

_None._

## Approved (Awaiting Merge)

PRs that passed review (`loom:pr`); unmarked PRs are queued for Champion auto-merge, PRs marked `*(held …)*` are not (the hold decides).

- **#1623**: fix(install): retire dropped skill registrations when re-linking — closes #1618 *(held: champion merge-risk hold)*
- **#1696**: fix: keep consumer-modified skills in the resync set and anvil:help — closes #1666 *(held: champion merge-risk hold)*

## Proposed

Issues carrying `loom:curated`.

- **#1396**: paper-review: add a reader-flow lens (define-before-use, one name per concept, body order vs intro roadmap, figure proximity) *(curated)* *(held)*
- **#1441**: paper-review reader-flow lens: clause-2 recurrence not clearly below noise floor (antenna, transmon, motor) *(curated)* *(held)*
- **#1748**: Compare an anvil skill with a bare agent on the same briefs *(curated)* *(held)*
- **#1759**: ip-search: confirm the USPTO query syntax, 404 body and search coverage with a live key *(curated)* *(held)*
- **#1763**: Run the renderer and optional-extra tests on a weekly schedule: no workflow runs them today *(curated)*

## Proposed (Architect / Hermit)

_None._

## Epics

_None._

## Backlog Balance

| Bucket | Count |
|------|-------|
| Operator merge-risk holds | 2 |
| Very important | 1 |
| Important | 2 |
| Ready (`loom:issue`, net of holds/building/open-linked-PRs) | 0 |
| In Progress (`loom:building`) | 3 |
| Held, no other bucket | 3 |
| PRs awaiting review | 0 |
| Approved PRs awaiting merge | 2 |
| Curated | 5 |
| Architect / Hermit proposals | 0 |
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
