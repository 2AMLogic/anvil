"""Linked-install consumer mode: ``install.sh --link`` and ``--copy`` (issue #1562).

Linked mode installs Anvil once per machine under a link root (``--host``,
issue #1561) and lets every consumer resolve it through a channel, so an
upgrade or a rollback is one pointer move on the machine and nothing in any
repo. These tests cover the installer's consumer half -- ``L3`` (consumer
links), ``L4`` (read-only host tree), ``L5`` (tracked metadata), ``L7`` (mode
switching) and ``L8`` (what stays in the consumer) of ``2AMLogic/repo``'s
``INSTALLER-CONTRACT.md`` -- and the copy-to-linked-to-copy round trip. The
host half is ``test_install_host_channels.py``; copy mode is unchanged and
stays covered by the other ``test_install_*.py`` modules.

Each spot-check the contract names is a test here:

* ``git ls-files -s`` shows only mode ``120000`` entries for the payload, and
  the count equals the number the layout documents (31 at layout 3);
* the same version tree serves two scratch consumers, and after ``uv run
  --project .anvil`` in each -- against a ``chmod -R a-w`` tree -- ``find
  <link-root> -newer <marker>`` is empty;
* ``--link`` refuses, naming the files, when a directory it would replace
  holds anything Anvil did not ship or a file modified after install;
* ``--link --dry-run`` and ``--copy --dry-run`` print the plan, exit 0 and
  write nothing;
* switching between copy and linked mode leaves no mix behind, and the link
  root is never touched.

A channel tree must carry a ``.venv`` before anything links, so every test
that links shares one synced install (module-scoped, skipped without ``uv``,
the convention ``test_install_uv_runnable.py`` set). Anything that moves a
channel installs its own root; refusals that never reach the venv use a
``--no-sync`` root. ``uv`` is available where the suite runs in CI; without
it the linking tests skip with a clear reason rather than error.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import time
import tomllib
from pathlib import Path

import pytest

from anvil.lib.testing import assert_ok, tree_hash

REPO_ROOT = Path(__file__).resolve().parents[2]
INSTALLER = REPO_ROOT / "scripts" / "install-anvil.sh"
VERSION = (REPO_ROOT / "VERSION").read_text().strip()
# A second installed tree under the same link root, for channel moves. The
# installer only ever installs this checkout's VERSION, so the fixture copies
# the installed tree; activation only requires a version directory to exist.
SECOND_VERSION = "0.0.1"
CHANNEL = "stable"
# The skill `retired_root`'s channel has stopped shipping. `copy_consumer`
# installs it, so its body carries a recorded as-installed hash.
RETIRED_SKILL = "memo"
LAYOUT_VERSION = 4
DEFAULT_ROOT = "/opt/2amlogic"
# The six fixed links, as `consumer path -> channel subdirectory`. Both the
# per-skill Claude shims (.claude/skills/anvil-<skill>) and the per-skill
# Antigravity / Codex shims (.agents/skills/anvil-<skill>) are appended from the
# shipped skill set, which is what the channel ships too.
FIXED_LINKS = {
    ".anvil/anvil": "anvil",
    ".anvil/skills": "skills",
    ".anvil/roles": "roles",
    ".anvil/scripts": "scripts",
    ".anvil/.venv": ".venv",
    ".claude/agents/anvil": "agents",
}
METADATA_KEYS = {"mode", "link_root", "channel", "layout_version", "min_version"}
UV_IMPORT = (
    "import anvil.lib.critics, anvil.lib.review_schema, anvil.lib.rubric;"
    " print(anvil.lib.critics.__file__)"
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _uv_present() -> bool:
    return shutil.which("uv") is not None


def _shipped_skills() -> list[str]:
    return sorted(p.parent.name for p in (REPO_ROOT / "anvil" / "skills").glob("*/SKILL.md"))


def _shipped_agents() -> list[str]:
    return sorted(p.name for p in (REPO_ROOT / "anvil" / "agents").glob("anvil-*.md"))


def _link_count() -> int:
    return len(FIXED_LINKS) + 2 * len(_shipped_skills())


def _expected_links(root: Path, channel: str = CHANNEL) -> dict[str, str]:
    """Every link the layout writes, as `consumer-relative path -> readlink`."""

    out = {rel: str(root / "anvil" / channel / sub) for rel, sub in FIXED_LINKS.items()}
    for skill in _shipped_skills():
        out[f".claude/skills/anvil-{skill}"] = str(
            root / "anvil" / channel / "claude-skills" / f"anvil-{skill}"
        )
        out[f".agents/skills/anvil-{skill}"] = str(
            root / "anvil" / channel / "codex-skills" / f"anvil-{skill}"
        )
    return out


def _run(*args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    """Run the installer non-interactively (``-y <args>``) and capture output."""

    return subprocess.run(
        ["bash", str(INSTALLER), "-y", *args],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
        env=env,
        stdin=subprocess.DEVNULL,
    )


def _host(root: Path, *extra: str) -> subprocess.CompletedProcess[str]:
    return _run("--host", f"--root={root}", *extra)


def _link(root: Path, consumer: Path, *extra: str) -> subprocess.CompletedProcess[str]:
    return _run("--link", f"--root={root}", *extra, str(consumer))


def _copy(consumer: Path, *extra: str) -> subprocess.CompletedProcess[str]:
    """Copy mode with the explicit switch flag; ``--no-sync`` keeps it uv-free."""

    return _run("--copy", "--no-sync", *extra, str(consumer))


def _copy_install(consumer: Path, *extra: str) -> subprocess.CompletedProcess[str]:
    """Plain copy mode (no --copy), without building a venv."""

    return _run("--no-sync", *extra, str(consumer))


def _links(consumer: Path) -> dict[str, str]:
    """Every symlink under ``consumer`` as `relative path -> readlink`, never followed.

    ``os.walk(followlinks=False)`` lists a symlinked directory in ``dirnames``
    but does not descend into it, which is exactly the contract here.
    """

    out: dict[str, str] = {}
    for dirpath, dirnames, filenames in os.walk(consumer, followlinks=False):
        for name in sorted(dirnames) + sorted(filenames):
            path = Path(dirpath) / name
            if path.is_symlink():
                out[path.relative_to(consumer).as_posix()] = os.readlink(path)
    return out


def _snapshot(root: Path) -> dict[str, str]:
    """Map every entry under ``root`` to a stable descriptor; links never followed.

    A link that was replaced by a copy, re-pointed, or deleted is visible, and
    nothing written *through* a link into its target escapes the comparison
    (the target tree is snapshotted separately).
    """

    out: dict[str, str] = {}
    if not root.exists():
        return out
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames.sort()
        for name in sorted(dirnames) + sorted(filenames):
            path = Path(dirpath) / name
            rel = path.relative_to(root).as_posix()
            if path.is_symlink():
                out[rel] = f"symlink -> {os.readlink(path)}"
            elif path.is_dir():
                out[rel] = "<dir>"
            elif path.is_file():
                out[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
    return out


def _tree(root: Path, version: str = VERSION) -> Path:
    return root / "anvil" / "versions" / version


def _channels(root: Path) -> dict[str, str]:
    tool_dir = root / "anvil"
    if not tool_dir.is_dir():
        return {}
    return {p.name: os.readlink(p) for p in sorted(tool_dir.iterdir()) if p.is_symlink()}


def _root_state(root: Path) -> dict[str, object]:
    """What a host run could change at ``root``, whether or not it exists yet.

    The link root is shared with the other linked 2AM Logic tools, so on a
    provisioned machine it is already there and populated. Only
    ``<root>/anvil`` is the installer's to write, so only that is snapshotted.
    An absent directory and an empty one snapshot alike; the two flags tell
    them apart, so a root or tool directory created empty still shows.
    """

    tool_dir = root / "anvil"
    return {
        "root": root.exists(),
        "tool_dir": tool_dir.exists(),
        "tree": _snapshot(tool_dir),
    }


def _ensure_second_tree(root: Path) -> Path:
    second = _tree(root, SECOND_VERSION)
    if not second.exists():
        shutil.copytree(_tree(root), second, symlinks=True)
    return second


def _mark(root: Path) -> Path:
    """Stamp a file *now*, outside ``root``; anything written under it is newer.

    The sleep covers file systems with one-second mtime granularity.
    """

    marker = root.parent / f"{root.name}.marker"
    marker.touch()
    time.sleep(1.1)
    return marker


def _newer_than(root: Path, marker: Path) -> list[str]:
    found = subprocess.run(
        ["find", str(root), "-newer", str(marker)],
        capture_output=True,
        text=True,
        check=True,
    )
    return [line for line in found.stdout.splitlines() if line]


def _metadata(consumer: Path) -> dict:
    return json.loads((consumer / ".anvil" / "install-metadata.json").read_text())


def _git(consumer: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(consumer), *args], capture_output=True, text=True, check=True
    )


def _git_add_all(consumer: Path) -> None:
    _git(consumer, "init", "-q")
    _git(consumer, "-c", "user.email=t@e", "-c", "user.name=T", "add", "-A")


def _check_ignore(consumer: Path, rel: str) -> bool:
    """``git check-ignore`` without the raise: "not ignored" is a normal answer."""

    result = subprocess.run(
        ["git", "-C", str(consumer), "check-ignore", "-q", rel], capture_output=True
    )
    assert result.returncode in (0, 1), result.stderr
    return result.returncode == 0


def _tracked(consumer: Path) -> dict[str, str]:
    """``git ls-files -s`` as `path -> mode`."""

    out: dict[str, str] = {}
    for line in _git(consumer, "ls-files", "-s").stdout.splitlines():
        mode, _oid, _stage, path = line.split(maxsplit=3)
        out[path] = mode
    return out


# Consumer-owned content that must survive every link, re-link and --copy.
CONSUMER_EDITS = (".anvil/themes/starter/CONSUMER.txt", ".anvil/voice/CONSUMER.md")
CONSUMER_APPENDS = (".gitignore", ".anvil/.gitignore")


def _plant_consumer_edits(consumer: Path) -> dict[str, bytes]:
    for rel in CONSUMER_EDITS:
        (consumer / rel).parent.mkdir(parents=True, exist_ok=True)
        (consumer / rel).write_bytes(b"my notes\n")
    for rel in CONSUMER_APPENDS:
        with (consumer / rel).open("ab") as handle:
            handle.write(b"# consumer line -- keep me\n")
    return {rel: (consumer / rel).read_bytes() for rel in CONSUMER_EDITS + CONSUMER_APPENDS}


def _strip_recorded_hashes(consumer: Path) -> None:
    """Rewrite the copy manifest as a pre-#152 / pre-#490 legacy one."""

    manifest = consumer / ".anvil" / "install-metadata.json"
    legacy = json.loads(manifest.read_text())
    for key in ("skill_hashes", "lib_hash"):
        legacy.pop(key)
    manifest.write_text(json.dumps(legacy))


def _expected_links_without(root: Path, skill: str) -> dict[str, str]:
    """The layout of a channel that ships every skill of this checkout but ``skill``."""

    return {
        rel: target
        for rel, target in _expected_links(root).items()
        if not rel.endswith(f"/anvil-{skill}")
    }


def _assert_retired_skill_pruned(consumer: Path, root: Path) -> None:
    """The consumer is linked to ``root`` and nothing of ``RETIRED_SKILL`` is left in it."""

    assert _links(consumer) == _expected_links_without(root, RETIRED_SKILL)
    for rel in (
        f".anvil/skills/{RETIRED_SKILL}",
        f".claude/skills/anvil-{RETIRED_SKILL}",
        f".agents/skills/anvil-{RETIRED_SKILL}",
    ):
        assert not (consumer / rel).exists() and not (consumer / rel).is_symlink(), rel
    assert list((consumer / ".claude" / "agents").glob(f"anvil-{RETIRED_SKILL}-*.md")) == []
    # The skills the channel still ships resolve through the link.
    assert (consumer / ".anvil" / "skills" / "deck" / "SKILL.md").is_file()


# ---------------------------------------------------------------------------
# Shared installs
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def link_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A link root with this checkout's tree installed, venv included, on `stable`."""

    if not _uv_present():
        pytest.skip("uv not on PATH: a channel tree needs a .venv before it can be linked")
    root = tmp_path_factory.mktemp("link-root")
    assert_ok(_host(root, "--channel", CHANNEL))
    return root


@pytest.fixture(scope="module")
def nosync_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A ``--no-sync`` tree: for refusals that never reach the venv."""

    root = tmp_path_factory.mktemp("link-root-nosync")
    assert_ok(_host(root, "--no-sync", "--channel", CHANNEL))
    return root


@pytest.fixture(scope="module")
def retired_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A link root whose `stable` channel no longer ships ``RETIRED_SKILL``.

    Its own root, because the installed tree is narrowed in place: the skill's
    body, importable mirror, both registration shims and agent definitions are
    removed, which is what a release that retired the skill would ship. A
    ``--no-sync`` tree plus an empty ``.venv`` directory satisfies the channel
    check (the directory only has to exist to be linked); nothing that uses
    this root runs uv, so these tests do not need it either.
    """

    root = tmp_path_factory.mktemp("link-root-retired")
    assert_ok(_host(root, "--no-sync", "--channel", CHANNEL))
    tree = _tree(root)
    (tree / ".venv").mkdir()
    for rel in (
        f"skills/{RETIRED_SKILL}",
        f"anvil/skills/{RETIRED_SKILL}",
        f"claude-skills/anvil-{RETIRED_SKILL}",
        f"codex-skills/anvil-{RETIRED_SKILL}",
    ):
        shutil.rmtree(tree / rel)
    agents = list((tree / "agents").glob(f"anvil-{RETIRED_SKILL}-*.md"))
    assert agents, "the fixture expects the retired skill to ship agent definitions"
    for agent in agents:
        agent.unlink()
    return root


@pytest.fixture
def fresh_consumer(tmp_path: Path) -> Path:
    consumer = tmp_path / "consumer"
    consumer.mkdir()
    return consumer


@pytest.fixture
def copy_consumer(tmp_path: Path) -> Path:
    """A copy install of a strict skill subset, ready to be linked over."""

    consumer = tmp_path / "consumer"
    consumer.mkdir()
    assert_ok(_copy_install(consumer, "--skills=memo,deck"))
    return consumer


@pytest.fixture
def linked_consumer(tmp_path: Path, link_root: Path) -> Path:
    consumer = tmp_path / "consumer"
    consumer.mkdir()
    assert_ok(_link(link_root, consumer))
    return consumer


# ---------------------------------------------------------------------------
# L3 -- the layout
# ---------------------------------------------------------------------------


def test_link_writes_exactly_the_documented_links(link_root: Path, fresh_consumer: Path) -> None:
    result = _link(link_root, fresh_consumer)

    assert_ok(result)
    assert f"layout: {_link_count()} links" in result.stdout
    links = _links(fresh_consumer)
    assert links == _expected_links(link_root)
    assert len(links) == 54, "the documented count for layout_version 4"
    # Every target resolves to a directory of the channel tree.
    for rel, target in _expected_links(link_root).items():
        assert (fresh_consumer / rel).is_dir(), rel
        assert Path(target).is_dir(), target
    # No copy of the payload, no copy-mode guide or sidecar.
    assert not (fresh_consumer / ".anvil" / "CLAUDE.md").exists()
    assert not (fresh_consumer / ".anvil" / ".install-local.json").exists()
    assert (fresh_consumer / ".anvil" / "skills" / "memo" / "SKILL.md").is_file()
    assert (fresh_consumer / ".claude" / "skills" / "anvil-memo" / "SKILL.md").is_file()
    assert (fresh_consumer / ".agents" / "skills" / "anvil-memo" / "SKILL.md").is_file()
    assert not (fresh_consumer / ".agents" / "skills" / "anvil").exists()
    assert (fresh_consumer / ".claude" / "agents" / "anvil" / "anvil-memo-drafter.md").is_file()
    # Nothing under the link root moved.
    assert _channels(link_root)[CHANNEL] == f"versions/{VERSION}"


def test_links_commit_as_mode_120000_and_the_lock_file_stays_ignored(
    link_root: Path, fresh_consumer: Path
) -> None:
    assert_ok(_link(link_root, fresh_consumer))
    (fresh_consumer / ".anvil" / "uv.lock").write_text("version = 1\n")
    _git_add_all(fresh_consumer)

    tracked = _tracked(fresh_consumer)
    linked = {path for path, mode in tracked.items() if mode == "120000"}
    assert linked == set(_expected_links(link_root))
    assert len(linked) == _link_count()
    # Only the payload is linked; what stays in the consumer is a regular file.
    for rel in (".anvil/pyproject.toml", ".anvil/.gitignore", ".anvil/install-metadata.json"):
        assert tracked[rel] == "100644", rel
    # uv's lock file is ignored; the .venv link is not (a `.venv/` directory
    # pattern does not match a symlink), so the link itself is committable.
    assert ".anvil/uv.lock" not in tracked
    assert _check_ignore(fresh_consumer, ".anvil/uv.lock")
    assert not _check_ignore(fresh_consumer, ".anvil/.venv")


def test_link_defaults_to_the_stable_channel_and_the_documented_root(
    fresh_consumer: Path,
) -> None:
    # C4: with no --root the channel is looked up under /opt/2amlogic, the
    # root the contract names as the default, and the refusal says so.
    if Path(DEFAULT_ROOT, "anvil", CHANNEL).is_dir():
        pytest.skip(f"a channel is installed under {DEFAULT_ROOT} on this machine")
    result = _run("--link", "--dry-run", str(fresh_consumer))

    assert result.returncode != 0, result.stdout
    assert f"channel '{CHANNEL}' is not installed under {DEFAULT_ROOT}/anvil" in result.stderr
    assert f"install.sh --host --root {DEFAULT_ROOT} --channel {CHANNEL}" in result.stderr
    assert list(fresh_consumer.iterdir()) == []


def test_host_and_link_share_the_default_root(tmp_path: Path) -> None:
    # The default root is the real one, so it is absent on a machine with no
    # linked install and populated on one that has them (#1633). The dry run
    # has to leave it as it found it in either case.
    root = Path(DEFAULT_ROOT)
    before = _root_state(root)

    result = _host(root, "--dry-run")

    assert_ok(result)
    assert f"version tree:     {_tree(root)}" in result.stdout
    assert _root_state(root) == before


def test_help_documents_the_linked_mode() -> None:
    result = subprocess.run(
        ["bash", str(INSTALLER), "--help"], capture_output=True, text=True, check=True
    )
    assert "--link[=<channel>]" in result.stdout
    assert "--copy" in result.stdout
    assert f"--root <dir>        Link root (default {DEFAULT_ROOT})" in result.stdout
    assert "agent-tools" not in result.stdout


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["--link", "--skills=memo"], "--skills= is a copy-mode flag and is not valid with --link"),
        (["--link", "--force"], "--force is a copy-mode flag and is not valid with --link"),
        (
            ["--link", "--fix-tracked"],
            "--fix-tracked is a copy-mode flag and is not valid with --link",
        ),
        (["--link", "--no-sync"], "--no-sync is a copy-mode flag and is not valid with --link"),
        (
            ["--link", "--channel", "stable"],
            "--channel requires --host; with --link pass the channel",
        ),
        (["--link", "--activate", "1.2.3"], "--activate requires --host"),
        (["--link", "--list"], "--list requires --host"),
        (["--link", "--prune"], "--prune requires --host"),
        (["--link=versions"], "invalid channel name"),
        (["--link="], "--link= requires a channel name"),
        (["--link", "--host"], "mutually exclusive"),
        (["--link", "--copy"], "mutually exclusive"),
        (["--copy", "--host"], "mutually exclusive"),
        (["--link", "--root=relative/dir"], "--root must be an absolute path"),
    ],
)
def test_link_refuses_flags_that_do_not_apply(
    nosync_root: Path, fresh_consumer: Path, args: list[str], message: str
) -> None:
    before_root = tree_hash(_tree(nosync_root))
    root_args = [] if any(a.startswith("--root") for a in args) else [f"--root={nosync_root}"]

    result = _run(*args, *root_args, str(fresh_consumer))

    assert result.returncode != 0, result.stdout
    assert message in result.stderr, result.stderr
    assert list(fresh_consumer.iterdir()) == []
    assert tree_hash(_tree(nosync_root)) == before_root


def test_link_requires_a_consumer(nosync_root: Path) -> None:
    result = _run("--link", f"--root={nosync_root}")
    assert result.returncode != 0
    assert "target repository path required" in result.stderr


def test_copy_without_a_consumer_is_still_refused() -> None:
    result = _run("--copy")
    assert result.returncode != 0
    assert "target repository path required" in result.stderr


# ---------------------------------------------------------------------------
# L3 -- refusals, before the first write
# ---------------------------------------------------------------------------


def test_link_refuses_a_missing_channel_and_names_the_host_command(
    link_root: Path, fresh_consumer: Path
) -> None:
    (fresh_consumer / "keep").write_text("x")
    before = _snapshot(fresh_consumer)
    before_root = tree_hash(_tree(link_root))

    for extra in ([], ["--dry-run"]):
        result = _link(link_root, fresh_consumer, "--link=canary", *extra)
        assert result.returncode != 0, result.stdout
        assert "channel 'canary' is not installed" in result.stderr
        assert f"{link_root}/anvil/canary" in result.stderr
        assert "install.sh --host" in result.stderr and "--channel canary" in result.stderr
    assert _snapshot(fresh_consumer) == before
    assert tree_hash(_tree(link_root)) == before_root

    # A root with nothing under it at all names the root too.
    empty_root = fresh_consumer.parent / "empty-root"
    empty_root.mkdir()
    result = _link(empty_root, fresh_consumer)
    assert result.returncode != 0
    assert f"channel '{CHANNEL}' is not installed under {empty_root}/anvil" in result.stderr


def test_link_refuses_a_channel_tree_without_a_venv_or_a_layout_file(
    nosync_root: Path, fresh_consumer: Path
) -> None:
    # --no-sync leaves no .venv: the link would dangle, so nothing is linked.
    result = _link(nosync_root, fresh_consumer)
    assert result.returncode != 0, result.stdout
    assert "has no .venv/ directory" in result.stderr
    assert "--no-sync" in result.stderr
    assert list(fresh_consumer.iterdir()) == []

    # A tree with a venv but no layout_version file is refused the same way.
    tree = _tree(nosync_root)
    (tree / ".venv").mkdir()
    (tree / "layout_version").unlink()
    try:
        result = _link(nosync_root, fresh_consumer)
    finally:
        (tree / ".venv").rmdir()
        (tree / "layout_version").write_text(f"{LAYOUT_VERSION}\n")
    assert result.returncode != 0, result.stdout
    assert "layout_version" in result.stderr
    assert list(fresh_consumer.iterdir()) == []


def test_link_refuses_consumer_modified_skill_bodies_naming_each(
    link_root: Path, copy_consumer: Path
) -> None:
    for rel in (".anvil/skills/memo/SKILL.md", ".anvil/skills/deck/rubric.md"):
        with (copy_consumer / rel).open("a") as handle:
            handle.write("\nconsumer edit\n")
    before = _snapshot(copy_consumer)

    result = _link(link_root, copy_consumer)

    assert result.returncode != 0, result.stdout
    assert "refusing to link" in result.stderr
    assert ".anvil/skills/memo (consumer-modified since install" in result.stderr
    assert ".anvil/skills/deck (consumer-modified since install" in result.stderr
    assert _snapshot(copy_consumer) == before
    assert (copy_consumer / ".anvil" / "CLAUDE.md").is_file()


def test_link_refuses_a_consumer_added_skill_file_naming_it(
    link_root: Path, copy_consumer: Path
) -> None:
    # A file Anvil did not ship is not a modification (issue #1637), but a
    # linked skills directory has no place for it either: --link refuses and
    # names the file rather than deleting it with the copied directory --
    # from the recorded file list, and from the recorded hash alone for a
    # manifest written before the list existed.
    added = copy_consumer / ".anvil" / "skills" / "memo" / "voice.md"
    added.write_text("# house voice\n")
    manifest_path = copy_consumer / ".anvil" / "install-metadata.json"

    for pre_file_list in (False, True):
        if pre_file_list:
            legacy = json.loads(manifest_path.read_text())
            legacy.pop("skill_files")
            manifest_path.write_text(json.dumps(legacy))
        before = _snapshot(copy_consumer)

        result = _link(link_root, copy_consumer)

        assert result.returncode != 0, result.stdout
        assert "refusing to link" in result.stderr
        assert ".anvil/skills/memo/voice.md" in result.stderr
        assert "a file Anvil did not ship" in result.stderr
        assert "command not found" not in result.stderr
        assert "consumer-modified since install" not in result.stderr
        assert _snapshot(copy_consumer) == before


def test_link_refuses_a_consumer_symlink_in_a_skill_body(
    link_root: Path, copy_consumer: Path, tmp_path: Path
) -> None:
    voice = tmp_path / "house-voice.md"
    voice.write_text("house\n")
    added = copy_consumer / ".anvil" / "skills" / "memo" / "voice.md"
    added.symlink_to(voice)

    result = _link(link_root, copy_consumer)

    assert result.returncode != 0, result.stdout
    assert ".anvil/skills/memo/voice.md" in result.stderr
    assert added.is_symlink()


def test_link_refuses_a_lib_override_edit_naming_the_file(
    link_root: Path, copy_consumer: Path
) -> None:
    styles = copy_consumer / ".anvil" / "anvil" / "lib" / "memo" / "styles.css"
    styles.write_text(styles.read_text() + "\nbody { color: red }\n")
    before = _snapshot(copy_consumer)

    result = _link(link_root, copy_consumer)

    assert result.returncode != 0, result.stdout
    assert ".anvil/anvil/lib/memo/styles.css" in result.stderr
    assert "lib override asset" in result.stderr
    assert _snapshot(copy_consumer) == before


def test_link_refuses_foreign_files_naming_them(link_root: Path, copy_consumer: Path) -> None:
    foreign = (
        ".anvil/anvil/my_override.py",
        ".anvil/anvil/lib/custom/thing.py",
        ".anvil/roles/anvil-my-role.md",
        ".anvil/scripts/my-tool.sh",
        ".claude/skills/anvil-memo/NOTES.md",
        ".agents/skills/anvil-deck/NOTES.md",
        ".anvil/skills/my-own-doctype/SKILL.md",
    )
    for rel in foreign:
        path = copy_consumer / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("mine\n")
    before = _snapshot(copy_consumer)

    result = _link(link_root, copy_consumer)

    assert result.returncode != 0, result.stdout
    for rel in foreign:
        # A consumer-authored skill directory is named as the directory; every
        # loose file is named as the file.
        assert rel.removesuffix("/SKILL.md") in result.stderr, (rel, result.stderr)
    assert "a file Anvil did not ship" in result.stderr
    assert ".anvil/skills/my-own-doctype (a skill directory Anvil did not install)" in result.stderr
    assert "inside a registration directory" in result.stderr
    assert _snapshot(copy_consumer) == before
    assert not (set(_links(copy_consumer)) & set(_expected_links(link_root)))


def test_link_ignores_bytecode_cruft_in_a_copied_tree(
    link_root: Path, copy_consumer: Path
) -> None:
    for parent in (copy_consumer / ".anvil" / "roles", copy_consumer / ".anvil" / "anvil" / "lib"):
        pycache = parent / "__pycache__"
        pycache.mkdir()
        (pycache / "x.cpython-311.pyc").write_bytes(b"\x00")

    assert_ok(_link(link_root, copy_consumer))

    assert _links(copy_consumer) == _expected_links(link_root)


def test_link_accepts_an_untouched_legacy_copy_install_without_recorded_hashes(
    link_root: Path, copy_consumer: Path
) -> None:
    # A pre-#152 / pre-#490 manifest has no skill_hashes and no lib_hash. A
    # changed body is refused conservatively (exactly as copy mode would skip
    # it); an untouched one still links, because it is byte-identical to the
    # channel's copy.
    with (copy_consumer / ".anvil" / "skills" / "memo" / "SKILL.md").open("a") as handle:
        handle.write("\nlegacy edit\n")
    _strip_recorded_hashes(copy_consumer)
    result = _link(link_root, copy_consumer)
    assert result.returncode != 0, result.stdout
    assert ".anvil/skills/memo (differs from the channel's copy" in result.stderr

    assert_ok(_copy_install(copy_consumer, "--force", "--skills=memo,deck"))
    _strip_recorded_hashes(copy_consumer)
    assert_ok(_link(link_root, copy_consumer))
    assert _links(copy_consumer) == _expected_links(link_root)


def test_link_drops_registrations_of_skills_removed_upstream(
    link_root: Path, copy_consumer: Path
) -> None:
    # A skill anvil installed once but the channel no longer ships: its body
    # goes with the linked skills/ directory, and its registrations go too
    # (copy mode's Stage 7.6 prune), because the prior manifest proves anvil
    # installed them. The sibling-prefix agent is anvil's to prune as well.
    manifest = copy_consumer / ".anvil" / "install-metadata.json"
    data = json.loads(manifest.read_text())
    data["installed_skills"].append("zz-gone")
    manifest.write_text(json.dumps(data))
    leftovers = (
        Path(".anvil/skills/zz-gone/SKILL.md"),
        Path(".anvil/anvil/skills/zz-gone/lib/stale.py"),
        Path(".claude/skills/anvil-zz-gone/SKILL.md"),
        Path(".agents/skills/anvil-zz-gone/SKILL.md"),
        Path(".claude/agents/anvil-zz-gone-drafter.md"),
        Path(".claude/agents/anvil-zz-gone-provisional-drafter.md"),
    )
    for rel in leftovers:
        (copy_consumer / rel).parent.mkdir(parents=True, exist_ok=True)
        (copy_consumer / rel).write_text("stale\n")

    result = _link(link_root, copy_consumer)

    assert_ok(result)
    for rel in leftovers:
        assert not (copy_consumer / rel).exists() and not (copy_consumer / rel).is_symlink(), rel
    assert _links(copy_consumer) == _expected_links(link_root)


def test_link_refuses_an_edited_body_of_a_skill_the_channel_retired(
    retired_root: Path, copy_consumer: Path
) -> None:
    # The channel no longer ships the skill, so its copied body goes with the
    # skills/ directory the link replaces. An untouched body is anvil's to
    # prune; an edited one is the only copy of the consumer's work, so the
    # recorded as-installed hash is checked before the removal is approved.
    assert RETIRED_SKILL in _metadata(copy_consumer)["skill_hashes"]
    body = copy_consumer / ".anvil" / "skills" / RETIRED_SKILL / "SKILL.md"
    installed = body.read_bytes()
    body.write_bytes(installed + b"\nconsumer requirement\n")
    before = _snapshot(copy_consumer)

    for extra in (["--dry-run"], []):
        result = _link(retired_root, copy_consumer, *extra)

        assert result.returncode != 0, (extra, result.stdout)
        assert "refusing to link" in result.stderr
        assert f".anvil/skills/{RETIRED_SKILL} (consumer-modified since install" in result.stderr
        assert f"channel '{CHANNEL}' no longer ships this skill" in result.stderr
        # Only the edited body is named: the untouched one the channel still
        # ships is not an offender.
        assert ".anvil/skills/deck" not in result.stderr
        assert _snapshot(copy_consumer) == before, extra

    # The edit was the only obstacle: with the installed body back, the same
    # link goes through and prunes the retired skill.
    body.write_bytes(installed)
    assert_ok(_link(retired_root, copy_consumer))
    _assert_retired_skill_pruned(copy_consumer, retired_root)


def test_link_refuses_a_symlink_to_an_untouched_retired_skill(
    retired_root: Path, copy_consumer: Path
) -> None:
    assert RETIRED_SKILL in _metadata(copy_consumer)["skill_hashes"]
    rel = f".anvil/skills/{RETIRED_SKILL}"
    body = copy_consumer / rel
    saved = body.rename(copy_consumer / "saved-skill")
    body.symlink_to(saved, target_is_directory=True)
    before = _snapshot(copy_consumer)

    for extra in (["--dry-run"], []):
        result = _link(retired_root, copy_consumer, *extra)

        assert result.returncode != 0, (extra, result.stdout)
        assert f"{rel} (not a skill directory Anvil installed)" in result.stderr
        assert _snapshot(copy_consumer) == before, extra


def test_link_prunes_an_untouched_body_of_a_skill_the_channel_retired(
    retired_root: Path, copy_consumer: Path
) -> None:
    # The same retired skill, recorded hash and all, with its body exactly as
    # installed: the dry run plans the prune and writes nothing, and the apply
    # removes the body and every registration of it.
    assert RETIRED_SKILL in _metadata(copy_consumer)["skill_hashes"]
    before = _snapshot(copy_consumer)

    result = _link(retired_root, copy_consumer, "--dry-run")

    assert_ok(result)
    assert "the copied payload is unmodified" in result.stdout
    assert "replace .anvil/skills ->" in result.stdout
    for rel in (f".claude/skills/anvil-{RETIRED_SKILL}", f".agents/skills/anvil-{RETIRED_SKILL}"):
        assert f"remove {rel}/ (flat copy-mode registration" in result.stdout, rel
    assert (
        f"remove .claude/agents/anvil-{RETIRED_SKILL}-drafter.md (flat copy-mode registration"
        in result.stdout
    )
    assert _snapshot(copy_consumer) == before

    assert_ok(_link(retired_root, copy_consumer))
    _assert_retired_skill_pruned(copy_consumer, retired_root)


def test_link_leaves_a_consumer_agent_file_alone(link_root: Path, copy_consumer: Path) -> None:
    # An `anvil-*.md` file the channel does not ship, for a skill anvil never
    # installed, is not anvil's to remove.
    mine = copy_consumer / ".claude" / "agents" / "anvil-my-own-agent.md"
    mine.parent.mkdir(parents=True, exist_ok=True)
    mine.write_text("---\nname: anvil-my-own-agent\n---\n")

    assert_ok(_link(link_root, copy_consumer))

    assert mine.read_text() == "---\nname: anvil-my-own-agent\n---\n"
    assert _links(copy_consumer) == _expected_links(link_root)


def test_link_refuses_a_symlink_above_a_link_target(link_root: Path, fresh_consumer: Path) -> None:
    elsewhere = fresh_consumer.parent / "elsewhere"
    elsewhere.mkdir()
    (fresh_consumer / ".claude").symlink_to(elsewhere, target_is_directory=True)
    before = _snapshot(fresh_consumer)

    result = _link(link_root, fresh_consumer)

    assert result.returncode != 0, result.stdout
    assert "a symlink above" in result.stderr
    assert str(fresh_consumer / ".claude") in result.stderr
    assert _snapshot(fresh_consumer) == before
    assert list(elsewhere.iterdir()) == []


# ---------------------------------------------------------------------------
# L7 / L8 -- copy -> linked
# ---------------------------------------------------------------------------


def test_copy_to_linked_leaves_no_mixed_state(link_root: Path, copy_consumer: Path) -> None:
    assert_ok(_copy_install(copy_consumer, "--skills=memo,deck"))
    # Copy-only artifacts a real copy install carries.
    (copy_consumer / ".anvil" / "uv.lock").write_text("lock\n")
    venv = copy_consumer / ".anvil" / ".venv"
    venv.mkdir()
    (venv / "pyvenv.cfg").write_text("home = /nowhere\n")
    assert (copy_consumer / ".anvil" / "CLAUDE.md").is_file()
    assert (copy_consumer / ".anvil" / ".install-local.json").is_file()
    assert list((copy_consumer / ".claude" / "agents").glob("anvil-*.md"))
    for rel in (".claude/skills/anvil-memo", ".agents/skills/anvil-memo"):
        assert (copy_consumer / rel / "SKILL.md").is_file()
    edits = _plant_consumer_edits(copy_consumer)
    (copy_consumer / "CLAUDE.md").write_text("# Consumer notes\n\nkeep me\n")

    result = _link(link_root, copy_consumer)

    assert_ok(result)
    assert "the copied payload is unmodified" in result.stdout
    assert _links(copy_consumer) == _expected_links(link_root)
    # Copy-only artifacts and flat registrations are gone, and the copied
    # venv directory became the link: nothing copied is left at a linked path.
    for rel in (".anvil/.install-local.json", ".anvil/CLAUDE.md", ".anvil/uv.lock"):
        assert not (copy_consumer / rel).exists(), rel
    assert (copy_consumer / ".anvil" / ".venv").is_symlink()
    assert (venv / "pyvenv.cfg").read_text() != "home = /nowhere\n"  # the copy is gone
    codex_shims = list((copy_consumer / ".agents" / "skills").iterdir())
    assert sorted(p.name for p in codex_shims) == [f"anvil-{s}" for s in _shipped_skills()]
    assert all(p.is_symlink() for p in codex_shims)
    assert (copy_consumer / ".agents" / "skills" / "anvil-memo" / "SKILL.md").is_file()
    assert not (copy_consumer / ".agents" / "skills" / "anvil").exists()
    assert list((copy_consumer / ".claude" / "agents").glob("anvil-*.md")) == []
    assert len(list((copy_consumer / ".claude" / "agents" / "anvil").glob("anvil-*.md"))) > 0
    # Linked mode brings every skill, not the copied subset.
    shims = list((copy_consumer / ".claude" / "skills").iterdir())
    assert sorted(p.name for p in shims) == [f"anvil-{s}" for s in _shipped_skills()]
    assert all(p.is_symlink() for p in shims)
    # Consumer-owned content survived, and the copy-mode Anvil block became
    # the linked one without touching the rest of the file.
    assert (copy_consumer / "CLAUDE.md").read_text().startswith("# Consumer notes\n\nkeep me\n")
    for rel, content in edits.items():
        assert content in (copy_consumer / rel).read_bytes(), rel
    assert (copy_consumer / ".anvil" / ".gitignore").read_text().count("uv.lock\n") == 1


def test_marker_blocks_are_version_free_and_name_the_channel(
    link_root: Path, fresh_consumer: Path
) -> None:
    assert_ok(_link(link_root, fresh_consumer))

    for name in ("CLAUDE.md", "AGENTS.md"):
        text = (fresh_consumer / name).read_text()
        assert text.count("<!-- BEGIN ANVIL -->") == 1
        assert f"`{link_root}/anvil/{CHANNEL}/`" in text
        assert f"{link_root}/anvil/{CHANNEL}/CLAUDE.md" in text
        assert VERSION not in text, "the merged block must not state the Anvil version"
        assert "Install Date" not in text
    claude = (fresh_consumer / "CLAUDE.md").read_text()
    agents = (fresh_consumer / "AGENTS.md").read_text()
    assert "`/anvil:<skill>`" in claude and "`/anvil:<skill>`" not in agents
    assert ".agents/skills/anvil-<skill>/SKILL.md" in agents
    assert "/anvil-<skill>" in agents
    assert "$anvil-<skill>" in agents
    assert "`install-anvil.sh --copy .`" in claude


def test_consumer_scaffolds_and_gitignore_patterns_match_copy_mode(
    link_root: Path, tmp_path: Path
) -> None:
    linked, copied = tmp_path / "linked", tmp_path / "copied"
    linked.mkdir()
    copied.mkdir()
    assert_ok(_link(link_root, linked))
    assert_ok(_copy_install(copied))

    assert tree_hash(linked / ".anvil" / "themes") == tree_hash(copied / ".anvil" / "themes")
    assert tree_hash(linked / ".anvil" / "voice") == tree_hash(copied / ".anvil" / "voice")
    for pattern in ("*.local.md", "/.voice/", "**/*.vision/pages/", "**/*.vision/slides/"):
        assert pattern in (linked / ".gitignore").read_text()
        assert (linked / ".gitignore").read_text().count(pattern) == 1
    for pattern in ("__pycache__/", "*.py[cod]", ".venv/", "*.egg-info/", ".install-local.json"):
        assert pattern in (linked / ".anvil" / ".gitignore").read_text()
    assert "uv.lock" in (linked / ".anvil" / ".gitignore").read_text()
    assert "uv.lock" not in (copied / ".anvil" / ".gitignore").read_text()


# ---------------------------------------------------------------------------
# L5 -- tracked metadata, and the version-free pyproject (L4 / L8)
# ---------------------------------------------------------------------------


def test_link_metadata_records_the_channel_and_no_version(
    link_root: Path, fresh_consumer: Path
) -> None:
    assert_ok(_link(link_root, fresh_consumer))

    metadata = _metadata(fresh_consumer)
    assert set(metadata) == METADATA_KEYS
    assert metadata["mode"] == "linked"
    assert metadata["link_root"] == str(link_root)
    assert metadata["channel"] == CHANNEL
    assert metadata["layout_version"] == LAYOUT_VERSION
    assert metadata["min_version"] == VERSION
    text = (fresh_consumer / ".anvil" / "install-metadata.json").read_text()
    for forbidden in ("anvil_version", '"version"', '"commit"', "install_date", "anvil_source"):
        assert forbidden not in text, forbidden
    assert not (fresh_consumer / ".anvil" / ".install-local.json").exists()

    pyproject = (fresh_consumer / ".anvil" / "pyproject.toml").read_text()
    parsed = tomllib.loads(pyproject)
    assert parsed["project"]["version"] == "0.0.0"
    assert parsed["project"]["dependencies"] == []
    assert parsed["tool"]["uv"]["package"] is False
    assert VERSION not in pyproject


# ---------------------------------------------------------------------------
# L7 -- linked -> linked
# ---------------------------------------------------------------------------


def test_link_is_idempotent(link_root: Path, linked_consumer: Path) -> None:
    before = _snapshot(linked_consumer)

    result = _link(link_root, linked_consumer)

    assert_ok(result)
    assert "already linked" in result.stdout
    assert _snapshot(linked_consumer) == before


def test_relink_follows_the_channel_and_the_root(tmp_path: Path) -> None:
    if not _uv_present():
        pytest.skip("uv not on PATH: a channel tree needs a .venv before it can be linked")
    root = tmp_path / "link-root"
    root.mkdir()
    assert_ok(_host(root, "--channel", CHANNEL))
    consumer = tmp_path / "consumer"
    consumer.mkdir()
    assert_ok(_link(root, consumer))

    _ensure_second_tree(root)
    assert_ok(_host(root, "--activate", SECOND_VERSION, "--channel", "canary"))
    result = _link(root, consumer, "--link=canary")

    assert_ok(result)
    assert _links(consumer) == _expected_links(root, "canary")
    assert _metadata(consumer)["channel"] == "canary"
    assert f"`{root}/anvil/canary/`" in (consumer / "CLAUDE.md").read_text()

    # Back to stable, over its own existing links, without an error.
    assert_ok(_link(root, consumer))
    assert _links(consumer) == _expected_links(root)
    assert _metadata(consumer)["channel"] == CHANNEL

    # A different root re-points every link and is what the metadata records.
    other = tmp_path / "other-root"
    other.mkdir()
    assert_ok(_host(other, "--channel", CHANNEL))
    assert_ok(_link(other, consumer))
    assert _links(consumer) == _expected_links(other)
    assert _metadata(consumer)["link_root"] == str(other)


# ---------------------------------------------------------------------------
# L8 -- consumer-owned files across a channel upgrade
# ---------------------------------------------------------------------------


def test_nothing_in_the_consumer_changes_when_the_channel_moves(tmp_path: Path) -> None:
    if not _uv_present():
        pytest.skip("uv not on PATH: a channel tree needs a .venv before it can be linked")
    root = tmp_path / "link-root"
    root.mkdir()
    assert_ok(_host(root, "--channel", CHANNEL))
    consumer = tmp_path / "consumer"
    consumer.mkdir()
    assert_ok(_link(root, consumer))
    _plant_consumer_edits(consumer)
    (consumer / "CLAUDE.md").write_text((consumer / "CLAUDE.md").read_text() + "\nmy note\n")
    before = _snapshot(consumer)

    _ensure_second_tree(root)
    assert_ok(_host(root, "--activate", SECOND_VERSION, "--channel", CHANNEL))
    # An upgrade needs no re-run at all; one is harmless and changes nothing.
    assert_ok(_link(root, consumer))

    # Every consumer-owned file is byte-identical (no version anywhere) and
    # the links still name the channel, so the whole tree is unchanged while
    # what they resolve to moved to the other version.
    assert _snapshot(consumer) == before
    assert (consumer / ".anvil" / "skills").resolve() == _tree(root, SECOND_VERSION) / "skills"


# ---------------------------------------------------------------------------
# L7 -- linked -> copy
# ---------------------------------------------------------------------------


def test_copy_mode_refuses_a_linked_consumer_and_hints_at_copy(
    link_root: Path, linked_consumer: Path
) -> None:
    before = _snapshot(linked_consumer)
    before_root = tree_hash(_tree(link_root))

    for extra in ([], ["--force"]):
        result = _copy_install(linked_consumer, *extra)
        assert result.returncode != 0, result.stdout
        assert "refusing to install" in result.stderr
        assert "symlink" in result.stderr.lower()
        assert str(linked_consumer / ".anvil" / "anvil") + " -> " in result.stderr
        assert "re-run with --copy" in result.stderr
        assert "Stage 5:" not in result.stdout
    # --dry-run refuses rather than previewing a clean copy install (#1560).
    result = _run("--dry-run", "--no-sync", str(linked_consumer))
    assert result.returncode != 0
    assert _snapshot(linked_consumer) == before
    assert tree_hash(_tree(link_root)) == before_root


def test_copy_switches_back_to_a_pure_copy_tree_without_touching_the_link_root(
    link_root: Path, linked_consumer: Path
) -> None:
    edits = _plant_consumer_edits(linked_consumer)
    gitignore_before = (linked_consumer / ".anvil" / ".gitignore").read_bytes()
    before_root = tree_hash(_tree(link_root))
    marker = _mark(link_root)

    result = _copy(linked_consumer)

    assert_ok(result)
    assert "switching" in result.stdout and "linked payload removed" in result.stdout
    # Not one layout link is left; the payload is a copy again.
    assert not (set(_links(linked_consumer)) & set(_expected_links(link_root)))
    for rel in (".anvil/anvil", ".anvil/skills", ".anvil/roles", ".anvil/scripts"):
        assert (linked_consumer / rel).is_dir() and not (linked_consumer / rel).is_symlink(), rel
    assert not (linked_consumer / ".agents" / "skills" / "anvil").exists()
    assert not (linked_consumer / ".claude" / "agents" / "anvil").exists()
    assert (linked_consumer / ".anvil" / "CLAUDE.md").is_file()
    assert (linked_consumer / ".anvil" / ".install-local.json").is_file()
    flat_agents = (linked_consumer / ".claude" / "agents").glob("anvil-*.md")
    assert sorted(p.name for p in flat_agents) == _shipped_agents()
    codex_shims = list((linked_consumer / ".agents" / "skills").glob("anvil-*"))
    assert len(codex_shims) == len(_shipped_skills())
    metadata = _metadata(linked_consumer)
    assert "mode" not in metadata and metadata["anvil_version"] == VERSION
    assert metadata["layout_version"] == 2
    pyproject = tomllib.loads((linked_consumer / ".anvil" / "pyproject.toml").read_text())
    assert pyproject["project"]["version"] == VERSION
    assert pyproject["project"]["dependencies"]
    claude_md = (linked_consumer / "CLAUDE.md").read_text()
    assert "See `.anvil/CLAUDE.md` for the full guide" in claude_md
    # Consumer-owned files are exactly as they were, .anvil/.gitignore included.
    for rel, content in edits.items():
        assert content in (linked_consumer / rel).read_bytes(), rel
    assert (linked_consumer / ".anvil" / ".gitignore").read_bytes() == gitignore_before
    # The link root was neither written to nor changed.
    assert _newer_than(link_root, marker) == []
    assert tree_hash(_tree(link_root)) == before_root
    assert _channels(link_root) == {CHANNEL: f"versions/{VERSION}"}


def test_copy_with_skills_subset_removes_all_linked_symlinks_and_allows_plain_reinstall(
    link_root: Path, linked_consumer: Path
) -> None:
    before = _snapshot(linked_consumer)
    before_root = tree_hash(_tree(link_root))
    marker = _mark(link_root)

    # --dry-run plans removal of every layout symlink, not just the subset.
    dry = _run("--copy", "--dry-run", "--no-sync", "--skills=memo", str(linked_consumer))
    assert_ok(dry)
    for rel, target in _expected_links(link_root).items():
        assert f"remove linked symlink {rel} -> {target}" in dry.stdout, rel
    assert _snapshot(linked_consumer) == before

    # Real switch with --skills=memo leaves zero layout/channel symlinks and only memo copied.
    result = _copy(linked_consumer, "--skills=memo")
    assert_ok(result)
    assert not (set(_links(linked_consumer)) & set(_expected_links(link_root)))
    assert not any(str(link_root) in t for t in _links(linked_consumer).values())
    assert sorted(p.name for p in (linked_consumer / ".claude" / "skills").iterdir()) == [
        "anvil-help",
        "anvil-memo",
    ]
    assert all(not p.is_symlink() for p in (linked_consumer / ".claude" / "skills").iterdir())
    assert sorted(p.name for p in (linked_consumer / ".agents" / "skills").iterdir()) == [
        "anvil-help",
        "anvil-memo",
    ]
    assert all(not p.is_symlink() for p in (linked_consumer / ".agents" / "skills").iterdir())
    assert not (linked_consumer / ".agents" / "skills" / "anvil").exists()
    assert not (linked_consumer / ".claude" / "agents" / "anvil").exists()
    metadata = _metadata(linked_consumer)
    assert "mode" not in metadata and set(metadata["installed_skills"]) == {"memo", "help"}
    assert _newer_than(link_root, marker) == []
    assert tree_hash(_tree(link_root)) == before_root

    # Subsequent plain copy install succeeds cleanly without hitting stray links.
    assert_ok(_copy_install(linked_consumer))
    assert not any(str(link_root) in t for t in _links(linked_consumer).values())


def test_copy_removes_channel_link_for_skill_removed_upstream_while_refusing_stray(
    link_root: Path, tmp_path: Path
) -> None:
    # A channel that shipped a skill this checkout no longer carries leaves a
    # `.claude/skills/anvil-<old>` link pointing into that channel's
    # claude-skills/ dir; --copy removes it cleanly using the linked manifest.
    consumer = tmp_path / "consumer"
    consumer.mkdir()
    assert_ok(_link(link_root, consumer))
    removed_link = consumer / ".claude" / "skills" / "anvil-zz-gone"
    removed_link.symlink_to(
        link_root / "anvil" / CHANNEL / "claude-skills" / "anvil-zz-gone",
        target_is_directory=True,
    )
    removed_codex_link = consumer / ".agents" / "skills" / "anvil-zz-gone"
    removed_codex_link.symlink_to(
        link_root / "anvil" / CHANNEL / "codex-skills" / "anvil-zz-gone",
        target_is_directory=True,
    )
    assert_ok(_copy(consumer))
    assert not removed_link.exists() and not removed_link.is_symlink()
    assert not removed_codex_link.exists() and not removed_codex_link.is_symlink()
    assert not (set(_links(consumer)) & set(_expected_links(link_root)))
    assert not any(str(link_root) in t for t in _links(consumer).values())

    # A stray `.claude/skills/anvil-*` symlink pointing outside the channel is
    # NOT part of the linked layout and still refuses cleanly.
    consumer2 = tmp_path / "consumer2"
    consumer2.mkdir()
    assert_ok(_link(link_root, consumer2))
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    stray = consumer2 / ".claude" / "skills" / "anvil-my-custom"
    stray.symlink_to(elsewhere, target_is_directory=True)
    before = _snapshot(consumer2)

    result = _copy(consumer2)
    assert result.returncode != 0, result.stdout
    assert str(stray) in result.stderr
    assert _snapshot(consumer2) == before


def test_copy_still_refuses_a_symlink_that_is_not_part_of_the_linked_layout(
    link_root: Path, tmp_path: Path
) -> None:
    consumer = tmp_path / "consumer"
    consumer.mkdir()
    assert_ok(_link(link_root, consumer))
    shared = tmp_path / "shared"
    shared.mkdir()
    (shared / "SENTINEL").write_text("x")
    stray = consumer / ".anvil" / "themes" / "starter"
    shutil.rmtree(stray)
    stray.symlink_to(shared, target_is_directory=True)
    before = _snapshot(consumer)

    for extra in ([], ["--force"]):
        result = _copy(consumer, *extra)
        assert result.returncode != 0, result.stdout
        assert str(stray) in result.stderr
        assert _snapshot(consumer) == before
    assert [p.name for p in shared.iterdir()] == ["SENTINEL"]


def test_copy_on_a_consumer_that_was_never_linked_is_a_plain_copy_install(
    fresh_consumer: Path,
) -> None:
    result = _copy(fresh_consumer)

    assert_ok(result)
    assert "switching" not in result.stdout
    assert "mode" not in _metadata(fresh_consumer)
    assert (fresh_consumer / ".anvil" / "CLAUDE.md").is_file()
    # The payload is a copy: no layout path is a symlink.
    assert not (set(_links(fresh_consumer)) & set(_expected_links(Path("/never"))))
    assert (fresh_consumer / ".claude" / "skills" / "anvil-memo").is_dir()
    assert not (fresh_consumer / ".claude" / "skills" / "anvil-memo").is_symlink()


# ---------------------------------------------------------------------------
# C4 -- --dry-run
# ---------------------------------------------------------------------------


def test_link_dry_run_prints_the_plan_and_writes_nothing(link_root: Path, tmp_path: Path) -> None:
    consumer = tmp_path / "consumer"
    consumer.mkdir()
    marker = _mark(link_root)

    result = _run("--link", f"--root={link_root}", "--dry-run", str(consumer))

    assert_ok(result)
    assert f"links ({_link_count()}):" in result.stdout
    for rel, target in _expected_links(link_root).items():
        assert f"create  {rel} -> {target}" in result.stdout, rel
    assert "write .anvil/pyproject.toml" in result.stdout
    assert "write .anvil/install-metadata.json" in result.stdout
    assert "DRY-RUN: no files were written" in result.stdout
    assert list(consumer.iterdir()) == []
    assert _newer_than(link_root, marker) == []


def test_link_dry_run_over_a_copy_install_prints_the_switch_and_writes_nothing(
    link_root: Path, copy_consumer: Path
) -> None:
    before = _snapshot(copy_consumer)

    result = _run("--link", f"--root={link_root}", "--dry-run", str(copy_consumer))

    assert_ok(result)
    assert "replace .anvil/skills ->" in result.stdout
    assert "the copied payload directory is replaced by the link" in result.stdout
    assert "remove .anvil/CLAUDE.md (copy-mode artifact)" in result.stdout
    assert "replace .agents/skills/anvil-memo ->" in result.stdout
    assert (
        "remove .claude/agents/anvil-memo-drafter.md (flat copy-mode registration" in result.stdout
    )
    assert "replace existing Anvil block in AGENTS.md" in result.stdout
    assert _snapshot(copy_consumer) == before


def test_link_dry_run_still_refuses(link_root: Path, copy_consumer: Path) -> None:
    with (copy_consumer / ".anvil" / "skills" / "memo" / "SKILL.md").open("a") as handle:
        handle.write("\nedit\n")
    before = _snapshot(copy_consumer)

    result = _run("--link", f"--root={link_root}", "--dry-run", str(copy_consumer))

    assert result.returncode != 0, result.stdout
    assert ".anvil/skills/memo (consumer-modified since install" in result.stderr
    assert _snapshot(copy_consumer) == before


def test_copy_dry_run_prints_the_switch_plan_and_writes_nothing(
    link_root: Path, linked_consumer: Path
) -> None:
    before = _snapshot(linked_consumer)

    result = _run("--copy", "--dry-run", "--no-sync", str(linked_consumer))

    assert_ok(result)
    for rel, target in _expected_links(link_root).items():
        assert f"remove linked symlink {rel} -> {target}" in result.stdout, rel
    assert "remove linked .anvil/install-metadata.json" in result.stdout
    assert "remove linked .anvil/pyproject.toml" in result.stdout
    assert "[dry-run] install" in result.stdout  # the copy plan follows the switch
    assert "DRY-RUN: no files were written" in result.stdout
    assert _snapshot(linked_consumer) == before


# ---------------------------------------------------------------------------
# L4 -- the channel's venv serves every consumer, read-only
# ---------------------------------------------------------------------------


def test_uv_run_through_the_channel_writes_nothing_under_a_read_only_link_root(
    tmp_path: Path, link_root: Path
) -> None:
    consumers = []
    for name in ("one", "two"):
        consumer = tmp_path / name
        consumer.mkdir()
        assert_ok(_link(link_root, consumer))
        consumers.append(consumer)
    tree = _tree(link_root)
    subprocess.run(["chmod", "-R", "a-w", str(tree)], check=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
    try:
        marker = _mark(link_root)
        for consumer in consumers:
            imported = subprocess.run(
                ["uv", "run", "--project", ".anvil", "python", "-c", UV_IMPORT],
                capture_output=True,
                text=True,
                cwd=consumer,
                env=env,
            )
            assert_ok(imported)
            assert Path(imported.stdout.strip().splitlines()[-1]).resolve() == (
                tree / "anvil" / "lib" / "critics.py"
            ).resolve()
            # The one file uv writes lands in the consumer and is ignored.
            assert (consumer / ".anvil" / "uv.lock").is_file()
            _git_add_all(consumer)
            assert _check_ignore(consumer, ".anvil/uv.lock")

        # A documented skill CLI invocation, through the same link.
        cli = subprocess.run(
            [
                "uv",
                "run",
                "--project",
                ".anvil",
                "python",
                "-m",
                "anvil.lib.vocab_reminder",
                "--help",
            ],
            capture_output=True,
            text=True,
            cwd=consumers[0],
            env=env,
        )
        assert_ok(cli)

        assert _newer_than(link_root, marker) == []
    finally:
        subprocess.run(["chmod", "-R", "u+w", str(tree)], check=True)


def test_relink_and_copy_clean_legacy_depth2_agents_anvil_symlink(
    link_root: Path, tmp_path: Path
) -> None:
    """Upgrading from layout_version 3 cleans legacy ``.agents/skills/anvil`` link."""

    # Simulate a legacy layout-3 consumer: remove depth-1 .agents/skills/anvil-* links
    # and plant the old depth-2 .agents/skills/anvil -> codex-skills symlink.
    consumer1 = tmp_path / "legacy-relink"
    consumer1.mkdir()
    assert_ok(_link(link_root, consumer1))
    for p in list((consumer1 / ".agents" / "skills").glob("anvil-*")):
        p.unlink()
    legacy = consumer1 / ".agents" / "skills" / "anvil"
    legacy.symlink_to(link_root / "anvil" / CHANNEL / "codex-skills", target_is_directory=True)

    assert_ok(_link(link_root, consumer1))
    assert not legacy.exists() and not legacy.is_symlink()
    assert _links(consumer1) == _expected_links(link_root)

    # Same legacy layout-3 consumer switching back to copy mode via --copy.
    consumer2 = tmp_path / "legacy-copy"
    consumer2.mkdir()
    assert_ok(_link(link_root, consumer2))
    for p in list((consumer2 / ".agents" / "skills").glob("anvil-*")):
        p.unlink()
    legacy2 = consumer2 / ".agents" / "skills" / "anvil"
    legacy2.symlink_to(link_root / "anvil" / CHANNEL / "codex-skills", target_is_directory=True)

    assert_ok(_copy(consumer2))
    assert not legacy2.exists() and not legacy2.is_symlink()
    assert (consumer2 / ".agents" / "skills" / "anvil-memo" / "SKILL.md").is_file()
