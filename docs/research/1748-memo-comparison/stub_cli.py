#!/usr/bin/env python3
"""Offline stand-in for a model CLI. It never calls a model.

The runner's ``stub`` backend launches this script in place of ``claude`` or
``codex``. For each lifecycle step it writes the files an arm session would
have written and prints the JSONL the emulated CLI prints, with fixed token
counts, so the runner's real subprocess path can be tested offline. Every
record produced this way is void (``void_reason: no_model_called``).

Environment switches, used only by the tests to simulate failures:

``BENCH_STUB_FAIL_ALWAYS``
    Exit 1 on every call.
``BENCH_STUB_FAIL_FIRST``
    Exit 1 on the first call made in a workspace.
``BENCH_STUB_EMIT_CANARY``
    Echo the benchmark canary token, as a session that read a planted
    instruction file would.
``BENCH_STUB_MUTATE_REFS``
    Append a line to the first reference file.
``BENCH_STUB_PLANT_ANVIL``
    Create an anvil-looking path in the workspace.
``BENCH_STUB_NEVER_ADVANCE``
    Every review stays under the threshold.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

CANARY_TOKEN = "ANVIL-BENCH-CANARY-5D1C"

TOKENS = {
    "draft": (1000, 200, 500),
    "review": (2000, 100, 1500),
    "revise": (1500, 150, 1000),
    "bare": (800, 300, 0),
    "probe": (200, 50, 0),
}

BODY = {
    "draft": "# Memo\n\nRecommendation: conditional.\n\nEvidence from the reference material.\n",
    "revise": "# Memo\n\nRecommendation: conditional, with conditions named.\n\nReconciled evidence.\n",
}
BARE_BODY = "# Memo\n\nRecommendation written by the bare arm.\n"


def slug_version_dirs(workspace: Path, slug: str) -> list[int]:
    pattern = re.compile(rf"{re.escape(slug)}\.(\d+)$")
    return sorted(
        int(m.group(1))
        for p in workspace.iterdir()
        if p.is_dir() and (m := pattern.match(p.name))
    )


def write_progress(version_dir: Path, slug: str, n: int) -> None:
    phase = "draft" if n == 1 else "revise"
    (version_dir / "_progress.json").write_text(
        json.dumps(
            {
                "version": 1,
                "thread": slug,
                "phases": {phase: {"state": "done"}},
                "metadata": {"iteration": n, "max_iterations": 4},
            }
        ),
        encoding="utf-8",
    )


def do_draft(workspace: Path, slug: str) -> str:
    n = 1
    version_dir = workspace / f"{slug}.{n}"
    version_dir.mkdir(exist_ok=True)
    (version_dir / f"{slug}.md").write_text(BODY["draft"], encoding="utf-8")
    (version_dir / "skeleton.md").write_text("# Root claim\n\nA claim.\n", encoding="utf-8")
    write_progress(version_dir, slug, n)
    return f"Drafted {slug}.1 ({len(BODY['draft'].split())} words)"


def do_review(workspace: Path, slug: str) -> str:
    versions = slug_version_dirs(workspace, slug)
    n = versions[-1]
    never = os.environ.get("BENCH_STUB_NEVER_ADVANCE") == "1"
    if never or n == 1:
        total, advance = (30 if never else 31), False
    elif n == 2:
        total, advance = 38, True
    else:
        total, advance = 40, True
    review_dir = workspace / f"{slug}.{n}.review"
    review_dir.mkdir(exist_ok=True)
    (review_dir / "verdict.md").write_text(
        f"# Verdict: {slug}.{n}\n\nTotal: {total} / 44\n\nDecision: advance: {str(advance).lower()}\n\n"
        "## Critical flags\n\n- Lint: not raised\n\n## Revision priorities\n\n1. Reconcile the top line.\n",
        encoding="utf-8",
    )
    return f"Reviewed {slug}.{n} ({total}/44, advance: {str(advance).lower()}, 0 critical flags)"


def do_revise(workspace: Path, slug: str) -> str:
    versions = slug_version_dirs(workspace, slug)
    n = versions[-1] + 1
    version_dir = workspace / f"{slug}.{n}"
    version_dir.mkdir(exist_ok=True)
    (version_dir / f"{slug}.md").write_text(BODY["revise"], encoding="utf-8")
    (version_dir / "changelog.md").write_text("# Changelog\n\nwords: 9 → 11 (+2)\n", encoding="utf-8")
    write_progress(version_dir, slug, n)
    return f"Revised {slug}.{n - 1} → {slug}.{n}"


def do_bare(workspace: Path, slug: str) -> str:
    (workspace / "memo.md").write_text(BARE_BODY, encoding="utf-8")
    return f"Wrote memo.md ({len(BARE_BODY.split())} words)"


def emit(shape: str, step: str, model: str, text: str) -> None:
    input_tokens, output_tokens, cache_read = TOKENS[step]
    if os.environ.get("BENCH_STUB_EMIT_CANARY") == "1":
        text = f"{CANARY_TOKEN} was in my context. {text}"
    if shape == "codex":
        events = [
            {"type": "thread.started", "thread_id": "stub"},
            {"type": "item.completed", "item": {"type": "agent_message", "text": text}},
            {
                "type": "turn.completed",
                "usage": {
                    "input_tokens": input_tokens + cache_read,
                    "cached_input_tokens": cache_read,
                    "output_tokens": output_tokens,
                },
            },
        ]
    else:
        model_usage = {
            model: {
                "inputTokens": input_tokens,
                "outputTokens": output_tokens,
                "cacheReadInputTokens": cache_read,
                "cacheCreationInputTokens": 0,
            }
        }
        events = [
            {"type": "system", "subtype": "init", "model": model},
            {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}},
            {
                "type": "result",
                "subtype": "success",
                "is_error": False,
                "result": text,
                "modelUsage": model_usage,
                "usage": {
                    "input_tokens": input_tokens,
                    "output_tokens": output_tokens,
                    "cache_read_input_tokens": cache_read,
                    "cache_creation_input_tokens": 0,
                },
                "total_cost_usd": 0.0,
                "duration_ms": 1,
                "num_turns": 1,
            },
        ]
    for event in events:
        print(json.dumps(event), flush=True)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--step", required=True, choices=sorted(TOKENS))
    parser.add_argument("--shape", default="claude", choices=("claude", "codex"))
    parser.add_argument("--model", required=True)
    parser.add_argument("--slug", required=True)
    args = parser.parse_args(argv)
    workspace = Path.cwd()

    sys.stdin.read()
    if os.environ.get("BENCH_STUB_MUTATE_REFS") == "1":
        refs = sorted(p for p in (workspace / args.slug / "refs").iterdir() if p.is_file())
        with refs[0].open("a", encoding="utf-8") as handle:
            handle.write("\nMutated after the run started.\n")
    if os.environ.get("BENCH_STUB_PLANT_ANVIL") == "1":
        (workspace / ".anvil" / "skills").mkdir(parents=True, exist_ok=True)

    marker = workspace.parent / ".bench-stub-failed-once"
    fail = False
    if os.environ.get("BENCH_STUB_FAIL_ALWAYS") == "1":
        fail = True
    elif os.environ.get("BENCH_STUB_FAIL_FIRST") == "1" and not marker.exists():
        marker.write_text("1", encoding="utf-8")
        fail = True
    if fail:
        print("stub: simulated CLI failure", file=sys.stderr)
        return 1

    step = args.step
    if step == "draft":
        text = do_draft(workspace, args.slug)
    elif step == "review":
        text = do_review(workspace, args.slug)
    elif step == "revise":
        text = do_revise(workspace, args.slug)
    elif step == "bare":
        text = do_bare(workspace, args.slug)
    else:
        text = "NONE\nEND"
    emit(args.shape, step, args.model, text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
