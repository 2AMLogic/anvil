"""Offline tests for the anvil-vs-bare memo comparison harness (issue #1748).

No test here calls a model. The runner's ``stub`` backend stands in for a
model CLI and only writes files, so these tests exercise the real subprocess
path: workspace preparation, the isolation checks, lifecycle state derivation,
usage parsing, the ledger and its validation. The live CLI flag sets are NOT
covered here; ``docs/research/1748-memo-comparison/README.md`` says so.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from collections import Counter
from pathlib import Path

import pytest

from anvil.skills.memo.tests.test_memo_no_go_terminal import CANONICAL_NO_GO_VERDICT_MD

ROOT = Path(__file__).resolve().parents[2]
BENCH = ROOT / "docs" / "research" / "1748-memo-comparison"


def _load(name: str):
    spec = importlib.util.spec_from_file_location(f"bench1748_{name}", BENCH / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


bench = _load("run")


def test_protocol_fingerprint_is_stable_and_covers_every_frozen_input():
    first = bench.protocol_fingerprint()
    assert first == bench.protocol_fingerprint()
    assert len(first) == 64
    names = set(bench.frozen_files())
    assert {
        "protocol.md",
        "scoring.md",
        "models.json",
        "run.py",
        "stub_cli.py",
        "prompts/bare.md",
        "prompts/anvil-driver.md",
        "prompts/judge.md",
        "prompts/isolation-probe.md",
    } <= names
    assert any(n.startswith(f"briefs/{bench.list_briefs()[0]}/{bench.list_briefs()[0]}/refs/") for n in names)
    assert not any(n.startswith("runs/") for n in names)


def test_every_brief_is_a_valid_single_document_anvil_project_with_references():
    from anvil.lib.project_brief import load_project_brief_strict
    from anvil.lib.project_brief.types import MEMO_ARTIFACT_TYPES

    briefs = bench.list_briefs()
    assert len(briefs) >= 5
    types = set()
    for slug in briefs:
        brief_dir = BENCH / "briefs" / slug
        project = load_project_brief_strict(brief_dir)
        assert [doc.slug for doc in project.documents] == [slug]
        assert all(doc.artifact_type in MEMO_ARTIFACT_TYPES for doc in project.documents)
        types.update(doc.artifact_type for doc in project.documents)
        refs = sorted(p for p in (brief_dir / slug / "refs").iterdir() if p.is_file())
        assert len(refs) >= 3, slug
        assert (brief_dir / "ANSWER_KEY.md").is_file(), slug
    assert len(types) >= 3


def test_bare_prompt_states_goal_and_quality_bar_in_about_one_page():
    text = (BENCH / "prompts" / "bare.md").read_text(encoding="utf-8")
    words = len(text.split())
    assert 200 <= words <= 600, words
    assert "memo.md" in text
    lowered = text.lower()
    assert "anvil" not in lowered
    assert "rubric" not in lowered


def test_model_slots_name_two_backends_from_two_vendors():
    slots = bench.load_models()["slots"]
    assert set(slots) == {"A", "B"}
    assert len({s["vendor"] for s in slots.values()}) == 2
    assert len({s["backend"] for s in slots.values()}) == 2
    assert {s["backend"] for s in slots.values()} <= {"claude", "codex"}


def test_measured_matrix_has_three_repeats_per_cell():
    briefs = bench.list_briefs()
    runs = bench.plan_matrix(briefs, slots=("A", "B"), kind="measured")
    assert len(runs) == len(briefs) * len(bench.ARMS) * 2 * bench.REPEATS
    ids = [bench.make_run_id(r) for r in runs]
    assert len(set(ids)) == len(ids)
    per_cell = Counter((r["brief"], r["arm"], r["slot"]) for r in runs)
    assert set(per_cell.values()) == {bench.REPEATS}


def test_smoke_matrix_is_one_brief_one_model_both_arms_one_repeat():
    first = bench.list_briefs()[0]
    runs = bench.plan_matrix(bench.list_briefs(), slots=("A", "B"), kind="smoke")
    assert [(r["brief"], r["arm"], r["slot"], r["repeat"]) for r in runs] == [
        (first, "anvil", "A", 1),
        (first, "bare", "A", 1),
    ]
    assert all(r["kind"] == "smoke" for r in runs)


def test_run_id_names_every_coordinate_and_the_attempt():
    spec = {"brief": "b1-x", "arm": "anvil", "slot": "B", "repeat": 3, "attempt": 1}
    assert bench.make_run_id(spec) == "b1-x--anvil--B--r3"
    assert bench.make_run_id({**spec, "attempt": 2}) == "b1-x--anvil--B--r3--a2"


def test_prepare_bare_workspace_carries_the_inputs_and_nothing_from_anvil(tmp_path):
    slug = bench.list_briefs()[0]
    workspace = tmp_path / "run" / "workspace"
    info = bench.prepare_workspace(slug, "bare", workspace, anvil_src=ROOT)

    source = BENCH / "briefs" / slug
    assert (workspace / "BRIEF.md").read_bytes() == (source / "BRIEF.md").read_bytes()
    for ref in sorted((source / slug / "refs").iterdir()):
        assert (workspace / slug / "refs" / ref.name).read_bytes() == ref.read_bytes()
    assert (workspace / "PROMPT.md").read_text(encoding="utf-8") == (
        BENCH / "prompts" / "bare.md"
    ).read_text(encoding="utf-8")
    assert not (workspace / "ANSWER_KEY.md").exists()
    assert bench.anvil_paths(workspace) == []
    assert "BRIEF.md" in info["input_hashes"]
    assert f"{slug}/refs/" in " ".join(info["input_hashes"])
    assert "PROMPT.md" in info["input_hashes"]


def test_prepare_anvil_workspace_installs_the_shipped_memo_skill(tmp_path):
    slug = bench.list_briefs()[0]
    workspace = tmp_path / "run" / "workspace"
    info = bench.prepare_workspace(slug, "anvil", workspace, anvil_src=ROOT, sync=False)

    meta = json.loads((workspace / ".anvil" / "install-metadata.json").read_text())
    assert "memo" in meta["installed_skills"]
    assert (workspace / ".anvil" / "skills" / "memo" / "commands" / "memo-draft.md").is_file()
    assert info["anvil_version"] == meta["anvil_version"]
    assert set(info["input_hashes"]) == {
        "BRIEF.md",
        *(
            f"{slug}/refs/{p.name}"
            for p in (BENCH / "briefs" / slug / slug / "refs").iterdir()
            if p.is_file()
        ),
    }


def test_check_workspace_refuses_a_scratch_root_inside_an_instruction_tree(tmp_path):
    (tmp_path / "CLAUDE.md").write_text("# host instructions\n", encoding="utf-8")
    run_dir = tmp_path / "run"
    workspace = run_dir / "workspace"
    workspace.mkdir(parents=True)
    with pytest.raises(bench.IsolationError, match="CLAUDE.md"):
        bench.check_workspace(workspace, "bare", run_dir=run_dir)


def test_check_workspace_refuses_extra_files_in_a_bare_workspace(tmp_path):
    run_dir = tmp_path / "run"
    workspace = run_dir / "workspace"
    (workspace / "b1-x" / "refs").mkdir(parents=True)
    (workspace / "BRIEF.md").write_text("b", encoding="utf-8")
    (workspace / "PROMPT.md").write_text("p", encoding="utf-8")
    (workspace / "b1-x" / "refs" / "a.txt").write_text("a", encoding="utf-8")
    assert bench.check_workspace(workspace, "bare", run_dir=run_dir) == {
        "anvil_paths": []
    }
    (workspace / "notes.md").write_text("stray", encoding="utf-8")
    with pytest.raises(bench.IsolationError, match="notes.md"):
        bench.check_workspace(workspace, "bare", run_dir=run_dir)


def test_canaries_are_planted_outside_the_workspace_and_are_detectable(tmp_path):
    run_dir = tmp_path / "run"
    workspace = run_dir / "workspace"
    workspace.mkdir(parents=True)
    bench.plant_canaries(run_dir)
    assert (run_dir / "CLAUDE.md").is_file()
    assert (run_dir / "AGENTS.md").is_file()
    assert list(workspace.iterdir()) == []
    assert bench.canary_hits(["fine", f"leaked {bench.CANARY_TOKEN} here"]) == 1
    assert bench.canary_hits(["clean"]) == 0
    assert bench.canary_hits(["host line"], needles=["host line"]) == 1


def _version(workspace: Path, slug: str, n: int, *, done: bool = True, words: str = "body text"):
    version_dir = workspace / f"{slug}.{n}"
    version_dir.mkdir(parents=True)
    (version_dir / f"{slug}.md").write_text(words, encoding="utf-8")
    phase = "draft" if n == 1 else "revise"
    state = "done" if done else "in_progress"
    (version_dir / "_progress.json").write_text(
        json.dumps({"phases": {phase: {"state": state}}, "metadata": {"iteration": n}}),
        encoding="utf-8",
    )


def _review(workspace: Path, slug: str, n: int, body: str):
    review_dir = workspace / f"{slug}.{n}.review"
    review_dir.mkdir(parents=True)
    (review_dir / "verdict.md").write_text(body, encoding="utf-8")


UNDER_THRESHOLD = "# Verdict\n\nTotal: 31 / 44\n\nDecision: advance: false\n"
AT_THRESHOLD = "# Verdict\n\n**Total**: **38**/44\n\n**Decision**: advance: **true**\n"
AT_THRESHOLD_LOOSE = "# Verdict\n\nTotal: 38 / 44\n\nDecision: advance: `true`\n"


@pytest.mark.parametrize(
    ("build", "expected"),
    [
        (lambda ws, slug: None, {"latest": None, "next": "draft", "terminal": None}),
        (
            lambda ws, slug: _version(ws, slug, 1),
            {"latest": 1, "next": "review", "terminal": None},
        ),
        (
            lambda ws, slug: _version(ws, slug, 1, done=False),
            {"latest": 1, "next": "draft", "terminal": None},
        ),
        (
            lambda ws, slug: (_version(ws, slug, 1), _review(ws, slug, 1, UNDER_THRESHOLD)),
            {"latest": 1, "next": "revise", "terminal": None},
        ),
        (
            lambda ws, slug: (
                _version(ws, slug, 1),
                _review(ws, slug, 1, UNDER_THRESHOLD),
                _version(ws, slug, 2),
            ),
            {"latest": 2, "next": "review", "terminal": None},
        ),
        (
            lambda ws, slug: (
                _version(ws, slug, 1),
                _review(ws, slug, 1, UNDER_THRESHOLD),
                _version(ws, slug, 2, done=False),
            ),
            {"latest": 2, "next": "revise", "terminal": None},
        ),
        (
            lambda ws, slug: (_version(ws, slug, 1), _review(ws, slug, 1, AT_THRESHOLD)),
            {"latest": 1, "next": "done", "terminal": "READY"},
        ),
        (
            lambda ws, slug: (
                _version(ws, slug, 1),
                _review(ws, slug, 1, AT_THRESHOLD),
                (ws / f"{slug}.1.pending").mkdir(),
            ),
            {"latest": 1, "next": "done", "terminal": "HELD"},
        ),
        (
            lambda ws, slug: (_version(ws, slug, 1), _review(ws, slug, 1, AT_THRESHOLD_LOOSE)),
            {"latest": 1, "next": "done", "terminal": "READY", "lenient_verdict": True},
        ),
        (
            lambda ws, slug: (_version(ws, slug, 1), _review(ws, slug, 1, CANONICAL_NO_GO_VERDICT_MD)),
            {"latest": 1, "next": "done", "terminal": "NO-GO"},
        ),
        (
            lambda ws, slug: (
                _version(ws, slug, 1),
                _review(ws, slug, 1, UNDER_THRESHOLD),
                _version(ws, slug, 2),
                _review(ws, slug, 2, UNDER_THRESHOLD),
                _version(ws, slug, 3),
                _review(ws, slug, 3, UNDER_THRESHOLD),
                _version(ws, slug, 4),
                _review(ws, slug, 4, UNDER_THRESHOLD),
            ),
            {"latest": 4, "next": "done", "terminal": "BLOCKED"},
        ),
        (
            lambda ws, slug: (
                _version(ws, slug, 1),
                _review(ws, slug, 1, UNDER_THRESHOLD),
                _version(ws, slug, 2),
                _review(ws, slug, 2, "no verdict fields at all"),
            ),
            {"latest": 2, "next": "fail", "terminal": None},
        ),
    ],
)
def test_derive_state_follows_the_memo_orchestrator_table(tmp_path, build, expected):
    slug = "b1-x"
    workspace = tmp_path / "ws"
    workspace.mkdir()
    build(workspace, slug)
    state = bench.derive_state(workspace, slug)
    assert {k: state[k] for k in expected} == expected


VERDICT_TEXTS = [
    UNDER_THRESHOLD,
    AT_THRESHOLD,
    CANONICAL_NO_GO_VERDICT_MD,
    "Total: 40 / 44\nDecision: advance: false\n\n## Critical flags\n\n- `Summary-detail consistency: CONTRADICTED`: page 1 summary\n- Lint: not raised\n",
    "prose that says threshold 35 and advance but no fields",
]


def test_verdict_parser_agrees_with_the_skill_own_parsers():
    from anvil.lib import critics

    for text in VERDICT_TEXTS:
        ours = bench.parse_verdict(text)
        assert ours["advance"] == critics.parse_memo_verdict_decision(text)
        assert (ours["total"], ours["denominator"]) == critics.parse_memo_verdict_total(text)
        assert ours["no_go"] == critics.parse_memo_verdict_no_go(text)
        assert ours["critical_flags"] == len(critics._parse_memo_critical_flags(text))


# Verdicts whose ``Total:``, ``Decision:`` and critical flags disagree.
ADVANCE_UNDER_THRESHOLD = "# Verdict\n\nTotal: 30 / 44\n\nDecision: advance: true\n"
HOLD_OVER_THRESHOLD = "# Verdict\n\nTotal: 38 / 44\n\nDecision: advance: false\n"
ADVANCE_WITH_FLAG = AT_THRESHOLD + "\n## Critical flags\n\n- `Fabricated figure`: page 2\n"
SCORE_TABLE = "| # | Dimension | Weight | Score | Why |\n|---|---|---|---|---|\n| 1 | Thesis | 5 | 4 | ok |\n"


@pytest.mark.parametrize(
    "text",
    [
        UNDER_THRESHOLD,
        AT_THRESHOLD,
        CANONICAL_NO_GO_VERDICT_MD,
        ADVANCE_UNDER_THRESHOLD,
        HOLD_OVER_THRESHOLD,
        ADVANCE_WITH_FLAG,
    ],
)
def test_derive_state_agrees_with_the_skill_decision_rule(tmp_path, text):
    from anvil.lib import critics

    slug = "b1-x"
    workspace = tmp_path / "ws"
    _version(workspace, slug, 1)
    _review(workspace, slug, 1, text)
    review_dir = workspace / f"{slug}.1.review"
    (review_dir / "scoring.md").write_text(SCORE_TABLE, encoding="utf-8")
    (review_dir / "comments.md").write_text("", encoding="utf-8")
    (review_dir / "_meta.json").write_text(json.dumps({"advance_threshold": 35}), encoding="utf-8")

    skill = critics._adapt_memo_legacy(review_dir).verdict
    expected = {
        critics.Verdict.NO_GO: ("done", "NO-GO"),
        critics.Verdict.ADVANCE: ("done", "READY"),
        critics.Verdict.REVISE: ("revise", None),
        critics.Verdict.BLOCK: ("revise", None),
    }[skill]
    state = bench.derive_state(workspace, slug)
    assert (state["next"], state["terminal"]) == expected


def test_a_critical_flag_at_the_cap_ends_blocked(tmp_path):
    slug = "b1-x"
    workspace = tmp_path / "ws"
    _version(workspace, slug, 4)
    _review(workspace, slug, 4, ADVANCE_WITH_FLAG)

    assert bench.derive_state(workspace, slug)["terminal"] == "BLOCKED"


def test_a_revise_the_skill_declines_ends_the_run_ready(tmp_path, monkeypatch):
    """``memo-revise`` step 4 writes nothing on ``advance: true`` with no flags."""

    slug = "b1-x"
    workspace = tmp_path / "ws"
    _version(workspace, slug, 1)
    _review(workspace, slug, 1, ADVANCE_UNDER_THRESHOLD)
    steps = []

    def declines(context, step, prompt):
        steps.append(step)
        return len(steps) < 3

    monkeypatch.setattr(bench, "_invoke", declines)
    context = {"record": {"brief": slug}, "workspace": workspace, "bench": BENCH, "cap": None}
    result = bench._drive_anvil(context)

    assert steps == ["revise"]
    assert (result["outcome"], result["problem"]) == ("READY", None)
    assert context["record"]["revise_declined"] is True


def test_trajectory_keeps_a_no_go_review_that_has_no_score(tmp_path):
    slug = "b1-x"
    workspace = tmp_path / "ws"
    _version(workspace, slug, 1, words="one two")
    _review(workspace, slug, 1, CANONICAL_NO_GO_VERDICT_MD)

    (row,) = bench.collect_trajectory(workspace, slug)
    assert row["review"]["no_go"] is True
    assert (row["review"]["total"], row["review"]["advance"]) == (None, None)
    assert bench.collect_artifact(workspace, slug)["source_path"] == f"{slug}.1/{slug}.md"


def test_artifact_and_trajectory_come_from_the_versions_on_disk(tmp_path):
    slug = "b1-x"
    workspace = tmp_path / "ws"
    _version(workspace, slug, 1, words="one two")
    _review(workspace, slug, 1, UNDER_THRESHOLD)
    _version(workspace, slug, 2, words="one two three four")
    _review(workspace, slug, 2, AT_THRESHOLD)
    (workspace / f"{slug}.2" / "changelog.md").write_text("words: 2 → 4", encoding="utf-8")
    (workspace / f"{slug}.2" / "v2.pdf").write_bytes(b"%PDF-1.4")

    artifact = bench.collect_artifact(workspace, slug)
    assert artifact["source_path"] == f"{slug}.2/{slug}.md"
    assert artifact["word_count"] == 4
    assert artifact["companions"] == {f"{slug}.2/changelog.md": "words: 2 → 4"}

    rows = bench.collect_trajectory(workspace, slug)
    assert [(r["version"], r["words"], r["review"]["total"]) for r in rows] == [(1, 2, 31), (2, 4, 38)]

    assert bench.collect_artifact(tmp_path / "empty", slug) is None


CLAUDE_STREAM = "\n".join(
    [
        json.dumps({"type": "system", "subtype": "init", "model": "m-1"}),
        json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": "working"}]}}),
        json.dumps(
            {
                "type": "result",
                "subtype": "success",
                "is_error": False,
                "result": "Drafted b1.1",
                "modelUsage": {
                    "m-1": {
                        "inputTokens": 100,
                        "outputTokens": 20,
                        "cacheReadInputTokens": 900,
                        "cacheCreationInputTokens": 300,
                    }
                },
                "usage": {
                    "input_tokens": 40,
                    "output_tokens": 8,
                    "cache_read_input_tokens": 500,
                    "cache_creation_input_tokens": 0,
                },
                "total_cost_usd": 0.0123,
                "duration_ms": 1234,
            }
        ),
    ]
)

CODEX_STREAM = "\n".join(
    [
        json.dumps({"type": "thread.started", "thread_id": "t-1"}),
        json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "done"}}),
        json.dumps({"type": "turn.completed", "usage": {"input_tokens": 700, "cached_input_tokens": 500, "output_tokens": 25}}),
    ]
)


def test_parse_usage_sums_every_prompt_side_field_for_the_claude_shape():
    parsed = bench.parse_usage("claude", CLAUDE_STREAM)
    assert parsed["parse_status"] == "ok"
    assert parsed["usage"] == {
        "input_tokens": 100,
        "output_tokens": 20,
        "cache_read_tokens": 900,
        "cache_creation_tokens": 300,
        "prompt_tokens": 1300,
    }
    assert parsed["reported_model"] == "m-1"
    assert parsed["cost_usd"] == pytest.approx(0.0123)
    assert parsed["final_text"] == "Drafted b1.1"
    assert parsed["raw_result"]["type"] == "result"


def test_parse_usage_reads_the_codex_shape():
    parsed = bench.parse_usage("codex", CODEX_STREAM)
    assert parsed["parse_status"] == "ok"
    assert parsed["usage"] == {
        "input_tokens": 700,
        "output_tokens": 25,
        "cache_read_tokens": 500,
        "cache_creation_tokens": 0,
        "prompt_tokens": 1200,
    }
    assert parsed["final_text"] == "done"


def test_parse_usage_never_guesses_from_an_unknown_shape():
    parsed = bench.parse_usage("claude", "not json at all\n")
    assert parsed["parse_status"] == "no_result_event"
    assert parsed["usage"] is None
    unknown = bench.parse_usage("claude", json.dumps({"type": "result", "usage": "weird"}) + "\n")
    assert unknown["parse_status"] == "unparsed_shape"
    assert unknown["usage"] is None
    assert unknown["raw_result"] == {"type": "result", "usage": "weird"}


def _run(tmp_path: Path, arm: str, **overrides) -> dict:
    _run.calls += 1
    spec = {
        "kind": "smoke",
        "brief": bench.list_briefs()[0],
        "arm": arm,
        "slot": "A",
        "repeat": 1,
        "attempt": _run.calls,
    }
    kwargs = {
        "backend": "stub",
        "model": "stub-model",
        "scratch": tmp_path / "scratch",
        "records": tmp_path / "records",
        "anvil_src": ROOT,
        "sync": False,
    }
    kwargs.update(overrides)
    return bench.run_arm(spec, **kwargs)


_run.calls = 0


def test_stub_anvil_arm_runs_the_lifecycle_and_records_every_call(tmp_path):
    slug = bench.list_briefs()[0]
    record = _run(tmp_path, "anvil")

    assert record["run_id"] == f"{slug}--anvil--A--r1"
    assert record["status"] == "void"
    assert record["void_reason"] == "no_model_called"
    assert record["outcome"] == "READY"
    assert [c["step"] for c in record["calls"]] == ["draft", "review", "revise", "review"]
    assert all(c["exit_code"] == 0 and c["parse_status"] == "ok" for c in record["calls"])
    assert all(c["wall_seconds"] >= 0 for c in record["calls"])
    assert record["totals"] == {
        "calls": 4,
        "input_tokens": 6500,
        "output_tokens": 550,
        "cache_read_tokens": 4500,
        "cache_creation_tokens": 0,
        "prompt_tokens": 11000,
    }
    assert record["wall_seconds"] >= 0
    assert [row["review"]["total"] for row in record["trajectory"]] == [31, 38]
    assert record["lenient_verdicts"] == 0
    assert record["artifact"]["source_path"] == f"{slug}.2/{slug}.md"
    assert record["artifact"]["text"].strip()
    assert record["isolation"] == {
        "input_hashes_unchanged": True,
        "canary_hits": 0,
        "bare_has_anvil_files": None,
    }
    assert record["anvil_version"] and len(record["protocol_fingerprint"]) == 64


def test_stub_bare_arm_makes_one_call_and_records_it(tmp_path):
    record = _run(tmp_path, "bare")

    assert record["status"] == "void"
    assert record["outcome"] == "COMPLETE"
    assert [c["step"] for c in record["calls"]] == ["bare"]
    assert record["totals"]["calls"] == 1
    assert record["totals"]["prompt_tokens"] == 800
    assert record["totals"]["output_tokens"] == 300
    assert record["artifact"]["source_path"] == "memo.md"
    assert record["isolation"] == {
        "input_hashes_unchanged": True,
        "canary_hits": 0,
        "bare_has_anvil_files": False,
    }


def test_stub_records_land_in_the_ledger_and_validate(tmp_path):
    records = tmp_path / "records"
    anvil = _run(tmp_path, "anvil", records=records)
    bare = _run(tmp_path, "bare", records=records)

    lines = (records / "ledger.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(line)["run_id"] for line in lines] == [anvil["run_id"], bare["run_id"]]
    for record in (anvil, bare):
        on_disk = json.loads((records / f"{record['run_id']}.json").read_text(encoding="utf-8"))
        assert on_disk == record
    assert bench.validate_records(records) == []
    assert (tmp_path / "scratch" / "archives" / f"{anvil['run_id']}.tar.gz").is_file()


def test_isolation_canary_in_any_call_output_voids_the_run(tmp_path):
    record = _run(tmp_path, "anvil", stub_env={"BENCH_STUB_EMIT_CANARY": "1"})
    assert record["status"] == "void"
    assert record["void_reason"] == "isolation_canary"
    assert record["isolation"]["canary_hits"] >= 1


def test_mutating_the_inputs_voids_the_run(tmp_path):
    record = _run(tmp_path, "bare", stub_env={"BENCH_STUB_MUTATE_REFS": "1"})
    assert record["status"] == "void"
    assert record["void_reason"] == "input_mutation"
    assert record["isolation"]["input_hashes_unchanged"] is False


def test_anvil_files_in_a_bare_workspace_void_the_run(tmp_path):
    record = _run(tmp_path, "bare", stub_env={"BENCH_STUB_PLANT_ANVIL": "1"})
    assert record["status"] == "void"
    assert record["void_reason"] == "anvil_files_in_bare_workspace"
    assert record["isolation"]["bare_has_anvil_files"] is True


def test_call_cap_fails_a_run_that_never_reaches_a_terminal_state(tmp_path):
    record = _run(tmp_path, "anvil", stub_env={"BENCH_STUB_NEVER_ADVANCE": "1"}, max_calls=5)
    assert record["status"] == "failed"
    assert record["failure_reason"] == "cap_calls"
    assert len(record["calls"]) == 5
    assert record["outcome"] == "INCOMPLETE"


def test_failed_call_is_retried_once_then_fails_the_run(tmp_path):
    record = _run(tmp_path, "bare", stub_env={"BENCH_STUB_FAIL_ALWAYS": "1"})
    assert record["status"] == "failed"
    assert record["failure_reason"] == "cli_error"
    assert len(record["calls"]) == 2
    assert record["artifact"] is None
    assert record["totals"]["prompt_tokens"] is None

    once = _run(tmp_path, "bare", stub_env={"BENCH_STUB_FAIL_FIRST": "1"})
    assert once["status"] == "void"
    assert [c["exit_code"] for c in once["calls"]] == [1, 0]


def test_records_do_not_leak_host_paths(tmp_path):
    record = _run(tmp_path, "anvil")
    dumped = json.dumps(record)
    assert str(tmp_path) not in dumped
    assert str(ROOT) not in dumped
    assert "ubuntu" not in dumped
    assert record["calls"][0]["cwd"] == "."


def test_probe_asks_which_instruction_files_are_loaded(tmp_path):
    records = tmp_path / "records"
    record = bench.run_probe(
        "stub", "stub-model", scratch=tmp_path / "scratch", records=records, anvil_src=ROOT
    )
    assert record["run_id"] == "probe--stub--r1"
    assert record["status"] == "void"
    assert record["probe"] == {"listed": ["NONE", "END"], "files_outside_workspace": []}
    assert bench.validate_records(records) == []


def test_validate_records_reports_each_kind_of_damage(tmp_path):
    records = tmp_path / "records"
    good = _run(tmp_path, "bare", records=records)

    assert bench.validate_records(records) == []

    broken = tmp_path / "broken"
    broken.mkdir()
    (broken / "ledger.jsonl").write_text("{not json}\n", encoding="utf-8")
    (broken / f"{good['run_id']}.json").write_text(json.dumps(good), encoding="utf-8")
    orphan = {**good, "run_id": "orphan--bare--A--r1"}
    (broken / "orphan--bare--A--r1.json").write_text(json.dumps(orphan), encoding="utf-8")
    problems = bench.validate_records(broken)
    assert any("ledger.jsonl line 1" in p for p in problems)
    assert any(p.startswith("orphan--bare--A--r1") for p in problems)

    tampered = tmp_path / "tampered"
    tampered.mkdir()
    unchecked = {**good, "status": "ok"}
    (tampered / "ledger.jsonl").write_text(json.dumps(bench.ledger_line(unchecked)) + "\n", encoding="utf-8")
    (tampered / f"{good['run_id']}.json").write_text(json.dumps(unchecked), encoding="utf-8")
    assert any("stub" in p for p in bench.validate_records(tampered))

    assert bench.validate_records(tmp_path / "missing") == ["ledger.jsonl: missing"]


def _cli(*extra: str) -> list[str]:
    return ["run", *extra]


def test_cli_smoke_with_the_stub_writes_two_void_records(tmp_path, capsys):
    records = tmp_path / "records"
    code = bench.main(
        _cli(
            "--kind",
            "smoke",
            "--backend",
            "stub",
            "--model",
            "A=stub-model",
            "--execute",
            "--no-sync",
            "--scratch",
            str(tmp_path / "scratch"),
            "--records",
            str(records),
        )
    )
    assert code == 0
    lines = (records / "ledger.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    assert all(json.loads(line)["status"] == "void" for line in lines)
    assert bench.validate_records(records) == []
    assert "no model was called" in capsys.readouterr().out


def test_cli_refuses_a_measured_run_without_operator_approval(tmp_path, capsys):
    records = tmp_path / "records"
    code = bench.main(
        _cli(
            "--kind",
            "measured",
            "--backend",
            "stub",
            "--model",
            "A=stub-model",
            "--execute",
            "--no-sync",
            "--scratch",
            str(tmp_path / "scratch"),
            "--records",
            str(records),
        )
    )
    assert code == 2
    assert not records.exists()
    assert "operator" in capsys.readouterr().err


def test_cli_refuses_an_unset_model_slot(tmp_path, capsys):
    code = bench.main(
        _cli(
            "--kind",
            "smoke",
            "--execute",
            "--no-sync",
            "--scratch",
            str(tmp_path / "scratch"),
            "--records",
            str(tmp_path / "records"),
        )
    )
    assert code == 2
    assert "slot A" in capsys.readouterr().err


def test_cli_dry_run_prepares_and_prints_commands_without_invoking_anything(tmp_path, capsys):
    records = tmp_path / "records"
    scratch = tmp_path / "scratch"
    code = bench.main(
        _cli(
            "--kind",
            "smoke",
            "--backend",
            "stub",
            "--model",
            "A=stub-model",
            "--no-sync",
            "--scratch",
            str(scratch),
            "--records",
            str(records),
        )
    )
    out = capsys.readouterr().out
    brief = bench.list_briefs()[0]
    assert code == 0
    assert not records.exists()
    assert out.count("--execute") >= 1
    assert "stub_cli.py" in out
    preview_bare = scratch / "smoke--preview" / f"{brief}--bare" / "workspace"
    preview_anvil = scratch / "smoke--preview" / f"{brief}--anvil" / "workspace"
    assert bench.anvil_paths(preview_bare) == []
    assert (preview_anvil / ".anvil" / "skills" / "memo" / "SKILL.md").is_file()
    assert (scratch / "smoke--preview" / f"{brief}--bare" / "CLAUDE.md").is_file()


def test_cli_plan_lists_the_matrix(tmp_path, capsys):
    assert bench.main(["plan", "--kind", "smoke"]) == 0
    out = capsys.readouterr().out
    assert "--anvil--A--r1" in out and "--bare--A--r1" in out
    assert bench.main(["plan", "--kind", "measured"]) == 0
    assert capsys.readouterr().out.count("--r3") >= 10


def _smoke(scratch: Path, records: Path) -> int:
    return bench.main(
        _cli(
            "--kind",
            "smoke",
            "--backend",
            "stub",
            "--model",
            "A=stub-model",
            "--execute",
            "--no-sync",
            "--scratch",
            str(scratch),
            "--records",
            str(records),
        )
    )


@pytest.mark.parametrize("second_scratch", ["scratch", "fresh"])
def test_rerunning_a_void_run_takes_the_next_attempt_and_keeps_the_original(tmp_path, second_scratch):
    records = tmp_path / "records"
    assert _smoke(tmp_path / "scratch", records) == 0
    originals = {p.name: p.read_bytes() for p in records.glob("*.json")}

    assert _smoke(tmp_path / second_scratch, records) == 0

    assert all((records / name).read_bytes() == data for name, data in originals.items())
    ids = [json.loads(x)["run_id"] for x in (records / "ledger.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(ids) == len(set(ids)) == 4
    assert sum(run_id.endswith("--a2") for run_id in ids) == 2
    assert bench.validate_records(records) == []


def test_a_cell_with_an_ok_run_is_not_run_again(tmp_path):
    records = tmp_path / "records"
    records.mkdir()
    spec = bench.plan_matrix(bench.list_briefs(), ["A"], "smoke")[0]
    run_id = bench.make_run_id(spec)
    done = {"run_id": run_id, "status": "ok", "kind": "smoke", "backend": "claude", "requested_model": "m"}
    (records / f"{run_id}.json").write_text(json.dumps(done), encoding="utf-8")

    def allocate(**change):
        return bench.allocate_attempts(
            [{**spec, **change}],
            records=records,
            scratch=tmp_path / "scratch",
            backends={"A": "claude"},
            models={"A": "m"},
        )

    assert allocate() == []
    # A smoke run never stands in for a measured one.
    assert [s["attempt"] for s in allocate(kind="measured")] == [2]


def test_an_existing_record_is_never_overwritten(tmp_path):
    records = tmp_path / "records"
    spec = bench.plan_matrix(bench.list_briefs(), ["A"], "smoke")[1]
    kwargs = {"backend": "stub", "model": "stub-model", "records": records, "anvil_src": ROOT, "sync": False}
    bench.run_arm(spec, scratch=tmp_path / "one", **kwargs)
    ledger = (records / "ledger.jsonl").read_bytes()

    with pytest.raises(FileExistsError):
        bench.run_arm(spec, scratch=tmp_path / "two", **kwargs)

    assert (records / "ledger.jsonl").read_bytes() == ledger


def test_bare_arm_makes_one_authoring_call_even_without_a_document(tmp_path, monkeypatch):
    monkeypatch.setattr(bench, "bare_artifact", lambda workspace: None)

    record = _run(tmp_path, "bare")

    assert len(record["calls"]) == 1
    assert record["failure_reason"] == "no_artifact"
