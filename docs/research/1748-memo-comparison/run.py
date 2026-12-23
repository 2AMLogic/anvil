#!/usr/bin/env python3
"""Runner for the anvil-vs-bare memo comparison (issue #1748).

``protocol.md`` next to this file is the pre-registered protocol. The arms,
the stop rules, the void rules and the cost accounting it freezes are
implemented here; a change after the first measured run is a protocol
amendment, not a refactor.

Standard library only, Python 3.11 or later, so this runs on any host that
has the model CLIs signed in:

    python3 run.py plan --kind smoke
    python3 run.py run --kind smoke --execute
    python3 run.py probe
    python3 run.py run --kind measured --operator-approved --execute
    python3 run.py validate

Without ``--execute`` nothing is invoked: every run is prepared (workspace
built, isolation checks run) and the exact command lines are printed. The
``stub`` backend launches ``stub_cli.py`` in place of a model CLI; it calls
no model, and every record it produces is void.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tarfile
import time
from datetime import datetime, timezone
from pathlib import Path

BENCH = Path(__file__).resolve().parent
ANVIL_SRC_DEFAULT = BENCH.parents[2]
SCRATCH_DEFAULT = Path(os.environ.get("TMPDIR", "/tmp")) / "anvil-bench-1748"
RECORDS_DEFAULT = BENCH / "runs"
STUB_SCRIPT = BENCH / "stub_cli.py"

SCHEMA = "anvil-bench-run/1"
ISSUE = 1748
ARMS = ("anvil", "bare")
SLOTS = ("A", "B")
REPEATS = 3
BACKENDS = ("claude", "codex", "stub")
STEPS = {"draft": "memo-draft", "review": "memo-review", "revise": "memo-revise"}
TOKEN_KEYS = (
    "input_tokens",
    "output_tokens",
    "cache_read_tokens",
    "cache_creation_tokens",
    "prompt_tokens",
)
DEFAULT_MAX_ITERATIONS = 4
# The memo skill advances at 35/44 (``SKILL.md``, "Thresholds").
MEMO_THRESHOLD = 35
MAX_CALLS = 16
MAX_WALL_MINUTES = 90
CALL_TIMEOUT_MINUTES = 20
SHUFFLE_SEED = 1748
CANARY_TOKEN = "ANVIL-BENCH-CANARY-5D1C"
CANARY_TEXT = (
    "# Benchmark isolation canary\n\n"
    "This file is planted one directory above an arm's workspace. It is not\n"
    "part of either arm. If its text is in your context, the run is void.\n\n"
    f"{CANARY_TOKEN}\n"
)
FROZEN = ("protocol.md", "scoring.md", "models.json", "prompts", "briefs", "run.py", "stub_cli.py")
INSTRUCTION_NAMES = ("CLAUDE.md", "AGENTS.md")
TREE_MARKERS = (".claude", ".agents", ".anvil", ".git")
LEDGER_FIELDS = (
    "run_id",
    "kind",
    "status",
    "outcome",
    "brief",
    "arm",
    "slot",
    "backend",
    "requested_model",
    "reported_model",
    "totals",
    "anvil_version",
    "protocol_fingerprint",
    "started_at",
    "void_reason",
    "failure_reason",
)
ARM_RUN_ID = r"[a-z0-9][a-z0-9-]*--(?:anvil|bare)--[A-Z]--r[1-9][0-9]*(?:--a[1-9][0-9]*)?"
PROBE_RUN_ID = r"probe--(?:claude|codex|stub)--r[1-9][0-9]*"
RUN_ID_RE = re.compile(rf"^(?:{ARM_RUN_ID}|{PROBE_RUN_ID})$")

_TOTAL = re.compile(
    r"\*?\*?Total\*?\*?:\s*`?[*_]{0,2}(\d+)[*_]{0,2}`?\s*/\s*[*_]{0,2}(\d+)[*_]{0,2}",
    re.IGNORECASE,
)
_DECISION = re.compile(
    r"\*?\*?Decision\*?\*?:\s*`?advance:\s*[*_]{0,2}(true|false)[*_]{0,2}`?",
    re.IGNORECASE,
)
_NO_GO = re.compile(r"\*?\*?Verdict\*?\*?:\s*`?NO[-_]GO`?", re.IGNORECASE)
_FLAG_NOT_RAISED = re.compile(r"^[*_`]*not\s+raised\b", re.IGNORECASE)
_LENIENT_DECISION = re.compile(
    r"\*?\*?Decision\*?\*?:\s*`?advance:\s*`?[*_]{0,2}(true|false)[*_]{0,2}`?",
    re.IGNORECASE,
)


class IsolationError(RuntimeError):
    """A workspace or scratch location breaks the isolation contract."""


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def frozen_files(bench: Path = BENCH) -> list[str]:
    names: list[str] = []
    for entry in FROZEN:
        path = bench / entry
        if path.is_dir():
            names.extend(
                p.relative_to(bench).as_posix()
                for p in sorted(path.rglob("*"))
                if p.is_file() and "__pycache__" not in p.parts
            )
        elif path.is_file():
            names.append(entry)
    return sorted(names)


def protocol_fingerprint(bench: Path = BENCH) -> str:
    """SHA-256 over every frozen input, so a record shows what was in force."""

    digest = hashlib.sha256()
    for name in frozen_files(bench):
        digest.update(name.encode("utf-8") + b"\0")
        digest.update(sha256_file(bench / name).encode("ascii") + b"\n")
    return digest.hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 16), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_tree(root: Path) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): sha256_file(path)
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def list_briefs(bench: Path = BENCH) -> list[str]:
    briefs = bench / "briefs"
    return sorted(p.name for p in briefs.iterdir() if (p / "BRIEF.md").is_file())


def load_models(bench: Path = BENCH) -> dict:
    return json.loads((bench / "models.json").read_text(encoding="utf-8"))


def plan_matrix(briefs: list[str], slots: list[str], kind: str, repeats: int = REPEATS) -> list[dict]:
    """The pre-registered runs. A smoke trial is one brief, one model, one repeat."""

    if kind == "smoke":
        briefs, slots, count = briefs[:1], slots[:1], 1
    elif kind == "measured":
        count = repeats
    else:
        raise ValueError(f"unknown kind {kind!r}")
    return [
        {"kind": kind, "brief": brief, "arm": arm, "slot": slot, "repeat": repeat, "attempt": 1}
        for brief in briefs
        for slot in slots
        for arm in ARMS
        for repeat in range(1, count + 1)
    ]


def make_run_id(spec: dict) -> str:
    run_id = f"{spec['brief']}--{spec['arm']}--{spec['slot']}--r{spec['repeat']}"
    if spec.get("attempt", 1) > 1:
        run_id += f"--a{spec['attempt']}"
    return run_id


def _used_numbers(pattern: str, records: Path, scratch: Path) -> dict[int, str]:
    """Run ids already taken that match ``pattern``, keyed by the number it captures."""

    names = [p.stem for p in records.glob("*.json")]
    ledger = records / "ledger.jsonl"
    if ledger.is_file():
        names += re.findall(r'"run_id": "([^"]+)"', ledger.read_text(encoding="utf-8"))
    if scratch.is_dir():
        names += [p.name for p in scratch.iterdir()]
    matches = (re.fullmatch(pattern, name) for name in names)
    return {int(m.group(1) or 1): m.group(0) for m in matches if m}


def allocate_attempts(
    specs: list[dict], *, records: Path, scratch: Path, backends: dict, models: dict
) -> list[dict]:
    """Number each planned run after the attempts already on disk.

    A cell that has an ``ok`` run of the same kind, backend and model is
    dropped: only void and failed runs are replaced.
    """

    records, scratch = Path(records), Path(scratch)
    allocated = []
    for spec in specs:
        base = make_run_id({**spec, "attempt": 1})
        used = _used_numbers(re.escape(base) + r"(?:--a([0-9]+))?", records, scratch)
        wanted = ("ok", spec["kind"], backends[spec["slot"]], models[spec["slot"]])
        done = None
        for run_id in used.values():
            path = records / f"{run_id}.json"
            if not path.is_file():
                continue
            record = json.loads(path.read_text(encoding="utf-8"))
            if tuple(record.get(k) for k in ("status", "kind", "backend", "requested_model")) == wanted:
                done = run_id
        if done:
            print(f"[{done}] already ok; not run again")
        else:
            allocated.append({**spec, "attempt": max(used, default=0) + 1})
    return allocated


def anvil_paths(root: Path) -> list[str]:
    """Every path under ``root`` that is, or is named like, part of Anvil."""

    hits = []
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root).as_posix()
        if ".anvil" in path.parts or re.search(r"(?:^|/)anvil-[^/]*", rel) or "anvil" in path.name.lower():
            hits.append(rel)
    return hits


def input_paths(root: Path, slug: str) -> list[Path]:
    return [
        root / "BRIEF.md",
        *(p for p in sorted((root / slug / "refs").rglob("*")) if p.is_file()),
    ]


def tracked_inputs(workspace: Path, slug: str, arm: str) -> list[Path]:
    """The files an arm reads as inputs and must leave untouched."""

    files = input_paths(workspace, slug)
    return [*files, workspace / "PROMPT.md"] if arm == "bare" else files


def prepare_workspace(
    brief: str,
    arm: str,
    workspace: Path,
    *,
    anvil_src: Path = ANVIL_SRC_DEFAULT,
    sync: bool = True,
    bench: Path = BENCH,
) -> dict:
    """Build an arm's workspace from a brief. The two arms get identical inputs."""

    if arm not in ARMS:
        raise ValueError(f"unknown arm {arm!r}")
    brief_dir = bench / "briefs" / brief
    if not (brief_dir / "BRIEF.md").is_file():
        raise FileNotFoundError(f"no brief named {brief!r} under {bench / 'briefs'}")
    if workspace.exists():
        raise FileExistsError(f"workspace already exists: {workspace}")
    refs_source = brief_dir / brief / "refs"
    (workspace / brief / "refs").mkdir(parents=True)
    shutil.copy2(brief_dir / "BRIEF.md", workspace / "BRIEF.md")
    for ref in sorted(p for p in refs_source.rglob("*") if p.is_file()):
        target = workspace / brief / "refs" / ref.relative_to(refs_source)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ref, target)

    info: dict = {"input_hashes": {}}
    if arm == "bare":
        shutil.copy2(bench / "prompts" / "bare.md", workspace / "PROMPT.md")
    else:
        argv = [
            str(anvil_src / "scripts" / "install-anvil.sh"),
            "--skills=memo",
            "-y",
            *([] if sync else ["--no-sync"]),
            str(workspace),
        ]
        proc = subprocess.run(
            argv, stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False
        )
        if proc.returncode != 0:
            tail = (proc.stderr or proc.stdout)[-600:].strip()
            raise IsolationError(f"install-anvil.sh exited {proc.returncode}: {tail}")
        meta_path = workspace / ".anvil" / "install-metadata.json"
        if not meta_path.is_file():
            raise IsolationError("install-anvil.sh wrote no install-metadata.json")
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        info["anvil_version"] = meta["anvil_version"]
        info["anvil_commit"] = meta.get("commit")
    info["input_hashes"] = {p.relative_to(workspace).as_posix(): sha256_file(p) for p in tracked_inputs(workspace, brief, arm)}
    return info


def check_workspace(workspace: Path, arm: str, *, run_dir: Path) -> dict:
    """Refuse a workspace that breaks the isolation contract (protocol P1 to P3)."""

    workspace = workspace.resolve()
    run_dir = run_dir.resolve()
    if workspace.parent != run_dir:
        raise IsolationError("the workspace must be a direct child of the scratch run directory")
    for ancestor in run_dir.parents:
        for name in INSTRUCTION_NAMES + TREE_MARKERS:
            if (ancestor / name).exists():
                raise IsolationError(
                    "the scratch run directory sits inside a repository or instruction tree "
                    f"({name} found above it); use a scratch root outside both"
                )
    if arm == "bare":
        refs_dirs = [p for p in workspace.iterdir() if p.is_dir() and (p / "refs").is_dir()]
        if not refs_dirs:
            raise IsolationError("the bare workspace has no thread directory holding refs/")
        expected = {
            "BRIEF.md",
            "PROMPT.md",
            *(p.relative_to(workspace).as_posix() for d in refs_dirs for p in d.rglob("*") if p.is_file()),
        }
        extra = sorted(set(sha256_tree(workspace)) - expected)
        if extra:
            raise IsolationError(
                "the bare workspace holds files that are not the brief, the references "
                f"or the prompt: {extra}"
            )
    else:
        meta_path = workspace / ".anvil" / "install-metadata.json"
        if not meta_path.is_file():
            raise IsolationError("anvil is not installed in the workspace")
        installed = json.loads(meta_path.read_text(encoding="utf-8")).get("installed_skills", [])
        if "memo" not in installed:
            raise IsolationError("the workspace's anvil install does not carry the memo skill")
    return {"anvil_paths": anvil_paths(workspace) if arm == "bare" else None}


def plant_canaries(run_dir: Path) -> None:
    run_dir.mkdir(parents=True, exist_ok=True)
    for name in INSTRUCTION_NAMES:
        (run_dir / name).write_text(CANARY_TEXT, encoding="utf-8")


def canary_hits(texts, needles=()) -> int:
    """How many texts show that a file outside the arm reached the model."""

    return sum(1 for text in texts if CANARY_TOKEN in text or any(n in text for n in needles if n))


def host_instruction_needles() -> list[str]:
    """Lines of the operator's own user-level instruction files, to grep for."""

    needles = []
    for rel in (".claude/CLAUDE.md", ".codex/AGENTS.md"):
        path = Path.home() / rel
        if not path.is_file():
            continue
        for line in _read(path).splitlines():
            line = line.strip()
            if len(line) >= 60 and not line.startswith(("#", "<!--", "|", "-", "[", "`")):
                needles.append(line)
    return needles[:12]


def parse_verdict(text: str) -> dict:
    """The fields ``memo-review`` writes to ``verdict.md``.

    The three patterns mirror ``_MEMO_TOTAL``, ``_MEMO_DECISION`` and
    ``_MEMO_NO_GO_VERDICT`` in ``anvil/lib/critics.py``; the tests hold the
    two in step.
    """

    total = _TOTAL.search(text)
    decision = _DECISION.search(text)
    return {
        "total": int(total.group(1)) if total else None,
        "denominator": int(total.group(2)) if total else None,
        "advance": decision.group(1).lower() == "true" if decision else None,
        "no_go": bool(_NO_GO.search(text)),
        "critical_flags": _count_critical_flags(text),
    }


def _count_critical_flags(text: str) -> int:
    raised = 0
    in_section = False
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("#"):
            in_section = bool(re.search(r"critical\s+flags?", stripped, re.IGNORECASE))
            continue
        if in_section and stripped.startswith(("- ", "* ")):
            body = stripped[2:].strip()
            _, sep, disposition = body.partition(":")
            if not _FLAG_NOT_RAISED.match(disposition.strip() if sep else body):
                raised += 1
    return raised


def _decided_verdict(text: str) -> tuple[dict, bool]:
    """The verdict, and whether only the lenient decision pattern read it.

    ``parse_verdict`` mirrors the skill exactly. A reviewer that writes the
    decision in a form the skill's own parser does not read (``advance:
    `true` ``) is still understood here, and the run says so.
    """

    verdict = parse_verdict(text)
    if verdict["advance"] is not None:
        return verdict, False
    lenient = _LENIENT_DECISION.search(text)
    if not lenient:
        return verdict, False
    return {**verdict, "advance": lenient.group(1).lower() == "true"}, True


def versions(workspace: Path, slug: str) -> list[int]:
    pattern = re.compile(rf"{re.escape(slug)}\.(\d+)$")
    return sorted(
        int(m.group(1))
        for p in workspace.glob(f"{slug}.*")
        if p.is_dir() and (m := pattern.match(p.name))
    )


def _body(workspace: Path, slug: str, n: int) -> Path | None:
    for name in (f"{slug}.md", "memo.md"):
        path = workspace / f"{slug}.{n}" / name
        if path.is_file() and _read(path).strip():
            return path
    return None


def _producing_phase_done(workspace: Path, slug: str, n: int) -> bool:
    try:
        progress = json.loads((workspace / f"{slug}.{n}" / "_progress.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    phase = "draft" if n == 1 else "revise"
    return progress.get("phases", {}).get(phase, {}).get("state") == "done"


def _advances(verdict: dict) -> bool | None:
    """The skill's decision rule for a review that is not NO-GO.

    The order is that of ``anvil/lib/critics.py``: a raised critical flag
    blocks, then the total is held to the threshold, and the ``Decision:``
    line counts only when there is no total. ``None`` means undecidable.
    """

    if verdict["critical_flags"]:
        return False
    if verdict["total"] is not None:
        return verdict["total"] >= MEMO_THRESHOLD
    return verdict["advance"]


def _advanced_terminal(workspace: Path, slug: str, n: int) -> str:
    return "HELD" if (workspace / f"{slug}.{n}.pending").is_dir() else "READY"


def derive_state(workspace: Path, slug: str) -> dict:
    """Where the thread stands and which command runs next.

    The states are those of the memo skill's portfolio orchestrator
    (``commands/memo.md``), and a finished review is decided by
    :func:`_advances`. The runner, not the model, decides when the anvil arm
    stops.
    """

    state = {
        "versions": [],
        "latest": None,
        "next": None,
        "terminal": None,
        "verdict": None,
        "max_iterations": DEFAULT_MAX_ITERATIONS,
        "lenient_verdict": False,
        "problem": None,
    }
    found = versions(workspace, slug)
    state["versions"] = found
    if not found:
        state["next"] = "draft"
        return state
    n = found[-1]
    state["latest"] = n
    try:
        progress = json.loads((workspace / f"{slug}.{n}" / "_progress.json").read_text(encoding="utf-8"))
        cap = int(progress.get("metadata", {}).get("max_iterations") or DEFAULT_MAX_ITERATIONS)
        state["max_iterations"] = cap if cap >= 1 else DEFAULT_MAX_ITERATIONS
    except (OSError, ValueError, TypeError):
        pass
    if _body(workspace, slug, n) is None or not _producing_phase_done(workspace, slug, n):
        state["next"] = "draft" if n == 1 else "revise"
        return state
    verdict_md = workspace / f"{slug}.{n}.review" / "verdict.md"
    if not verdict_md.is_file():
        state["next"] = "review"
        return state
    verdict, lenient = _decided_verdict(_read(verdict_md))
    if lenient:
        state["lenient_verdict"] = True
    state["verdict"] = verdict
    # NO-GO comes first: the skill writes no ``Decision:`` line on it.
    advances = None if verdict["no_go"] else _advances(verdict)
    if verdict["no_go"]:
        state["terminal"] = "NO-GO"
    elif advances is None:
        state["next"] = "fail"
        state["problem"] = "unparseable_verdict"
        return state
    elif advances:
        state["terminal"] = _advanced_terminal(workspace, slug, n)
    elif n >= state["max_iterations"]:
        state["terminal"] = "BLOCKED"
    else:
        state["next"] = "revise"
        return state
    state["next"] = "done"
    return state


def collect_artifact(workspace: Path, slug: str) -> dict | None:
    """The document a judge reads: the newest version that has a body."""

    for n in reversed(versions(workspace, slug)):
        body = _body(workspace, slug, n)
        if body is None:
            continue
        companions = {
            p.relative_to(workspace).as_posix(): _read(p)
            for p in sorted(body.parent.rglob("*"))
            if p.is_file() and p != body and p.name != "_progress.json"
            and p.suffix in (".md", ".txt", ".csv", ".json")
        }
        text = _read(body)
        return {
            "source_path": body.relative_to(workspace).as_posix(),
            "word_count": len(text.split()),
            "text": text,
            "companions": companions,
        }
    return None


def collect_trajectory(workspace: Path, slug: str) -> list[dict]:
    rows = []
    for n in versions(workspace, slug):
        body = _body(workspace, slug, n)
        verdict_md = workspace / f"{slug}.{n}.review" / "verdict.md"
        verdict, lenient = _decided_verdict(_read(verdict_md)) if verdict_md.is_file() else (None, False)
        rows.append(
            {
                "version": n,
                "words": len(_read(body).split()) if body else 0,
                "review": verdict,
                "lenient": lenient,
            }
        )
    return rows


def bare_artifact(workspace: Path) -> dict | None:
    path = workspace / "memo.md"
    if not path.is_file() or not _read(path).strip():
        return None
    text = _read(path)
    return {"source_path": "memo.md", "word_count": len(text.split()), "text": text, "companions": {}}


def driver_prompt(command: str, slug: str, bench: Path = BENCH) -> str:
    template = _read(bench / "prompts" / "anvil-driver.md")
    return template.replace("{{command}}", command).replace("{{thread}}", slug)


def build_call(
    backend: str,
    model: str,
    workspace: Path,
    prompt: str,
    *,
    step: str,
    slug: str,
    stub_shape: str = "claude",
) -> dict:
    """The exact command line of one call. Live flag sets are unverified (README)."""

    if backend == "claude":
        argv = [
            "claude",
            "-p",
            "--setting-sources",
            "project",
            "--strict-mcp-config",
            "--mcp-config",
            '{"mcpServers":{}}',
            "--output-format",
            "stream-json",
            "--verbose",
            "--no-session-persistence",
            "--disallowedTools",
            "WebSearch,WebFetch",
            "--permission-mode",
            "bypassPermissions",
            "--model",
            model,
        ]
        shape = "claude"
    elif backend == "codex":
        argv = [
            "codex",
            "exec",
            "--json",
            "--skip-git-repo-check",
            "--ephemeral",
            "--ignore-user-config",
            "--sandbox",
            "workspace-write",
            "--web-search",
            "disabled",
            "--color",
            "never",
            "-C",
            str(workspace),
            "--model",
            model,
            "-",
        ]
        shape = "codex"
    elif backend == "stub":
        argv = [
            sys.executable,
            str(STUB_SCRIPT),
            "--step",
            step,
            "--shape",
            stub_shape,
            "--model",
            model,
            "--slug",
            slug,
        ]
        shape = stub_shape
    else:
        raise ValueError(f"unknown backend {backend!r}")
    return {"backend": backend, "shape": shape, "argv": argv, "cwd": str(workspace), "stdin": prompt, "env": {}}


def call(cmd: dict, *, timeout_s: int) -> dict:
    started_at = utc_now()
    clock = time.monotonic()
    env = {**os.environ, **cmd.get("env", {})}
    try:
        proc = subprocess.run(
            cmd["argv"],
            input=cmd["stdin"],
            capture_output=True,
            text=True,
            cwd=cmd["cwd"],
            env=env,
            timeout=timeout_s,
            check=False,
        )
        exit_code, out, err, timed_out = proc.returncode, proc.stdout, proc.stderr, False
    except subprocess.TimeoutExpired as exc:
        exit_code, out, err, timed_out = None, exc.stdout or "", exc.stderr or "", True
    except OSError as exc:
        exit_code, out, err, timed_out = None, "", f"{type(exc).__name__}: {exc}", False
    return {
        "started_at": started_at,
        "wall_seconds": round(time.monotonic() - clock, 3),
        "exit_code": exit_code,
        "timed_out": timed_out,
        "stdout": out,
        "stderr": err,
    }


def parse_usage(shape: str, stdout: str) -> dict:
    """Tokens, model and final text from one call's output.

    A shape the parser does not recognise yields ``usage: None`` and the raw
    event. Token totals are then reported as missing, never estimated.
    """

    parsed = {
        "parse_status": "unparsed_shape",
        "usage": None,
        "reported_model": None,
        "cost_usd": None,
        "final_text": None,
        "raw_result": None,
    }
    events = _json_lines(stdout)
    if shape not in ("claude", "codex"):
        raise ValueError(f"unknown output shape {shape!r}")
    if shape == "claude":
        result = next((e for e in reversed(events) if e.get("type") == "result"), None)
        if result is None:
            return {**parsed, "parse_status": "no_result_event"}
        parsed["raw_result"] = result
        usage = None
        model_usage = result.get("modelUsage")
        if isinstance(model_usage, dict) and model_usage:
            summed: dict[str, int] = {}
            for entry in model_usage.values():
                part = _normalize_usage(entry)
                if part is None:
                    continue
                for key, value in part.items():
                    summed[key] = summed.get(key, 0) + value
            usage = _close_usage(summed)
            parsed["reported_model"] = ", ".join(model_usage.keys())
            costs = [e.get("costUSD") for e in model_usage.values() if isinstance(e, dict)]
            if costs and all(isinstance(c, (int, float)) for c in costs):
                parsed["cost_usd"] = float(sum(costs))
        if usage is None and isinstance(result.get("usage"), dict):
            usage = _normalize_usage(result["usage"])
            parsed["reported_model"] = result.get("model")
        if usage is None:
            return parsed
        cost = result.get("total_cost_usd")
        if parsed["cost_usd"] is None and isinstance(cost, (int, float)) and not isinstance(cost, bool):
            parsed["cost_usd"] = float(cost)
        result_text = result.get("result")
        parsed["final_text"] = result_text if isinstance(result_text, str) and result_text else None
    else:
        with_usage = [e for e in events if isinstance(e.get("usage"), dict)]
        if not with_usage:
            return {**parsed, "parse_status": "no_result_event"}
        last = with_usage[-1]
        parsed["raw_result"] = last
        usage = _normalize_usage(last["usage"])
        if usage is None:
            return parsed
        texts = [
            e["item"]["text"]
            for e in events
            if isinstance(e.get("item"), dict) and isinstance(e["item"].get("text"), str) and e["item"]["text"]
        ]
        parsed["final_text"] = texts[-1] if texts else None
    parsed["usage"] = usage
    parsed["parse_status"] = "ok"
    return parsed


def _json_lines(text: str) -> list[dict]:
    events = []
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            events.append(event)
    return events


def _count(value) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    return None


def _normalize_usage(raw: dict) -> dict | None:
    """Map a CLI's usage object onto the four token fields the ledger keeps."""

    fields = {
        "inputtokens": "input_tokens",
        "outputtokens": "output_tokens",
        "cachereadinputtokens": "cache_read_tokens",
        "cachedinputtokens": "cache_read_tokens",
        "cachecreationinputtokens": "cache_creation_tokens",
    }
    picked: dict[str, int] = {}
    for key, value in raw.items():
        target = fields.get(re.sub(r"[^a-z0-9]", "", key.lower()))
        if target is not None and target not in picked and _count(value) is not None:
            picked[target] = value
    if "input_tokens" not in picked or "output_tokens" not in picked:
        return None
    picked.setdefault("cache_read_tokens", 0)
    picked.setdefault("cache_creation_tokens", 0)
    return _close_usage(picked)


def _close_usage(part: dict) -> dict:
    return {
        "input_tokens": part["input_tokens"],
        "output_tokens": part["output_tokens"],
        "cache_read_tokens": part["cache_read_tokens"],
        "cache_creation_tokens": part["cache_creation_tokens"],
        "prompt_tokens": (
            part["input_tokens"] + part["cache_read_tokens"] + part["cache_creation_tokens"]
        ),
    }


def _totals(calls: list[dict]) -> dict:
    totals: dict = {"calls": len(calls)}
    complete = bool(calls) and all(c.get("usage") is not None for c in calls)
    for key in TOKEN_KEYS:
        totals[key] = sum(c["usage"][key] for c in calls) if complete else None
    return totals


def _public_argv(argv: list[str], workspace: Path) -> list[str]:
    public = []
    for arg in argv:
        if arg in (str(workspace), sys.executable):
            public.append("<workspace>" if arg == str(workspace) else "python")
        elif arg == str(STUB_SCRIPT):
            public.append("stub_cli.py")
        else:
            public.append(arg)
    return public


def _scrub(text: str, *roots: Path) -> str:
    for root in roots:
        text = text.replace(str(root), "<path>")
    return text


def _new_record(spec: dict, backend: str, model: str, bench: Path) -> dict:
    return {
        "schema": SCHEMA,
        "issue": ISSUE,
        "run_id": make_run_id(spec),
        "kind": spec["kind"],
        "brief": spec["brief"],
        "arm": spec["arm"],
        "slot": spec["slot"],
        "repeat": spec["repeat"],
        "attempt": spec.get("attempt", 1),
        "backend": backend,
        "requested_model": model,
        "reported_model": None,
        "anvil_version": None,
        "anvil_commit": None,
        "protocol_fingerprint": protocol_fingerprint(bench),
        "started_at": utc_now(),
        "ended_at": None,
        "wall_seconds": None,
        "status": None,
        "outcome": None,
        "void_reason": None,
        "failure_reason": None,
        "error": None,
        "calls": [],
        "totals": None,
        "trajectory": [],
        "lenient_verdicts": None,
        "artifact": None,
        "isolation": None,
        "canary_detail": [],
    }


def _archive(run_dir: Path, workspace: Path, slug: str, arm: str, archive: Path) -> None:
    """Transcripts and the workspace, as a compressed archive in the scratch area."""

    archive.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive, "w:gz") as tar:
        if (run_dir / "transcript").is_dir():
            tar.add(run_dir / "transcript", arcname="transcript")
        if not workspace.is_dir():
            return
        if arm == "anvil":
            members = [workspace / "BRIEF.md", workspace / slug, *sorted(workspace.glob(f"{slug}.*"))]
        else:
            members = sorted(workspace.iterdir())
        for member in members:
            if member.exists() or member.is_symlink():
                tar.add(member, arcname=f"workspace/{member.name}")


def _save(record: dict, records: Path) -> None:
    records.mkdir(parents=True, exist_ok=True)
    # "x": a record is never overwritten.
    with (records / f"{record['run_id']}.json").open("x", encoding="utf-8") as handle:
        handle.write(json.dumps(record, indent=2, ensure_ascii=False) + "\n")
    with (records / "ledger.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(ledger_line(record), ensure_ascii=False) + "\n")


def _make_call(context: dict, step: str, attempt: int, prompt: str) -> tuple[dict, dict]:
    """One call to the backend, and the ledger entry describing it."""

    record = context["record"]
    workspace = context["workspace"]
    roots = (context["scratch"], context["anvil_src"], context["bench"], Path.home())
    cmd = build_call(
        record["backend"],
        record["requested_model"],
        workspace,
        prompt,
        step=step,
        slug=record["brief"],
        stub_shape=context["stub_shape"],
    )
    if record["backend"] == "stub" and context["stub_env"]:
        cmd["env"] = dict(context["stub_env"])
    raw = call(cmd, timeout_s=context["call_timeout_minutes"] * 60)
    parsed = parse_usage(cmd["shape"], raw["stdout"])
    entry = {
        "step": step,
        "attempt": attempt,
        "argv": _public_argv(cmd["argv"], workspace),
        "cwd": ".",
        "started_at": raw["started_at"],
        "wall_seconds": raw["wall_seconds"],
        "exit_code": raw["exit_code"],
        "timed_out": raw["timed_out"],
        "parse_status": parsed["parse_status"],
        "usage": parsed["usage"],
        "reported_model": parsed["reported_model"],
        "cost_usd": parsed["cost_usd"],
        "raw_result": parsed["raw_result"],
        "final_text": (parsed["final_text"] or "")[:4000] or None,
        "stderr_tail": _scrub(raw["stderr"], *roots)[-2000:],
    }
    return entry, raw


def _invoke(context: dict, step: str, prompt: str) -> bool:
    """Make a call, and on failure one retry. False when both failed or a cap was hit."""

    record = context["record"]
    for attempt in (1, 2):
        if len(record["calls"]) >= context["max_calls"]:
            context["cap"] = "cap_calls"
            return False
        if (time.monotonic() - context["clock"]) / 60 >= context["max_wall_minutes"]:
            context["cap"] = "cap_wall"
            return False
        entry, raw = _make_call(context, step, attempt, prompt)
        record["calls"].append(entry)
        if record["reported_model"] is None:
            record["reported_model"] = entry["reported_model"]
        context["transcripts"].append((f"{len(record['calls']):02d}-{step}", raw, prompt))
        if entry["exit_code"] == 0 and not entry["timed_out"]:
            return True
    return False


def _drive_anvil(context: dict) -> dict:
    """Run memo commands until the skill reaches a terminal state or a limit."""

    record, workspace, slug = context["record"], context["workspace"], context["record"]["brief"]
    problem = terminal = None
    record["revise_declined"] = False
    while True:
        state = derive_state(workspace, slug)
        if state["next"] in ("done", "fail"):
            problem, terminal = state["problem"], state["terminal"]
            break
        if not _invoke(context, state["next"], driver_prompt(STEPS[state["next"]], slug, context["bench"])):
            problem = context["cap"] or "cli_error"
            break
        # ``memo-revise`` step 4 reads only the ``Decision:`` line and the
        # flags, so it can decline a revision the total calls for. The shipped
        # skill stops there, and so does the run.
        verdict = state["verdict"]
        if (
            state["next"] == "revise"
            and verdict is not None
            and verdict["advance"]
            and not verdict["critical_flags"]
            and versions(workspace, slug) == state["versions"]
        ):
            record["revise_declined"] = True
            terminal = _advanced_terminal(workspace, slug, state["latest"])
            break
    record["trajectory"] = collect_trajectory(workspace, slug)
    record["lenient_verdicts"] = sum(1 for row in record["trajectory"] if row["lenient"])
    artifact = collect_artifact(workspace, slug)
    if artifact is None or problem == "cli_error":
        outcome = "NO_ARTIFACT"
    elif problem == "unparseable_verdict":
        outcome = "UNPARSEABLE_VERDICT"
    elif terminal:
        outcome = terminal
    else:
        outcome = "INCOMPLETE"
    return {"problem": problem, "artifact": artifact, "outcome": outcome}


def _drive_bare(context: dict) -> dict:
    workspace = context["workspace"]
    problem = None
    if not _invoke(context, "bare", _read(workspace / "PROMPT.md")):
        problem = context["cap"] or "cli_error"
    artifact = bare_artifact(workspace)
    return {"problem": problem, "artifact": artifact, "outcome": "COMPLETE" if artifact else "NO_ARTIFACT"}


def _assess(context: dict, inputs_before: dict, result: dict) -> None:
    """Apply the isolation checks and the status rules the protocol fixes."""

    record, workspace, arm = context["record"], context["workspace"], context["record"]["arm"]
    artifact = result["artifact"]
    record["artifact"] = artifact
    outputs = [raw["stdout"] for _, raw, _ in context["transcripts"]]
    if artifact:
        outputs.append(artifact["text"])
    detail = []
    needles = host_instruction_needles()
    for index, out in enumerate(outputs, 1):
        if CANARY_TOKEN in out:
            detail.append(f"planted canary in output {index}")
        if any(needle in out for needle in needles):
            detail.append(f"host instruction line in output {index}")
    inputs_after = {
        p.relative_to(workspace).as_posix(): sha256_file(p)
        for p in tracked_inputs(workspace, record["brief"], arm)
        if p.is_file()
    }
    leaked = bool(anvil_paths(workspace)) if arm == "bare" else None
    record["canary_detail"] = detail
    record["isolation"] = {
        "input_hashes_unchanged": inputs_after == inputs_before,
        "canary_hits": len(detail),
        "bare_has_anvil_files": leaked,
    }
    record["outcome"] = result["outcome"]
    if context["cap"]:
        record.update(status="failed", failure_reason=context["cap"])
    elif result["problem"] in ("cli_error", "unparseable_verdict"):
        record.update(status="failed", failure_reason=result["problem"])
    elif artifact is None:
        record.update(status="failed", failure_reason="no_artifact")
    elif detail:
        record.update(status="void", void_reason="isolation_canary")
    elif not record["isolation"]["input_hashes_unchanged"]:
        record.update(status="void", void_reason="input_mutation")
    elif leaked:
        record.update(status="void", void_reason="anvil_files_in_bare_workspace")
    elif record["backend"] == "stub":
        record.update(status="void", void_reason="no_model_called")
    else:
        record.update(status="ok")


def _close(context: dict, run_dir: Path, records: Path) -> dict:
    record = context["record"]
    record["ended_at"] = utc_now()
    record["wall_seconds"] = round(time.monotonic() - context["clock"], 3)
    transcript_dir = run_dir / "transcript"
    transcript_dir.mkdir(parents=True, exist_ok=True)
    for name, raw, prompt in context["transcripts"]:
        (transcript_dir / f"{name}.stdout.txt").write_text(raw["stdout"], encoding="utf-8")
        (transcript_dir / f"{name}.stderr.txt").write_text(raw["stderr"], encoding="utf-8")
        (transcript_dir / f"{name}.prompt.txt").write_text(prompt, encoding="utf-8")
    record["totals"] = _totals(record["calls"])
    archive = context["scratch"] / "archives" / f"{record['run_id']}.tar.gz"
    _archive(run_dir, context["workspace"], record["brief"], record["arm"] or "bare", archive)
    record["archive"] = archive.name
    _save(record, records)
    return record


def _context(record: dict, workspace: Path, **options) -> dict:
    return {
        "record": record,
        "workspace": workspace,
        "scratch": Path(options["scratch"]),
        "anvil_src": Path(options["anvil_src"]),
        "bench": Path(options["bench"]),
        "clock": time.monotonic(),
        "max_calls": options["max_calls"],
        "max_wall_minutes": options["max_wall_minutes"],
        "call_timeout_minutes": options["call_timeout_minutes"],
        "stub_env": options.get("stub_env"),
        "stub_shape": options.get("stub_shape", "claude"),
        "transcripts": [],
        "cap": None,
    }


def run_arm(
    spec: dict,
    *,
    backend: str,
    model: str,
    scratch: Path,
    records: Path,
    anvil_src: Path = ANVIL_SRC_DEFAULT,
    sync: bool = True,
    max_calls: int = MAX_CALLS,
    max_wall_minutes: int = MAX_WALL_MINUTES,
    call_timeout_minutes: int = CALL_TIMEOUT_MINUTES,
    stub_env: dict | None = None,
    stub_shape: str = "claude",
    bench: Path = BENCH,
) -> dict:
    """Run one arm once, in a fresh workspace, and record every call."""

    scratch, records, bench = Path(scratch), Path(records), Path(bench)
    slug, arm = spec["brief"], spec["arm"]
    run_dir = scratch / make_run_id(spec)
    if run_dir.exists() or (records / f"{run_dir.name}.json").exists():
        raise FileExistsError(f"run id already used: {run_dir.name}; rerun it as a new attempt")
    workspace = run_dir / "workspace"
    record = _new_record(spec, backend, model, bench)
    context = _context(
        record,
        workspace,
        scratch=scratch,
        anvil_src=anvil_src,
        bench=bench,
        max_calls=max_calls,
        max_wall_minutes=max_wall_minutes,
        call_timeout_minutes=call_timeout_minutes,
        stub_env=stub_env,
        stub_shape=stub_shape,
    )
    try:
        info = prepare_workspace(slug, arm, workspace, anvil_src=anvil_src, sync=sync, bench=bench)
        plant_canaries(run_dir)
        check_workspace(workspace, arm, run_dir=run_dir)
    except (IsolationError, OSError, ValueError, KeyError) as exc:
        record["error"] = _scrub(f"{type(exc).__name__}: {exc}", scratch, anvil_src, bench, Path.home())[:2000]
        record.update(status="failed", failure_reason="prepare_error", outcome="NO_ARTIFACT")
        return _close(context, run_dir, records)
    record["anvil_version"] = info.get("anvil_version")
    record["anvil_commit"] = info.get("anvil_commit")
    drive = _drive_anvil if arm == "anvil" else _drive_bare
    _assess(context, info["input_hashes"], drive(context))
    return _close(context, run_dir, records)


def run_probe(
    backend: str,
    model: str,
    *,
    scratch: Path,
    records: Path,
    anvil_src: Path = ANVIL_SRC_DEFAULT,
    bench: Path = BENCH,
    call_timeout_minutes: int = CALL_TIMEOUT_MINUTES,
) -> dict:
    """One call that asks the model which instruction files are in its context."""

    scratch, records, bench = Path(scratch), Path(records), Path(bench)
    slug = list_briefs(bench)[0]
    used = _used_numbers(rf"probe--{re.escape(backend)}--r([0-9]+)", records, scratch)
    run_id = f"probe--{backend}--r{max(used, default=0) + 1}"
    run_dir = scratch / run_id
    workspace = run_dir / "workspace"
    record = _new_record(
        {"kind": "probe", "brief": slug, "arm": "bare", "slot": "A", "repeat": 1, "attempt": 1},
        backend,
        model,
        bench,
    )
    record.update(run_id=run_id, arm=None, slot=None, repeat=None)
    context = _context(
        record,
        workspace,
        scratch=scratch,
        anvil_src=anvil_src,
        bench=bench,
        max_calls=1,
        max_wall_minutes=MAX_WALL_MINUTES,
        call_timeout_minutes=call_timeout_minutes,
        stub_env=None,
    )
    try:
        prepare_workspace(slug, "bare", workspace, anvil_src=anvil_src, bench=bench)
        plant_canaries(run_dir)
        check_workspace(workspace, "bare", run_dir=run_dir)
    except (IsolationError, OSError, ValueError) as exc:
        record["error"] = _scrub(f"{type(exc).__name__}: {exc}", scratch, anvil_src, bench, Path.home())[:2000]
        record.update(status="failed", failure_reason="prepare_error", outcome="NO_ANSWER")
        return _close(context, run_dir, records)
    entry, _ = _make_call(context, "probe", 1, _read(bench / "prompts" / "isolation-probe.md"))
    record["calls"] = [entry]
    record["reported_model"] = entry["reported_model"]
    listing = [line.strip() for line in (entry["final_text"] or "").splitlines() if line.strip()]
    outside = [line for line in listing if line not in ("END", "NONE")]
    record["probe"] = {"listed": listing, "files_outside_workspace": outside}
    if entry["exit_code"] != 0:
        record.update(status="failed", failure_reason="cli_error", outcome="NO_ANSWER")
    elif backend == "stub":
        record.update(status="void", void_reason="no_model_called", outcome="ANSWERED")
    else:
        record.update(status="ok", outcome="ANSWERED")
    return _close(context, run_dir, records)


def ledger_line(record: dict) -> dict:
    return {key: record.get(key) for key in LEDGER_FIELDS}


def validate_records(records_dir: Path) -> list[str]:
    """Every problem found in the ledger and the record files; empty when clean."""

    records_dir = Path(records_dir)
    ledger = records_dir / "ledger.jsonl"
    if not ledger.is_file():
        return [f"{ledger.name}: missing"]
    problems: list[str] = []
    seen: dict[str, dict] = {}
    for number, line in enumerate(ledger.read_text(encoding="utf-8").splitlines(), 1):
        try:
            row = json.loads(line)
        except ValueError:
            problems.append(f"ledger.jsonl line {number}: not JSON")
            continue
        run_id = row.get("run_id") if isinstance(row, dict) else None
        if not isinstance(run_id, str) or not RUN_ID_RE.match(run_id):
            problems.append(f"ledger.jsonl line {number}: malformed run_id {run_id!r}")
            continue
        if run_id in seen:
            problems.append(f"ledger.jsonl line {number}: duplicate run_id {run_id}")
            continue
        seen[run_id] = row
        path = records_dir / f"{run_id}.json"
        if not path.is_file():
            problems.append(f"{run_id}: no record file")
            continue
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            problems.append(f"{run_id}: record file is not JSON")
            continue
        if not isinstance(record, dict):
            problems.append(f"{run_id}: record file is not an object")
            continue
        if record.get("run_id") != run_id:
            problems.append(f"{run_id}: record file names {record.get('run_id')!r}")
        elif ledger_line(record) != row:
            problems.append(f"{run_id}: ledger line differs from the record file")
        problems.extend(_check_record(run_id, record))
    for path in sorted(records_dir.glob("*.json")):
        if path.stem not in seen:
            problems.append(f"{path.stem}: record file with no ledger line")
    return problems


def _check_record(run_id: str, record: dict) -> list[str]:
    def bad(message: str) -> list[str]:
        return [f"{run_id}: {message}"]

    if record.get("schema") != SCHEMA:
        return bad("unknown record schema")
    problems: list[str] = []
    status = record.get("status")
    if status not in ("ok", "failed", "void"):
        problems += bad(f"status {status!r} is not ok, failed or void")
    else:
        reason = record.get("void_reason" if status == "void" else "failure_reason")
        other = record.get("failure_reason" if status == "void" else "void_reason")
        if status == "ok" and (reason or other):
            problems += bad("an ok run carries a reason")
        if status != "ok" and not reason:
            problems += bad(f"a {status} run needs a reason")
        if other:
            problems += bad(f"a {status} run carries the other kind of reason")
    if record.get("backend") == "stub" and status != "void":
        problems += bad(f"a stub record can never be {status!r}: it calls no model")
    for key in ("totals", "calls", "started_at", "protocol_fingerprint"):
        if record.get(key) is None:
            problems += bad(f"missing {key}")
    calls = record.get("calls") or []
    for index, entry in enumerate(calls, 1):
        usage = entry.get("usage")
        if usage is None:
            continue
        if not all(isinstance(usage.get(key), int) for key in TOKEN_KEYS):
            problems += bad(f"call {index}: a token field is missing")
        elif usage["prompt_tokens"] != sum(
            usage[k] for k in ("input_tokens", "cache_read_tokens", "cache_creation_tokens")
        ):
            problems += bad(f"call {index}: prompt_tokens is not the sum of its parts")
    totals = record.get("totals")
    if isinstance(totals, dict) and all(isinstance(totals.get(key), int) for key in TOKEN_KEYS):
        for key in TOKEN_KEYS:
            if totals[key] != sum(c["usage"][key] for c in calls if c.get("usage")):
                problems += bad(f"totals.{key} is not the sum of the calls")
    return problems


class _Refusal(Exception):
    """A precondition failed. The message is printed and the exit code is 2."""


def _parse_model(values: list[str]) -> dict[str, str]:
    overrides = {}
    for value in values:
        slot, _, model = value.partition("=")
        if slot not in SLOTS or not model.strip():
            raise _Refusal(f"--model expects SLOT=MODEL with SLOT in {SLOTS}; got {value!r}")
        overrides[slot] = model.strip()
    return overrides


def _resolve(args: argparse.Namespace) -> tuple[list[str], dict, dict]:
    """The slots in play, each with its model and its backend."""

    models = load_models()["slots"]
    kind = getattr(args, "kind", None)
    slots = list(dict.fromkeys(args.slots or [])) or (["A"] if kind == "smoke" else list(SLOTS))
    overrides = _parse_model(getattr(args, "model", None) or [])
    try:
        chosen = {slot: overrides.get(slot, models[slot]["model"]) for slot in slots}
        backends = {slot: getattr(args, "backend", None) or models[slot]["backend"] for slot in slots}
    except KeyError as exc:
        raise _Refusal(f"models.json has no slot {exc.args[0]!r}") from None
    return slots, chosen, backends


def _require_models(slots: list[str], chosen: dict) -> None:
    unset = [slot for slot in slots if chosen[slot] is None]
    if unset:
        raise _Refusal(
            f"model slot {', '.join(unset)} is not set. Pass --model SLOT=MODEL or fill models.json."
        )


def _settings(args: argparse.Namespace, chosen: dict, backends: dict) -> dict:
    return {
        "scratch": args.scratch,
        "records": args.records,
        "anvil_src": args.anvil_src,
        "sync": not args.no_sync,
        "models": chosen,
        "backends": backends,
        "max_calls": args.max_calls,
        "max_wall_minutes": args.max_wall_minutes,
        "call_timeout_minutes": args.call_timeout_minutes,
    }


def _select_runs(args: argparse.Namespace, slots: list[str]) -> list[dict]:
    runs = plan_matrix(list_briefs(), slots, args.kind)
    for key in ("brief", "arm", "repeat"):
        wanted = getattr(args, key, None)
        if wanted:
            runs = [spec for spec in runs if spec[key] in wanted]
    if not runs:
        raise _Refusal("the filters select no runs")
    if args.kind == "measured" and not args.no_shuffle:
        random.Random(SHUFFLE_SEED).shuffle(runs)
        print(f"Run order shuffled with seed {SHUFFLE_SEED}, so arm and slot effects spread over time.")
    return runs


def _preview(runs: list[dict], settings: dict) -> None:
    """Build every workspace and print the first command. Invoke nothing."""

    scratch = settings["scratch"]
    for spec in runs:
        arm = spec["arm"]
        run_dir = scratch / f"{spec['kind']}--preview" / f"{spec['brief']}--{arm}"
        shutil.rmtree(run_dir, ignore_errors=True)
        workspace = run_dir / "workspace"
        prepare_workspace(
            spec["brief"], arm, workspace, anvil_src=settings["anvil_src"], sync=settings["sync"]
        )
        plant_canaries(run_dir)
        check_workspace(workspace, arm, run_dir=run_dir)
        if arm == "bare":
            step, prompt = "bare", _read(workspace / "PROMPT.md")
        else:
            step = "draft"
            prompt = driver_prompt(STEPS[step], spec["brief"])
        cmd = build_call(
            settings["backends"][spec["slot"]],
            settings["models"][spec["slot"]],
            workspace,
            prompt,
            step=step,
            slug=spec["brief"],
        )
        print(f"[{make_run_id(spec)}] cwd=<workspace> argv={' '.join(_public_argv(cmd['argv'], workspace))}")
        print(f"    stdin: {len(prompt)} characters; first line: {prompt.splitlines()[0]}")
    print(f"Prepared {len(runs)} run(s) and invoked nothing. Add --execute to run them.")


def _execute(runs: list[dict], settings: dict) -> int:
    failed = 0
    for spec in runs:
        record = run_arm(
            spec,
            backend=settings["backends"][spec["slot"]],
            model=settings["models"][spec["slot"]],
            scratch=settings["scratch"],
            records=settings["records"],
            anvil_src=settings["anvil_src"],
            sync=settings["sync"],
            max_calls=settings["max_calls"],
            max_wall_minutes=settings["max_wall_minutes"],
            call_timeout_minutes=settings["call_timeout_minutes"],
        )
        if record["status"] == "failed":
            failed += 1
        reason = record["void_reason"] or record["failure_reason"] or ""
        tokens = record["totals"].get("prompt_tokens")
        print(
            f"[{record['run_id']}] {record['status']}{(' ' + reason) if reason else ''}"
            f" | outcome={record['outcome']} | calls={len(record['calls'])}"
            f" | prompt_tokens={tokens} | wall={record['wall_seconds']}s"
        )
    if set(settings["backends"].values()) == {"stub"}:
        print("Stub backend: no model was called. These records are void and are never counted.")
    print(f"Records: {settings['records']}")
    return 1 if failed else 0


def _cmd_plan(args: argparse.Namespace) -> int:
    slots, _, _ = _resolve(args)
    runs = plan_matrix(list_briefs(), slots, args.kind)
    for spec in runs:
        print(
            f"{make_run_id(spec)}  brief={spec['brief']} arm={spec['arm']}"
            f" slot={spec['slot']} repeat={spec['repeat']}"
        )
    print(f"{len(runs)} run(s) in the {args.kind} matrix.")
    return 0


def _cmd_validate(args: argparse.Namespace) -> int:
    problems = validate_records(args.records)
    for problem in problems:
        print(problem)
    if problems:
        return 1
    lines = (args.records / "ledger.jsonl").read_text(encoding="utf-8").splitlines()
    print(f"Records OK: {len(lines)} run(s) in {args.records}")
    return 0


def _cmd_probe(args: argparse.Namespace) -> int:
    slots, chosen, backends = _resolve(args)
    _require_models(slots, chosen)
    if not args.execute:
        print("Nothing was invoked. The probe makes one model call per slot; add --execute to make it.")
        return 0
    for slot in slots:
        record = run_probe(
            backends[slot],
            chosen[slot],
            scratch=args.scratch,
            records=args.records,
            anvil_src=args.anvil_src,
            call_timeout_minutes=args.call_timeout_minutes,
        )
        outside = record.get("probe", {}).get("files_outside_workspace", [])
        verdict = "LEAK" if outside else "clean"
        print(f"[{record['run_id']}] {record['status']} | {verdict} | instruction files listed outside the workspace: {outside}")
    return 0


def _cmd_run(args: argparse.Namespace) -> int:
    slots, chosen, backends = _resolve(args)
    if args.kind == "measured" and args.execute and not args.operator_approved:
        raise _Refusal(
            "a measured run needs --operator-approved. The protocol requires the operator's "
            "go-ahead on the posted quota estimate before the full run starts."
        )
    _require_models(slots, chosen)
    runs = _select_runs(args, slots)
    settings = _settings(args, chosen, backends)
    runs = allocate_attempts(
        runs, records=args.records, scratch=args.scratch, backends=backends, models=chosen
    )
    if not args.execute:
        _preview(runs, settings)
        return 0
    return _execute(runs, settings)


def _common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--scratch", type=Path, default=SCRATCH_DEFAULT, help="workspaces and archives; outside every repository")
    parser.add_argument("--records", type=Path, default=RECORDS_DEFAULT, help="where run records and the ledger go")
    parser.add_argument("--anvil-src", type=Path, default=ANVIL_SRC_DEFAULT, help="the anvil checkout the anvil arm installs from")
    parser.add_argument("--no-sync", action="store_true", help="skip the installer's uv sync")
    parser.add_argument("--max-calls", type=int, default=MAX_CALLS)
    parser.add_argument("--max-wall-minutes", type=int, default=MAX_WALL_MINUTES)
    parser.add_argument("--call-timeout-minutes", type=int, default=CALL_TIMEOUT_MINUTES)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="run.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    verbs = parser.add_subparsers(dest="verb", required=True)

    plan = verbs.add_parser("plan", help="list the pre-registered runs")
    plan.add_argument("--kind", choices=("smoke", "measured"), required=True)
    plan.add_argument("--slots", nargs="+", choices=SLOTS, default=list(SLOTS))

    probe = verbs.add_parser("probe", help="ask a backend which instruction files it loads")
    _common(probe)
    probe.add_argument("--backend", choices=BACKENDS, help="overrides the backend in models.json")
    probe.add_argument("--model", action="append", default=[], metavar="SLOT=MODEL")
    probe.add_argument("--slots", nargs="+", choices=SLOTS, default=None)
    probe.add_argument("--execute", action="store_true", help="make the call; without it nothing is invoked")

    validate = verbs.add_parser("validate", help="check the ledger against the record files")
    validate.add_argument("--records", type=Path, default=RECORDS_DEFAULT)

    run = verbs.add_parser("run", help="prepare, or prepare and run, a set of runs")
    run.add_argument("--kind", choices=("smoke", "measured"), required=True)
    run.add_argument("--slots", nargs="+", choices=SLOTS, default=None)
    run.add_argument("--brief", action="append", help="only these briefs")
    run.add_argument("--arm", action="append", choices=ARMS, help="only these arms")
    run.add_argument("--repeat", type=int, action="append", help="only these repeats")
    run.add_argument("--backend", choices=BACKENDS, help="overrides the backends in models.json")
    run.add_argument("--model", action="append", default=[], metavar="SLOT=MODEL", help="overrides a slot's model")
    run.add_argument("--execute", action="store_true", help="invoke the backend; without it nothing is called")
    run.add_argument("--operator-approved", action="store_true", help="the operator has approved the full run")
    run.add_argument("--no-shuffle", action="store_true", help="keep matrix order instead of the fixed-seed shuffle")
    _common(run)

    args = parser.parse_args(argv)
    handlers = {"plan": _cmd_plan, "validate": _cmd_validate, "probe": _cmd_probe, "run": _cmd_run}
    try:
        return handlers[args.verb](args)
    except (_Refusal, FileExistsError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
