# Protocol: the anvil memo skill against a bare agent

Issue: #1748. Shared benchmark rules: 2AMLogic/2am#10131.

Status: frozen. This file, `scoring.md`, the briefs, the prompts and
`models.json` are merged before the first live run. A later change is an
amendment (last section), not an edit.

## Question

Given the same brief, the same reference material and the same authoring
model, does `anvil:memo` as shipped produce a better memo than the model
working from a one-page prompt?

"Better" is decided by blind pairwise preference and by counting factual
errors and unsupported claims. It is not decided by anvil's own rubric.

## Predictions, stated before any run

These are expectations, not results. The report scores itself against them.

1. The anvil arm wins more pairs than it loses on factual errors and
   unsupported claims, because its reviewer checks claims against the
   references.
2. The gap is wider on briefs whose sources disagree with each other than on
   briefs with thin sources.
3. The anvil arm uses 5 to 20 times the prompt tokens of the bare arm.
4. Some anvil runs end BLOCKED or NO-GO. Their documents are still judged.
5. Judges can tell which document came from the anvil arm more often than
   chance, from its structure and citation style.

If prediction 1 fails, or holds only where prediction 5 holds strongly, the
result says little for the skill. If prediction 3 holds and prediction 1
fails, the review loop is the first part to test removing.

## Arms

### anvil arm

- Workspace: the brief and the references, plus Anvil installed from a
  pinned checkout with `scripts/install-anvil.sh --skills=memo -y
  <workspace>`. The record keeps the anvil version and commit.
- Lifecycle: the canonical `draft → review → revise` loop only. Optional
  critics (`memo-redteam`, `memo-comprehension`), figures and operator flags
  (`--polish`, `--reject`, `--plan`) are not run.
- One command per agent session, each in a fresh context. The session gets
  `prompts/anvil-driver.md` with the command file and the thread name.
- The runner, not the model, decides what runs next. After each command it
  reads the thread from disk, by the states of the memo skill's own
  orchestrator (`commands/memo.md`).
- A review advances by the skill's decision rule (`anvil/lib/critics.py`), in
  this order: `Verdict: NO-GO` stops the run; any raised critical flag blocks;
  the total is held to 35/44; the `Decision:` line counts only when there is
  no total.
- Stop: a terminal state, or a safety cap.

| After a command | Next |
|---|---|
| No version, or version 1 is unfinished | `memo-draft` |
| Newest version is 2 or later and is unfinished | `memo-revise` |
| Newest version finished, no review | `memo-review` |
| Review does not advance, version below the cap of 4 | `memo-revise` |
| Review advances, no pending marker | READY, stop |
| Review advances, pending marker present | HELD, stop |
| Review says `Verdict: NO-GO` | NO-GO, stop |
| Review does not advance, version at the cap | BLOCKED, stop |
| `memo-revise` writes no version: `advance: true`, no flags, total under 35 | READY or HELD, stop, recorded as `revise_declined` |
| Review verdict cannot be parsed | failed |

- Safety caps: 16 calls and 90 minutes per run. A call that exits non-zero
  is made once more.
- Judged document: the newest version that has a body, in every terminal
  state. The terminal state is reported as an outcome of its own. A run with
  no version at all is `failed`.

### bare arm

- Workspace: the same `BRIEF.md` and the same reference files, byte for
  byte, plus `PROMPT.md` (a copy of `prompts/bare.md`), and nothing from
  Anvil.
- One session, one call, no review pass. The document is `memo.md`.
- The prompt is meant to be a strong baseline. It states the goal and the
  quality bar, and it tells the agent to check its draft against the
  material. It describes no process.

### Held constant

- The brief and the references.
- The authoring model: two slots, A and B, each used in both arms.
- Tool policy: no web tools in either arm.
- The judged surface: Markdown body text. Not PDF, not figures.

## Isolation

| # | Property | How it is enforced |
|---|---|---|
| P1 | The bare arm sees nothing from Anvil | Before the run the bare workspace must hold exactly the brief, the references and the prompt. After it, no path may belong to Anvil. A violation voids the run. |
| P2 | The anvil arm is the skill as shipped | Installed by the pinned installer. Version and commit are recorded. |
| P3 | Neither arm picks up instruction files from the benchmark host or the anvil repository | Workspaces sit under a scratch root with no `CLAUDE.md`, `AGENTS.md`, `.git`, `.claude`, `.agents` or `.anvil` above it. Any such file is refused. Two canary files are planted one directory above each workspace. Their token in any call output voids the run. |
| P4 | Neither arm loads the host's settings, hooks or MCP servers | The backend flags below, checked by `run.py probe`. |
| P5 | Neither arm changes the inputs | `BRIEF.md` and the references are hashed before and after. A difference voids the run. |
| P6 | Both arms get identical inputs | The runner copies both from one brief directory. Tests assert it. |

### Backend flags

| Backend | Flags |
|---|---|
| `claude` | `-p --setting-sources project --strict-mcp-config --mcp-config {"mcpServers":{}} --output-format stream-json --verbose --no-session-persistence --disallowedTools WebSearch,WebFetch --permission-mode bypassPermissions` |
| `codex` | `exec --json --skip-git-repo-check --ephemeral --ignore-user-config --sandbox workspace-write --web-search disabled --color never -C <workspace> -` |

**These flags are not yet verified against a live model.** They come from
each CLI's `--help` on the host where the harness was built. The smoke trial
starts with `run.py probe`, which asks the model which instruction files are
in its context. If the probe lists anything outside the workspace, the flags
are corrected and this table amended before any measured run.

Known limits:

- `claude` has no operating-system sandbox here. The session runs with
  permission prompts bypassed, as automation requires. Run arms under a
  dedicated account or container when one is available. `codex` runs in
  `workspace-write`.
- `claude` may still load a user-level `CLAUDE.md`. The probe detects it,
  together with a search of every transcript for lines from that file. The
  remedy is a dedicated account.
- `prompt_tokens` is the sum of every prompt-side field the CLI reports. The
  two CLIs may count cached tokens differently, so compare tokens within one
  slot only.

## Design

| Factor | Levels |
|---|---|
| Brief | 5 |
| Arm | anvil, bare |
| Authoring model | 2 slots, A and B, from two vendors (`models.json`) |
| Repeat | 3 per cell |

- 5 × 2 × 2 × 3 = 60 runs. A cell is brief × arm × slot. Three repeats per
  cell before any conclusion. Fewer repeats make a smoke test.
- Smoke trial: brief 1 × both arms × slot A × 1 repeat = 2 runs. It
  exercises the harness and measures the size of real calls. It is never
  used to draw a conclusion.
- Measured runs are shuffled with seed 1748, so arm and slot effects spread
  over time.
- Every run gets a fresh workspace. Nothing carries over between runs.

| Brief | Memo type | What it tests |
|---|---|---|
| `b1-harborlite` | investment-memo | Sources that disagree: founder claims against a billing export |
| `b2-kelpwave` | investment-memo | Thin evidence: company claims and a conflicted market study |
| `b3-ferroline` | challenge-memo | A named thesis against mixed evidence |
| `b4-granary-row` | strategy-memo | Arithmetic across documents, with a wrong extrapolation on offer |
| `b5-tidewater` | tactical-plan | A plan against dates and constraints that do not fit |

All five are invented. Each has an answer key (`ANSWER_KEY.md`) listing the
load-bearing facts, the planted traps, and the calls that are acceptable
either way. Judges get the answer key. Neither arm does.

## Run records

`runs/ledger.jsonl` holds one line per run. `runs/<run-id>.json` holds the
full record. A run id is `<brief>--<arm>--<slot>--r<repeat>`, with `--a<n>`
appended for a replacement attempt.

A record holds: the model requested and the model the CLI reported; the
anvil version and commit; a fingerprint of every frozen input; every call
with its command line, wall time, exit code, tokens, cost where the CLI
reports it, and the raw result event; the outcome; the judged text; and for
the anvil arm the score trajectory across versions.

A call whose output the runner cannot parse is recorded with its
`parse_status` and no token figures. The run's token totals are then missing,
never estimated.

Raw transcripts and the workspace are archived in the scratch area, not
committed.

## Status rules, fixed in advance

| Status | When | In the report |
|---|---|---|
| `ok` | The run completed and every isolation check is clean | Counted |
| `void` | An isolation check failed: a canary was seen, the inputs changed, or Anvil files appeared in a bare workspace | Listed with the reason. Excluded. Replaced. |
| `failed` | No document, a call failed twice, a cap was hit, or a verdict could not be parsed | Listed with the reason. Excluded from preference. Counted in the failure rate. Replaced. |

A void or failed run is rerun as attempt 2, 3 and so on under the same run
id with a suffix. The original stays in the ledger. The runner takes the next
free number itself when `run` is repeated, never overwrites a record, and does
not rerun a cell that has an `ok` run of the same kind, backend and model.

## What this does not test

- Optional critics, figures and PDF rendering.
- Other skills. `deck` is the next candidate.
- A bare arm given a review loop, or a token budget matching the anvil arm.
- Real briefs. Invented briefs avoid contamination by training data. They
  may also be easier.

## Amendments

A change to any frozen file after the first measured run starts is an
amendment. It is dated and described here, with its reason. A correction to
the backend flag table made during the smoke trial, before any measured run,
is logged here too.

| Date | Change | Reason |
|---|---|---|
| | | |

## Where the shared rules are met

| Rule (2AMLogic/2am#10131) | Where |
|---|---|
| 1. Always a bare-agent version | The bare arm |
| 2. Three repeats per cell. Fewer is a smoke test | Design. The smoke trial is labelled as one |
| 3. Protocol and scoring committed before the first run | This directory is merged before the smoke trial runs |
| 4. Every run published, figures traceable to run ids | The ledger and the records. The report quotes run ids |
| 5. Rerun on a trigger | The conclusion names its triggers |
| 6. Quota that would expire, never production capacity | The estimate is posted on the issue. Runs wait for the operator |
