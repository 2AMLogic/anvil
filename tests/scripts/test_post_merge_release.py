"""Tests for ``scripts/post-merge-release.sh`` (issue #1708).

Two conventions used to serialize every PR that touched the installed
surface: each bumped the single monotonic ``VERSION``, and each inserted its
entry at the same anchor in ``CHANGELOG.md``. Two open PRs therefore always
collided on both, and the slower one was rebased, re-bumped and re-reviewed
for as long as siblings kept landing — PR #1685 lost five Doctor → Judge
cycles that way with no code finding after the first.

A PR now writes neither file. It adds its own ``changelog.d/`` fragment, and
this script — the one trusted writer, run on ``main`` after each merge —
bumps ``VERSION`` for the merged surface changes and collates the pending
fragments, as one commit built on the tip it just fetched. The push is never
forced: if ``main`` moved first the commit is discarded and rebuilt on the new
tip, so an intervening merge is always preserved.

What is pinned here, against a throwaway forge (a bare repo), a clone that
plays the PR authors, and a clone that plays the CI checkout:

- two concurrent surface PRs both merge with no rework, in either timing;
- every entry lands exactly once, and a retry bumps nothing;
- a changelog-only change collates without a bump, and a surface change with
  no entry still bumps — the two exemptions stay independent;
- the ``<!-- loom:no-surface-change -->`` marker, in a commit message or in the
  merged PR's body, skips the bump;
- the version commit is reported for tagging until its tag exists.

Distinct file basename per the #58 cross-skill collision convention.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "post-merge-release.sh"
GATE = REPO_ROOT / "scripts" / "check-surface-version-bump.sh"
FRAGMENTS = REPO_ROOT / "scripts" / "changelog-fragments.py"

MARKER = "<!-- loom:no-surface-change -->"
FORGE_REPO = "acme/widgets"
STD_PATH = "/usr/bin:/bin:/usr/local/bin"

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

BASE_TREE = {
    "VERSION": "0.11.0\n",
    "CLAUDE.md": "# Anvil\n\n**Anvil Version**: 0.11.0\n**Status**: fine\n",
    "pyproject.toml": '[project]\nname = "anvil"\nversion = "0.11.0"\n',
    "README.md": "# Anvil\n\n**Status:** v0.11.0 — canary-hardened\n",
    "CHANGELOG.md": CHANGELOG,
    "changelog.d/README.md": "# Changelog fragments\n",
    "anvil/lib/critics.py": "# critics\n",
    "anvil/skills/memo/SKILL.md": "# memo\n",
    "scripts/install-anvil.sh": "#!/usr/bin/env bash\n",
    "scripts/resync-installed.sh": "#!/usr/bin/env bash\n",
    "docs/README.md": "# docs\n",
}


def _git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args], cwd=repo, capture_output=True, text=True, check=check
    )


def _out(repo: Path, *args: str) -> str:
    return _git(repo, *args).stdout.strip()


def _write(repo: Path, relpath: str, content: str) -> None:
    target = repo / relpath
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")


def _identify(repo: Path) -> None:
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test")
    _git(repo, "config", "commit.gpgsign", "false")


class Forge:
    """A bare remote, the authors' clone (``src``) and the CI checkout (``runner``)."""

    def __init__(self, tmp_path: Path) -> None:
        self.tmp = tmp_path
        self.bare = tmp_path / "forge.git"
        self.src = tmp_path / "src"
        self.runner = tmp_path / "runner"
        self.bodies = tmp_path / "pr-bodies"
        self.bodies.mkdir()
        self._pr = 100

        self.src.mkdir()
        _git(self.src, "init", "-q", "-b", "main")
        _identify(self.src)
        for relpath, content in BASE_TREE.items():
            _write(self.src, relpath, content)
        # The writer runs the tree's own version.sh, so the fixture ships the real one.
        shutil.copy2(REPO_ROOT / "scripts" / "version.sh", self.src / "scripts" / "version.sh")
        _git(self.src, "add", "-A")
        _git(self.src, "commit", "-q", "-m", "base commit")
        self.base = _out(self.src, "rev-parse", "HEAD")

        _git(tmp_path, "init", "-q", "--bare", "-b", "main", str(self.bare))
        # Tests tag in the bare repo directly; an annotated tag needs a tagger
        # identity, and a CI runner has no global one to fall back on.
        _identify(self.bare)
        _git(self.src, "remote", "add", "origin", str(self.bare))
        _git(self.src, "push", "-q", "origin", "main:refs/heads/main")
        # Steady state: the version on main is already tagged.
        _git(self.src, "push", "-q", "origin", f"{self.base}:refs/tags/v0.11.0")

        _git(tmp_path, "clone", "-q", str(self.bare), str(self.runner))
        _identify(self.runner)

    # --- the authors' side -------------------------------------------------

    def branch(
        self,
        name: str,
        changes: dict[str, str],
        message: str,
        *,
        base: str | None = None,
    ) -> str:
        """Commit ``changes`` on a new branch cut from ``base`` (default: the base commit)."""
        _git(self.src, "checkout", "-q", "-b", name, base or self.base)
        for relpath, content in changes.items():
            _write(self.src, relpath, content)
        _git(self.src, "add", "-A")
        _git(self.src, "commit", "-q", "-m", message)
        return _out(self.src, "rev-parse", "HEAD")

    def merge(self, name: str, *, body: str | None = None) -> str:
        """Merge a branch into the forge's main the way a PR merge does."""
        merge = self.build_merge(name, body=body)
        _git(self.src, "push", "-q", "origin", "main:refs/heads/main")
        return merge

    def build_merge(self, name: str, *, body: str | None = None) -> str:
        """Build the merge commit on the authors' main without pushing it."""
        self._pr += 1
        _git(self.src, "checkout", "-q", "main")
        _git(self.src, "fetch", "-q", "origin", "main")
        _git(self.src, "merge", "-q", "--ff-only", "FETCH_HEAD")
        _git(
            self.src, "merge", "-q", "--no-ff",
            "-m", f"Merge pull request #{self._pr} from acme/{name}", name,
        )
        merge = _out(self.src, "rev-parse", "HEAD")
        if body is not None:
            (self.bodies / merge).write_text(body, encoding="utf-8")
        return merge

    # --- the forge's state ---------------------------------------------------

    def tip(self) -> str:
        return _out(self.bare, "rev-parse", "refs/heads/main")

    def show(self, relpath: str, ref: str = "refs/heads/main") -> str:
        return _git(self.bare, "show", f"{ref}:{relpath}").stdout

    def tree(self, ref: str = "refs/heads/main") -> list[str]:
        return _out(self.bare, "ls-tree", "-r", "--name-only", ref).splitlines()

    def first_parents(self) -> list[str]:
        return _out(self.bare, "rev-list", "--first-parent", "refs/heads/main").splitlines()

    def is_ancestor(self, commit: str, of: str) -> bool:
        return _git(self.bare, "merge-base", "--is-ancestor", commit, of, check=False).returncode == 0

    def versions(self) -> set[str]:
        """The version each of the four version-bearing files carries on main."""
        patterns = {
            "VERSION": r"^(\d+\.\d+\.\d+)$",
            "CLAUDE.md": r"Anvil Version\*\*: (\d+\.\d+\.\d+)",
            "pyproject.toml": r'^version = "(\d+\.\d+\.\d+)"$',
            "README.md": r"\*\*Status:\*\* v(\d+\.\d+\.\d+)",
        }
        found = set()
        for relpath, pattern in patterns.items():
            match = re.search(pattern, self.show(relpath), re.MULTILINE)
            assert match, f"no version in {relpath} on main"
            found.add(match.group(1))
        return found

    # --- the trusted writer --------------------------------------------------

    def gh_stub(self) -> Path:
        """A ``gh`` that answers the merged-PR body lookup from ``pr-bodies/<sha>``."""
        stub = self.tmp / "bin" / "gh"
        stub.parent.mkdir(exist_ok=True)
        stub.write_text(
            "\n".join(
                [
                    "#!/usr/bin/env bash",
                    'echo "$*" >> "$(dirname "$0")/gh.log"',
                    '[[ -z "${STUB_GH_FAIL:-}" ]] || exit 1',
                    'sha="${2##*/commits/}"; sha="${sha%/pulls}"',
                    f'cat "{self.bodies}/$sha" 2>/dev/null',
                    "exit 0",
                    "",
                ]
            ),
            encoding="utf-8",
        )
        stub.chmod(0o755)
        return stub

    def gh_calls(self) -> str:
        log = self.tmp / "bin" / "gh.log"
        return log.read_text(encoding="utf-8") if log.exists() else ""

    def write(
        self,
        *args: str,
        repo: bool = False,
        env_extra: dict[str, str] | None = None,
        path_prefix: Path | None = None,
    ) -> subprocess.CompletedProcess:
        env = {
            "PATH": f"{path_prefix}{os.pathsep}{STD_PATH}" if path_prefix else STD_PATH,
            "HOME": str(self.tmp),
            "TMPDIR": str(self.tmp),
            "PYTHON_BIN": sys.executable,
            "GH_BIN": str(self.gh_stub()),
        }
        if env_extra:
            env.update(env_extra)
        cmd = ["bash", str(SCRIPT), "--remote", "origin", "--branch", "main"]
        if repo:
            cmd += ["--repo", FORGE_REPO]
        return subprocess.run(
            [*cmd, *args], cwd=self.runner, capture_output=True, text=True, env=env, check=False
        )


def _outputs(result: subprocess.CompletedProcess) -> dict[str, str]:
    """The ``key=value`` lines the writer prints for the workflow."""
    found = {}
    for line in result.stdout.splitlines():
        match = re.match(r"^([a-z_]+)=(.*)$", line)
        if match:
            found[match.group(1)] = match.group(2)
    return found


def _unreleased(text: str, heading: str) -> str:
    unreleased = text.split("## [Unreleased]", 1)[1].split("\n## ", 1)[0]
    return unreleased.split(f"### {heading}\n", 1)[1].split("\n### ", 1)[0]


@pytest.fixture()
def forge(tmp_path: Path) -> Forge:
    return Forge(tmp_path)


SURFACE_A = {
    "anvil/lib/critics.py": "# critics, fixed\n",
    "changelog.d/1701-critics.fixed.md": "- **Critics fix (#1701).** Fixed.\n",
}
SURFACE_B = {
    "anvil/skills/memo/SKILL.md": "# memo, extended\n",
    "changelog.d/1702-memo.added.md": "- **Memo extension (#1702).** Added.\n",
}


def test_script_exists_and_is_executable() -> None:
    assert SCRIPT.is_file(), f"missing {SCRIPT}"
    assert SCRIPT.stat().st_mode & 0o111, "post-merge-release.sh must be executable"


# --- two concurrent surface PRs ----------------------------------------------


def test_two_quick_merges_get_one_bump_and_both_entries(forge: Forge) -> None:
    """Both PRs land before the writer runs: one commit covers them."""
    forge.branch("issue-1701", SURFACE_A, "fix: critics")
    forge.branch("issue-1702", SURFACE_B, "feat: memo")
    forge.merge("issue-1701")
    second = forge.merge("issue-1702")

    result = forge.write()
    assert result.returncode == 0, result.stderr
    out = _outputs(result)
    assert out["wrote"] == "true" and out["bumped"] == "true"
    assert out["collated"] == "2"
    assert out["version"] == "0.11.1"

    assert forge.versions() == {"0.11.1"}, "the four version fields must move together"
    assert forge.first_parents()[:2] == [out["commit"], second], (
        "the generated commit must sit directly on the tip it was built from"
    )

    changelog = forge.show("CHANGELOG.md")
    assert changelog.count("#1701") == 1 and changelog.count("#1702") == 1
    assert "#1701" in _unreleased(changelog, "Fixed")
    assert "#1702" in _unreleased(changelog, "Added")
    assert [p for p in forge.tree() if p.startswith("changelog.d/")] == [
        "changelog.d/README.md"
    ]


def test_merge_writer_merge_writer_bumps_twice(forge: Forge) -> None:
    """The slower PR merges after the writer already bumped for its sibling.

    This is the case that used to cost a Doctor pass and a Judge pass: the
    second branch was cut before the first landed, and it merges untouched.
    """
    forge.branch("issue-1701", SURFACE_A, "fix: critics")
    forge.branch("issue-1702", SURFACE_B, "feat: memo")

    forge.merge("issue-1701")
    first = forge.write()
    assert first.returncode == 0, first.stderr
    assert forge.versions() == {"0.11.1"}

    forge.merge("issue-1702")
    second = forge.write()
    assert second.returncode == 0, second.stderr
    assert _outputs(second)["bumped"] == "true"
    assert forge.versions() == {"0.11.2"}

    changelog = forge.show("CHANGELOG.md")
    assert changelog.count("#1701") == 1 and changelog.count("#1702") == 1


def test_old_convention_conflicts_where_fragments_do_not(forge: Forge) -> None:
    """Why the convention changed, as a merge that git itself refuses."""
    edited = CHANGELOG.replace("### Fixed\n\n", "### Fixed\n\n- **{}.**\n\n", 1)
    forge.branch(
        "old-a",
        {"VERSION": "0.11.1\n", "CHANGELOG.md": edited.format("Old A (#1711)")},
        "fix: old a",
    )
    forge.branch(
        "old-b",
        {"VERSION": "0.11.1\n", "CHANGELOG.md": edited.format("Old B (#1712)")},
        "fix: old b",
    )
    forge.merge("old-a")
    _git(forge.src, "checkout", "-q", "main")
    refused = _git(forge.src, "merge", "--no-ff", "-m", "Merge old-b", "old-b", check=False)
    assert refused.returncode != 0, "two same-anchor changelog edits must conflict"
    assert "CHANGELOG.md" in refused.stdout
    _git(forge.src, "merge", "--abort")

    forge.branch("issue-1701", SURFACE_A, "fix: critics")
    forge.branch("issue-1702", SURFACE_B, "feat: memo")
    forge.merge("issue-1701")
    forge.merge("issue-1702")  # raises if git reports a conflict


def test_second_pr_passes_every_check_after_its_sibling_lands(forge: Forge) -> None:
    """Neither author reserves a version or touches a shared file.

    The slower PR is checked exactly as CI and Champion would check it, after
    the sibling merged and the writer moved ``main``.
    """
    forge.branch("issue-1701", SURFACE_A, "fix: critics")
    slow = forge.branch("issue-1702", SURFACE_B, "feat: memo")
    forge.merge("issue-1701")
    assert forge.write().returncode == 0
    _git(forge.src, "fetch", "-q", "origin", "main")
    env = {"PATH": STD_PATH, "HOME": str(forge.tmp)}

    gate = subprocess.run(
        ["bash", str(GATE), "--base", "FETCH_HEAD", "--head", slow],
        cwd=forge.src, capture_output=True, text=True, env=env, check=False,
    )
    assert gate.returncode == 0, gate.stderr
    assert "post-merge writer bumps VERSION" in gate.stdout

    fragments = subprocess.run(
        [sys.executable, str(FRAGMENTS), "check", "--base", "FETCH_HEAD", "--head", slow],
        cwd=forge.src, capture_output=True, text=True, env=env, check=False,
    )
    assert fragments.returncode == 0, fragments.stderr

    forge.merge("issue-1702")
    assert forge.write().returncode == 0
    assert forge.versions() == {"0.11.2"}


# --- retries -----------------------------------------------------------------


def test_retry_after_the_version_commit_is_pushed_bumps_nothing(forge: Forge) -> None:
    forge.branch("issue-1701", SURFACE_A, "fix: critics")
    forge.merge("issue-1701")
    first = _outputs(forge.write())
    tip = forge.tip()

    retry = forge.write()
    assert retry.returncode == 0, retry.stderr
    out = _outputs(retry)
    assert out["wrote"] == "false" and out["bumped"] == "false"
    assert forge.tip() == tip, "a retry must not add a commit"
    assert forge.versions() == {"0.11.1"}
    assert forge.show("CHANGELOG.md").count("#1701") == 1
    # ...but it still knows which commit carries the untagged version.
    assert out["sha"] == first["commit"]
    assert out["tag"] == "v0.11.1" and out["tag_needed"] == "true"


def test_nothing_pending_writes_nothing(forge: Forge) -> None:
    tip = forge.tip()
    result = forge.write()
    assert result.returncode == 0, result.stderr
    out = _outputs(result)
    assert out["wrote"] == "false"
    assert out["tag_needed"] == "false", "v0.11.0 is already tagged at its commit"
    assert forge.tip() == tip


def test_intervening_merge_is_preserved_when_main_moves_first(
    forge: Forge, tmp_path: Path
) -> None:
    """A PR merges between the writer's fetch and its push.

    The writer must not overwrite it. Its first commit is discarded and
    rebuilt on the new tip, and the push stays a plain fast-forward.
    """
    forge.branch("issue-1701", SURFACE_A, "fix: critics")
    forge.branch("issue-1702", SURFACE_B, "feat: memo")
    forge.merge("issue-1701")
    racing = forge.build_merge("issue-1702")  # built, not yet on the forge

    real_git = shutil.which("git", path=STD_PATH)
    shim = tmp_path / "gitbin" / "git"
    shim.parent.mkdir()
    shim.write_text(
        "\n".join(
            [
                "#!/usr/bin/env bash",
                "# Land the racing merge just before the writer's first push.",
                'if [[ " $* " == *" push "* && ! -e "$(dirname "$0")/raced" ]]; then',
                '  touch "$(dirname "$0")/raced"',
                f'  "{real_git}" -C "{forge.src}" push -q origin main:refs/heads/main',
                "fi",
                f'exec "{real_git}" "$@"',
                "",
            ]
        ),
        encoding="utf-8",
    )
    shim.chmod(0o755)

    result = forge.write(path_prefix=shim.parent)
    assert result.returncode == 0, result.stderr
    assert (shim.parent / "raced").exists(), "the race was never staged"
    out = _outputs(result)

    assert forge.first_parents()[:2] == [out["commit"], racing], (
        "the intervening merge must be the generated commit's parent, not overwritten"
    )
    assert forge.versions() == {"0.11.1"}, "one bump covers both merges"
    changelog = forge.show("CHANGELOG.md")
    assert changelog.count("#1701") == 1 and changelog.count("#1702") == 1


def test_refused_push_with_an_unmoved_tip_fails_closed(forge: Forge) -> None:
    """A push refused for another reason (protection, credentials) is not a race."""
    forge.branch("issue-1701", SURFACE_A, "fix: critics")
    forge.merge("issue-1701")
    merged_tip = forge.tip()
    hook = forge.bare / "hooks" / "pre-receive"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text("#!/usr/bin/env bash\necho 'protected branch' >&2\nexit 1\n", encoding="utf-8")
    hook.chmod(0o755)

    result = forge.write()
    assert result.returncode == 2, result.stdout
    assert "has not moved" in result.stderr
    assert "protected branch" in result.stderr, "the remote's reason must be shown"
    assert forge.tip() == merged_tip
    assert forge.versions() == {"0.11.0"}
    assert _outputs(result) == {}, "a failed run must not report a commit to tag"


# --- the two exemptions stay independent ---------------------------------------


def test_changelog_only_change_collates_without_a_bump(forge: Forge) -> None:
    """A fix outside the installed surface owes an entry, not a version."""
    forge.branch(
        "issue-1703",
        {
            "docs/README.md": "# docs, fixed\n",
            "changelog.d/1703-docs.fixed.md": "- **Docs fix (#1703).** Fixed.\n",
        },
        "fix: docs",
    )
    forge.merge("issue-1703")

    result = forge.write()
    assert result.returncode == 0, result.stderr
    out = _outputs(result)
    assert out["wrote"] == "true" and out["bumped"] == "false"
    assert out["collated"] == "1"
    assert forge.versions() == {"0.11.0"}
    assert "#1703" in _unreleased(forge.show("CHANGELOG.md"), "Fixed")
    assert out["tag_needed"] == "false", "no new version, so nothing new to tag"


def test_surface_change_with_no_entry_still_bumps(forge: Forge) -> None:
    """A ``refactor:`` of installed code is changelog-exempt and still owes a version."""
    forge.branch("issue-1704", {"anvil/lib/critics.py": "# critics, refactored\n"}, "refactor: critics")
    forge.merge("issue-1704")
    before = forge.show("CHANGELOG.md")

    result = forge.write()
    assert result.returncode == 0, result.stderr
    out = _outputs(result)
    assert out["bumped"] == "true" and out["collated"] == "0"
    assert forge.versions() == {"0.11.1"}
    assert forge.show("CHANGELOG.md") == before


def test_marker_in_a_commit_message_skips_the_bump(forge: Forge) -> None:
    forge.branch(
        "issue-1705",
        {
            "anvil/skills/memo/SKILL.md": "# memo (typo fix)\n",
            "changelog.d/1705-typo.fixed.md": "- **Typo (#1705).** Fixed.\n",
        },
        f"fix: a typo in the memo skill\n\n{MARKER}\n",
    )
    forge.merge("issue-1705")

    result = forge.write()
    assert result.returncode == 0, result.stderr
    out = _outputs(result)
    assert out["bumped"] == "false", "the marker declares no installed-behavior change"
    assert out["collated"] == "1", "the marker is not a changelog exemption"
    assert forge.versions() == {"0.11.0"}


def test_marker_in_the_merged_pr_body_skips_the_bump(forge: Forge) -> None:
    forge.branch("issue-1706", {"anvil/skills/memo/SKILL.md": "# memo (typo fix)\n"}, "docs: a typo")
    merge = forge.merge("issue-1706", body=f"## Summary\n\nTypo only.\n\n{MARKER}\n")

    result = forge.write(repo=True)
    assert result.returncode == 0, result.stderr
    assert _outputs(result)["bumped"] == "false"
    assert forge.versions() == {"0.11.0"}
    assert f"api repos/{FORGE_REPO}/commits/{merge}/pulls" in forge.gh_calls()


def test_unreadable_pr_body_bumps(forge: Forge) -> None:
    """A marker that cannot be read is not an exemption: an extra bump is harmless,
    a missed one makes every consumer read "current"."""
    forge.branch("issue-1706", {"anvil/skills/memo/SKILL.md": "# memo (typo fix)\n"}, "docs: a typo")
    forge.merge("issue-1706", body=MARKER)

    result = forge.write(repo=True, env_extra={"STUB_GH_FAIL": "1"})
    assert result.returncode == 0, result.stderr
    assert _outputs(result)["bumped"] == "true"
    assert "could not read" in result.stderr
    assert forge.versions() == {"0.11.1"}


def test_pr_bodies_are_only_read_for_surface_changes(forge: Forge) -> None:
    forge.branch("issue-1703", {"docs/README.md": "# docs, fixed\n"}, "docs: fix")
    forge.merge("issue-1703", body=MARKER)

    assert forge.write(repo=True).returncode == 0
    assert forge.gh_calls() == "", "a docs merge needs no API call"


def test_merge_that_carried_its_own_bump_is_not_bumped_again(forge: Forge) -> None:
    """A PR opened under the old convention can still merge during the changeover."""
    forge.branch(
        "old-style",
        {
            "anvil/lib/critics.py": "# critics, changed\n",
            "VERSION": "0.11.1\n",
            "CLAUDE.md": BASE_TREE["CLAUDE.md"].replace("0.11.0", "0.11.1"),
            "pyproject.toml": BASE_TREE["pyproject.toml"].replace("0.11.0", "0.11.1"),
            "README.md": BASE_TREE["README.md"].replace("0.11.0", "0.11.1"),
        },
        "fix: critics, with the old in-PR bump",
    )
    merge = forge.merge("old-style")

    result = forge.write()
    assert result.returncode == 0, result.stderr
    out = _outputs(result)
    assert out["wrote"] == "false"
    assert forge.versions() == {"0.11.1"}
    assert out["sha"] == merge, "the merge that changed VERSION is the version commit"
    assert out["tag_needed"] == "true"


# --- a changelog the writer cannot commit --------------------------------------


@pytest.mark.parametrize("dry_run", [False, True], ids=["write", "dry-run"])
def test_a_linked_changelog_stops_the_writer_and_keeps_every_entry(
    forge: Forge, dry_run: bool
) -> None:
    """``CHANGELOG.md`` on main is a link to a tracked file under ``docs/``.

    The writer commits the path ``CHANGELOG.md``. Collating through the link
    would update ``docs/CHANGELOG.md``, which is not in that commit, and the
    commit would still delete the fragments: the entries would be gone and the
    run would report success. The run must stop instead, with nothing written.
    """
    _git(forge.src, "checkout", "-q", "-b", "relocate", forge.base)
    (forge.src / "CHANGELOG.md").rename(forge.src / "docs" / "CHANGELOG.md")
    (forge.src / "CHANGELOG.md").symlink_to("docs/CHANGELOG.md")
    for relpath, content in {**SURFACE_A, **SURFACE_B}.items():
        _write(forge.src, relpath, content)
    _git(forge.src, "add", "-A")
    _git(forge.src, "commit", "-q", "-m", "fix: critics and memo\n\n<!-- anvil:changelog-edit -->\n")
    merged = forge.merge("relocate")

    result = forge.write(*(["--dry-run"] if dry_run else []))
    assert result.returncode == 2, result.stdout
    assert "CHANGELOG.md must be a regular file" in result.stderr
    assert _outputs(result) == {}, "a stopped run must not report a commit to tag"
    assert forge.tip() == merged, "nothing may be pushed: not the bump either"
    assert forge.versions() == {"0.11.0"}
    assert forge.show("docs/CHANGELOG.md") == CHANGELOG
    assert [p for p in forge.tree() if p.startswith("changelog.d/")] == [
        "changelog.d/1701-critics.fixed.md",
        "changelog.d/1702-memo.added.md",
        "changelog.d/README.md",
    ], "every pending entry must still be pending"
    assert _out(forge.runner, "status", "--porcelain") == ""


# --- what the writer leaves behind -------------------------------------------


def test_generated_commit_touches_only_the_writers_files(forge: Forge) -> None:
    forge.branch("issue-1701", SURFACE_A, "fix: critics")
    forge.merge("issue-1701")
    out = _outputs(forge.write())

    changed = _out(forge.bare, "diff", "--name-only", f"{out['commit']}^", out["commit"]).splitlines()
    assert sorted(changed) == [
        "CHANGELOG.md",
        "CLAUDE.md",
        "README.md",
        "VERSION",
        "changelog.d/1701-critics.fixed.md",
        "pyproject.toml",
    ]
    message = _out(forge.bare, "log", "-1", "--format=%B", out["commit"])
    assert message.startswith("chore(release): bump Anvil to 0.11.1")
    assert "#" not in message, "no issue reference: a commit on main can close issues"
    assert "Signed-off-by" not in message


def test_runner_checkout_is_left_untouched(forge: Forge) -> None:
    forge.branch("issue-1701", SURFACE_A, "fix: critics")
    forge.merge("issue-1701")
    head = _out(forge.runner, "rev-parse", "HEAD")

    assert forge.write().returncode == 0
    assert _out(forge.runner, "rev-parse", "HEAD") == head
    assert _out(forge.runner, "status", "--porcelain") == ""
    assert len(_out(forge.runner, "worktree", "list").splitlines()) == 1, (
        "the temporary worktree must be removed"
    )


def test_dry_run_writes_nothing(forge: Forge) -> None:
    forge.branch("issue-1701", SURFACE_A, "fix: critics")
    forge.merge("issue-1701")
    tip = forge.tip()

    result = forge.write("--dry-run")
    assert result.returncode == 0, result.stderr
    assert "0.11.0 -> 0.11.1" in result.stdout
    assert "changelog.d/1701-critics.fixed.md" in result.stdout
    assert forge.tip() == tip
    assert _outputs(result)["wrote"] == "false"


def test_github_output_file_receives_the_outputs(forge: Forge, tmp_path: Path) -> None:
    forge.branch("issue-1701", SURFACE_A, "fix: critics")
    forge.merge("issue-1701")
    sink = tmp_path / "github_output.txt"
    sink.write_text("earlier=1\n", encoding="utf-8")

    result = forge.write("--github-output", str(sink))
    assert result.returncode == 0, result.stderr
    written = dict(line.split("=", 1) for line in sink.read_text(encoding="utf-8").splitlines())
    assert written["earlier"] == "1", "the file is appended to, not replaced"
    assert written == {"earlier": "1", **_outputs(result)}
    assert set(_outputs(result)) == {
        "wrote", "bumped", "collated", "commit", "version", "sha", "tag", "tag_needed",
    }


# --- the tagging handoff ------------------------------------------------------


@pytest.mark.parametrize("annotated", [False, True])
def test_tag_is_not_needed_once_the_version_commit_is_tagged(
    forge: Forge, annotated: bool
) -> None:
    forge.branch("issue-1701", SURFACE_A, "fix: critics")
    forge.merge("issue-1701")
    commit = _outputs(forge.write())["commit"]
    if annotated:
        _git(forge.bare, "tag", "-a", "-m", "v0.11.1", "v0.11.1", commit)
    else:
        _git(forge.bare, "tag", "v0.11.1", commit)

    out = _outputs(forge.write())
    assert out["sha"] == commit
    assert out["tag_needed"] == "false"


def test_tag_on_another_commit_is_still_reported_for_tagging(forge: Forge) -> None:
    """The writer does not judge it. tag-on-version refuses to move a published tag."""
    forge.branch("issue-1701", SURFACE_A, "fix: critics")
    forge.merge("issue-1701")
    commit = _outputs(forge.write())["commit"]
    _git(forge.bare, "tag", "v0.11.1", forge.base)

    out = _outputs(forge.write())
    assert out["sha"] == commit and out["tag_needed"] == "true"


def test_only_the_current_version_is_reported_for_tagging(forge: Forge) -> None:
    """An older untagged version is not this script's to hand off.

    Its tag is requested from tag-on-version.yml directly. Routed through the
    writer, the request would wait in the writer's one concurrency group and
    be replaced by the run for the next push.
    """
    forge.branch("issue-1701", SURFACE_A, "fix: critics")
    forge.branch("issue-1702", SURFACE_B, "feat: memo")
    forge.merge("issue-1701")
    older = _outputs(forge.write())["commit"]
    forge.merge("issue-1702")

    result = forge.write()
    assert result.returncode == 0, result.stderr
    out = _outputs(result)
    assert out["version"] == "0.11.2" and out["sha"] == forge.tip() != older
    assert not [key for key in out if key.startswith("backfill")]

    refused = forge.write("--tag-target", older)
    assert refused.returncode == 2, refused.stdout
    assert "unknown argument" in refused.stderr


# --- usage --------------------------------------------------------------------


def test_unknown_argument_is_a_usage_error(forge: Forge) -> None:
    result = forge.write("--nope")
    assert result.returncode == 2
    assert "unknown argument" in result.stderr


def test_help_prints_the_header_without_leaking_code() -> None:
    result = subprocess.run(
        ["bash", str(SCRIPT), "--help"], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr
    for needle in ("--dry-run", "--repo", "--github-output", "Exit codes"):
        assert needle in result.stdout, f"--help must document {needle!r}"
    assert "set -euo pipefail" not in result.stdout
