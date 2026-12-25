"""Tests for ``scripts/check-surface-version-bump.sh`` (issues #1152, #1708).

``VERSION`` is the only mechanical signal a consumer has that its installed
``.anvil/`` copies are stale: ``scripts/install-anvil.sh`` reads it at install
time and records it in ``.anvil/install-metadata.json``, and every downstream
"am I current?" check diffs against that. So every change to the installed
surface must move it (#1152).

A PR used to make that move itself, and the gate enforced it. ``VERSION`` is
one monotonic number, though, so two open PRs that both bumped chose the same
value, and whichever merged second was rebased, re-bumped and re-reviewed —
PR #1685 lost five Doctor → Judge cycles that way (#1708). The bump now
happens on ``main`` after the merge (``scripts/post-merge-release.sh``), and
the gate's question is inverted:

- 0 = the PR's own diff leaves every version value alone
- 1 = the PR's own diff changes a version value
- 2 = bad usage / unresolvable refs

On a pass it reports what the writer will do: nothing (no surface change), a
bump, or no bump because the ``<!-- loom:no-surface-change -->`` marker is
present. ``--classify`` prints that as one word (``none`` / ``bump`` /
``exempt``) for the writer, which calls it per merged commit.

The verdict depends on the PR's own diff alone, so a sibling landing first can
no longer fail it. ``--pr <number>`` (#1540) stays as Champion's pre-merge
check: it catches a PR opened under the old convention that still carries a
hand-written bump behind a green check.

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
    classify: bool = False,
):
    env = {"PATH": "/usr/bin:/bin:/usr/local/bin", "HOME": str(repo)}
    if pr_body is not None:
        env["PR_BODY"] = pr_body
    cmd = ["bash", str(SCRIPT), "--base", base, "--head", head]
    if tip is not None:
        cmd += ["--tip", tip]
    if classify:
        cmd.append("--classify")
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


SURFACE_PATHS = [
    "anvil/skills/memo/SKILL.md",
    "anvil/lib/critics.py",
    "anvil/roles/reviewer.md",
    "anvil/agents/anvil-memo-draft.md",
    "anvil/templates/themes/starter/theme.css",
    "scripts/install-anvil.sh",
    "scripts/resync-installed.sh",
]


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


def test_changelog_fragment_only_change_passes(repo: Path) -> None:
    """A fragment is not installed into a consumer — not part of the surface."""
    _git(repo, "checkout", "-q", "-b", "feature")
    _write(repo, "changelog.d/1702-a-fix.fixed.md", "- **A fix (#1702).**\n")
    _commit(repo, "fix: a non-surface fix")

    result = _run(repo)
    assert result.returncode == 0, result.stderr
    assert "no installed-surface changes" in result.stdout


# --- (b) surface change: the PR passes, the writer bumps ----------------------


@pytest.mark.parametrize("relpath", SURFACE_PATHS)
def test_surface_change_without_a_bump_passes(repo: Path, relpath: str) -> None:
    """The #1708 inversion: a surface PR that leaves VERSION alone is correct."""
    _git(repo, "checkout", "-q", "-b", "feature")
    _write(repo, relpath, "# changed\n")
    _commit(repo, "feat: change the installed surface")

    result = _run(repo)
    assert result.returncode == 0, result.stderr
    assert "installed surface changed" in result.stdout
    assert "post-merge writer bumps VERSION" in result.stdout
    assert MARKER in result.stdout, "the pass must still say how to opt out of a bump"


def test_deleted_surface_file_is_a_surface_change(repo: Path) -> None:
    """Removing an installed file is a consumer-visible change too."""
    _git(repo, "checkout", "-q", "-b", "feature")
    (repo / "anvil/skills/memo/SKILL.md").unlink()
    _commit(repo, "feat: drop the memo skill body")

    assert _run(repo, classify=True).stdout.strip() == "bump"


# --- (c) the marker: surface change, no bump ----------------------------------


def test_marker_in_pr_body_is_reported(repo: Path) -> None:
    _git(repo, "checkout", "-q", "-b", "feature")
    _write(repo, "anvil/skills/memo/SKILL.md", "# memo (typo fix)\n")
    _commit(repo, "docs: fix a typo in the memo skill")

    result = _run(repo, pr_body=f"## Summary\n\nTypo only.\n\n{MARKER}\n")
    assert result.returncode == 0, result.stderr
    assert "marker found in the PR body" in result.stdout
    assert "will not bump VERSION" in result.stdout


def test_marker_in_commit_message_is_reported(repo: Path) -> None:
    _git(repo, "checkout", "-q", "-b", "feature")
    _write(repo, "anvil/skills/memo/SKILL.md", "# memo (typo fix)\n")
    _commit(repo, f"docs: fix a typo in the memo skill\n\n{MARKER}\n")

    result = _run(repo)
    assert result.returncode == 0, result.stderr
    assert "marker found in a commit message" in result.stdout


def test_marker_in_newest_commit_of_a_large_log_is_found(
    repo: Path, tmp_path: Path
) -> None:
    """A marker that IS in the range must not read as absent (#1577).

    The check used to be ``git log … | grep -qF "$MARKER"`` under
    ``set -o pipefail``. ``git log`` prints newest first and ``grep -q``
    exits at the first match, so with the marker in the newest commit and
    512 KiB — eight Linux pipe buffers — of older commit messages still to
    write, ``git log`` is blocked on a full pipe when ``grep`` goes away,
    dies of SIGPIPE (141), and ``pipefail`` fails the very pipeline that
    found the marker: the writer would then bump for a change that was
    explicitly exempted.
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
    assert _run(repo, classify=True).stdout.strip() == "exempt"


def test_unrelated_pr_body_is_not_the_marker(repo: Path) -> None:
    """A body without the exact marker string does not opt out of the bump."""
    _git(repo, "checkout", "-q", "-b", "feature")
    _write(repo, "anvil/lib/critics.py", "# critics, revised\n")
    _commit(repo, "feat: revise critics")

    body = "## Summary\n\nNo surface change, honest.\n"
    assert _run(repo, pr_body=body, classify=True).stdout.strip() == "bump"


# --- (d) the PR must not write the version ------------------------------------


def test_version_bump_in_a_surface_pr_fails(repo: Path) -> None:
    """What every surface PR did before #1708 is now the defect."""
    _git(repo, "checkout", "-q", "-b", "feature")
    _write(repo, "anvil/lib/critics.py", "# changed\n")
    _write(repo, "VERSION", "0.11.1\n")
    _commit(repo, "feat: change the surface and bump")

    result = _run(repo)
    assert result.returncode == 1, result.stdout
    assert "changes Anvil's version" in result.stderr
    assert "VERSION: 0.11.0 -> 0.11.1" in result.stderr
    assert "./scripts/version.sh set 0.11.0" in result.stderr, (
        "the failure must print the command that converts the branch"
    )
    assert "post-merge-release" in result.stderr


def test_version_bump_without_a_surface_change_fails(repo: Path) -> None:
    _git(repo, "checkout", "-q", "-b", "feature")
    _write(repo, "VERSION", "0.11.1\n")
    _commit(repo, "chore: bump")

    result = _run(repo)
    assert result.returncode == 1, result.stdout
    assert "VERSION: 0.11.0 -> 0.11.1" in result.stderr


def test_marker_does_not_excuse_a_version_bump(repo: Path) -> None:
    """The marker opts out of a bump; it is not a licence to write one."""
    _git(repo, "checkout", "-q", "-b", "feature")
    _write(repo, "anvil/lib/critics.py", "# changed\n")
    _write(repo, "VERSION", "0.11.1\n")
    _commit(repo, f"feat: change the surface and bump\n\n{MARKER}\n")

    assert _run(repo, pr_body=MARKER).returncode == 1


VERSION_LINES = {
    "CLAUDE.md": "# Anvil\n\n**Anvil Version**: {v}\n**Status**: fine\n",
    "pyproject.toml": '[project]\nname = "anvil"\nversion = "{v}"\n',
    "README.md": "# Anvil\n\n**Status:** v{v} — canary-hardened\n",
}


@pytest.mark.parametrize("relpath", sorted(VERSION_LINES))
def test_every_version_bearing_file_is_guarded(repo: Path, relpath: str) -> None:
    """A hand-edited version line outside VERSION is the same collision."""
    for name, template in VERSION_LINES.items():
        _write(repo, name, template.format(v="0.11.0"))
    _commit(repo, "chore: add the other version-bearing files")
    _git(repo, "checkout", "-q", "-b", "feature")
    _write(repo, relpath, VERSION_LINES[relpath].format(v="0.11.1"))
    _commit(repo, "chore: hand-edit one version line")

    result = _run(repo)
    assert result.returncode == 1, result.stdout
    assert f"{relpath}: 0.11.0 -> 0.11.1" in result.stderr


def test_guarded_files_match_version_sh() -> None:
    """The gate's file list is a literal copy of ``version.sh list``; pin them equal."""
    listed = subprocess.run(
        ["bash", str(REPO_ROOT / "scripts" / "version.sh"), "list"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    script = SCRIPT.read_text(encoding="utf-8")
    declared = script.split("VERSION_FILES=(", 1)[1].split(")", 1)[0]
    assert [token.strip('"') for token in declared.split()] == listed


def test_unrelated_edit_to_a_version_bearing_file_passes(repo: Path) -> None:
    """Values are compared, not files: README and CLAUDE.md change all the time."""
    for name, template in VERSION_LINES.items():
        _write(repo, name, template.format(v="0.11.0"))
    _commit(repo, "chore: add the other version-bearing files")
    _git(repo, "checkout", "-q", "-b", "feature")
    _write(repo, "README.md", VERSION_LINES["README.md"].format(v="0.11.0") + "\nMore.\n")
    _write(repo, "CLAUDE.md", VERSION_LINES["CLAUDE.md"].format(v="0.11.0") + "\nMore.\n")
    _commit(repo, "docs: update the guides")

    result = _run(repo)
    assert result.returncode == 0, result.stderr


def test_adding_a_version_bearing_file_is_not_a_bump(repo: Path) -> None:
    """One side has no value to compare; that is not a changed value."""
    _git(repo, "checkout", "-q", "-b", "feature")
    _write(repo, "pyproject.toml", VERSION_LINES["pyproject.toml"].format(v="0.11.0"))
    _commit(repo, "chore: add pyproject.toml")

    result = _run(repo)
    assert result.returncode == 0, result.stderr


# --- (e) a sibling landing first cannot fail the PR (#1708) -------------------


def _writer_bumps_main(repo: Path, version: str) -> None:
    """A sibling PR merged and the post-merge writer bumped VERSION on main."""
    _write(repo, "anvil/skills/memo/SKILL.md", f"# memo {version}\n")
    _commit(repo, "feat: sibling changes the surface")
    _write(repo, "VERSION", f"{version}\n")
    _commit(repo, f"chore(release): bump Anvil to {version}")


@pytest.mark.parametrize("tip", [None, "main"])
def test_surface_pr_passes_after_a_sibling_lands(repo: Path, tip: str | None) -> None:
    """The regression this issue is about.

    Under the in-PR bump the second of two concurrent surface PRs failed
    here every time: it had chosen the number the first one landed.
    """
    _git(repo, "branch", "feature")
    _writer_bumps_main(repo, "0.11.1")
    _git(repo, "checkout", "-q", "feature")
    _write(repo, "anvil/lib/critics.py", "# changed on feature\n")
    _commit(repo, "fix: change critics")

    result = _run(repo, tip=tip)
    assert result.returncode == 0, result.stderr
    assert "installed surface changed (1 file(s))" in result.stdout, (
        "the sibling's surface change is not this PR's"
    )


def test_docs_pr_passes_after_a_sibling_lands(repo: Path) -> None:
    _git(repo, "branch", "feature")
    _writer_bumps_main(repo, "0.11.1")
    _git(repo, "checkout", "-q", "feature")
    _write(repo, "WORK_LOG.md", "# revised work log\n")
    _commit(repo, "docs: update work log")

    result = _run(repo)
    assert result.returncode == 0, result.stderr
    assert "no installed-surface changes" in result.stdout


def test_pr_that_merged_the_bumped_base_passes(repo: Path) -> None:
    """Updating a branch brings main's new VERSION in; that is not the PR's edit."""
    _git(repo, "checkout", "-q", "-b", "feature")
    _write(repo, "anvil/lib/critics.py", "# changed on feature\n")
    _commit(repo, "fix: change critics")
    _git(repo, "checkout", "-q", "main")
    _writer_bumps_main(repo, "0.11.1")
    _git(repo, "checkout", "-q", "feature")
    _git(repo, "merge", "-q", "--no-ff", "-m", "Merge main into feature", "main")

    result = _run(repo)
    assert result.returncode == 0, result.stderr
    assert (repo / "VERSION").read_text(encoding="utf-8").strip() == "0.11.1"


def test_stale_in_pr_bump_fails_after_a_sibling_lands(repo: Path) -> None:
    """A PR still carrying its own bump is told what to restore, whatever main holds."""
    _git(repo, "checkout", "-q", "-b", "feature")
    _write(repo, "anvil/lib/critics.py", "# changed\n")
    _write(repo, "VERSION", "0.11.1\n")
    _commit(repo, "feat: change the surface and bump")
    _git(repo, "checkout", "-q", "main")
    _writer_bumps_main(repo, "0.11.1")

    result = _run(repo, head="feature")
    assert result.returncode == 1, result.stdout
    assert "./scripts/version.sh set 0.11.0" in result.stderr


def test_unrelated_histories_use_direct_diff(repo: Path) -> None:
    _git(repo, "checkout", "-q", "--orphan", "feature")
    _write(repo, "anvil/lib/critics.py", "# changed in independent history\n")
    _commit(repo, "independent root with the same VERSION")

    result = _run(repo)
    assert result.returncode == 0, result.stderr
    assert "installed surface changed" in result.stdout


# --- (f) --classify: the writer's per-commit question -------------------------


def test_classify_prints_one_word_per_case(repo: Path) -> None:
    _git(repo, "checkout", "-q", "-b", "docs-only")
    _write(repo, "docs/README.md", "# docs, revised\n")
    _commit(repo, "docs: revise notes")
    none = _run(repo, classify=True)

    _git(repo, "checkout", "-q", "-b", "surface", "main")
    _write(repo, "anvil/lib/critics.py", "# changed\n")
    _commit(repo, "feat: change critics")
    bump = _run(repo, classify=True)
    exempt = _run(repo, classify=True, pr_body=MARKER)

    for result, word in ((none, "none"), (bump, "bump"), (exempt, "exempt")):
        assert result.returncode == 0, result.stderr
        assert result.stdout == f"{word}\n", "the writer parses this output"


def test_classify_does_not_judge_a_version_edit(repo: Path) -> None:
    """A merge that carried its own bump is history, not something to refuse."""
    _git(repo, "checkout", "-q", "-b", "feature")
    _write(repo, "anvil/lib/critics.py", "# changed\n")
    _write(repo, "VERSION", "0.11.1\n")
    _commit(repo, "feat: change the surface and bump")

    result = _run(repo, classify=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout == "bump\n"


def test_classify_reads_a_merge_commit_against_its_first_parent(repo: Path) -> None:
    """How the writer asks: ``--base <merge>^ --head <merge>``."""
    _git(repo, "checkout", "-q", "-b", "feature")
    _write(repo, "anvil/skills/memo/SKILL.md", "# memo (typo fix)\n")
    _commit(repo, f"docs: fix a typo\n\n{MARKER}\n")
    _git(repo, "checkout", "-q", "main")
    _write(repo, "docs/README.md", "# docs, revised on main\n")
    _commit(repo, "docs: unrelated")
    _git(repo, "merge", "-q", "--no-ff", "-m", "Merge pull request #9", "feature")

    result = _run(repo, base="HEAD^", head="HEAD", classify=True)
    assert result.stdout == "exempt\n", (
        "the marker in a PR commit must be visible from the merge commit"
    )


# --- (g) --tip is accepted and ignored ----------------------------------------


@pytest.mark.parametrize("tip", ["main", "origin/", "deadbeefdeadbeefdeadbeefdeadbeefdeadbeef"])
def test_tip_is_ignored(repo: Path, tip: str) -> None:
    """Old guidance still passes ``--tip``; it must not become a usage error."""
    _git(repo, "checkout", "-q", "-b", "feature")
    _write(repo, "anvil/lib/critics.py", "# changed\n")
    _commit(repo, "feat: change the surface")

    result = _run(repo, tip=tip)
    assert result.returncode == 0, result.stderr
    assert "--tip is ignored" in result.stderr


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


def test_workflow_no_longer_compares_against_the_base_tip() -> None:
    """A PR carries no VERSION, so there is no tip to compare it with (#1708)."""
    text = (REPO_ROOT / ".github" / "workflows" / "version-bump-gate.yml").read_text(
        encoding="utf-8"
    )
    assert "--tip" not in text
    assert "GATE_TIP_REF" not in text


def test_workflow_checks_changelog_fragments() -> None:
    """The other shared edit point is gated in the same workflow."""
    text = (REPO_ROOT / ".github" / "workflows" / "version-bump-gate.yml").read_text(
        encoding="utf-8"
    )
    assert "scripts/changelog-fragments.py check" in text


def test_marker_convention_is_documented_in_claude_md() -> None:
    text = (REPO_ROOT / "CLAUDE.md").read_text(encoding="utf-8")
    assert MARKER in text, (
        "the no-surface-change marker must be documented in CLAUDE.md"
    )
    assert "check-surface-version-bump.sh" in text


def test_post_merge_bump_is_documented_in_claude_md() -> None:
    text = (REPO_ROOT / "CLAUDE.md").read_text(encoding="utf-8")
    section = text.split("### Installed-surface VERSION discipline", 1)[1]
    section = section.split("\n### ", 1)[0]
    assert "post-merge-release" in section
    assert "#1708" in section
    assert "./scripts/version.sh bump patch" not in section, (
        "the section must no longer tell a Builder to bump in the PR"
    )


# --- (h) --pr: Champion's pre-merge check (#1540) -----------------------------
#
# A sibling merge can no longer invalidate a PR, so this is no longer a race
# detector. It stays because a PR opened under the old convention can still
# carry a hand-written bump behind a green check that predates the inverted
# gate. ``--pr <number>`` evaluates one PR as it is NOW: one uncached REST call
# for ``base.ref`` / ``head.sha`` / ``body``, a fresh fetch of the base branch
# and of ``refs/pull/<N>/head``, then the same check with ``--base`` =
# merge-base and ``PR_BODY`` = the live PR body.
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


def test_pr_surface_change_passes(tmp_path: Path) -> None:
    remote = _build_pr_remote(tmp_path, {"anvil/lib/critics.py": "# changed\n"})

    result = _run_pr(tmp_path, remote, pr_meta=_pr_meta(remote.pr_head))
    assert result.returncode == 0, result.stderr
    assert "post-merge writer bumps VERSION" in result.stdout
    assert f"api repos/{PR_REPO}/pulls/{PR_NUMBER}" in _stub_calls(tmp_path)


@pytest.mark.parametrize("subdir", [".", "anvil/lib"])
@pytest.mark.parametrize(
    "shadow_ref", ["refs/heads/main", f"refs/pull/{PR_NUMBER}/head"]
)
def test_pr_passes_after_a_sibling_and_the_writer_land(
    tmp_path: Path, subdir: str, shadow_ref: str
) -> None:
    """The PR #1532 / #1685 shape, which used to exit 1 here.

    A green check, then a sibling lands and the writer bumps ``main``.
    Nothing about this PR changed, so nothing about its verdict may. A local
    branch named origin/main must not shadow the remote-tracking ref either.
    """
    remote = _build_pr_remote(tmp_path, {"anvil/lib/critics.py": "# changed\n"})
    _git(remote.clone, "fetch", "origin", f"{shadow_ref}:refs/heads/origin/main")
    remote.advance_main(
        {"anvil/skills/memo/SKILL.md": "# memo 0.11.1\n", "VERSION": "0.11.1\n"},
        "chore(release): bump Anvil to 0.11.1",
    )
    assert remote.clone_version_at("refs/remotes/origin/main") == "0.11.0"

    result = _run_pr(
        tmp_path, remote, pr_meta=_pr_meta(remote.pr_head), cwd=remote.clone / subdir
    )
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert "installed surface changed (1 file(s))" in result.stdout
    assert remote.clone_version_at("refs/remotes/origin/main") == "0.11.1", (
        "--pr must refresh the base branch's remote-tracking ref"
    )


def test_pr_carrying_its_own_bump_fails(tmp_path: Path) -> None:
    """The case --pr is kept for: an old-convention PR behind a stale green check."""
    remote = _build_pr_remote(
        tmp_path, {"anvil/lib/critics.py": "# changed\n", "VERSION": "0.11.1\n"}
    )

    result = _run_pr(tmp_path, remote, pr_meta=_pr_meta(remote.pr_head))
    assert result.returncode == 1, result.stdout
    assert "VERSION: 0.11.0 -> 0.11.1" in result.stderr
    assert "./scripts/version.sh set 0.11.0" in result.stderr


def test_pr_marker_in_live_body_is_reported(tmp_path: Path) -> None:
    remote = _build_pr_remote(
        tmp_path, {"anvil/skills/memo/SKILL.md": "# memo (typo fix)\n"}
    )

    result = _run_pr(tmp_path, remote, pr_meta=_pr_meta(remote.pr_head, MARKER))
    assert result.returncode == 0, result.stderr
    assert "marker found in the PR body" in result.stdout


def test_pr_live_body_overrides_a_stale_pr_body_env(tmp_path: Path) -> None:
    """Only the live body speaks for the PR: a marker in the ambient PR_BODY
    that the PR itself no longer carries does not opt out of the bump."""
    remote = _build_pr_remote(
        tmp_path, {"anvil/skills/memo/SKILL.md": "# memo, revised\n"}
    )

    result = _run_pr(
        tmp_path,
        remote,
        pr_meta=_pr_meta(remote.pr_head, "no marker here"),
        env_extra={"PR_BODY": MARKER},
    )
    assert result.returncode == 0, result.stderr
    assert "post-merge writer bumps VERSION" in result.stdout
    assert "marker found" not in result.stdout


def test_pr_non_surface_pr_passes(tmp_path: Path) -> None:
    remote = _build_pr_remote(tmp_path, {"docs/README.md": "# docs, revised\n"})
    remote.advance_main(
        {"anvil/skills/memo/SKILL.md": "# memo 0.11.1\n", "VERSION": "0.11.1\n"},
        "chore(release): bump Anvil to 0.11.1",
    )

    result = _run_pr(tmp_path, remote, pr_meta=_pr_meta(remote.pr_head))
    assert result.returncode == 0, result.stderr
    assert "no installed-surface changes" in result.stdout


def test_pr_marker_in_commit_message_is_reported(tmp_path: Path) -> None:
    remote = _build_pr_remote(
        tmp_path,
        {"anvil/skills/memo/SKILL.md": "# memo (typo fix)\n"},
        pr_message=f"docs: fix a typo in the memo skill\n\n{MARKER}\n",
    )

    result = _run_pr(tmp_path, remote, pr_meta=_pr_meta(remote.pr_head))
    assert result.returncode == 0, result.stderr
    assert "marker found in a commit message" in result.stdout


# --- (i) --pr fail-closed: exit 2 is "could not evaluate", never a verdict ----


def test_pr_head_moved_mid_check_is_fail_closed(tmp_path: Path) -> None:
    """The API's head.sha is stale by the time the fetch runs: do not guess."""
    remote = _build_pr_remote(tmp_path, {"anvil/lib/critics.py": "# changed\n"})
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
    assert "OK" not in result.stdout


def test_pr_base_fetch_failure_is_fail_closed(tmp_path: Path) -> None:
    remote = _build_pr_remote(tmp_path, {"anvil/lib/critics.py": "# changed\n"})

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
    remote = _build_pr_remote(tmp_path, {"anvil/lib/critics.py": "# changed\n"})

    result = _run_pr(
        tmp_path, remote, pr_meta=_pr_meta(remote.pr_head), pr_number=PR_NUMBER + 1
    )
    assert result.returncode == 2
    assert "fetch" in result.stderr
    assert f"refs/pull/{PR_NUMBER + 1}/head" in result.stderr


def test_pr_api_failure_is_fail_closed(tmp_path: Path) -> None:
    remote = _build_pr_remote(tmp_path, {"anvil/lib/critics.py": "# changed\n"})

    result = _run_pr(tmp_path, remote, pr_meta=None)
    assert result.returncode == 2
    assert "could not fetch PR" in result.stderr
    assert f"{PR_REPO}#{PR_NUMBER}" in result.stderr


def test_pr_missing_gh_is_fail_closed(tmp_path: Path) -> None:
    remote = _build_pr_remote(tmp_path, {"anvil/lib/critics.py": "# changed\n"})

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
    remote = _build_pr_remote(tmp_path, {"anvil/lib/critics.py": "# changed\n"})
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
    remote = _build_pr_remote(tmp_path, {"anvil/lib/critics.py": "# changed\n"})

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
    remote = _build_pr_remote(tmp_path, {"anvil/lib/critics.py": "# changed\n"})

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
    remote = _build_pr_remote(tmp_path, {"anvil/lib/critics.py": "# changed\n"})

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
    remote = _build_pr_remote(tmp_path, {"anvil/lib/critics.py": "# changed\n"})

    result = _run_pr(
        tmp_path,
        remote,
        pr_meta=_pr_meta(remote.pr_head),
        env_extra={"LOOM_REPO": "someone/elsewhere"},
    )
    assert result.returncode == 0, result.stderr
    assert f"api repos/{PR_REPO}/pulls/{PR_NUMBER}" in _stub_calls(tmp_path)


# --- (j) --pr leaves the --base/--head contract untouched ---------------------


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
    _commit(repo, "feat: change the surface")
    _git(repo, "checkout", "-q", "main")

    wrapper = _git_logging_wrapper(tmp_path)
    env = {
        "PATH": f"{wrapper.parent}{os.pathsep}{STUB_PATH}",
        "HOME": str(repo),
        "GH_BIN": str(_gh_stub(tmp_path, None)),
    }
    result = subprocess.run(
        ["bash", str(SCRIPT), "--base", "main", "--head", "feature"],
        cwd=repo,
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "post-merge writer bumps VERSION" in result.stdout
    git_calls = (tmp_path / "gitbin" / "git.log").read_text(encoding="utf-8")
    assert not any(
        line.split(" ")[0] in {"fetch", "pull"} for line in git_calls.splitlines()
    ), f"--base/--head must not fetch:\n{git_calls}"
    assert _stub_calls(tmp_path) == "", "--base/--head must not call gh"


def test_help_documents_every_mode_without_leaking_code() -> None:
    result = subprocess.run(
        ["bash", str(SCRIPT), "--help"], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr
    for needle in (
        "--pr <number>",
        "--repo <owner/repo>",
        "--remote <name>",
        "GH_BIN",
        "--classify",
    ):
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
    assert "#1540" in section, "the section must say where the check came from"
    assert "loom:changes-requested" in section, (
        "exit 1 must route the PR to Doctor via loom:changes-requested"
    )
    assert "champion-pr-merge.md" in section and "resync-installed.sh" in section, (
        "the section must say why the check lives here, not in the vendored command"
    )


def test_scripts_readme_lists_the_modes() -> None:
    readme = (REPO_ROOT / "scripts" / "README.md").read_text(encoding="utf-8")
    row = next(
        line
        for line in readme.splitlines()
        if line.startswith("| `check-surface-version-bump.sh`")
    )
    assert "--classify" in row and "--pr <number>" in row
