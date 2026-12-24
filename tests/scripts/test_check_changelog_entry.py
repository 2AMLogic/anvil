"""Tests for ``scripts/check-changelog-entry.sh`` (issue #1037).

At the v0.11.0 cut, ``/repo:release``'s merged-work coverage check found the
``[Unreleased]`` section covered ~28 items while the cycle had merged ~50 more
``feat``/``fix``/``security`` PRs with no entry — including two whole new
skills. The convention existed; nothing in the Builder → Judge cycle ever
checked it, so the gap only surfaced at release time as hand reconstruction.

``check-changelog-entry.sh`` is the cheap deterministic pre-flight that closes
that gap, following the exit-code convention of
``.loom/scripts/require-complexity-marker.sh``:

- 0 = has an entry, or a valid exemption
- 1 = missing entry (or a contradicted ``CHANGELOG: yes`` claim)
- 2 = could not evaluate

Since #1708 "an entry" means the PR's own fragment file,
``changelog.d/<slug>.<category>.md``. An edit to ``CHANGELOG.md`` no longer
counts: every PR inserted at the same line there, so any two open PRs
conflicted, and the post-merge writer now collates the fragments instead.

Most tests drive the script's offline mode (``--title`` / ``--body-file`` /
``--files-file``) and the live-mode test uses a local files API fixture. Distinct file
basename per the #58 cross-skill collision convention.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "check-changelog-entry.sh"


def _run(
    tmp_path: Path, title: str, body: str = "", files: str = "", commits: str | None = None
) -> subprocess.CompletedProcess:
    body_file = tmp_path / "body.md"
    files_file = tmp_path / "files.txt"
    body_file.write_text(body, encoding="utf-8")
    files_file.write_text(files, encoding="utf-8")
    command = [
        "bash",
        str(SCRIPT),
        "--title",
        title,
        "--body-file",
        str(body_file),
        "--files-file",
        str(files_file),
    ]
    if commits is not None:
        commits_file = tmp_path / "commits.txt"
        commits_file.write_text(commits, encoding="utf-8")
        command += ["--commits-file", str(commits_file)]
    return subprocess.run(command, capture_output=True, text=True)


def test_script_exists_and_is_executable() -> None:
    assert SCRIPT.is_file(), f"missing {SCRIPT}"
    assert SCRIPT.stat().st_mode & 0o111, "check-changelog-entry.sh must be executable"


# --- exempt types -------------------------------------------------------------


@pytest.mark.parametrize(
    "title",
    [
        "docs: repo-wide hygiene pass",
        "chore(tooling): update loom 0.18.27 to 0.18.45",
        "test(lib): cover the convergence tie-break",
        "refactor(skills): fold duplicate render helpers into lib",
        "ci: pin the runner image",
    ],
)
def test_non_worthy_types_are_exempt(tmp_path: Path, title: str) -> None:
    """docs/chore/test/refactor/ci PRs need no entry, even with an empty diff."""
    result = _run(tmp_path, title, files="README.md\n")
    assert result.returncode == 0, result.stderr
    assert "EXEMPT" in result.stdout


@pytest.mark.parametrize(
    "title",
    [
        "Update the thing",
        # The live example: PR #1033 merged with a scope-first, type-less title.
        "corpus-provenance: flag claims whose scope exceeds their cited row",
    ],
)
def test_non_conventional_title_is_could_not_classify(tmp_path: Path, title: str) -> None:
    """A type-less title exits 2, not 0.

    Declining to guess is not the same as passing: reporting "exempt" for a
    title with no declared type is exactly how a real feature slips through.
    The conventional-commit title format is separately required by
    ``builder-pr.md`` § "PR Titles"; this check just refuses to launder a
    violation of it into a clean pass.
    """
    result = _run(tmp_path, title, files="anvil/lib/critics.py\n")
    assert result.returncode == 2, result.stdout
    assert "COULD NOT CLASSIFY" in result.stderr


# --- changelog-worthy types ---------------------------------------------------


@pytest.mark.parametrize(
    "title",
    [
        "feat: add the anvil:ip-search skill",
        "fix: version.sh --tag creates annotated tags",
        "security: stop leaking the API key into logs",
        "feat(skills): add the anvil:diff viewer",
        "fix(lib)!: change the review-schema contract",
    ],
)
def test_worthy_types_pass_when_a_fragment_is_added(tmp_path: Path, title: str) -> None:
    result = _run(
        tmp_path, title, files="A\tchangelog.d/1037-entry.fixed.md\nanvil/lib/critics.py\n"
    )
    assert result.returncode == 0, result.stderr
    assert "OK" in result.stdout
    assert "changelog.d/1037-entry.fixed.md" in result.stdout, (
        "the Judge reads the entry at the path this prints"
    )


@pytest.mark.parametrize(
    "title",
    [
        "feat: add the anvil:ip-search skill",
        "fix: version.sh --tag creates annotated tags",
        "security: stop leaking the API key into logs",
        "feat(skills)!: rewrite the deck rubric",
    ],
)
def test_worthy_types_fail_with_no_entry_and_no_claim(tmp_path: Path, title: str) -> None:
    """The regression this issue is about: a silent skip must exit 1."""
    result = _run(tmp_path, title, files="anvil/skills/paper/SKILL.md\n")
    assert result.returncode == 1, result.stdout
    assert "MISSING" in result.stderr


def test_fragment_first_in_a_large_diff_still_counts(tmp_path: Path) -> None:
    """A fragment that IS in the diff must not read as absent (#1577).

    The check used to be ``printf '%s\\n' "$FILES" | grep -qE …`` under
    ``set -o pipefail``. With thousands of changed files after the first
    match, ``grep -q`` exits before ``printf`` has written them all, the
    builtin dies of SIGPIPE (141), and ``pipefail`` fails the pipeline — a
    PR that carries an entry then trips the false-``yes`` contradiction.
    """
    files = "A\tchangelog.d/1577-a-thing.added.md\n" + "".join(
        f"pkg/module/file-{i:05d}.py\n" for i in range(20000)
    )
    result = _run(
        tmp_path,
        "feat: add a thing",
        body="CHANGELOG: yes — added changelog.d/1577-a-thing.added.md\n",
        files=files,
    )
    assert result.returncode == 0, f"{result.stdout}\n{result.stderr}"
    assert "OK" in result.stdout


def test_false_yes_claim_is_the_loud_failure(tmp_path: Path) -> None:
    """`CHANGELOG: yes` with no fragment in the diff is a contradiction.

    Same shape and severity tier as a false ``TDD: yes`` (``judge.md``
    § "Test-First (TDD) Claim Verification").
    """
    result = _run(
        tmp_path,
        "feat: add the anvil:diff viewer",
        body="## Summary\n\nAdds a viewer.\n\nCHANGELOG: yes\n",
        files="anvil/skills/diff/SKILL.md\n",
    )
    assert result.returncode == 1, result.stdout
    assert "claims 'CHANGELOG: yes'" in result.stderr


def test_explicit_no_claim_is_accepted(tmp_path: Path) -> None:
    """An honest `CHANGELOG: no — <reason>` is advisory, never blocking."""
    result = _run(
        tmp_path,
        "fix: correct a stale path in the worked example",
        body="CHANGELOG: no — example-only fix, no user-facing behavior change\n",
        files="anvil/skills/memo/examples/worked/memo.md\n",
    )
    assert result.returncode == 0, result.stderr
    assert "OK" in result.stdout


def test_yes_claim_corroborated_by_the_diff_passes(tmp_path: Path) -> None:
    result = _run(
        tmp_path,
        "feat: add the anvil:ip-search skill",
        body="CHANGELOG: yes — Added, changelog.d/957-ip-search.added.md\n",
        files="A\tchangelog.d/957-ip-search.added.md\nanvil/skills/ip-search/SKILL.md\n",
    )
    assert result.returncode == 0, result.stderr


# --- the entry is a fragment, not an edit to CHANGELOG.md (#1708) ------------


@pytest.mark.parametrize("status", ["D\t", "M\t", "T\t", "R100\told\t", ""])
def test_only_an_addition_proves_a_fragment_claim(tmp_path: Path, status: str) -> None:
    result = _run(
        tmp_path, "fix: something", body="CHANGELOG: yes",
        files=f"{status}changelog.d/other.fixed.md\n",
    )
    assert result.returncode == 1, result.stdout
    assert "claims 'CHANGELOG: yes'" in result.stderr


@pytest.mark.skipif(not shutil.which("jq"), reason="the gh fixture runs the actual jq filter")
@pytest.mark.parametrize("status,expected", [("added", 0), ("removed", 1), ("modified", 1), ("renamed", 1)])
def test_live_check_uses_the_files_api_status(tmp_path: Path, status: str, expected: int) -> None:
    entry = {"status": status, "filename": "changelog.d/entry.fixed.md"}
    if status == "renamed":
        entry["previous_filename"] = "changelog.d/old.fixed.md"
    (tmp_path / "files.json").write_text(json.dumps([entry]))
    gh = tmp_path / "gh"
    gh.write_text(
        """#!/usr/bin/env bash
set -eu
case "$1" in
  pr) printf '%s\\n' 'fix: something' '---anvil-changelog-check-sep---' 'CHANGELOG: yes' ;;
  api)
    [[ "$2" == --paginate && "$3" == 'repos/org/repo/pulls/7/files?per_page=100' && "$4" == --jq ]]
    jq -r "$5" files.json ;;
  *) exit 2 ;;
esac
"""
    )
    gh.chmod(0o755)
    result = subprocess.run(
        [str(SCRIPT), "7", "org/repo"], cwd=tmp_path, capture_output=True, text=True,
        env={**os.environ, "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}"},
    )
    assert result.returncode == expected, result.stdout + result.stderr


def test_changelog_md_edit_is_not_an_entry(tmp_path: Path) -> None:
    """The old convention, on a PR that has not been converted yet."""
    result = _run(
        tmp_path,
        "fix: give same-named inputs separate scratch threads",
        body="CHANGELOG: yes — Fixed entry under [Unreleased]\n",
        files="CHANGELOG.md\nanvil/skills/deslop/lib/ingest.py\n",
    )
    assert result.returncode == 1, result.stdout
    assert "changelog.d/" in result.stderr
    assert "CHANGELOG.md" in result.stderr, "the failure must say where the entry is now"


def test_changelog_md_edit_without_a_claim_is_not_an_entry(tmp_path: Path) -> None:
    result = _run(
        tmp_path,
        "fix: give same-named inputs separate scratch threads",
        files="CHANGELOG.md\nanvil/skills/deslop/lib/ingest.py\n",
    )
    assert result.returncode == 1, result.stdout
    assert "changelog.d/" in result.stderr


def test_fragment_alongside_a_changelog_md_edit_is_flagged(tmp_path: Path) -> None:
    """The entry exists, so this check passes; the leftover edit is called out."""
    result = _run(
        tmp_path,
        "fix: something",
        files="M\tCHANGELOG.md\nA\tchangelog.d/1708-something.fixed.md\n",
    )
    assert result.returncode == 0, result.stderr
    assert "CHANGELOG.md" in result.stdout
    assert "changelog-fragments.py check" in result.stdout


# --- a declared editorial edit to CHANGELOG.md is not a misplaced entry -------
#
# `scripts/changelog-fragments.py check` passes a CHANGELOG.md edit that carries
# the changelog-edit marker in the PR body or in a commit message. This script
# reads the same PR, so it has to give the same answer: reporting "its entry is
# an edit to CHANGELOG.md" for a typo fix in a released section sends the Judge
# to request a conversion that CI does not ask for.

EDIT_MARKER = "<!-- anvil:changelog-edit -->"
TYPO_TITLE = "fix: correct a typo in the 0.11.0 release notes"
NO_CLAIM = "CHANGELOG: no — editorial correction to notes that are already released\n"


@pytest.mark.parametrize("where", ["body", "commit"])
def test_declared_editorial_edit_with_an_explicit_no_passes(tmp_path: Path, where: str) -> None:
    """The marker counts in both places the CI check reads it."""
    body = NO_CLAIM + (f"\n{EDIT_MARKER}\n" if where == "body" else "")
    commits = f"fix the typo\n\n{EDIT_MARKER}\n" if where == "commit" else "fix the typo\n"
    result = _run(tmp_path, TYPO_TITLE, body=body, files="CHANGELOG.md\n", commits=commits)
    assert result.returncode == 0, f"{result.stdout}\n{result.stderr}"
    assert "OK" in result.stdout
    assert "MISSING" not in result.stderr


def test_undeclared_edit_with_an_explicit_no_still_fails(tmp_path: Path) -> None:
    """Without the marker CI is red on the edit, so this check stays red too."""
    result = _run(
        tmp_path, TYPO_TITLE, body=NO_CLAIM, files="CHANGELOG.md\n", commits="fix the typo\n"
    )
    assert result.returncode == 1, result.stdout
    assert "changelog.d/" in result.stderr
    assert EDIT_MARKER in result.stderr, "the failure must name the way to declare the edit"


def test_declared_editorial_edit_is_not_itself_an_entry(tmp_path: Path) -> None:
    """The marker excuses the edit. A changelog-worthy PR still owes a fragment or a `no`."""
    result = _run(
        tmp_path,
        "fix: give same-named inputs separate scratch threads",
        body=f"{EDIT_MARKER}\n",
        files="CHANGELOG.md\nanvil/skills/deslop/lib/ingest.py\n",
    )
    assert result.returncode == 1, result.stdout
    assert "no 'CHANGELOG:' line" in result.stderr
    assert "its entry is an edit to CHANGELOG.md" not in result.stderr


def test_declared_editorial_edit_does_not_corroborate_a_yes(tmp_path: Path) -> None:
    result = _run(
        tmp_path,
        TYPO_TITLE,
        body=f"CHANGELOG: yes — Fixed\n\n{EDIT_MARKER}\n",
        files="CHANGELOG.md\n",
    )
    assert result.returncode == 1, result.stdout
    assert "claims 'CHANGELOG: yes'" in result.stderr
    assert "The diff edits CHANGELOG.md instead" not in result.stderr


def test_fragment_alongside_a_declared_editorial_edit_is_not_flagged(tmp_path: Path) -> None:
    result = _run(
        tmp_path,
        "fix: something",
        body=f"{EDIT_MARKER}\n",
        files="M\tCHANGELOG.md\nA\tchangelog.d/1708-something.fixed.md\n",
    )
    assert result.returncode == 0, result.stderr
    assert "changelog.d/1708-something.fixed.md" in result.stdout
    assert "NOTE" not in result.stdout


def test_missing_commits_file_exits_2(tmp_path: Path) -> None:
    result = subprocess.run(
        ["bash", str(SCRIPT), "--title", "fix: x", "--commits-file", str(tmp_path / "nope.txt")],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 2, result.stdout


@pytest.mark.parametrize(
    "path",
    [
        "changelog.d/README.md",  # the directory's own documentation
        "changelog.d/1708-something.md",  # no category
        "changelog.d/1708-something.bugfix.md",  # not a Keep-a-Changelog category
        "docs/changelog.d/1708-something.fixed.md",  # not the repo-root directory
        "changelog.d/nested/1708-something.fixed.md",  # not directly in it
    ],
)
def test_only_a_well_named_root_fragment_counts(tmp_path: Path, path: str) -> None:
    result = _run(tmp_path, "feat: something", files=f"A\t{path}\n")
    assert result.returncode == 1, result.stdout


@pytest.mark.parametrize(
    "category", ["added", "changed", "deprecated", "removed", "fixed", "security"]
)
def test_every_category_counts(tmp_path: Path, category: str) -> None:
    result = _run(
        tmp_path, "feat: something", files=f"A\tchangelog.d/1708-something.{category}.md\n"
    )
    assert result.returncode == 0, result.stderr


# --- claim-line parsing -------------------------------------------------------


@pytest.mark.parametrize(
    "line",
    [
        "CHANGELOG: no — docs-only",
        "- CHANGELOG: no — docs-only",
        "**CHANGELOG:** no — docs-only",
        "  changelog: no — docs-only",
        "* **CHANGELOG**: no — docs-only",
    ],
)
def test_claim_line_shapes_are_tolerated(tmp_path: Path, line: str) -> None:
    """PR bodies write this line five different ways; all of them count."""
    result = _run(
        tmp_path,
        "fix: something small",
        body=f"## Test Plan\n\nTDD: no — trivial\n{line}\n",
        files="anvil/lib/render.py\n",
    )
    assert result.returncode == 0, f"{result.stdout}\n{result.stderr}"


def test_last_claim_wins_over_quoted_prose(tmp_path: Path) -> None:
    """A body that quotes the convention before stating its own claim.

    Mirrors the #4840 fix in ``require-complexity-marker.sh``: an issue/PR that
    *discusses* the marker must not have the example text parsed as its claim.
    """
    body = (
        "This PR adds the convention. Builders write `CHANGELOG: yes` when they\n"
        "added an entry.\n\n"
        "CHANGELOG: no — process/docs change, nothing user-facing to record\n"
    )
    result = _run(tmp_path, "fix: wire up the check", body=body, files="scripts/x.sh\n")
    assert result.returncode == 0, f"{result.stdout}\n{result.stderr}"


# --- could-not-evaluate -------------------------------------------------------


def test_missing_files_argument_exits_2(tmp_path: Path) -> None:
    result = subprocess.run(
        ["bash", str(SCRIPT), "--files-file", str(tmp_path / "nope.txt")],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 2, result.stdout


def test_no_arguments_exits_2(tmp_path: Path) -> None:
    result = subprocess.run(["bash", str(SCRIPT)], capture_output=True, text=True)
    assert result.returncode == 2, result.stdout


def test_help_exits_0(tmp_path: Path) -> None:
    result = subprocess.run(["bash", str(SCRIPT), "--help"], capture_output=True, text=True)
    assert result.returncode == 0


def test_similarly_named_file_does_not_count(tmp_path: Path) -> None:
    """`CHANGELOG.md.bak` / `CHANGELOG_TEMPLATE.md` must not satisfy the check."""
    result = _run(
        tmp_path,
        "feat: something",
        files="CHANGELOG.md.bak\nCHANGELOG_TEMPLATE.md\nchangelog.d/x.fixed.md.bak\n",
    )
    assert result.returncode == 1, result.stdout
