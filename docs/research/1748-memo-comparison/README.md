# Anvil memo skill against a bare agent (issue #1748)

A pre-registered comparison of `anvil:memo`, as shipped, with the same model
working from a one-page prompt on the same briefs. It answers one question:
does the skill produce a better memo, and at what cost in tokens and time.

- [`protocol.md`](protocol.md): the arms, the isolation contract, the design,
  the status rules. Frozen.
- [`scoring.md`](scoring.md): who judges, what they see, the analysis. Frozen.
- [`run.py`](run.py): builds each arm's workspace, runs it, and records every
  call. [`stub_cli.py`](stub_cli.py) stands in for a model CLI offline.
- [`models.json`](models.json): the two authoring slots.
- [`briefs/`](briefs/): five invented briefs, each with references and an
  answer key for judges.
- [`prompts/`](prompts/): the bare prompt, the anvil driver, the judge and the
  isolation probe.
- `runs/`: the ledger and one record per run.

## Status

| Step | State |
|---|---|
| Protocol, scoring, briefs, prompts committed | Done in this change |
| Runner for both arms, with per-call records | Done. Verified offline only |
| Offline verification (stub backend, no model) | Done. Three void records in `runs/` |
| Smoke trial (real model) | **Not done** |
| Quota estimate posted on the issue | Done |
| Full run, judging, results, conclusion | Waits for the operator's go-ahead |

### Why the smoke trial has not run

The session that built this could not reach a model. On the host where the
harness was built, `claude`, `codex` and `agy` are installed, and none of the
three is signed in from that session (`claude auth status` reports not logged
in, `codex login status` reports not logged in, `agy models` asks for a sign
in). A Builder session does not launch model sessions of its own.

So **no live call has been made**. In particular the backend flag table in
`protocol.md` is taken from each CLI's `--help` and has not been exercised.
Whether more than one vendor is reachable for authoring and for judging is
also unknown. The protocol needs two.

## What was verified offline

Run on the AWS loom worker, with Anvil `0.11.107`:

```console
$ python3 run.py run --kind smoke --backend stub --model A=stub-model --execute
[b1-harborlite--anvil--A--r1] void no_model_called | outcome=READY | calls=4 | prompt_tokens=11000 | wall=1.3s
[b1-harborlite--bare--A--r1] void no_model_called | outcome=COMPLETE | calls=1 | prompt_tokens=800 | wall=0.04s
$ python3 run.py probe --backend stub --model A=stub-model --slots A --execute
[probe--stub--r1] void | clean | instruction files listed outside the workspace: []
$ python3 run.py validate
Records OK: 3 run(s) in runs/
```

The stub writes files where a model session would write them and prints the
JSONL the CLI prints. It calls no model, so its records are void and carry
`void_reason: no_model_called`. The token figures in them are the stub's
fixed numbers. They are not measurements.

That run exercised the real paths: Anvil installed by `install-anvil.sh`
with `uv sync` into the anvil workspace, the bare workspace holding only the
brief, the references and the prompt, canaries planted above both, the
lifecycle driven from disk to READY in four calls, input hashes unchanged,
records written and validated.

`tests/research/test_memo_comparison_bench.py` covers the same paths and the
failure branches: a canary leaking, an input being edited, Anvil files
appearing in a bare workspace, a call failing twice, the call cap, an
unparseable verdict, a damaged ledger. It also checks every brief with
Anvil's own strict brief parser, and that the runner's verdict reader agrees
with `anvil/lib/critics.py`.

Not covered anywhere yet: the two live CLIs.

## How to run

From a shell where the chosen CLI is signed in:

```console
$ python3 run.py plan --kind smoke
$ python3 run.py run --kind smoke --model A=<model-id>            # prints the commands, calls nothing
$ python3 run.py probe --model A=<model-id> --model B=<model-id> --execute
$ python3 run.py run --kind smoke --model A=<model-id> --execute   # the smoke trial
$ python3 run.py validate
$ python3 run.py run --kind measured --operator-approved --execute # only after the go-ahead
```

Repeating a `run` command replaces only the runs that are not `ok`, each as
the next attempt. The committed stub records are void and hold the first
attempt of both smoke cells, so the live smoke trial's run ids end in `--a2`.

Set both models in `models.json` before the measured run. The run refuses to
start while a slot is unset. Workspaces and archives go to
`$TMPDIR/anvil-bench-1748`, which must sit outside every repository and
instruction tree; the runner refuses a location that does not.

## Quota estimate

**No call has been measured.** These figures assume a size for each call and
spread the run matrix over it. The smoke trial replaces the assumptions with
measurements before the full run is approved.

Assumed size of one call: an anvil lifecycle command uses about 40k prompt
tokens (15k to 80k) and 5k output tokens (2k to 12k); a bare call uses 12k
prompt tokens (5k to 25k) and 3k output tokens (1.5k to 6k). An anvil run
makes two calls per version and stops at version 4 at the latest, so 2 to 8
calls, typically 6.

| | Runs | Calls | Prompt tokens | Output tokens |
|---|---|---|---|---|
| Smoke trial: anvil arm | 1 | 2 to 8 | 0.03M to 0.64M | 0.004M to 0.10M |
| Smoke trial: bare arm | 1 | 1 | 5k to 25k | 1.5k to 6k |
| Full run: anvil arm | 30 | 60 to 240 | 0.9M to 19.2M | 0.12M to 2.9M |
| Full run: bare arm | 30 | 30 | 0.15M to 0.75M | 0.05M to 0.18M |
| Full run: judging, two model judges | 72 pair-judgements | 72 | 0.4M to 1.4M | 0.09M |
| Optional: anvil-rubric scoring | 60 documents | 60 | about 1.5M | 0.12M |

Typical totals: smoke trial about 0.25M prompt and 0.03M output tokens. Full
run about 8.3M prompt and 1.1M output tokens, or 9.8M and 1.2M with the
rubric scoring. The full run's range runs from about 1.5M to 21M prompt
tokens. Human judging uses no tokens.

Wall time for the full run: 30 anvil runs at 8 to 40 minutes each, so 4 to
20 hours run one after another, or 2 to 7 hours with three in parallel. Bare
runs and judgements take minutes each.

The conversion into plan quota depends on the models chosen and is not
estimated here.
