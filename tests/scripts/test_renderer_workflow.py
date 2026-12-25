"""Regression tests for the weekly renderer job (#1763)."""

import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github/workflows/renderers.yml"


def check_report(report):
    return subprocess.run(
        [sys.executable, ROOT / "scripts/check-renderer-skips.py"],
        input=report,
        text=True,
        capture_output=True,
    )


@pytest.mark.parametrize(
    "reason",
    [
        "could not import 'PIL': No module named 'PIL'",
        "Pillow not installed ([auto_shrink] extra)",
        "could not import 'numpy'",
        "matplotlib not installed",
        "could not import 'jsonschema'",
        "jinja2 not importable",
        "xelatex chain unavailable",
        "pdflatex/bibtex not on PATH",
        "TeX Live not installed",
        "STIX Two Text missing",
        "an HTML/PDF engine required for the end-to-end render",
        "pandoc not on PATH",
        "weasyprint not on PATH",
        "pdfinfo not on PATH",
        "pdftoppm not on PATH",
        "pdftotext (poppler) not on PATH",
        "marp CLI not on PATH",
        "mmdc could not render (likely Chromium launch failure)",
        "uv and/or git not on PATH",
    ],
)
def test_missing_dependency_fails_the_job(reason):
    report = f"SKIPPED [1] tests/test_example.py:42: {reason}\n"
    result = check_report(report)
    assert result.returncode == 1
    assert reason in result.stderr


def test_skip_check_ignores_paths_normal_output_and_opt_in_tests():
    report = """tests/lib/test_figures.py .....
SKIPPED [1] tests/lib/test_vision.py:457: Real Anthropic VLM call is opt-in
SKIPPED [1] tests/lib/test_cite.py:33: network test skipped by default
SKIPPED [1] test_ip_search_corpus.py:635: live corpus smoke test
SKIPPED [2] tests/marp/test_example.py:9: symlinks not supported
"""
    result = check_report(report)
    assert result.returncode == 0
    assert result.stdout == report


def test_renderer_job_runs_both_trees_and_propagates_failures():
    doc = yaml.safe_load(WORKFLOW.read_text())
    triggers = doc[True]  # YAML 1.1 treats the plain key "on" as True.
    assert "schedule" in triggers and "workflow_dispatch" in triggers
    assert "pull_request" not in triggers and "merge_group" not in triggers
    job = doc["jobs"]["renderers"]
    assert job["permissions"] == {"contents": "read"}
    step = next(s for s in job["steps"] if "pytest tests/" in s.get("run", ""))
    assert "python -m pytest tests/ anvil/ -rfEs --color=no" in step["run"]
    assert "| python -u scripts/check-renderer-skips.py" in step["run"]
    assert step["shell"] == "bash"  # Actions runs explicit bash with pipefail.
    assert not step.get("continue-on-error")


def test_scheduled_failures_create_then_comment_on_one_issue():
    doc = yaml.safe_load(WORKFLOW.read_text())
    job = doc["jobs"]["report-failure"]
    assert job["needs"] == "renderers"
    assert job["if"] == "failure() && github.event_name == 'schedule'"
    assert job["permissions"] == {"issues": "write"}
    assert job["concurrency"]
    [step] = job["steps"]
    # Run the actual notification script with a local stand-in for the API.
    stub = """
    gh() {
        if [[ "$2" == --paginate ]]; then
            echo "$OPEN_ISSUE"
        else
            echo "$@"
        fi
    }
    """

    def notify(open_issue):
        return subprocess.run(
            ["bash", "-eo", "pipefail", "-c", stub + step["run"]],
            env={
                "OPEN_ISSUE": open_issue,
                "GITHUB_REPOSITORY": "owner/repo",
                "GITHUB_SERVER_URL": "https://github.com",
                "GITHUB_RUN_ID": "123",
                "GITHUB_SHA": "abc123",
            },
            text=True,
            capture_output=True,
            check=True,
        ).stdout

    first = notify("")
    assert first.startswith("api repos/owner/repo/issues ")
    assert "<!-- renderer-failure -->" in first
    second = notify("42")
    assert second.startswith("api repos/owner/repo/issues/42/comments ")
    assert "https://github.com/owner/repo/actions/runs/123" in second
