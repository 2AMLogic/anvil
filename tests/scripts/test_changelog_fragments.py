"""Tests for ``scripts/changelog-fragments.py`` (issue #1708).

Every changelog-worthy PR used to insert its entry at the same anchor in
``CHANGELOG.md`` — the top of ``### Fixed`` or ``### Added`` under
``[Unreleased]`` — so any two open PRs conflicted there, always. PR #1685
lost five Doctor → Judge cycles to that (and to the matching ``VERSION``
collision) with no code finding after the first.

A PR now adds its entry as its own file, ``changelog.d/<slug>.<category>.md``,
and never edits ``CHANGELOG.md``. Two files with different names cannot
conflict. ``scripts/post-merge-release.sh`` collates the pending fragments
into ``CHANGELOG.md`` on ``main`` after the merge.

Two subcommands carry that contract:

- ``check --base <ref> [--head <ref>]`` is the PR-time gate: the PR's own diff
  must leave ``CHANGELOG.md`` alone and every fragment it adds must be
  well-formed. Exit 0 / 1 / 2 (clean / violation / could not evaluate).
- ``collate`` moves every pending fragment under its ``[Unreleased]`` heading
  and deletes the file, in one step, so an entry lands exactly once.

Each test builds a throwaway tree, so nothing depends on this repository's
own changelog. Distinct file basename per the #58 cross-skill collision
convention.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "changelog-fragments.py"

EDIT_MARKER = "<!-- anvil:changelog-edit -->"

CHANGELOG = """# Changelog

## [Unreleased]

### Added

- **Existing added entry (#1).** Old text.

### Fixed

- **Existing fixed entry (#2).** Old text.

## [0.11.0] — 2026-08-13

### Fixed

- **Released fix (#3).** Shipped.
"""


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args], cwd=repo, capture_output=True, text=True, check=True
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


def _tool(
    root: Path, *args: str, pr_body: str | None = None
) -> subprocess.CompletedProcess:
    env = {"PATH": "/usr/bin:/bin:/usr/local/bin", "HOME": str(root)}
    if pr_body is not None:
        env["PR_BODY"] = pr_body
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=root,
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )


@pytest.fixture()
def tree(tmp_path: Path) -> Path:
    """A non-git tree with a changelog and an empty fragment directory."""
    root = tmp_path / "tree"
    _write(root, "CHANGELOG.md", CHANGELOG)
    _write(root, "changelog.d/README.md", "# Changelog fragments\n")
    return root


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    """The same tree as a git repo with a base commit on ``main``."""
    repo = tmp_path / "fixture-repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test")
    _git(repo, "config", "commit.gpgsign", "false")
    _write(repo, "CHANGELOG.md", CHANGELOG)
    _write(repo, "changelog.d/README.md", "# Changelog fragments\n")
    _write(repo, "anvil/lib/critics.py", "# critics\n")
    _commit(repo, "base commit")
    return repo


def _section(text: str, heading: str) -> str:
    """The body of the first ``### <heading>`` under ``[Unreleased]``."""
    unreleased = text.split("## [Unreleased]", 1)[1].split("\n## ", 1)[0]
    body = unreleased.split(f"### {heading}\n", 1)[1]
    return body.split("\n### ", 1)[0]


def test_script_exists() -> None:
    assert SCRIPT.is_file(), f"missing {SCRIPT}"


# --- collate ------------------------------------------------------------------


def test_collate_places_each_entry_under_its_heading(tree: Path) -> None:
    _write(tree, "changelog.d/1701-new-thing.added.md", "- **New thing (#1701).** Added.\n")
    _write(tree, "changelog.d/1702-a-fix.fixed.md", "- **A fix (#1702).** Fixed.\n")

    result = _tool(tree, "collate")
    assert result.returncode == 0, result.stderr

    text = (tree / "CHANGELOG.md").read_text(encoding="utf-8")
    assert "- **New thing (#1701).** Added." in _section(text, "Added")
    assert "- **A fix (#1702).** Fixed." in _section(text, "Fixed")
    assert "#1701" not in _section(text, "Fixed")
    assert "#1702" not in _section(text, "Added")


def test_collate_inserts_above_the_existing_entries(tree: Path) -> None:
    """Newest first, matching where PRs used to insert by hand."""
    _write(tree, "changelog.d/1702-a-fix.fixed.md", "- **A fix (#1702).** Fixed.\n")
    assert _tool(tree, "collate").returncode == 0

    fixed = _section((tree / "CHANGELOG.md").read_text(encoding="utf-8"), "Fixed")
    assert fixed.index("#1702") < fixed.index("#2")


def test_collate_removes_the_fragment_and_keeps_the_readme(tree: Path) -> None:
    _write(tree, "changelog.d/1702-a-fix.fixed.md", "- **A fix (#1702).** Fixed.\n")
    assert _tool(tree, "collate").returncode == 0

    assert not (tree / "changelog.d/1702-a-fix.fixed.md").exists()
    assert (tree / "changelog.d/README.md").is_file()


def test_collate_twice_adds_each_entry_exactly_once(tree: Path) -> None:
    """A retry must not duplicate an entry: the file is gone, so there is nothing to do."""
    _write(tree, "changelog.d/1701-new-thing.added.md", "- **New thing (#1701).** Added.\n")
    _write(tree, "changelog.d/1702-a-fix.fixed.md", "- **A fix (#1702).** Fixed.\n")
    assert _tool(tree, "collate").returncode == 0
    once = (tree / "CHANGELOG.md").read_text(encoding="utf-8")

    second = _tool(tree, "collate")
    assert second.returncode == 0, second.stderr
    assert (tree / "CHANGELOG.md").read_text(encoding="utf-8") == once
    assert once.count("#1701") == 1
    assert once.count("#1702") == 1


def test_collate_with_nothing_pending_changes_nothing(tree: Path) -> None:
    before = (tree / "CHANGELOG.md").read_text(encoding="utf-8")
    result = _tool(tree, "collate")
    assert result.returncode == 0, result.stderr
    assert (tree / "CHANGELOG.md").read_text(encoding="utf-8") == before


def test_collate_leaves_released_sections_untouched(tree: Path) -> None:
    _write(tree, "changelog.d/1702-a-fix.fixed.md", "- **A fix (#1702).** Fixed.\n")
    assert _tool(tree, "collate").returncode == 0

    text = (tree / "CHANGELOG.md").read_text(encoding="utf-8")
    released = text.split("## [0.11.0]", 1)[1]
    assert "#1702" not in released
    assert "- **Released fix (#3).** Shipped." in released


def test_collate_creates_a_missing_category_heading(tree: Path) -> None:
    """``### Changed`` does not exist yet; it lands in Keep-a-Changelog order."""
    _write(tree, "changelog.d/1703-a-change.changed.md", "- **A change (#1703).** Changed.\n")
    assert _tool(tree, "collate").returncode == 0

    text = (tree / "CHANGELOG.md").read_text(encoding="utf-8")
    unreleased = text.split("## [Unreleased]", 1)[1].split("\n## ", 1)[0]
    assert "- **A change (#1703).** Changed." in _section(text, "Changed")
    assert (
        unreleased.index("### Added")
        < unreleased.index("### Changed")
        < unreleased.index("### Fixed")
    )


def test_collate_creates_a_trailing_category_inside_unreleased(tree: Path) -> None:
    """``### Security`` sorts after every existing heading, but stays above the release."""
    _write(tree, "changelog.d/1704-a-leak.security.md", "- **A leak (#1704).** Closed.\n")
    assert _tool(tree, "collate").returncode == 0

    text = (tree / "CHANGELOG.md").read_text(encoding="utf-8")
    assert text.index("### Security") < text.index("## [0.11.0]")
    assert "- **A leak (#1704).** Closed." in _section(text, "Security")


def test_collate_creates_the_unreleased_section_after_a_release(tree: Path) -> None:
    """The release flow promotes ``[Unreleased]`` and leaves no fresh heading behind."""
    _write(
        tree,
        "CHANGELOG.md",
        "# Changelog\n\n## [0.12.0] — 2026-12-25\n\n### Fixed\n\n- **Released (#9).** Shipped.\n",
    )
    _write(tree, "changelog.d/1702-a-fix.fixed.md", "- **A fix (#1702).** Fixed.\n")
    assert _tool(tree, "collate").returncode == 0

    text = (tree / "CHANGELOG.md").read_text(encoding="utf-8")
    assert text.index("## [Unreleased]") < text.index("## [0.12.0]")
    assert "- **A fix (#1702).** Fixed." in _section(text, "Fixed")
    assert text.split("## [0.12.0]", 1)[1].count("#1702") == 0


def test_collate_bullets_a_fragment_written_without_one(tree: Path) -> None:
    _write(
        tree,
        "changelog.d/1702-a-fix.fixed.md",
        "**A fix (#1702).** First line.\nSecond line.\n",
    )
    assert _tool(tree, "collate").returncode == 0

    fixed = _section((tree / "CHANGELOG.md").read_text(encoding="utf-8"), "Fixed")
    assert "- **A fix (#1702).** First line.\n  Second line." in fixed


def test_collate_dry_run_writes_nothing(tree: Path) -> None:
    _write(tree, "changelog.d/1702-a-fix.fixed.md", "- **A fix (#1702).** Fixed.\n")
    before = (tree / "CHANGELOG.md").read_text(encoding="utf-8")

    result = _tool(tree, "collate", "--dry-run")
    assert result.returncode == 0, result.stderr
    assert "1702-a-fix.fixed.md" in result.stdout
    assert (tree / "CHANGELOG.md").read_text(encoding="utf-8") == before
    assert (tree / "changelog.d/1702-a-fix.fixed.md").is_file()


def test_collate_skips_a_malformed_name_and_still_collates_the_rest(tree: Path) -> None:
    """One bad file on ``main`` must not block every other pending entry."""
    _write(tree, "changelog.d/1702-a-fix.fixed.md", "- **A fix (#1702).** Fixed.\n")
    _write(tree, "changelog.d/no-category.md", "- **Stray (#1799).** Stray.\n")

    result = _tool(tree, "collate")
    assert result.returncode == 0, result.stderr
    assert "no-category.md" in result.stderr

    text = (tree / "CHANGELOG.md").read_text(encoding="utf-8")
    assert "#1702" in text
    assert "#1799" not in text
    assert (tree / "changelog.d/no-category.md").is_file()


def test_list_prints_pending_fragments_in_name_order(tree: Path) -> None:
    _write(tree, "changelog.d/1702-a-fix.fixed.md", "- fix\n")
    _write(tree, "changelog.d/1701-new-thing.added.md", "- add\n")

    result = _tool(tree, "list")
    assert result.returncode == 0, result.stderr
    assert result.stdout.split() == [
        "changelog.d/1701-new-thing.added.md",
        "changelog.d/1702-a-fix.fixed.md",
    ]


def test_root_flag_targets_another_tree(tree: Path, tmp_path: Path) -> None:
    _write(tree, "changelog.d/1702-a-fix.fixed.md", "- **A fix (#1702).** Fixed.\n")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()

    result = _tool(elsewhere, "collate", "--root", str(tree))
    assert result.returncode == 0, result.stderr
    assert "#1702" in (tree / "CHANGELOG.md").read_text(encoding="utf-8")


# --- check --------------------------------------------------------------------


def test_check_passes_a_pr_that_adds_a_valid_fragment(repo: Path) -> None:
    _git(repo, "checkout", "-q", "-b", "feature")
    _write(repo, "anvil/lib/critics.py", "# changed\n")
    _write(repo, "changelog.d/1702-a-fix.fixed.md", "- **A fix (#1702).** Fixed.\n")
    _commit(repo, "fix: a fix")

    result = _tool(repo, "check", "--base", "main")
    assert result.returncode == 0, result.stderr
    assert "changelog.d/1702-a-fix.fixed.md" in result.stdout


@pytest.mark.parametrize("link_directory", [False, True], ids=["fragment", "directory"])
def test_check_and_collation_reject_links(repo: Path, link_directory: bool) -> None:
    _git(repo, "checkout", "-q", "-b", "feature")
    directory = repo / "changelog.d"
    if link_directory:
        directory.rename(repo / "notes")
        directory.symlink_to("notes", target_is_directory=True)
    else:
        (directory / "linked.fixed.md").symlink_to("README.md")
    _write(repo, "changelog.d/ordinary.fixed.md", "Ordinary entry.\n")
    head = _commit(repo, "add notes")
    # The PR gate must read modes from the named Git tree.
    _git(repo, "checkout", "-q", "main")
    checked = _tool(repo, "check", "--base", "main", "--head", head)
    assert checked.returncode == 1, checked.stdout
    assert "changelog.d" in checked.stderr
    _git(repo, "checkout", "-q", "feature")
    for command in ("list", "collate"):
        result = _tool(repo, command)
        assert result.returncode != 0, result.stdout
        assert "symlink" in result.stderr
    assert (repo / "CHANGELOG.md").read_text() == CHANGELOG
    assert (directory / "ordinary.fixed.md").is_file()


def _replace_changelog(root: Path, kind: str) -> Path | None:
    """Turn ``CHANGELOG.md`` into something other than a regular file.

    Returns the file a write through the link would reach, if there is one.
    """
    changelog = root / "CHANGELOG.md"
    target = root / "docs" / "CHANGELOG.md"
    target.parent.mkdir(exist_ok=True)
    if kind == "link":
        changelog.rename(target)
        changelog.symlink_to("docs/CHANGELOG.md")
        return target
    changelog.unlink()
    if kind == "dangling-link":
        changelog.symlink_to("docs/CHANGELOG.md")
        return target
    _write(root, "CHANGELOG.md/notes.md", CHANGELOG)
    return None


@pytest.mark.parametrize("kind", ["link", "directory"])
@pytest.mark.parametrize("declared", [False, True], ids=["undeclared", "declared-edit"])
def test_check_requires_a_regular_changelog(repo: Path, kind: str, declared: bool) -> None:
    """The writer commits ``CHANGELOG.md`` itself. The edit marker does not lift this."""
    _git(repo, "checkout", "-q", "-b", "feature")
    _replace_changelog(repo, kind)
    _write(repo, "changelog.d/1702-a-fix.fixed.md", "- **A fix (#1702).** Fixed.\n")
    message = "docs: move the changelog"
    if declared:
        message += f"\n\n{EDIT_MARKER}\n"
    head = _commit(repo, message)
    # The PR gate must read the type from the named Git tree.
    _git(repo, "checkout", "-q", "main")

    result = _tool(repo, "check", "--base", "main", "--head", head)
    assert result.returncode == 1, result.stdout
    assert "CHANGELOG.md" in result.stderr and "regular file" in result.stderr
    assert ("edits CHANGELOG.md directly" in result.stderr) is not declared


def test_check_accepts_a_declared_edit_that_keeps_the_changelog_regular(repo: Path) -> None:
    """A mode change is still a regular file: only the type is fixed."""
    _git(repo, "checkout", "-q", "-b", "feature")
    (repo / "CHANGELOG.md").chmod(0o755)
    _commit(repo, f"chore: changelog mode\n\n{EDIT_MARKER}\n")

    result = _tool(repo, "check", "--base", "main")
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("kind", ["link", "dangling-link", "directory"])
@pytest.mark.parametrize("dry_run", [False, True], ids=["collate", "dry-run"])
def test_collation_requires_a_regular_changelog(tree: Path, kind: str, dry_run: bool) -> None:
    """A rejected destination leaves every pending entry where it was.

    Written through a link, the entries would land in a file the writer does
    not commit, while its commit removed their fragments.
    """
    fragments = {
        "changelog.d/1701-new-thing.added.md": "- **New thing (#1701).** Added.\n",
        "changelog.d/1702-a-fix.fixed.md": "- **A fix (#1702).** Fixed.\n",
    }
    for relpath, content in fragments.items():
        _write(tree, relpath, content)
    target = _replace_changelog(tree, kind)
    before = target.read_text(encoding="utf-8") if target and target.exists() else None

    result = _tool(tree, "collate", *(["--dry-run"] if dry_run else []))
    assert result.returncode == 1, result.stdout
    assert "CHANGELOG.md must be a regular file" in result.stderr
    assert "Traceback" not in result.stderr
    for relpath, content in fragments.items():
        assert (tree / relpath).read_text(encoding="utf-8") == content, f"{relpath} must stay pending"
    if target is not None:
        after = target.read_text(encoding="utf-8") if target.exists() else None
        assert after == before, "nothing may be written through the link"
    listed = _tool(tree, "list")
    assert listed.returncode == 0 and listed.stdout.split() == sorted(fragments)


@pytest.mark.parametrize("operation", ["delete", "edit", "rename"])
def test_pr_must_preserve_a_pending_entry(repo: Path, operation: str) -> None:
    name = "changelog.d/pending.fixed.md"
    _write(repo, name, "A pending entry.\n")
    _commit(repo, "add the sibling's fragment")
    _git(repo, "checkout", "-q", "-b", "feature")
    pending = repo / name
    if operation == "delete":
        pending.unlink()
    elif operation == "edit":
        pending.write_text("Another fix.\n")
    else:
        pending.rename(pending.with_name("new.fixed.md"))
    _commit(repo, operation)
    checked = _tool(repo, "check", "--base", "main")
    assert checked.returncode == 1, checked.stdout
    assert name in checked.stderr


def test_check_passes_a_pr_with_no_changelog_changes(repo: Path) -> None:
    _git(repo, "checkout", "-q", "-b", "feature")
    _write(repo, "anvil/lib/critics.py", "# changed\n")
    _commit(repo, "refactor: tidy critics")

    result = _tool(repo, "check", "--base", "main")
    assert result.returncode == 0, result.stderr


def test_check_rejects_a_direct_changelog_edit(repo: Path) -> None:
    """The shared edit point: this is the conflict the convention removes."""
    _git(repo, "checkout", "-q", "-b", "feature")
    _write(repo, "CHANGELOG.md", CHANGELOG.replace("### Fixed\n", "### Fixed\n\n- **Mine (#1702).**\n", 1))
    _commit(repo, "fix: a fix")

    result = _tool(repo, "check", "--base", "main")
    assert result.returncode == 1, result.stdout
    assert "CHANGELOG.md" in result.stderr
    assert "changelog.d/" in result.stderr
    assert "git checkout" in result.stderr, "the failure must say how to convert"


@pytest.mark.parametrize("where", ["body", "commit"])
def test_check_accepts_a_declared_changelog_edit(repo: Path, where: str) -> None:
    """An editorial correction to a released section has to stay possible."""
    _git(repo, "checkout", "-q", "-b", "feature")
    _write(repo, "CHANGELOG.md", CHANGELOG.replace("Shipped.", "Shipped in 0.11.0."))
    message = "docs: correct a released entry"
    if where == "commit":
        message += f"\n\n{EDIT_MARKER}\n"
    _commit(repo, message)

    body = f"Editorial.\n\n{EDIT_MARKER}\n" if where == "body" else None
    result = _tool(repo, "check", "--base", "main", pr_body=body)
    assert result.returncode == 0, result.stderr


def test_check_ignores_changelog_edits_that_landed_on_the_base(repo: Path) -> None:
    """The writer collated a sibling's entry on main after this PR branched."""
    _git(repo, "branch", "feature")
    _write(repo, "CHANGELOG.md", CHANGELOG.replace("### Fixed\n", "### Fixed\n\n- **Sibling (#1700).**\n", 1))
    _commit(repo, "chore(release): collate 1 changelog fragment")
    _git(repo, "checkout", "-q", "feature")
    _write(repo, "changelog.d/1702-a-fix.fixed.md", "- **A fix (#1702).** Fixed.\n")
    _commit(repo, "fix: a fix")

    result = _tool(repo, "check", "--base", "main")
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(
    "name",
    [
        "1702-a-fix.md",  # no category
        "1702-a-fix.bugfix.md",  # not a Keep-a-Changelog category
        "1702-a-fix.fixed.txt",  # not markdown
        "1702 a fix.fixed.md",  # whitespace in the slug
        "nested/1702-a-fix.fixed.md",  # not directly in changelog.d/
    ],
)
def test_check_rejects_a_malformed_fragment_name(repo: Path, name: str) -> None:
    _git(repo, "checkout", "-q", "-b", "feature")
    _write(repo, f"changelog.d/{name}", "- **A fix (#1702).** Fixed.\n")
    _commit(repo, "fix: a fix")

    result = _tool(repo, "check", "--base", "main")
    assert result.returncode == 1, result.stdout
    assert name in result.stderr
    assert "fixed" in result.stderr, "the failure must list the valid categories"


@pytest.mark.parametrize("content", ["", "   \n\n"])
def test_check_rejects_an_empty_fragment(repo: Path, content: str) -> None:
    _git(repo, "checkout", "-q", "-b", "feature")
    _write(repo, "changelog.d/1702-a-fix.fixed.md", content)
    _commit(repo, "fix: a fix")

    result = _tool(repo, "check", "--base", "main")
    assert result.returncode == 1, result.stdout
    assert "empty" in result.stderr


def test_check_rejects_a_fragment_that_carries_a_heading(repo: Path) -> None:
    """A ``## `` line pasted into ``CHANGELOG.md`` would end ``[Unreleased]`` early."""
    _git(repo, "checkout", "-q", "-b", "feature")
    _write(repo, "changelog.d/1702-a-fix.fixed.md", "### Fixed\n\n- **A fix (#1702).**\n")
    _commit(repo, "fix: a fix")

    result = _tool(repo, "check", "--base", "main")
    assert result.returncode == 1, result.stdout
    assert "heading" in result.stderr


def test_check_only_judges_the_prs_own_fragments(repo: Path) -> None:
    """A malformed file already on main is not this PR's defect."""
    _write(repo, "changelog.d/stray.md", "- stray\n")
    _commit(repo, "chore: a stray file lands on main")
    _git(repo, "checkout", "-q", "-b", "feature")
    _write(repo, "changelog.d/1702-a-fix.fixed.md", "- **A fix (#1702).** Fixed.\n")
    _commit(repo, "fix: a fix")

    result = _tool(repo, "check", "--base", "main")
    assert result.returncode == 0, result.stderr


def test_check_allows_editing_the_fragment_readme(repo: Path) -> None:
    _git(repo, "checkout", "-q", "-b", "feature")
    _write(repo, "changelog.d/README.md", "# Changelog fragments\n\nMore words.\n")
    _commit(repo, "docs: expand the fragment readme")

    result = _tool(repo, "check", "--base", "main")
    assert result.returncode == 0, result.stderr


def test_check_without_base_is_a_usage_error(repo: Path) -> None:
    result = _tool(repo, "check")
    assert result.returncode == 2


def test_check_with_an_unresolvable_base_is_a_usage_error(repo: Path) -> None:
    result = _tool(repo, "check", "--base", "deadbeefdeadbeefdeadbeefdeadbeefdeadbeef")
    assert result.returncode == 2
    assert "not found" in result.stderr


# --- the convention is documented where authors look --------------------------


def test_fragment_directory_documents_the_convention() -> None:
    readme = REPO_ROOT / "changelog.d" / "README.md"
    assert readme.is_file(), f"missing {readme}"
    text = readme.read_text(encoding="utf-8")
    for category in ("added", "changed", "deprecated", "removed", "fixed", "security"):
        assert category in text, f"{category} is not documented in {readme}"


def test_this_repositorys_pending_fragments_are_well_formed() -> None:
    """Whatever is pending on this tree must collate: a bad name would be skipped."""
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "list", "--root", str(REPO_ROOT)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stderr == "", f"malformed fragment(s) in changelog.d/:\n{result.stderr}"


# --- the convention is documented where agents read it (#1708) -------------------


def _claude_section(heading: str) -> str:
    text = (REPO_ROOT / "CLAUDE.md").read_text(encoding="utf-8")
    return text.split(heading, 1)[1].split("\n### ", 1)[0]


def test_builder_and_judge_instructions_describe_fragments() -> None:
    section = _claude_section("### Changelog discipline")
    assert "changelog.d/<slug>.<category>.md" in section
    assert "#1708" in section
    assert "python3 scripts/changelog-fragments.py check --base origin/main" in section
    assert "<!-- anvil:changelog-edit -->" in section
    assert "Add the entry to `CHANGELOG.md`" not in section, (
        "the section must no longer tell a Builder to edit CHANGELOG.md"
    )
    judge = section.split("**Judge", 1)[1]
    assert "./scripts/check-changelog-entry.sh <pr-number>" in judge
    assert "`changelog.d/<slug>.<category>.md` file in the diff" in judge


def test_open_pr_conversion_steps_are_documented() -> None:
    section = _claude_section("### Changelog discipline")
    assert "**Converting an open PR.**" in section
    steps = section.split("**Converting an open PR.**", 1)[1]
    assert "git merge-base origin/main HEAD" in steps
    assert './scripts/version.sh set "$(git show "$BASE:VERSION")"' in steps
    assert 'git checkout "$BASE" -- CHANGELOG.md' in steps


def test_agents_md_points_at_the_fragment_convention() -> None:
    text = (REPO_ROOT / "AGENTS.md").read_text(encoding="utf-8")
    assert "changelog.d/<slug>.<category>.md" in text
    assert "Do not bump `VERSION`" in text


def test_scripts_readme_lists_the_new_scripts() -> None:
    readme = (REPO_ROOT / "scripts" / "README.md").read_text(encoding="utf-8")
    rows = [line for line in readme.splitlines() if line.startswith("| `")]
    assert any(row.startswith("| `changelog-fragments.py`") for row in rows)
    assert any(row.startswith("| `post-merge-release.sh`") for row in rows)
