"""Tests for ``scripts/check-surface-version-bump.sh`` (issue #1152).

``VERSION`` is the only mechanical signal a consumer has that its installed
``.anvil/`` copies are stale: ``scripts/install-anvil.sh`` reads it at install
time and records it in ``.anvil/install-metadata.json``, and every downstream
"am I current?" check diffs against that. Before this gate, ``VERSION`` moved
only when someone ran a bump by hand — it read ``0.11.0`` while ``main`` was 61
commits past the ``v0.11.0`` tag, so every consumer reported "current" for
changes it did not have.

The gate mirrors ``.loom/scripts/check-defaults-version-bump.sh`` (loom#5874)
but watches Anvil's real installed surface instead of loom's ``defaults/``:

- 0 = no surface change in the diff, OR VERSION was also changed, OR the
  ``<!-- loom:no-surface-change -->`` marker is present
- 1 = surface changed, VERSION did not, no marker
- 2 = bad usage / unresolvable refs

``--tip <ref>`` (#1508) adds a second question for a PR that did bump: is the
head's ``VERSION`` strictly greater than the base branch's *current* tip? The
PR's ``base.sha`` records the base branch's tip at event time. The gate diffs
from the merge base, so two PRs that branched from the same commit can both
bump to the same number and pass a ``--base``-only gate.

``--pr <number>`` (#1540) re-asks both questions at merge time against the live
base-branch tip, for the case where a sibling bumped after the CI gate ran.

Each test builds a throwaway git repo so nothing here depends on this
repository's own history. Distinct file basename per the #58 cross-skill
collision convention.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "check-surface-version-bump.sh"

MARKER = "<!-- loom:no-surface-change -->"

LARGE_LOG_TAIL_LINES = 8192
LARGE_LOG_FILLER_LINE = ("filler " * 9)[:63] + "\n"


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout


def _write(repo: Path, relpath: str, content: str) -> None:
    target = repo / relpath
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")


def _commit(repo: Path, message: str) -> str:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", message)
    return _git(repo, "rev-parse", "HEAD").strip()


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    """A minimal anvil-shaped git repo with a base commit on ``main``."""
    repo = tmp_path / "fixture-repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test")
    _git(repo, "config", "commit.gpgsign", "false")

    _write(repo, "VERSION", "0.11.0\n")
    _write(repo, "anvil/skills/memo/SKILL.md", "# memo\n")
    _write(repo, "anvil/lib/critics.py", "# critics\n")
    _write(repo, "scripts/install-anvil.sh", "#!/usr/bin/env bash\n")
    _write(repo, "scripts/resync-installed.sh", "#!/usr/bin/env bash\n")
    _write(repo, "docs/README.md", "# docs\n")
    _write(repo, "tests/lib/test_critics.py", "# test\n")
    _write(repo, "WORK_LOG.md", "# work log\n")
    _commit(repo, "base commit")
    return repo


def _run(
    repo: Path,
    base: str = "main",
    head: str = "HEAD",
    pr_body: str | None = None,
    tip: str | None = None,
):
    env = {"PATH": "/usr/bin:/bin:/usr/local/bin", "HOME": str(repo)}
    if pr_body is not None:
        env["PR_BODY"] = pr_body
    cmd = ["bash", str(SCRIPT), "--base", base, "--head", head]
    if tip is not None:
        cmd += ["--tip", tip]
    return subprocess.run(
        cmd,
        cwd=repo,
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )


def test_script_exists_and_is_executable() -> None:
    assert SCRIPT.is_file(), f"missing {SCRIPT}"
    assert SCRIPT.stat().st_mode & 0o111, (
        "check-surface-version-bump.sh must be executable"
    )


# --- (a) no surface change ----------------------------------------------------


def test_non_surface_change_passes(repo: Path) -> None:
    """A PR touching only docs/tests/work-log is outside the watched surface."""
    _git(repo, "checkout", "-q", "-b", "feature")
    _write(repo, "docs/README.md", "# docs, revised\n")
    _write(repo, "tests/lib/test_critics.py", "# test, revised\n")
    _write(repo, "WORK_LOG.md", "# work log, revised\n")
    _commit(repo, "docs: revise notes")

    result = _run(repo)
    assert result.returncode == 0, result.stderr
    assert "no installed-surface changes" in result.stdout


def test_changelog_only_change_passes(repo: Path) -> None:
    """CHANGELOG.md is not installed into a consumer — not part of the surface."""
    _git(repo, "checkout", "-q", "-b", "feature")
    _write(repo, "CHANGELOG.md", "# Changelog\n")
    _commit(repo, "docs: add changelog")

    result = _run(repo)
    assert result.returncode == 0, result.stderr


# --- (b) surface change + VERSION bump ---------------------------------------


@pytest.mark.parametrize(
    "relpath",
    [
        "anvil/skills/memo/SKILL.md",
        "anvil/lib/critics.py",
        "scripts/install-anvil.sh",
        "scripts/resync-installed.sh",
    ],
)
def test_surface_change_with_version_bump_passes(repo: Path, relpath: str) -> None:
    _git(repo, "checkout", "-q", "-b", "feature")
    _write(repo, relpath, "# changed\n")
    _write(repo, "VERSION", "0.11.1\n")
    _commit(repo, "feat: change the surface and bump")

    result = _run(repo)
    assert result.returncode == 0, result.stderr
    assert "VERSION was bumped" in result.stdout


# --- (c) marker exemption -----------------------------------------------------


def test_marker_in_pr_body_exempts(repo: Path) -> None:
    _git(repo, "checkout", "-q", "-b", "feature")
    _write(repo, "anvil/skills/memo/SKILL.md", "# memo (typo fix)\n")
    _commit(repo, "docs: fix a typo in the memo skill")

    result = _run(repo, pr_body=f"## Summary\n\nTypo only.\n\n{MARKER}\n")
    assert result.returncode == 0, result.stderr
    assert "marker found in the PR body" in result.stdout


def test_marker_in_commit_message_exempts(repo: Path) -> None:
    _git(repo, "checkout", "-q", "-b", "feature")
    _write(repo, "anvil/skills/memo/SKILL.md", "# memo (typo fix)\n")
    _commit(repo, f"docs: fix a typo in the memo skill\n\n{MARKER}\n")

    result = _run(repo)
    assert result.returncode == 0, result.stderr
    assert "marker found in a commit message" in result.stdout


def test_marker_in_newest_commit_of_a_large_log_exempts(
    repo: Path, tmp_path: Path
) -> None:
    """A marker that IS in the range must not read as absent (#1577).

    The check used to be ``git log … | grep -qF "$MARKER"`` under
    ``set -o pipefail``. ``git log`` prints newest first and ``grep -q``
    exits at the first match, so with the marker in the newest commit and
    512 KiB — eight Linux pipe buffers — of older commit messages still to
    write, ``git log`` is blocked on a full pipe when ``grep`` goes away,
    dies of SIGPIPE (141), and ``pipefail`` fails the very pipeline that
    found the marker: the gate then demands a VERSION bump for a change that
    was explicitly exempted.
    """
    _git(repo, "checkout", "-q", "-b", "feature")
    _write(repo, "anvil/lib/critics.py", "# changed\n")
    padding = tmp_path / "padding-message.txt"
    padding.write_text(
        "chore: long history\n\n" + LARGE_LOG_FILLER_LINE * LARGE_LOG_TAIL_LINES,
        encoding="utf-8",
    )
    _git(repo, "commit", "-q", "--allow-empty", "-F", str(padding))
    _commit(repo, f"docs: fix a typo in critics\n\n{MARKER}\n")

    result = _run(repo)
    assert result.returncode == 0, result.stderr
    assert "marker found in a commit message" in result.stdout


def test_unrelated_pr_body_does_not_exempt(repo: Path) -> None:
    """A body without the exact marker string is not an exemption."""
    _git(repo, "checkout", "-q", "-b", "feature")
    _write(repo, "anvil/lib/critics.py", "# critics, revised\n")
    _commit(repo, "feat: revise critics")

    result = _run(repo, pr_body="## Summary\n\nNo surface change, honest.\n")
    assert result.returncode == 1


# --- (d) surface change alone -------------------------------------------------


@pytest.mark.parametrize(
    "relpath",
    [
        "anvil/skills/memo/SKILL.md",
        "anvil/lib/critics.py",
        "anvil/roles/reviewer.md",
        "anvil/agents/anvil-memo-draft.md",
        "anvil/templates/themes/starter/theme.css",
        "scripts/install-anvil.sh",
        "scripts/resync-installed.sh",
    ],
)
def test_surface_change_without_bump_fails(repo: Path, relpath: str) -> None:
    _git(repo, "checkout", "-q", "-b", "feature")
    _write(repo, relpath, "# changed\n")
    _commit(repo, "feat: change the installed surface")

    result = _run(repo)
    assert result.returncode == 1
    assert "without a VERSION bump" in result.stderr
    assert relpath in result.stderr
    assert "./scripts/version.sh bump patch" in result.stderr
    assert MARKER in result.stderr


def test_deleted_surface_file_without_bump_fails(repo: Path) -> None:
    """Removing an installed file is a consumer-visible change too."""
    _git(repo, "checkout", "-q", "-b", "feature")
    (repo / "anvil/skills/memo/SKILL.md").unlink()
    _commit(repo, "feat: drop the memo skill body")

    result = _run(repo)
    assert result.returncode == 1


# --- (e) --tip: concurrent VERSION bump on the base branch (#1508) -----------


def _branched_pr(
    repo: Path, pr_version: str, *, relpath: str = "anvil/lib/critics.py"
) -> str:
    """Branch ``feature`` off ``main``, change the surface, bump to ``pr_version``.

    Returns the merge-base sha for tests that pass it directly, then
    leaves ``main`` checked out so a test can advance it as a "sibling PR".
    """
    merge_base = _git(repo, "rev-parse", "HEAD").strip()
    _git(repo, "checkout", "-q", "-b", "feature")
    _write(repo, relpath, "# changed\n")
    _write(repo, "VERSION", f"{pr_version}\n")
    _commit(repo, "feat: change the surface and bump")
    _git(repo, "checkout", "-q", "main")
    return merge_base


def _advance_main(repo: Path, version: str) -> None:
    """A sibling PR lands on main after ``feature`` branched, bumping VERSION."""
    _write(repo, "anvil/skills/memo/SKILL.md", f"# memo {version}\n")
    _write(repo, "VERSION", f"{version}\n")
    _commit(repo, f"feat: sibling bumps to {version}")


@pytest.mark.parametrize("main_bumps_version", [False, True])
@pytest.mark.parametrize("tip", [None, "main"])
def test_diverged_docs_pr_ignores_base_changes(
    repo: Path, main_bumps_version: bool, tip: str | None
) -> None:
    _git(repo, "branch", "feature")
    _write(repo, "scripts/install-anvil.sh", "# changed on main\n")
    if main_bumps_version:
        _write(repo, "VERSION", "0.11.1\n")
    _commit(repo, "change installer on main")
    _git(repo, "checkout", "-q", "feature")
    _write(repo, "WORK_LOG.md", "# revised work log\n")
    _commit(repo, "docs: update work log")

    result = _run(repo, tip=tip)
    assert result.returncode == 0, result.stderr
    assert "no installed-surface changes" in result.stdout


@pytest.mark.parametrize("tip", [None, "main"])
def test_diverged_surface_pr_cannot_use_base_bump(repo: Path, tip: str | None) -> None:
    _git(repo, "branch", "feature")
    _advance_main(repo, "0.11.1")
    _git(repo, "checkout", "-q", "feature")
    _write(repo, "anvil/lib/critics.py", "# changed on feature\n")
    _commit(repo, "change critics without bumping VERSION")

    result = _run(repo, tip=tip)
    assert result.returncode == 1, result.stdout
    assert "without a VERSION bump" in result.stderr
    assert "anvil/lib/critics.py" in result.stderr
    assert "anvil/skills/memo/SKILL.md" not in result.stderr


def test_unrelated_histories_use_direct_diff(repo: Path) -> None:
    _git(repo, "checkout", "-q", "--orphan", "feature")
    _write(repo, "anvil/lib/critics.py", "# changed in independent history\n")
    _commit(repo, "independent root with the same VERSION")

    result = _run(repo)
    assert result.returncode == 1, result.stdout
    assert "without a VERSION bump" in result.stderr
    assert "anvil/lib/critics.py" in result.stderr


def test_tip_collision_with_concurrent_bump_fails(repo: Path) -> None:
    """The #1504 shape: both PRs bump to the same number off the same base."""
    merge_base = _branched_pr(repo, "0.11.1")
    _advance_main(repo, "0.11.1")

    # Without --tip the gate is blind to the collision: that is the bug.
    assert _run(repo, base=merge_base, head="feature").returncode == 0

    result = _run(repo, base=merge_base, head="feature", tip="main")
    assert result.returncode == 1
    assert "0.11.1" in result.stderr
    assert "not newer than" in result.stderr
    assert "./scripts/version.sh bump patch" in result.stderr


def test_tip_ahead_of_head_fails(repo: Path) -> None:
    """Main moved past the PR's bumped number: head is strictly lower, not equal."""
    merge_base = _branched_pr(repo, "0.11.1")
    _advance_main(repo, "0.11.2")

    result = _run(repo, base=merge_base, head="feature", tip="main")
    assert result.returncode == 1


def test_tip_numeric_not_lexical_ordering(repo: Path) -> None:
    """0.11.10 is newer than 0.11.9 — a plain string compare gets this wrong."""
    _write(repo, "VERSION", "0.11.9\n")
    _commit(repo, "chore: version 0.11.9")
    merge_base = _branched_pr(repo, "0.11.10")
    result = _run(repo, base=merge_base, head="feature", tip="main")
    assert result.returncode == 0, result.stderr


def test_tip_below_head_passes(repo: Path) -> None:
    """The ordinary case: main has not moved, so head's bump is a real advance."""
    merge_base = _branched_pr(repo, "0.11.1")

    result = _run(repo, base=merge_base, head="feature", tip="main")
    assert result.returncode == 0, result.stderr
    assert "VERSION was bumped" in result.stdout


def test_tip_below_head_after_unrelated_main_change_passes(repo: Path) -> None:
    """Main moved on a non-VERSION change: still a real advance over its tip."""
    merge_base = _branched_pr(repo, "0.11.1")
    _write(repo, "docs/README.md", "# docs, revised\n")
    _commit(repo, "docs: unrelated")

    result = _run(repo, base=merge_base, head="feature", tip="main")
    assert result.returncode == 0, result.stderr


def test_tip_ignored_when_no_surface_change(repo: Path) -> None:
    """A docs-only PR owes no bump, so a colliding tip VERSION is irrelevant."""
    merge_base = _git(repo, "rev-parse", "HEAD").strip()
    _git(repo, "checkout", "-q", "-b", "feature")
    _write(repo, "docs/README.md", "# docs, revised\n")
    _commit(repo, "docs: revise notes")
    _git(repo, "checkout", "-q", "main")
    _advance_main(repo, "0.11.1")

    result = _run(repo, base=merge_base, head="feature", tip="main")
    assert result.returncode == 0, result.stderr
    assert "no installed-surface changes" in result.stdout


def test_tip_skipped_when_marker_exempts(repo: Path) -> None:
    """The marker declares no installed-behavior change; there is nothing to bump."""
    merge_base = _git(repo, "rev-parse", "HEAD").strip()
    _git(repo, "checkout", "-q", "-b", "feature")
    _write(repo, "anvil/skills/memo/SKILL.md", "# memo (typo fix)\n")
    _commit(repo, "docs: fix a typo in the memo skill")
    _git(repo, "checkout", "-q", "main")
    _advance_main(repo, "0.11.1")

    result = _run(repo, base=merge_base, head="feature", tip="main", pr_body=MARKER)
    assert result.returncode == 0, result.stderr
    assert "marker found in the PR body" in result.stdout


def test_surface_change_without_bump_still_fails_with_tip(repo: Path) -> None:
    """--tip only adds a check; the original no-bump failure is unchanged."""
    merge_base = _git(repo, "rev-parse", "HEAD").strip()
    _git(repo, "checkout", "-q", "-b", "feature")
    _write(repo, "anvil/lib/critics.py", "# changed\n")
    _commit(repo, "feat: change the surface")
    _git(repo, "checkout", "-q", "main")

    result = _run(repo, base=merge_base, head="feature", tip="main")
    assert result.returncode == 1
    assert "without a VERSION bump" in result.stderr


def test_unresolvable_tip_is_usage_error(repo: Path) -> None:
    result = _run(repo, tip="deadbeefdeadbeefdeadbeefdeadbeefdeadbeef")
    assert result.returncode == 2
    assert "tip ref" in result.stderr
    assert "not found" in result.stderr


def test_origin_slash_tip_is_usage_error(repo: Path) -> None:
    """The exact tip a merge-group run exports when base_ref is absent/empty.

    The workflow strips refs/heads/ off merge_group.base_ref and exports
    GATE_TIP_REF=origin/<branch>; an absent/empty field yields the literal
    string "origin/" -- non-empty, so the workflow's :? expansion never fires
    (issue #1529). The script's tip-ref existence check is what fails the
    run loudly (exit 2), and this pins that reliance explicitly.
    """
    result = _run(repo, tip="origin/")
    assert result.returncode == 2
    assert "tip ref 'origin/' not found" in result.stderr


def test_tip_without_version_file_is_usage_error(repo: Path) -> None:
    """A tip that has no VERSION to compare against is unevaluable, not a pass."""
    merge_base = _branched_pr(repo, "0.11.1")
    (repo / "VERSION").unlink()
    _commit(repo, "chore: drop VERSION on main")

    result = _run(repo, base=merge_base, head="feature", tip="main")
    assert result.returncode == 2
    assert "VERSION" in result.stderr


# --- usage / contract ---------------------------------------------------------


def test_missing_base_is_usage_error(repo: Path) -> None:
    result = subprocess.run(
        ["bash", str(SCRIPT)],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 2
    assert "--base <ref> is required" in result.stderr


def test_unresolvable_base_is_usage_error(repo: Path) -> None:
    result = _run(repo, base="deadbeefdeadbeefdeadbeefdeadbeefdeadbeef")
    assert result.returncode == 2
    assert "not found" in result.stderr


def test_list_paths_matches_documented_surface() -> None:
    result = subprocess.run(
        ["bash", str(SCRIPT), "--list-paths"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.split() == [
        "anvil/",
        "scripts/install-anvil.sh",
        "scripts/resync-installed.sh",
    ]


def test_watched_paths_exist_in_this_repo() -> None:
    """The watched surface must name real paths, or the gate is a silent no-op.

    This is the failure mode that made the vendored
    ``.loom/scripts/check-defaults-version-bump.sh`` useless here: it watches
    ``defaults/``, which this repo does not have, so it always exits 0.
    """
    result = subprocess.run(
        ["bash", str(SCRIPT), "--list-paths"],
        capture_output=True,
        text=True,
        check=True,
    )
    for raw in result.stdout.split():
        assert (REPO_ROOT / raw).exists(), f"watched path does not exist: {raw}"


def test_workflow_wires_the_script() -> None:
    workflow = REPO_ROOT / ".github" / "workflows" / "version-bump-gate.yml"
    assert workflow.is_file(), f"missing {workflow}"
    text = workflow.read_text(encoding="utf-8")
    assert "./scripts/check-surface-version-bump.sh" in text
    assert "fetch-depth: 0" in text, (
        "a shallow checkout makes the base sha unresolvable"
    )
    assert "PR_BODY:" in text, "the PR-body marker path needs PR_BODY plumbed in"
    assert "pull_request:" in text


def test_workflow_passes_the_base_branch_tip() -> None:
    """The gate must compare against the base branch's tip, not only base.sha (#1508)."""
    text = (REPO_ROOT / ".github" / "workflows" / "version-bump-gate.yml").read_text(
        encoding="utf-8"
    )
    # The invocation is event-branched: each arm derives TIP, and the gate call
    # passes --tip "$TIP" once for both.
    assert 'TIP="origin/$BASE_REF"' in text, (
        "pull_request arm must target the base branch's tip (#1508)"
    )
    assert 'TIP="${GATE_TIP_REF:?' in text, (
        "merge_group arm must consume the resolve step's exported tip (#1508)"
    )
    assert 'GATE_TIP_REF=origin/' in text, (
        "resolve step must export the base branch's tip for the queue arm (#1508)"
    )
    assert '--tip "$TIP"' in text, (
        "gate invocation must pass the derived tip (#1508)"
    )


def test_marker_convention_is_documented_in_claude_md() -> None:
    text = (REPO_ROOT / "CLAUDE.md").read_text(encoding="utf-8")
    assert MARKER in text, (
        "the no-surface-change marker must be documented in CLAUDE.md"
    )
    assert "check-surface-version-bump.sh" in text


def test_tip_flag_is_documented_in_claude_md() -> None:
    text = (REPO_ROOT / "CLAUDE.md").read_text(encoding="utf-8")
    assert "--tip" in text, "the --tip flag and its residual race must be documented"


# --- (f) --pr: merge-time re-check against the live base tip (#1540) ----------
#
# The CI gate ran when the PR head was pushed. A sibling PR can bump VERSION on
# the base branch afterwards, so by merge time a green check is minutes stale
# and the collision costs a Doctor round-trip (PR #1532). ``--pr <number>``
# re-evaluates one PR against the base branch AS IT IS NOW: one uncached REST
# call for ``base.ref`` / ``head.sha`` / ``body``, a fresh fetch of the base
# branch and of ``refs/pull/<N>/head``, then the existing gate with
# ``--base`` = merge-base, ``--tip`` = the live base tip and ``PR_BODY`` = the
# live PR body.
#
# The fixture is offline: a bare repo stands in for the forge (it carries
# ``refs/heads/main`` and ``refs/pull/<N>/head``), a clone of it is Champion's
# checkout (its ``origin/main`` and object store are allowed to lag), and a
# stub ``gh`` answers the API through ``GH_BIN``.

PR_REPO = "acme/widgets"
PR_NUMBER = 7
STUB_PATH = "/usr/bin:/bin:/usr/local/bin"


class _PrRemote:
    """The offline forge: a source repo, the bare remote, and a lagging clone."""

    def __init__(self, src: Path, bare: Path, clone: Path, pr_number: int) -> None:
        self.src = src
        self.bare = bare
        self.clone = clone
        self.pr_number = pr_number

    @property
    def pr_head(self) -> str:
        return _git(self.src, "rev-parse", "feature").strip()

    def push_pr(self) -> None:
        _git(
            self.src,
            "push",
            "-q",
            "-f",
            str(self.bare),
            f"feature:refs/pull/{self.pr_number}/head",
        )

    def commit_on_pr(self, changes: dict[str, str], message: str) -> str:
        """Force-push new work onto the PR head; the clone is NOT updated."""
        _git(self.src, "checkout", "-q", "feature")
        for relpath, content in changes.items():
            _write(self.src, relpath, content)
        sha = _commit(self.src, message)
        self.push_pr()
        _git(self.src, "checkout", "-q", "main")
        return sha

    def advance_main(self, changes: dict[str, str], message: str) -> str:
        """A sibling PR lands on the forge's main; the clone is NOT updated."""
        _git(self.src, "checkout", "-q", "main")
        for relpath, content in changes.items():
            _write(self.src, relpath, content)
        sha = _commit(self.src, message)
        _git(self.src, "push", "-q", str(self.bare), "main:refs/heads/main")
        _git(self.src, "checkout", "-q", "feature")
        return sha

    def clone_version_at(self, ref: str) -> str:
        return _git(self.clone, "show", f"{ref}:VERSION").strip()


def _build_pr_remote(
    tmp_path: Path,
    pr_changes: dict[str, str],
    *,
    pr_number: int = PR_NUMBER,
    pr_message: str = "feat: the PR",
) -> _PrRemote:
    src = tmp_path / "src"
    src.mkdir()
    _git(src, "init", "-q", "-b", "main")
    _git(src, "config", "user.email", "test@example.com")
    _git(src, "config", "user.name", "Test")
    _git(src, "config", "commit.gpgsign", "false")
    _write(src, "VERSION", "0.11.0\n")
    _write(src, "anvil/skills/memo/SKILL.md", "# memo\n")
    _write(src, "anvil/lib/critics.py", "# critics\n")
    _write(src, "scripts/install-anvil.sh", "#!/usr/bin/env bash\n")
    _write(src, "scripts/resync-installed.sh", "#!/usr/bin/env bash\n")
    _write(src, "docs/README.md", "# docs\n")
    _commit(src, "base commit")

    bare = tmp_path / "forge.git"
    _git(tmp_path, "init", "-q", "--bare", "-b", "main", str(bare))
    _git(src, "push", "-q", str(bare), "main:refs/heads/main")

    _git(src, "checkout", "-q", "-b", "feature")
    for relpath, content in pr_changes.items():
        _write(src, relpath, content)
    _commit(src, pr_message)
    _git(src, "push", "-q", str(bare), f"feature:refs/pull/{pr_number}/head")
    _git(src, "checkout", "-q", "main")

    clone = tmp_path / "checkout"
    _git(tmp_path, "clone", "-q", str(bare), str(clone))
    return _PrRemote(src, bare, clone, pr_number)


def _gh_stub(tmp_path: Path, pr_meta: str | None = None) -> Path:
    """A stub ``gh`` answering the two calls ``--pr`` mode makes.

    ``pr_meta`` is the canned ``gh api ... --jq`` output: a first line
    ``<base_ref><TAB><head_sha>`` followed by the raw PR body. ``None`` makes
    the API call fail. Every invocation is appended to ``invocations.log``.
    """
    if pr_meta is not None:
        (tmp_path / "stub_pr_meta.txt").write_text(pr_meta, encoding="utf-8")
    script = "\n".join(
        [
            "#!/usr/bin/env bash",
            'echo "$*" >> "$(dirname "$0")/invocations.log"',
            'if [[ "$1" == "repo" && "$2" == "view" ]]; then '
            f'echo "{PR_REPO}"; exit 0; fi',
            'if [[ "$1" == "api" && -f "${STUB_PR_META:-}" ]]; then '
            'cat "$STUB_PR_META"; exit 0; fi',
            "exit 1",
            "",
        ]
    )
    stub = tmp_path / "bin" / "gh"
    stub.parent.mkdir(exist_ok=True)
    stub.write_text(script, encoding="utf-8")
    stub.chmod(0o755)
    return stub


def _pr_meta(sha: str, body: str = "") -> str:
    return f"main\t{sha}\n{body}"


def _run_pr(
    tmp_path: Path,
    remote: _PrRemote,
    *,
    args: tuple[str, ...] = (),
    pr_meta: str | None,
    pr_number: int | str | None = None,
    env_extra: dict[str, str] | None = None,
    pass_repo: bool = True,
    gh_bin: str | None = None,
    cwd: Path | None = None,
):
    env = {
        "PATH": STUB_PATH,
        "HOME": str(tmp_path),
        "STUB_PR_META": str(tmp_path / "stub_pr_meta.txt"),
    }
    if gh_bin is None:
        gh_bin = str(_gh_stub(tmp_path, pr_meta))
    env["GH_BIN"] = gh_bin
    if env_extra:
        env.update(env_extra)
    pr_arg = PR_NUMBER if pr_number is None else pr_number
    cmd = ["bash", str(SCRIPT), "--pr", str(pr_arg)]
    if pass_repo:
        cmd += ["--repo", PR_REPO]
    cmd += list(args)
    return subprocess.run(
        cmd,
        cwd=cwd or remote.clone,
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )


def _stub_calls(tmp_path: Path) -> str:
    log = tmp_path / "bin" / "invocations.log"
    return log.read_text(encoding="utf-8") if log.exists() else ""


def test_pr_passes_when_bump_is_newer_than_live_tip(tmp_path: Path) -> None:
    remote = _build_pr_remote(
        tmp_path, {"anvil/lib/critics.py": "# changed\n", "VERSION": "0.11.1\n"}
    )

    result = _run_pr(tmp_path, remote, pr_meta=_pr_meta(remote.pr_head))
    assert result.returncode == 0, result.stderr
    assert "VERSION was bumped" in result.stdout
    assert "tip is 0.11.0" in result.stdout
    assert f"api repos/{PR_REPO}/pulls/{PR_NUMBER}" in _stub_calls(tmp_path)


@pytest.mark.parametrize("subdir", [".", "anvil/lib"])
@pytest.mark.parametrize(
    "shadow_ref", ["refs/heads/main", f"refs/pull/{PR_NUMBER}/head"]
)
def test_pr_collision_after_base_advances_fails(
    tmp_path: Path, subdir: str, shadow_ref: str
) -> None:
    """The PR #1532 race: a green CI check, then a sibling lands the same number.

    A local branch named origin/main at the old base would mask the tip's
    VERSION. At the PR head it would make the merge-base diff empty.
    """
    remote = _build_pr_remote(
        tmp_path, {"anvil/lib/critics.py": "# changed\n", "VERSION": "0.11.1\n"}
    )
    _git(remote.clone, "fetch", "origin", f"{shadow_ref}:refs/heads/origin/main")
    remote.advance_main(
        {"anvil/skills/memo/SKILL.md": "# memo 0.11.1\n", "VERSION": "0.11.1\n"},
        "feat: sibling bumps to 0.11.1",
    )
    assert remote.clone_version_at("refs/remotes/origin/main") == "0.11.0"

    result = _run_pr(
        tmp_path, remote, pr_meta=_pr_meta(remote.pr_head), cwd=remote.clone / subdir
    )
    assert result.returncode == 1, (result.stdout, result.stderr)
    assert "0.11.1 is not newer than 0.11.1" in result.stderr
    assert "./scripts/version.sh bump patch" in result.stderr
    assert remote.clone_version_at("refs/remotes/origin/main") == "0.11.1", (
        "--pr must refresh the base branch's remote-tracking ref"
    )


def test_pr_marker_in_live_body_exempts(tmp_path: Path) -> None:
    remote = _build_pr_remote(
        tmp_path, {"anvil/skills/memo/SKILL.md": "# memo (typo fix)\n"}
    )

    result = _run_pr(tmp_path, remote, pr_meta=_pr_meta(remote.pr_head, MARKER))
    assert result.returncode == 0, result.stderr
    assert "marker found in the PR body" in result.stdout


def test_pr_live_body_overrides_a_stale_pr_body_env(tmp_path: Path) -> None:
    """Only the live body speaks for the PR: a marker in the ambient PR_BODY
    that the PR itself no longer carries is not an exemption."""
    remote = _build_pr_remote(
        tmp_path, {"anvil/skills/memo/SKILL.md": "# memo, revised\n"}
    )

    result = _run_pr(
        tmp_path,
        remote,
        pr_meta=_pr_meta(remote.pr_head, "no marker here"),
        env_extra={"PR_BODY": MARKER},
    )
    assert result.returncode == 1
    assert "without a VERSION bump" in result.stderr


def test_pr_non_surface_pr_after_base_advances_passes(tmp_path: Path) -> None:
    remote = _build_pr_remote(tmp_path, {"docs/README.md": "# docs, revised\n"})
    remote.advance_main(
        {"anvil/skills/memo/SKILL.md": "# memo 0.11.1\n", "VERSION": "0.11.1\n"},
        "feat: sibling bumps to 0.11.1",
    )

    result = _run_pr(tmp_path, remote, pr_meta=_pr_meta(remote.pr_head))
    assert result.returncode == 0, result.stderr
    assert "no installed-surface changes" in result.stdout


def test_pr_surface_change_without_bump_fails(tmp_path: Path) -> None:
    remote = _build_pr_remote(tmp_path, {"anvil/lib/critics.py": "# changed\n"})

    result = _run_pr(tmp_path, remote, pr_meta=_pr_meta(remote.pr_head))
    assert result.returncode == 1
    assert "without a VERSION bump" in result.stderr


def test_pr_marker_in_commit_message_exempts(tmp_path: Path) -> None:
    remote = _build_pr_remote(
        tmp_path,
        {"anvil/skills/memo/SKILL.md": "# memo (typo fix)\n"},
        pr_message=f"docs: fix a typo in the memo skill\n\n{MARKER}\n",
    )

    result = _run_pr(tmp_path, remote, pr_meta=_pr_meta(remote.pr_head))
    assert result.returncode == 0, result.stderr
    assert "marker found in a commit message" in result.stdout


# --- (g) --pr fail-closed: exit 2 is "could not evaluate", never a verdict ----


def test_pr_head_moved_mid_check_is_fail_closed(tmp_path: Path) -> None:
    """The API's head.sha is stale by the time the fetch runs: do not guess."""
    remote = _build_pr_remote(
        tmp_path, {"anvil/lib/critics.py": "# changed\n", "VERSION": "0.11.1\n"}
    )
    stale_sha = remote.pr_head
    moved_sha = remote.commit_on_pr(
        {"anvil/lib/critics.py": "# changed again\n"},
        "feat: a force-push the API has not seen",
    )
    assert moved_sha != stale_sha

    result = _run_pr(tmp_path, remote, pr_meta=_pr_meta(stale_sha))
    assert result.returncode == 2
    assert "moved" in result.stderr
    assert stale_sha in result.stderr
    assert "not newer than" not in result.stderr


def test_pr_base_fetch_failure_is_fail_closed(tmp_path: Path) -> None:
    remote = _build_pr_remote(
        tmp_path, {"anvil/lib/critics.py": "# changed\n", "VERSION": "0.11.1\n"}
    )

    result = _run_pr(
        tmp_path,
        remote,
        pr_meta=_pr_meta(remote.pr_head),
        args=("--remote", "no-such-remote"),
    )
    assert result.returncode == 2
    assert "fetch" in result.stderr
    assert "refs/heads/main" in result.stderr


def test_pr_head_fetch_failure_is_fail_closed(tmp_path: Path) -> None:
    """No refs/pull/<N>/head on the remote (a closed PR, a wrong --remote)."""
    remote = _build_pr_remote(
        tmp_path, {"anvil/lib/critics.py": "# changed\n", "VERSION": "0.11.1\n"}
    )

    result = _run_pr(
        tmp_path, remote, pr_meta=_pr_meta(remote.pr_head), pr_number=PR_NUMBER + 1
    )
    assert result.returncode == 2
    assert "fetch" in result.stderr
    assert f"refs/pull/{PR_NUMBER + 1}/head" in result.stderr


def test_pr_api_failure_is_fail_closed(tmp_path: Path) -> None:
    remote = _build_pr_remote(
        tmp_path, {"anvil/lib/critics.py": "# changed\n", "VERSION": "0.11.1\n"}
    )

    result = _run_pr(tmp_path, remote, pr_meta=None)
    assert result.returncode == 2
    assert "could not fetch PR" in result.stderr
    assert f"{PR_REPO}#{PR_NUMBER}" in result.stderr


def test_pr_missing_gh_is_fail_closed(tmp_path: Path) -> None:
    remote = _build_pr_remote(
        tmp_path, {"anvil/lib/critics.py": "# changed\n", "VERSION": "0.11.1\n"}
    )

    result = _run_pr(
        tmp_path,
        remote,
        pr_meta=_pr_meta(remote.pr_head),
        gh_bin=str(tmp_path / "nope" / "gh"),
    )
    assert result.returncode == 2
    assert "gh" in result.stderr


def test_pr_unresolvable_merge_base_is_fail_closed(tmp_path: Path) -> None:
    """A PR head with no common ancestor with the base branch cannot be diffed."""
    remote = _build_pr_remote(
        tmp_path, {"anvil/lib/critics.py": "# changed\n", "VERSION": "0.11.1\n"}
    )
    _git(remote.src, "checkout", "-q", "--orphan", "unrelated")
    _git(remote.src, "rm", "-rq", "--cached", ".")
    for path in remote.src.iterdir():
        if path.name != ".git" and path.is_dir():
            shutil.rmtree(path)
        elif path.name != ".git":
            path.unlink()
    _write(remote.src, "VERSION", "0.11.1\n")
    orphan = _commit(remote.src, "feat: unrelated history")
    _git(remote.src, "push", "-q", str(remote.bare), "unrelated:refs/pull/11/head")
    _git(remote.src, "checkout", "-q", "main")

    result = _run_pr(tmp_path, remote, pr_meta=_pr_meta(orphan), pr_number=11)
    assert result.returncode == 2
    assert "merge-base" in result.stderr


def test_pr_non_numeric_is_usage_error(tmp_path: Path) -> None:
    remote = _build_pr_remote(
        tmp_path, {"anvil/lib/critics.py": "# changed\n", "VERSION": "0.11.1\n"}
    )

    result = _run_pr(
        tmp_path, remote, pr_meta=_pr_meta(remote.pr_head), pr_number="seven"
    )
    assert result.returncode == 2
    assert "--pr" in result.stderr
    assert _stub_calls(tmp_path) == "", "a usage error must not reach the API"


@pytest.mark.parametrize("flag", ["--base", "--head", "--tip"])
@pytest.mark.parametrize(
    "operand", [("main",), ("",), ()], ids=["ref", "empty", "missing"]
)
def test_pr_conflicts_with_explicit_refs(
    tmp_path: Path, flag: str, operand: tuple[str, ...]
) -> None:
    remote = _build_pr_remote(
        tmp_path, {"anvil/lib/critics.py": "# changed\n", "VERSION": "0.11.1\n"}
    )

    result = _run_pr(
        tmp_path, remote, pr_meta=_pr_meta(remote.pr_head), args=(flag, *operand)
    )
    assert result.returncode == 2
    assert "--pr" in result.stderr
    assert flag in result.stderr
    assert _stub_calls(tmp_path) == "", "a usage error must not reach the API"


@pytest.mark.parametrize(
    ("pass_repo", "env_extra", "expect_repo_view"),
    [
        (False, {"LOOM_REPO": "acme/widgets"}, False),
        (False, None, True),
    ],
    ids=["LOOM_REPO", "gh-repo-view"],
)
def test_pr_repo_resolution(
    tmp_path: Path,
    pass_repo: bool,
    env_extra: dict[str, str] | None,
    expect_repo_view: bool,
) -> None:
    remote = _build_pr_remote(
        tmp_path, {"anvil/lib/critics.py": "# changed\n", "VERSION": "0.11.1\n"}
    )

    result = _run_pr(
        tmp_path,
        remote,
        pr_meta=_pr_meta(remote.pr_head),
        pass_repo=pass_repo,
        env_extra=env_extra,
    )
    assert result.returncode == 0, result.stderr
    calls = _stub_calls(tmp_path)
    assert f"api repos/{PR_REPO}/pulls/{PR_NUMBER}" in calls
    assert ("repo view" in calls) is expect_repo_view


def test_pr_explicit_repo_wins_over_loom_repo(tmp_path: Path) -> None:
    remote = _build_pr_remote(
        tmp_path, {"anvil/lib/critics.py": "# changed\n", "VERSION": "0.11.1\n"}
    )

    result = _run_pr(
        tmp_path,
        remote,
        pr_meta=_pr_meta(remote.pr_head),
        env_extra={"LOOM_REPO": "someone/elsewhere"},
    )
    assert result.returncode == 0, result.stderr
    assert f"api repos/{PR_REPO}/pulls/{PR_NUMBER}" in _stub_calls(tmp_path)


# --- (h) --pr leaves the --base/--head/--tip contract untouched ----------------


def _git_logging_wrapper(tmp_path: Path) -> Path:
    """A ``git`` shim on PATH that logs every invocation, then runs the real one."""
    real_git = shutil.which("git", path=STUB_PATH)
    assert real_git, "tests need a real git under the standard PATH"
    wrapper = tmp_path / "gitbin" / "git"
    wrapper.parent.mkdir(exist_ok=True)
    wrapper.write_text(
        "\n".join(
            [
                "#!/usr/bin/env bash",
                'echo "$*" >> "$(dirname "$0")/git.log"',
                f'exec "{real_git}" "$@"',
                "",
            ]
        ),
        encoding="utf-8",
    )
    wrapper.chmod(0o755)
    return wrapper


def test_without_pr_makes_no_gh_call_and_no_fetch(
    repo: Path, tmp_path: Path
) -> None:
    _git(repo, "checkout", "-q", "-b", "feature")
    _write(repo, "anvil/lib/critics.py", "# changed\n")
    _write(repo, "VERSION", "0.11.1\n")
    _commit(repo, "feat: change the surface and bump")
    _git(repo, "checkout", "-q", "main")

    wrapper = _git_logging_wrapper(tmp_path)
    env = {
        "PATH": f"{wrapper.parent}{os.pathsep}{STUB_PATH}",
        "HOME": str(repo),
        "GH_BIN": str(_gh_stub(tmp_path, None)),
    }
    result = subprocess.run(
        [
            "bash",
            str(SCRIPT),
            "--base",
            "main",
            "--head",
            "feature",
            "--tip",
            "main",
        ],
        cwd=repo,
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "VERSION was bumped" in result.stdout
    git_calls = (tmp_path / "gitbin" / "git.log").read_text(encoding="utf-8")
    assert not any(
        line.split(" ")[0] in {"fetch", "pull"} for line in git_calls.splitlines()
    ), f"--base/--head/--tip must not fetch:\n{git_calls}"
    assert _stub_calls(tmp_path) == "", "--base/--head/--tip must not call gh"


def test_help_documents_pr_mode_without_leaking_code() -> None:
    result = subprocess.run(
        ["bash", str(SCRIPT), "--help"], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr
    for needle in ("--pr <number>", "--repo <owner/repo>", "--remote <name>", "GH_BIN"):
        assert needle in result.stdout, f"--help must document {needle!r}"
    assert "set -euo pipefail" not in result.stdout, "--help must not leak code"
    assert "Exit codes" in result.stdout and "0 -" in result.stdout, (
        "--help must neither truncate nor leak code"
    )


def test_champion_pre_merge_check_is_documented_in_claude_md() -> None:
    text = (REPO_ROOT / "CLAUDE.md").read_text(encoding="utf-8")
    section = text.split("### Installed-surface VERSION discipline", 1)[1]
    section = section.split("\n### ", 1)[0]
    assert "check-surface-version-bump.sh --pr <" in section, (
        "Champion's pre-merge invocation must be documented in the VERSION section"
    )
    assert "#1540" in section and "2026-12-02" in section, (
        "the section must record the operator ruling that kept the in-PR model"
    )
    assert "loom:changes-requested" in section, (
        "exit 1 must route the PR to Doctor via loom:changes-requested"
    )
    assert "champion-pr-merge.md" in section and "resync-installed.sh" in section, (
        "the section must say why the check lives here, not in the vendored command"
    )


def test_scripts_readme_lists_pr_mode() -> None:
    readme = (REPO_ROOT / "scripts" / "README.md").read_text(encoding="utf-8")
    row = next(
        line
        for line in readme.splitlines()
        if line.startswith("| `check-surface-version-bump.sh`")
    )
    assert "--tip" in row and "--pr <number>" in row
