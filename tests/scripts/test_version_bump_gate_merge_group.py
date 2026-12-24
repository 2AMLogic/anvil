"""Tests for ``version-bump-gate.yml``'s steps (issues #1527, #1708).

Two things are pinned here.

**The merge-group arm's PR-body recovery (#1527).** A ``merge_group`` event
carries no ``pull_request`` object, so the queued PRs' bodies — where a marker
may live — are read from ``commits/{sha}/pulls``. For a queued commit on a
``gh-readonly-queue/...`` ref that association is unverified, so a failure
degrades to an empty body with a ``::warning::`` instead of red-lining every
merge group. Nothing else is taken from the API: the base and head shas come
from the event payload.

**No comparison with the base branch's tip (#1708).** A PR used to carry its
own ``VERSION`` bump, which had to be newer than the base tip, so the workflow
resolved that tip and a sibling that merged first turned a green run red. A PR
now writes neither ``VERSION`` nor ``CHANGELOG.md``, and the workflow checks
only the PR's own diff: no version value changed, and the changelog entry is a
``changelog.d/`` fragment. The last section runs the workflow's check steps
for a PR whose sibling has already landed, on both event types.

The behavioral tests execute each step's ``run`` block with the ``${{ ... }}``
expressions substituted the way the runner would, under a stub ``gh`` whose
response the test controls. The ``merge_group`` payload shape is from GitHub's
docs, not traced against a live event. Distinct file basename per the #58
cross-skill collision convention.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

import pytest
import yaml

from .test_post_merge_release import SURFACE_A, SURFACE_B, Forge, _git, _out

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "version-bump-gate.yml"
STEP_NAME = "Resolve queued PR bodies (merge groups only)"
RANGE_STEP_NAME = "Resolve the range and PR body"
MARKER = "<!-- loom:no-surface-change -->"

# What the (simulated) runner would inject for each GitHub expression the
# resolve step references.
EXPRESSIONS: dict[str, str] = {
    "github.repository": "2AMLogic/anvil",
    "github.event.merge_group.head_sha": "0123456789abcdef0123456789abcdef01234567",
    "github.token": "stub-token",
}

EXPR_RE = re.compile(r"\$\{\{\s*([^}]+?)\s*\}\}")


def _steps() -> list[dict]:
    doc = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    return doc["jobs"]["surface-version-bump"]["steps"]


def _step(name: str) -> dict:
    for step in _steps():
        if isinstance(step, dict) and step.get("name") == name:
            return step
    raise AssertionError(f"missing workflow step {name!r}")


def _resolve_step() -> dict:
    return _step(STEP_NAME)


def _gate_step() -> dict:
    doc = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    steps = doc["jobs"]["surface-version-bump"]["steps"]
    for step in steps:
        if isinstance(step, dict) and "./scripts/check-surface-version-bump.sh" in (
            step.get("run") or ""
        ):
            return step
    raise AssertionError("missing the gate invocation step")


def _substitute(text: str, expressions: dict[str, str] | None = None) -> str:
    known = EXPRESSIONS if expressions is None else expressions

    def repl(match: re.Match[str]) -> str:
        expr = match.group(1)
        if expr not in known:
            raise AssertionError(f"unhandled GitHub expression in step: {expr!r}")
        return known[expr]

    return EXPR_RE.sub(repl, text)


def _gh_stub(tmp_path: Path, prs: list[dict] | None) -> Path:
    """A stub ``gh`` on PATH: prints the canned PR list, or fails when None."""
    if prs is not None:
        (tmp_path / "stub_prs.json").write_text(json.dumps(prs), encoding="utf-8")
    script = "\n".join(
        [
            "#!/usr/bin/env bash",
            'echo "$*" >> "$(dirname "$0")/invocations.log"',
            'if [[ -f "${STUB_PRS_FILE:-}" ]]; then cat "$STUB_PRS_FILE"; exit 0; fi',
            "exit 1",
            "",
        ]
    )
    stub = tmp_path / "bin" / "gh"
    stub.parent.mkdir(exist_ok=True)
    stub.write_text(script, encoding="utf-8")
    stub.chmod(0o755)
    return stub


def _run_step(tmp_path: Path, prs: list[dict] | None) -> tuple[int, str, str, str]:
    """Execute the resolve step. Returns (exit_code, gh_calls, GITHUB_ENV, stderr)."""
    step = _resolve_step()
    script = _substitute(step["run"])

    env = dict(os.environ)
    env.pop("GH_TOKEN", None)
    for key, value in step.get("env", {}).items():
        env[key] = _substitute(value)
    stub = _gh_stub(tmp_path, prs)
    env["PATH"] = f"{stub.parent}{os.pathsep}{env['PATH']}"
    if prs is not None:
        env["STUB_PRS_FILE"] = str(tmp_path / "stub_prs.json")

    github_env = tmp_path / "github_env.txt"
    github_env.write_text("", encoding="utf-8")
    env["GITHUB_ENV"] = str(github_env)

    proc = subprocess.run(
        ["bash", "-c", script],
        capture_output=True,
        text=True,
        env=env,
        cwd=tmp_path,
        timeout=60,
    )
    calls = ""
    log = stub.parent / "invocations.log"
    if log.exists():
        calls = log.read_text(encoding="utf-8")
    return proc.returncode, calls, github_env.read_text(encoding="utf-8"), proc.stderr


def _github_env(text: str) -> dict[str, str]:
    """Parse a GITHUB_ENV file (``key=value`` lines and ``key<<DELIM`` heredocs)."""
    found: dict[str, str] = {}
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        heredoc = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)<<(.+)$", line)
        if heredoc:
            key, delim = heredoc.group(1), heredoc.group(2).strip()
            collected: list[str] = []
            i += 1
            while i < len(lines) and lines[i] != delim:
                collected.append(lines[i])
                i += 1
            assert i < len(lines), f"unterminated heredoc for {key} in GITHUB_ENV"
            found[key] = "\n".join(collected)
        elif "=" in line:
            key, _, value = line.partition("=")
            found[key] = value
        i += 1
    return found


def _env_value(github_env_text: str, key: str) -> str | None:
    return _github_env(github_env_text).get(key)


# --- the merge-group arm's PR-body recovery (#1527) -----------------------------


def test_nothing_but_the_body_is_taken_from_the_api(tmp_path: Path) -> None:
    """The API response's ``base.ref`` is never used, and no tip is exported."""
    prs = [
        {
            "number": 99,
            "body": "the queued body",
            "base": {"ref": "wrong-branch"},
        }
    ]
    code, _calls, github_env, _stderr = _run_step(tmp_path, prs)
    assert code == 0, "the resolve step must not fail when the API resolves"
    assert _github_env(github_env) == {"GATE_PR_BODY": "the queued body"}


def test_api_failure_degrades_to_an_empty_body(tmp_path: Path) -> None:
    """An unverified-association failure must not red-line the group (#1527).

    Exit 0, export no body, and warn: the group is still evaluated.
    """
    code, calls, github_env, stderr = _run_step(tmp_path, None)
    assert code == 0, (
        "the resolve step must not exit nonzero when the commits API yields "
        "no PR (issue #1527)"
    )
    assert _env_value(github_env, "GATE_PR_BODY") is None, (
        "a failed association must not fabricate a PR body"
    )
    assert "::warning::" in stderr, "the degradation must be visible in the log"
    assert "commits/" in calls, "the API is still consulted for the body"


def test_multi_member_bodies_are_joined(tmp_path: Path) -> None:
    """Any group member's body may carry a marker; all bodies are exported."""
    prs = [
        {"number": 30, "body": "first body", "base": {"ref": "main"}},
        {
            "number": 31,
            "body": "second <!-- loom:no-surface-change -->",
            "base": {"ref": "main"},
        },
    ]
    code, calls, github_env, _stderr = _run_step(tmp_path, prs)
    assert code == 0
    assert _env_value(github_env, "GATE_PR_BODY") == (
        "first body\nsecond <!-- loom:no-surface-change -->"
    )
    assert (
        f"repos/2AMLogic/anvil/commits/{EXPRESSIONS['github.event.merge_group.head_sha']}/pulls"
        in calls
    ), "the body must come from the merge-group head commit's PR association"


def test_resolve_step_never_exits_nonzero_on_the_association() -> None:
    """Text pin: the resolve step carries no ``exit 1`` (#1527)."""
    run = _resolve_step()["run"]
    assert "exit 1" not in run, (
        "an association failure must degrade, not red-line the group (#1527)"
    )
    assert "first | .base.ref" not in run, (
        "nothing but the body is derived from the API response (#1527)"
    )
    assert "${{" not in run, "interpolate via env:, not inside run:"


# --- no comparison with the base branch's tip (#1708) ---------------------------


def test_no_base_tip_is_resolved_anywhere() -> None:
    """A PR carries no VERSION, so there is no tip to compare it with."""
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "--tip" not in text
    assert "GATE_TIP_REF" not in text
    assert "base_ref" not in text, "the target branch's tip is no longer an input"


def _run_range_step(tmp_path: Path, expressions: dict[str, str], env_in: dict[str, str]):
    step = _step(RANGE_STEP_NAME)
    assert "${{" not in step["run"], "interpolate via env:, not inside run:"
    env = dict(os.environ)
    env.update(env_in)
    for key, value in step.get("env", {}).items():
        env[key] = _substitute(value, expressions)
    github_env = tmp_path / "range_env.txt"
    github_env.write_text("", encoding="utf-8")
    env["GITHUB_ENV"] = str(github_env)
    proc = subprocess.run(
        ["bash", "-c", step["run"]], capture_output=True, text=True, env=env,
        cwd=tmp_path, timeout=60,
    )
    return proc, _github_env(github_env.read_text(encoding="utf-8"))


def _range_expressions(event: str, **values: str) -> dict[str, str]:
    expressions = {
        "github.event_name": event,
        "github.event.pull_request.body": "",
        "github.event.pull_request.base.sha": "",
        "github.event.pull_request.head.sha": "",
        "github.event.merge_group.base_sha": "",
        "github.event.merge_group.head_sha": "",
    }
    expressions.update(values)
    return expressions


def test_range_step_reads_a_pull_request_event(tmp_path: Path) -> None:
    body = "Summary\n\nGATE_HEAD=injected\n<!-- loom:no-surface-change -->"
    proc, exported = _run_range_step(
        tmp_path,
        _range_expressions(
            "pull_request",
            **{
                "github.event.pull_request.body": body,
                "github.event.pull_request.base.sha": "b" * 40,
                "github.event.pull_request.head.sha": "a" * 40,
            },
        ),
        {},
    )
    assert proc.returncode == 0, proc.stderr
    assert exported == {"GATE_BASE": "b" * 40, "GATE_HEAD": "a" * 40, "GATE_BODY": body}, (
        "a body line shaped like an assignment must stay inside the body"
    )


def test_range_step_reads_a_merge_group_event(tmp_path: Path) -> None:
    proc, exported = _run_range_step(
        tmp_path,
        _range_expressions(
            "merge_group",
            **{
                "github.event.merge_group.base_sha": "c" * 40,
                "github.event.merge_group.head_sha": "d" * 40,
            },
        ),
        {"GATE_PR_BODY": "queued body"},
    )
    assert proc.returncode == 0, proc.stderr
    assert exported == {"GATE_BASE": "c" * 40, "GATE_HEAD": "d" * 40, "GATE_BODY": "queued body"}


def test_range_step_fails_closed_on_any_other_event(tmp_path: Path) -> None:
    proc, exported = _run_range_step(tmp_path, _range_expressions("push"), {})
    assert proc.returncode == 1
    assert "unsupported event" in proc.stderr
    assert exported == {}


def test_check_steps_require_the_resolved_range() -> None:
    """Text pin: neither check can run against an unset range."""
    gate = _gate_step()["run"]
    assert "./scripts/check-surface-version-bump.sh" in gate
    assert "GATE_BASE:?" in gate and "GATE_HEAD:?" in gate
    fragments = _fragments_step()
    assert "GATE_BASE:?" in fragments["run"] and "GATE_HEAD:?" in fragments["run"]
    assert fragments["if"] == "${{ !cancelled() }}", (
        "one push must report both conversions an old-convention PR owes"
    )


def _fragments_step() -> dict:
    for step in _steps():
        if "scripts/changelog-fragments.py check" in (step.get("run") or ""):
            return step
    raise AssertionError("missing the changelog fragment check step")


# --- the check steps, for a PR whose sibling already landed (#1708) --------------

CHECK_SCRIPTS = ("check-surface-version-bump.sh", "changelog-fragments.py")


@pytest.fixture()
def forge(tmp_path: Path) -> Forge:
    """A forge whose tree carries the scripts the check steps run."""
    forge = Forge(tmp_path)
    scripts = {
        f"scripts/{name}": (REPO_ROOT / "scripts" / name).read_text(encoding="utf-8")
        for name in CHECK_SCRIPTS
    }
    forge.branch("gate-tooling", scripts, "ci: add the gate scripts")
    for name in (*CHECK_SCRIPTS, "version.sh"):
        (forge.src / "scripts" / name).chmod(0o755)
    _git(forge.src, "add", "-A")
    _git(forge.src, "commit", "-q", "--amend", "--no-edit")
    forge.merge("gate-tooling")
    return forge


def _run_checks(checkout: Path, event: str, base: str, head: str, body: str) -> dict[str, int]:
    """Run the three check steps in ``checkout``. Returns each step's exit code.

    A step without ``if`` is skipped (``None`` is not recorded) once an earlier
    step failed; a step with ``if: ${{ !cancelled() }}`` runs regardless.
    """
    env = dict(os.environ)
    env.update({"GATE_BASE": base, "GATE_HEAD": head, "GATE_BODY": body})
    env.pop("PR_BODY", None)
    codes: dict[str, int] = {}
    failed = False
    names = [s["name"] for s in _steps()]
    for step in _steps()[names.index(RANGE_STEP_NAME) + 1 :]:
        condition = step.get("if")
        assert condition in (None, "${{ !cancelled() }}"), f"unmodelled condition: {condition!r}"
        assert "env" not in step, "the check steps read only what the range step exported"
        if failed and condition is None:
            continue
        proc = subprocess.run(
            ["bash", "-c", step["run"]], capture_output=True, text=True, env=env,
            cwd=checkout, timeout=120,
        )
        codes[step["name"]] = proc.returncode
        failed = failed or proc.returncode != 0
    assert event in ("pull_request", "merge_group")
    return codes


VERSION_CHECK = "Check the PR leaves the version to the post-merge writer"
FRAGMENT_CHECK = "Check the changelog entry is a fragment"
SYNC_CHECK = "Check version files are in sync"
ALL_PASS = {VERSION_CHECK: 0, FRAGMENT_CHECK: 0, SYNC_CHECK: 0}


def test_check_steps_are_the_three_expected() -> None:
    names = [s["name"] for s in _steps()]
    assert names[names.index(RANGE_STEP_NAME) + 1 :] == [VERSION_CHECK, FRAGMENT_CHECK, SYNC_CHECK]


def test_second_pr_passes_both_event_types_after_its_sibling_lands(forge: Forge) -> None:
    """Two surface PRs cut from the same base; the first merges and is bumped.

    The second is evaluated untouched: as a ``pull_request`` run against the
    new base tip, and as the ``merge_group`` run of its queued merge commit.
    Under the old convention both runs failed here.
    """
    start = forge.tip()
    forge.branch("issue-1701", SURFACE_A, "fix: critics", base=start)
    second_head = forge.branch("issue-1702", SURFACE_B, "feat: memo", base=start)
    forge.merge("issue-1701")
    written = forge.write()
    assert written.returncode == 0, written.stderr
    assert forge.versions() == {"0.11.1"}, "the sibling earned a bump on main"
    tip = forge.tip()

    # The checkout of either event is the second PR merged onto the new tip.
    queued = forge.build_merge("issue-1702")
    assert _out(forge.src, "rev-parse", "HEAD") == queued

    assert _run_checks(forge.src, "pull_request", tip, second_head, "Closes the issue.") == ALL_PASS
    assert _run_checks(forge.src, "merge_group", tip, queued, "") == ALL_PASS


def test_a_pr_that_still_bumps_and_edits_the_changelog_fails_both_checks(forge: Forge) -> None:
    """The old convention is reported in one run: version and changelog."""
    start = forge.tip()
    changelog = forge.show("CHANGELOG.md").replace(
        "### Fixed\n", "### Fixed\n\n- **Legacy entry (#1700).** Inserted by hand.\n", 1
    )
    head = forge.branch(
        "legacy",
        {
            "anvil/lib/critics.py": "# critics, legacy\n",
            "VERSION": "0.11.1\n",
            "CLAUDE.md": "# Anvil\n\n**Anvil Version**: 0.11.1\n**Status**: fine\n",
            "pyproject.toml": '[project]\nname = "anvil"\nversion = "0.11.1"\n',
            "README.md": "# Anvil\n\n**Status:** v0.11.1 — canary-hardened\n",
            "CHANGELOG.md": changelog,
        },
        "fix: legacy",
        base=start,
    )
    assert _run_checks(forge.src, "pull_request", start, head, "") == {
        VERSION_CHECK: 1, FRAGMENT_CHECK: 1, SYNC_CHECK: 0,
    }


def test_a_surface_change_with_an_exempt_changelog_still_passes(forge: Forge) -> None:
    """The two exemptions are independent: no fragment is required by this gate."""
    start = forge.tip()
    head = forge.branch(
        "refactor", {"anvil/lib/critics.py": "# critics, reshaped\n"}, "refactor: critics", base=start
    )
    assert _run_checks(forge.src, "pull_request", start, head, "CHANGELOG: no — refactor") == ALL_PASS


# --- converting a PR opened under the old convention (#1708) ---------------------


def _documented_conversion() -> tuple[str, str]:
    """The conversion commands in CLAUDE.md, split at the one manual step."""
    text = (REPO_ROOT / "CLAUDE.md").read_text(encoding="utf-8")
    section = text.split("**Converting an open PR.**", 1)[1]
    block = section.split("```bash\n", 1)[1].split("```", 1)[0]
    before, manual, after = block.partition("# The added lines are your entry.")
    assert manual, "the block must mark where the author saves the entry as a fragment"
    return before, after.split("\n", 1)[1]


def test_documented_conversion_turns_an_old_convention_pr_green(forge: Forge) -> None:
    """The steps given to authors of open PRs are run here as written.

    The PR bumped the version and inserted its entry in CHANGELOG.md; a
    sibling has since merged and been bumped on main. After the documented
    commands the PR passes the gate, merges, and its entry lands exactly once.
    """
    start = forge.tip()
    entry = "- **Legacy entry (#1700).** Inserted by hand."
    changelog = forge.show("CHANGELOG.md").replace("### Fixed\n", f"### Fixed\n\n{entry}\n", 1)
    forge.branch(
        "legacy",
        {
            "anvil/skills/memo/SKILL.md": "# memo, legacy\n",
            "VERSION": "0.11.1\n",
            "CLAUDE.md": "# Anvil\n\n**Anvil Version**: 0.11.1\n**Status**: fine\n",
            "pyproject.toml": '[project]\nname = "anvil"\nversion = "0.11.1"\n',
            "README.md": "# Anvil\n\n**Status:** v0.11.1 — canary-hardened\n",
            "CHANGELOG.md": changelog,
        },
        "fix: legacy",
        base=start,
    )
    forge.branch("issue-1701", SURFACE_A, "fix: critics", base=start)
    forge.merge("issue-1701")
    assert forge.write().returncode == 0
    assert forge.versions() == {"0.11.1"}, "main reached the number the open PR reserved"

    _git(forge.src, "checkout", "-q", "legacy")
    before, after = _documented_conversion()
    save_fragment = f"printf '%s\\n' '{entry}' > changelog.d/1700-legacy.fixed.md\n"
    env = dict(os.environ)
    env["GIT_MERGE_AUTOEDIT"] = "no"
    proc = subprocess.run(
        ["bash", "-euo", "pipefail", "-c", before + save_fragment + after],
        capture_output=True, text=True, env=env, cwd=forge.src, timeout=120,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert f"+{entry}" in proc.stdout, "the diff step must show the author their entry"

    head = _out(forge.src, "rev-parse", "HEAD")
    assert _run_checks(forge.src, "pull_request", forge.tip(), head, "") == ALL_PASS

    forge.merge("legacy")
    assert forge.write().returncode == 0
    assert forge.versions() == {"0.11.2"}, "the converted PR earns its own bump after merging"
    final = forge.show("CHANGELOG.md")
    assert final.count("#1700") == 1 and final.count("#1701") == 1
