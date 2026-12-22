"""Tests for the tag-on-version workflow's contract (issues #1599, #1708).

Linked installs fetch the git tag ``v<VERSION>``; ``VERSION`` on main moves for
every installed-surface change, so a tag has to follow each move or no current
version can be declared. ``.github/workflows/tag-on-version.yml`` does that
from CI. These assertions pin the load-bearing parts of its contract so a
future edit cannot quietly drop the CI gate, start moving published tags, or
widen the trigger beyond ``main``.

Since #1708 the version commit is written on main by
``post-merge-release.yml``. It has no pull request, so the gate is no longer a
lookup of an earlier ``pytest`` check run: the workflow runs the suite itself
on the commit it is about to tag, and the job that creates the tag needs that
job. ``test_post_merge_release_workflow.py`` runs the whole chain against a
throwaway forge; this file pins the structure. Distinct file basename per the
#58 cross-skill collision convention.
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


def _needs(job: dict) -> list[str]:
    needs = job.get("needs", [])
    return [needs] if isinstance(needs, str) else list(needs)


def test_workflow_parses_as_yaml() -> None:
    doc = _doc()
    assert doc["name"] == "tag-on-version"
    assert list(doc["jobs"]) == ["resolve", "pytest", "tag"]


def test_triggers_only_main_version_pushes_and_manual_dispatch() -> None:
    on = _doc()["on"]
    assert on["push"]["branches"] == ["main"]
    assert on["push"]["paths"] == ["VERSION"]
    assert "workflow_dispatch" in on
    assert "pull_request" not in on, "tags must never be cut from PR runs"
    assert "pull_request_target" not in on


def test_dispatch_takes_the_commit_to_tag() -> None:
    """post-merge-release.yml hands the version commit over as this input."""
    inputs = _doc()["on"]["workflow_dispatch"]["inputs"]
    assert "sha" in inputs
    assert inputs["sha"]["required"] is False, "a bare dispatch resolves the version at the event commit"


def test_only_main_may_tag() -> None:
    """workflow_dispatch can start from any branch; the first job stops it."""
    jobs = _doc()["jobs"]
    assert jobs["resolve"]["if"] == "github.ref == 'refs/heads/main'"
    assert "resolve" in _needs(jobs["pytest"])
    assert "resolve" in _needs(jobs["tag"])


def test_ci_gate_is_the_suite_run_on_the_commit_being_tagged() -> None:
    jobs = _doc()["jobs"]
    suite = jobs["pytest"]
    assert suite["uses"] == "./.github/workflows/pytest.yml"
    assert suite["with"] == {"ref": "${{ needs.resolve.outputs.sha }}"}
    assert "pytest" in _needs(jobs["tag"]), "the tag job must wait for the suite"
    for name in ("pytest", "tag"):
        condition = str(jobs[name].get("if", ""))
        for status in ("always()", "failure()", "cancelled()"):
            assert status not in condition, (
                f"{name}: a status function would let the job run after a failed suite"
            )
    for job in jobs.values():
        assert not job.get("continue-on-error")


def test_the_suite_is_not_run_again_for_an_existing_tag() -> None:
    jobs = _doc()["jobs"]
    assert jobs["resolve"]["outputs"]["exists"] == "${{ steps.existing.outputs.exists }}"
    assert jobs["pytest"]["if"] == "needs.resolve.outputs.exists != 'true'"
    assert jobs["tag"]["if"] == "needs.resolve.outputs.exists != 'true'"


def test_write_access_is_confined_to_the_tag_job() -> None:
    doc = _doc()
    assert doc["permissions"] == {}, "nothing is granted workflow-wide"
    jobs = doc["jobs"]
    assert jobs["resolve"]["permissions"] == {"contents": "read"}
    assert jobs["pytest"]["permissions"] == {"contents": "read"}, (
        "the suite runs repository code and must not hold a write token"
    )
    assert jobs["tag"]["permissions"] == {"contents": "write"}


def test_the_job_with_write_access_runs_no_repository_code() -> None:
    steps = _doc()["jobs"]["tag"]["steps"]
    assert steps
    for step in steps:
        assert "uses" not in step, "no checkout and no action in the job that can write"
        assert "./" not in step["run"], "no repository script in the job that can write"


def test_runs_for_the_same_commit_serialize_and_are_never_cancelled() -> None:
    conc = _doc()["concurrency"]
    assert conc["cancel-in-progress"] is False
    assert conc["group"] == "tag-on-version-${{ inputs.sha || github.sha }}"


def test_published_tags_are_never_moved() -> None:
    text = _text()
    assert "Published tags are never moved" in text
    assert "--force" not in text
    assert "-X PATCH" not in text and "--method PATCH" not in text
    assert "-X DELETE" not in text and "--method DELETE" not in text
    assert "git push" not in text


def test_target_is_validated_before_use() -> None:
    text = _text()
    assert 'sha="$(./scripts/version-commit.sh HEAD "$target")"' in text
    checkout = _doc()["jobs"]["resolve"]["steps"][0]
    assert checkout["with"]["ref"] == "main" and checkout["with"]["fetch-depth"] == 0
    # The dispatch input reaches the shell only through env, never inline.
    run_blocks = [
        step["run"]
        for job in _doc()["jobs"].values()
        for step in job.get("steps", [])
        if "run" in step
    ]
    assert len(run_blocks) == 3
    for block in run_blocks:
        assert "${{" not in block, "interpolate via env:, not inside run:"


def test_creates_a_tag_ref_not_a_release() -> None:
    text = _text()
    assert 'ref=refs/tags/$TAG' in text
    assert "gh release" not in text
