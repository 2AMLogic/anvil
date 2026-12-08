"""Tests for the tag-on-version workflow's contract (issue #1599).

Linked installs fetch the git tag ``v<VERSION>``; ``VERSION`` on main moves on
every installed-surface PR, so a tag has to follow each bump or no current
version can be declared. ``.github/workflows/tag-on-version.yml`` does that
from CI. These assertions pin the load-bearing parts of its contract so a
future edit cannot quietly drop the CI gate, start moving published tags, or
widen the trigger beyond ``main``. Distinct file basename per the #58
cross-skill collision convention.
"""

from __future__ import annotations

from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "tag-on-version.yml"


def _text() -> str:
    assert WORKFLOW.is_file(), f"missing {WORKFLOW}"
    return WORKFLOW.read_text(encoding="utf-8")


def _doc() -> dict:
    doc = yaml.safe_load(_text())
    # PyYAML (YAML 1.1) parses the bare key `on` as boolean True.
    if True in doc and "on" not in doc:
        doc["on"] = doc.pop(True)
    return doc


def test_workflow_parses_as_yaml() -> None:
    doc = _doc()
    assert doc["name"] == "tag-on-version"
    assert "tag" in doc["jobs"]


def test_triggers_only_main_version_pushes_and_manual_dispatch() -> None:
    on = _doc()["on"]
    assert on["push"]["branches"] == ["main"]
    assert on["push"]["paths"] == ["VERSION"]
    assert "workflow_dispatch" in on
    assert "pull_request" not in on, "tags must never be cut from PR runs"


def test_job_only_runs_on_main() -> None:
    """workflow_dispatch can start from any branch; only main may tag."""
    job = _doc()["jobs"]["tag"]
    assert job["if"] == "github.ref == 'refs/heads/main'"


def test_permissions_are_minimal_and_write_only_contents() -> None:
    perms = _doc()["permissions"]
    assert perms["contents"] == "write"
    assert set(perms) <= {"contents", "pull-requests", "checks"}
    assert perms.get("pull-requests") == "read"
    assert perms.get("checks") == "read"


def test_tagging_is_serialized_and_never_cancelled() -> None:
    conc = _doc()["concurrency"]
    assert conc["cancel-in-progress"] is False


def test_ci_gate_requires_a_successful_pytest_check_run() -> None:
    text = _text()
    assert 'select(.name == "pytest" and .conclusion == "success")' in text
    # Merge commits carry the PR head's checks, not their own.
    assert "commits/$SHA/pulls" in text


def test_published_tags_are_never_moved() -> None:
    text = _text()
    assert "Published tags are never moved" in text
    assert "--force" not in text
    assert "-X PATCH" not in text and "--method PATCH" not in text
    assert "git push" not in text


def test_target_is_validated_before_use() -> None:
    text = _text()
    assert "^[0-9a-f]{40}$" in text
    assert "^[0-9]+\\.[0-9]+\\.[0-9]+$" in text
    # The dispatch input reaches the shell only through env, never inline.
    run_blocks = [
        step["run"]
        for step in _doc()["jobs"]["tag"]["steps"]
        if "run" in step
    ]
    assert run_blocks
    for block in run_blocks:
        assert "${{" not in block, "interpolate via env:, not inside run:"


def test_creates_a_tag_ref_not_a_release() -> None:
    text = _text()
    assert 'ref=refs/tags/$TAG' in text
    assert "gh release" not in text
