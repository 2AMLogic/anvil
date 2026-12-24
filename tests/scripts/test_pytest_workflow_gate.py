"""Tests for the pytest workflow's trigger surface (issue #1525).

``.github/workflows/pytest.yml`` used to carry a path allowlist under
``pull_request``. That filter hid a real regression: PR #1524 changed only
``.github/workflows/version-bump-gate.yml`` — a path outside the allowlist —
so pytest never ran on it, even though
``tests/scripts/test_check_surface_version_bump.py`` asserts on that file's
text and fails on the tree it shipped. Path filtering is an optimisation, not
a correctness tool (.loom/docs/ci-principles.md): a check that cannot run must
never look like one that passed.

The workflow is now unfiltered and also fires on ``merge_group``, making it a
required-grade gate on both PRs and the combined tree a merge queue would
land. These assertions pin that contract so a future edit cannot quietly
reintroduce the filter or drop the merge-group trigger.

The second contract (issue #1635) is that the gate runs the installer tests
that need ``uv``. Seven files skip on ``shutil.which("uv")``; on a runner
without ``uv`` 145 of them skipped on every run and the check stayed green.
So ``uv`` is installed before the test step, unconditionally and without a
tolerated failure, and pytest reports each remaining skip with its reason.

The third contract (issue #1708) is that the workflow can be called. The
version commit that ``post-merge-release.yml`` writes on main has no pull
request, so ``tag-on-version.yml`` calls this workflow with ``ref`` set to the
commit it is about to tag and creates ``v<VERSION>`` only if the suite passes
there. The call must test that commit and must run the same suite a PR gets.
Distinct file basename per the #58 cross-skill collision convention.
"""

from __future__ import annotations

import re
import shlex
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "pytest.yml"


def _workflow_text() -> str:
    assert WORKFLOW.is_file(), f"missing {WORKFLOW}"
    return WORKFLOW.read_text(encoding="utf-8")


def _steps() -> list[dict]:
    return yaml.safe_load(_workflow_text())["jobs"]["pytest"]["steps"]


def _installs_uv(step: dict) -> bool:
    run = str(step.get("run", ""))
    return re.search(r"\bpip\b.*\binstall\b.*\buv\b", run) is not None


def _runs_pytest(step: dict) -> bool:
    return "pytest" in str(step.get("run", ""))


def test_pull_request_trigger_has_no_path_filter() -> None:
    """Every PR runs pytest — a path filter is what hid the #1524 regression."""
    text = _workflow_text()
    assert "pull_request:" in text
    assert "paths:" not in text, (
        "a path filter on pull_request hides regressions on filtered paths "
        "(issue #1525)"
    )


def test_merge_group_trigger_is_checks_requested() -> None:
    """The merge queue's combined tree must run the suite (#1525)."""
    text = _workflow_text()
    assert "merge_group:" in text
    assert "types: [checks_requested]" in text


def test_concurrency_never_cancels_a_merge_group_run() -> None:
    """PR runs cancel superseded runs; a started merge-group run is never cancelled."""
    text = _workflow_text()
    assert "cancel-in-progress: ${{ github.event_name == 'pull_request' }}" in text


def test_concurrency_group_is_unique_per_merge_group_commit() -> None:
    """A pending merge-group run must not be superseded by another run."""
    text = _workflow_text()
    assert "github.event.merge_group.head_sha" in text


def test_uv_is_installed_before_the_test_step() -> None:
    """145 installer tests skip without ``uv`` on PATH (issue #1635)."""
    steps = _steps()
    install = [i for i, step in enumerate(steps) if _installs_uv(step)]
    test = [i for i, step in enumerate(steps) if _runs_pytest(step)]
    assert install, "no step puts uv on the runner (issue #1635)"
    assert test, "no step runs pytest"
    assert install[0] < test[0], "uv must be on PATH before the test step runs"


def test_uv_install_step_cannot_pass_softly() -> None:
    """A tolerated or skipped install would bring the silent skips back."""
    uv_steps = [step for step in _steps() if _installs_uv(step)]
    assert uv_steps, "no step puts uv on the runner (issue #1635)"
    for step in uv_steps:
        assert not step.get("continue-on-error"), (
            "a failed uv install must fail the job, not skip 145 tests green"
        )
        assert "if" not in step, (
            "a conditional uv install is absent on some trigger, and its "
            "tests then skip green there"
        )


def test_pytest_command_names_every_skip() -> None:
    """Skip lines are added to the summary, so an unchosen skip is visible.

    ``-r`` replaces pytest's default ``fE`` set rather than extending it, so
    the flag must also keep ``f`` and ``E``: the FAILED one-liners that an
    11k-test log is grepped for must not go away.
    """
    runs = [str(step.get("run", "")) for step in _steps() if _runs_pytest(step)]
    assert runs, "no step runs pytest"
    for run in runs:
        reports = [
            set(token[2:]) for token in shlex.split(run) if token.startswith("-r")
        ]
        assert any(chars & {"s", "a", "A"} for chars in reports), (
            f"the pytest command does not report skips: {run!r}"
        )
        assert any({"f", "E"} <= chars for chars in reports), (
            f"the pytest command no longer lists failures and errors: {run!r}"
        )


def _doc() -> dict:
    doc = yaml.safe_load(_workflow_text())
    # PyYAML (YAML 1.1) parses the bare key `on` as boolean True.
    if True in doc and "on" not in doc:
        doc["on"] = doc.pop(True)
    return doc


def test_workflow_can_be_called_with_the_commit_to_test() -> None:
    """tag-on-version.yml runs the suite on the commit it is about to tag (#1708)."""
    call = _doc()["on"]["workflow_call"]
    ref = call["inputs"]["ref"]
    assert ref["type"] == "string"
    assert ref["required"] is False and ref["default"] == "", (
        "PR and merge-group runs pass no ref and must keep checkout's default"
    )


def test_a_called_run_checks_out_the_requested_commit() -> None:
    checkout = _steps()[0]
    assert checkout["uses"].startswith("actions/checkout@")
    assert checkout["with"]["ref"] == "${{ inputs.ref }}"


def test_a_called_run_gets_the_same_suite_as_a_pr() -> None:
    """No step is conditional on the event, so a tag is gated by the full suite."""
    for step in _steps():
        assert "if" not in step, f"conditional step: {step.get('name')}"
        assert not step.get("continue-on-error")


def test_a_called_run_has_its_own_concurrency_group() -> None:
    """Two version commits under test at once must not share a group."""
    group = _doc()["concurrency"]["group"]
    assert group.startswith("pytest-${{ inputs.ref || ")


def test_the_workflow_asks_for_read_access_only() -> None:
    """It runs repository code; the caller's write token must not reach it."""
    assert _doc()["permissions"] == {"contents": "read"}
