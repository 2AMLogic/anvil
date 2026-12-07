"""Linked-install host mode: ``install.sh --host`` (issue #1561).

Linked mode installs Anvil once per machine under a link root and lets every
consumer resolve it through a channel, so an upgrade or a rollback is one
pointer move on the machine and nothing in any repo. These tests cover the
installer's host half -- ``L1`` (host install), ``L2`` (channels) and ``L4``
(consumer-independent payload) of ``2AMLogic/repo``'s
``INSTALLER-CONTRACT.md``. The consumer half (``--link``) is #1562; copy mode
is unchanged and stays covered by the other ``test_install_*.py`` modules.

Each spot-check the contract names is a test here:

* install twice; the second run reports the tree unchanged and
  ``find <root> -newer <marker>`` is empty;
* ``import anvil.lib`` from outside the source repo against a read-only tree,
  writing nothing beneath the link root;
* activate A, then B, then A; ``readlink <root>/anvil/<channel>`` names A's
  tree and no file under either tree changed;
* a missing or unwritable root exits non-zero with the exact one-time
  administration command, and ``sudo`` is never run;
* ``--dry-run`` prints the plan and changes nothing.

Read-only assertions share one install per root (module-scoped fixtures);
anything that mutates a tree installs its own.
"""

from __future__ import annotations

import os
import re
import shutil
import stat
import subprocess
import time
import tomllib
from pathlib import Path

import pytest
import yaml

from anvil.lib.testing import assert_ok, parse_frontmatter, tree_hash

REPO_ROOT = Path(__file__).resolve().parents[2]
INSTALLER = REPO_ROOT / "scripts" / "install-anvil.sh"
VERSION = (REPO_ROOT / "VERSION").read_text().strip()
# A second installed tree under the same link root, for channel moves. The
# installer only ever installs this checkout's VERSION, so the fixture copies
# the installed tree; activation only requires a version directory to exist.
SECOND_VERSION = "0.0.1"
LAYOUT_VERSION = 4
FRONTMATTER_RE = re.compile(r"^---\n(.*?)\n---(?:\n|$)", re.DOTALL)


def _uv_present() -> bool:
    """``uv`` on PATH is required to build the host ``.venv``."""

    return shutil.which("uv") is not None


def _is_root() -> bool:
    return hasattr(os, "geteuid") and os.geteuid() == 0


def _shipped_skills() -> list[str]:
    return sorted(p.parent.name for p in (REPO_ROOT / "anvil" / "skills").glob("*/SKILL.md"))


def _host(
    *args: str, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    """Run the installer in host mode (``-y --host <args>``) and capture output."""

    return subprocess.run(
        ["bash", str(INSTALLER), "-y", "--host", *args],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
        env=env,
        stdin=subprocess.DEVNULL,
    )


def _install(
    root: Path, *extra: str, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    """Install this checkout's VERSION into ``root`` without building a venv."""

    return _host(f"--root={root}", "--no-sync", *extra, env=env)


def _tree(root: Path, version: str = VERSION) -> Path:
    return root / "anvil" / "versions" / version


def _activate(root: Path, version: str, channel: str) -> subprocess.CompletedProcess[str]:
    return _host(f"--root={root}", "--activate", version, "--channel", channel)


def _channels(root: Path) -> dict[str, str]:
    """Every channel under ``<root>/anvil`` as ``name -> symlink target``."""

    tool_dir = root / "anvil"
    if not tool_dir.is_dir():
        return {}
    return {
        p.name: os.readlink(p) for p in sorted(tool_dir.iterdir()) if p.is_symlink()
    }


def _staging_leftovers(root: Path) -> list[str]:
    """Staging dirs a completed or refused run must never leave behind."""

    found = [str(p) for p in (root / "anvil").glob(".tmp-*")]
    versions = root / "anvil" / "versions"
    if versions.is_dir():
        found += [str(p) for p in versions.glob(".tmp-*")]
    return found


def _mark(root: Path) -> Path:
    """Stamp a file *now*, outside ``root``.

    Anything written under ``root`` afterwards is newer than it. The sleep
    covers file systems with one-second mtime granularity (macOS HFS+), where
    a write in the same second as the stamp would not register.
    """

    marker = root.parent / f"{root.name}.marker"
    marker.touch()
    time.sleep(1.1)
    return marker


def _newer_than(root: Path, marker: Path) -> list[str]:
    """Paths under ``root`` modified after ``marker`` (the contract's spot-check)."""

    found = subprocess.run(
        ["find", str(root), "-newer", str(marker)],
        capture_output=True,
        text=True,
        check=True,
    )
    return [line for line in found.stdout.splitlines() if line]


def _id(name: str) -> str:
    """``id -un`` / ``id -gn``: what the installer's administration command names."""

    return subprocess.run(
        ["id", f"-{name[0]}n"], capture_output=True, text=True, check=True
    ).stdout.strip()


def _fake_sudo(tmp_path: Path) -> tuple[Path, Path]:
    """A ``sudo`` that records being called and fails; nothing legitimate runs it."""

    bin_dir = tmp_path / "fake-bin"
    bin_dir.mkdir()
    call_log = tmp_path / "sudo-was-called"
    sudo = bin_dir / "sudo"
    sudo.write_text(f'#!/usr/bin/env bash\necho "$@" > "{call_log}"\nexit 99\n')
    sudo.chmod(0o755)
    return bin_dir, call_log


def _path_with(bin_dir: Path) -> dict[str, str]:
    env = dict(os.environ)
    env["PATH"] = f"{bin_dir}{os.pathsep}{env['PATH']}"
    return env


def _ensure_second_tree(root: Path) -> Path:
    second = _tree(root, SECOND_VERSION)
    if not second.exists():
        shutil.copytree(_tree(root), second)
    return second


def _clear_channels(root: Path) -> None:
    """Drop every channel symlink, so a test starts from a known pointer state."""

    for link in (root / "anvil").iterdir():
        if link.is_symlink():
            link.unlink()


def _version_rows(listed: subprocess.CompletedProcess[str]) -> dict[str, str]:
    """``--list`` output as ``version -> its whole row``."""

    return {
        line.split()[0]: line
        for line in listed.stdout.splitlines()
        if line.strip() and line.strip()[0].isdigit()
    }


# ---------------------------------------------------------------------------
# Shared installs
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def nosync_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("link-root")
    assert_ok(_install(root))
    return root


@pytest.fixture(scope="module")
def two_version_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A link root with this checkout's tree installed; tests add the second."""

    root = tmp_path_factory.mktemp("link-root-two")
    assert_ok(_install(root))
    return root


@pytest.fixture(scope="module")
def synced_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    if not _uv_present():
        pytest.skip("uv not on PATH")
    root = tmp_path_factory.mktemp("link-root-synced")
    assert_ok(_host(f"--root={root}"))
    return root


# ---------------------------------------------------------------------------
# L1 / L4 -- the version tree
# ---------------------------------------------------------------------------


def test_host_install_builds_the_consumer_independent_version_tree(
    nosync_root: Path,
) -> None:
    tree = _tree(nosync_root)

    assert (tree / "VERSION").read_text().strip() == VERSION
    assert (tree / "layout_version").read_text().strip() == str(LAYOUT_VERSION)

    # Importable package mirror in copy mode's Stage 5 + Stage 7 shape.
    pkg = tree / "anvil"
    assert (pkg / "__init__.py").is_file()
    assert (pkg / "lib" / "__init__.py").is_file()
    assert (pkg / "templates" / "voice" / "vocab.words.txt").is_file()
    assert (pkg / "skills" / "__init__.py").is_file()
    assert tree_hash(REPO_ROOT / "anvil" / "lib", exclude="__pycache__") == tree_hash(
        pkg / "lib"
    )

    # Every shipped skill, with its lib/ at both documented locations.
    skills = _shipped_skills()
    assert skills, "no skills found under anvil/skills/*/SKILL.md"
    assert sorted(p.name for p in (tree / "skills").iterdir()) == skills
    for skill in skills:
        src = REPO_ROOT / "anvil" / "skills" / skill
        body = tree / "skills" / skill
        assert (body / "SKILL.md").is_file(), skill
        if (src / "lib").is_dir():
            # The #743 direct-invocation path `skills/<name>/lib/<script>.py`.
            assert (body / "lib").is_dir(), skill
            assert tree_hash(src / "lib", exclude="__pycache__") == tree_hash(
                body / "lib"
            ), skill
            # The importable mirror `anvil.skills.<name>.lib.*`.
            assert tree_hash(src / "lib", exclude="__pycache__") == tree_hash(
                pkg / "skills" / skill / "lib"
            ), skill
        if (src / "__init__.py").is_file():
            assert (pkg / "skills" / skill / "__init__.py").is_file(), skill
        assert (tree / "claude-skills" / f"anvil-{skill}" / "SKILL.md").is_file(), skill
        assert (tree / "codex-skills" / f"anvil-{skill}" / "SKILL.md").is_file(), skill

    # roles/, scripts/ and agents/ mirror the source.
    assert tree_hash(REPO_ROOT / "anvil" / "roles", exclude="__pycache__") == tree_hash(
        tree / "roles"
    )
    resync = tree / "scripts" / "resync-installed.sh"
    assert resync.read_bytes() == (REPO_ROOT / "scripts" / "resync-installed.sh").read_bytes()
    assert stat.S_IMODE(resync.stat().st_mode) == 0o755
    agents = sorted(p.name for p in (tree / "agents").iterdir())
    assert agents == sorted(
        p.name for p in (REPO_ROOT / "anvil" / "agents").glob("anvil-*.md")
    )
    assert agents, "no anvil-*.md agents installed"
    for name in agents:
        assert (tree / "agents" / name).read_bytes() == (
            REPO_ROOT / "anvil" / "agents" / name
        ).read_bytes()

    # Nothing rendered for one consumer or one machine (L4), no venv under
    # --no-sync, and no staging dir left behind.
    assert not (tree / "install-metadata.json").exists()
    assert not (tree / ".install-local.json").exists()
    assert not (tree / ".venv").exists()
    assert not (tree / "uv.lock").exists()
    assert _staging_leftovers(nosync_root) == []


def test_host_guide_is_date_free_and_carries_no_foreign_tool_blocks(
    nosync_root: Path,
) -> None:
    guide = (_tree(nosync_root) / "CLAUDE.md").read_text()
    assert guide.startswith(
        f"<!-- Generated by install-anvil.sh -->\n"
        f"<!-- Anvil Version: {VERSION} -->\n\n"
    )
    # A date would make two machines' trees for one version differ (L1).
    assert "Install Date" not in guide
    # The source repo's own Loom / Repo Skills blocks describe that repo.
    assert not re.search(r"<!-- (BEGIN|END) [^>]+ -->", guide)
    assert "## Status of work" in guide
    assert len(guide.encode("utf-8")) < 24_000


def test_host_codex_shims_carry_the_real_skill_descriptions(nosync_root: Path) -> None:
    for skill in _shipped_skills():
        shim = _tree(nosync_root) / "codex-skills" / f"anvil-{skill}" / "SKILL.md"
        match = FRONTMATTER_RE.match(shim.read_text())
        assert match, f"{shim} has no frontmatter"
        meta = yaml.safe_load(match.group(1))
        assert meta["name"] == f"anvil-{skill}"
        if skill == "memo":
            text = shim.read_text()
            assert "## Direct phase routing" in text
            assert ".anvil/skills/memo/commands/memo-review.md" in text
        source = parse_frontmatter(
            (REPO_ROOT / "anvil" / "skills" / skill / "SKILL.md").read_text()
        )
        assert " ".join(str(meta["description"]).split()) == " ".join(
            str(source["description"]).split()
        ), skill


def test_host_pyproject_is_not_a_package_and_mirrors_the_source_deps(
    nosync_root: Path,
) -> None:
    text = (_tree(nosync_root) / "pyproject.toml").read_text()
    host = tomllib.loads(text)
    source = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text())

    # An editable install would bake the staging path into its finder module.
    assert host["tool"]["uv"]["package"] is False
    assert "build-system" not in host
    assert host["project"]["version"] == VERSION
    assert host["project"]["dependencies"] == source["project"]["dependencies"]
    source_extras = source["project"]["optional-dependencies"]
    for name, reqs in host["project"]["optional-dependencies"].items():
        assert name in source_extras, name
        assert sorted(reqs) == sorted(source_extras[name]), name


# ---------------------------------------------------------------------------
# C3 / L1 -- flag discipline
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["--skills=memo"], "--skills= is a copy-mode flag"),
        (["--force"], "--force is a copy-mode flag"),
        (["--fix-tracked"], "--fix-tracked is a copy-mode flag"),
    ],
)
def test_host_refuses_consumer_scoped_flags(
    tmp_path: Path, args: list[str], message: str
) -> None:
    root = tmp_path / "link-root"
    root.mkdir()
    result = _install(root, *args)
    assert result.returncode != 0, result.stdout
    assert message in result.stderr
    assert list(root.iterdir()) == []


def test_host_refuses_a_consumer_repository_argument(tmp_path: Path) -> None:
    root = tmp_path / "link-root"
    root.mkdir()
    consumer = tmp_path / "consumer"
    consumer.mkdir()
    (consumer / "keep").write_text("x")
    result = _host(f"--root={root}", "--no-sync", str(consumer))
    assert result.returncode != 0, result.stdout
    assert "--host takes no consumer repository argument" in result.stderr
    assert list(root.iterdir()) == []
    assert sorted(p.name for p in consumer.iterdir()) == ["keep"]


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["-y"], "target repository path required"),
        (["-y", "--root={root}"], "--root requires --host"),
        (["--list"], "--list requires --host"),
        (["--prune"], "--prune requires --host"),
        (["--activate", "1.2.3"], "--activate requires --host"),
        (["--channel", "stable"], "--channel requires --host"),
    ],
)
def test_yes_alone_never_implies_host(tmp_path: Path, args: list[str], message: str) -> None:
    """C3: writes outside a consumer stay behind their own explicit flag."""

    root = tmp_path / "link-root"
    root.mkdir()
    args = [a.format(root=root) for a in args]
    result = subprocess.run(
        ["bash", str(INSTALLER), *args],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
        stdin=subprocess.DEVNULL,
    )
    assert result.returncode != 0, result.stdout
    assert message in result.stderr
    assert list(root.iterdir()) == []


def test_host_rejects_inconsistent_channel_requests(tmp_path: Path) -> None:
    root = tmp_path / "link-root"
    root.mkdir()
    for args, message in [
        (["--activate", "1.2.3"], "--activate requires --channel"),
        (["--activate", "latest", "--channel", "stable"], "requires an installed X.Y.Z version"),
        (["--list", "--prune"], "mutually exclusive"),
        (["--list", "--channel", "stable"], "--channel is not valid with --list"),
        (["--channel", "../versions"], "invalid channel name"),
        (["--channel", "versions"], "invalid channel name"),
    ]:
        result = _host(f"--root={root}", *args)
        assert result.returncode != 0, args
        assert message in result.stderr, args
    assert list(root.iterdir()) == []


def test_host_refuses_a_relative_root(tmp_path: Path) -> None:
    # The link root must be the same absolute directory on every machine.
    result = _host("--root=link-root", "--dry-run")
    assert result.returncode != 0, result.stdout
    assert "--root must be an absolute path (got: 'link-root')" in result.stderr


def test_host_expands_a_tilde_root_and_normalizes_a_trailing_slash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    root = home / "tools"
    root.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    tree = root / "anvil" / "versions" / VERSION

    result = _host("--root=~/tools", "--no-sync", "--dry-run")
    assert_ok(result)
    assert f"version tree:     {tree}" in result.stdout

    result = _host(f"--root={root}/", "--no-sync", "--dry-run")
    assert_ok(result)
    assert f"version tree:     {tree}" in result.stdout
    assert list(root.iterdir()) == []


# ---------------------------------------------------------------------------
# L1 -- immutability
# ---------------------------------------------------------------------------


def test_repeat_run_reports_the_tree_unchanged_and_writes_nothing(
    tmp_path: Path, nosync_root: Path
) -> None:
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    env = dict(os.environ)
    env["TMPDIR"] = str(scratch)

    marker = _mark(nosync_root)
    before = tree_hash(_tree(nosync_root))
    result = _install(nosync_root, env=env)
    assert_ok(result)
    assert "byte-identical" in result.stdout
    assert tree_hash(_tree(nosync_root)) == before
    assert _newer_than(nosync_root, marker) == []
    # The comparison payload was staged outside the link root and cleaned up.
    assert list(scratch.iterdir()) == []
    assert _staging_leftovers(nosync_root) == []
    # Installing a version never activates it (L1 default channel: none).
    assert _channels(nosync_root) == {}


def test_repeat_run_refuses_a_differing_tree_without_mutating_it(tmp_path: Path) -> None:
    root = tmp_path / "link-root"
    root.mkdir()
    assert_ok(_install(root))
    guide = _tree(root) / "CLAUDE.md"
    guide.write_text(guide.read_text() + "\nlocal edit\n")

    marker = _mark(root)
    result = _install(root)
    assert result.returncode != 0, result.stdout
    assert "refusing to rewrite" in result.stderr
    assert "CLAUDE.md" in result.stderr and "differ" in result.stderr
    assert guide.read_text().endswith("\nlocal edit\n")
    assert _newer_than(root, marker) == []
    assert _staging_leftovers(root) == []


def test_repeat_run_refuses_a_no_sync_state_mismatch_without_mutating_it(
    tmp_path: Path,
) -> None:
    # A --no-sync tree re-run without --no-sync would have to add a .venv.
    root = tmp_path / "link-root"
    root.mkdir()
    assert_ok(_install(root))
    marker = _mark(root)
    result = _host(f"--root={root}")
    assert result.returncode != 0, result.stdout
    assert "was built with --no-sync" in result.stderr
    assert not (_tree(root) / ".venv").exists()
    assert _newer_than(root, marker) == []
    assert _staging_leftovers(root) == []


def test_repeat_run_refuses_no_sync_over_a_synced_tree_without_mutating_it(
    synced_root: Path,
) -> None:
    # ... and a synced tree re-run with --no-sync would have to remove one.
    marker = _mark(synced_root)
    result = _install(synced_root)
    assert result.returncode != 0, result.stdout
    assert "carries a .venv" in result.stderr
    assert (_tree(synced_root) / ".venv").is_dir()
    assert _newer_than(synced_root, marker) == []


def test_failed_venv_build_publishes_nothing_and_leaves_no_staging_tree(
    tmp_path: Path,
) -> None:
    root = tmp_path / "link-root"
    root.mkdir()
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    fake_bin = tmp_path / "fake-bin"
    fake_bin.mkdir()
    uv = fake_bin / "uv"
    uv.write_text("#!/usr/bin/env bash\necho 'simulated uv failure' >&2\nexit 1\n")
    uv.chmod(0o755)
    env = _path_with(fake_bin)
    env["TMPDIR"] = str(scratch)

    result = _host(f"--root={root}", env=env)
    assert result.returncode != 0, result.stdout
    assert "uv sync failed" in result.stderr
    assert not _tree(root).exists()
    assert _staging_leftovers(root) == []
    assert list(scratch.iterdir()) == []


# ---------------------------------------------------------------------------
# L1 -- the link root
# ---------------------------------------------------------------------------


def test_missing_root_reports_the_admin_command_and_never_runs_sudo(
    tmp_path: Path,
) -> None:
    fake_bin, call_log = _fake_sudo(tmp_path)
    root = tmp_path / "opt" / "agent-tools"
    result = _host(f"--root={root}", "--no-sync", env=_path_with(fake_bin))

    assert result.returncode != 0
    assert (
        f"sudo mkdir -p {root} && sudo chown {_id('user')}:{_id('group')} {root}"
        in result.stderr
    )
    assert "never runs sudo" in result.stderr
    assert not call_log.exists(), "the installer invoked sudo"
    assert not root.exists(), "the installer created the link root itself"


@pytest.mark.skipif(_is_root(), reason="root is not stopped by directory permissions")
def test_unwritable_root_reports_the_admin_command_and_never_runs_sudo(
    tmp_path: Path,
) -> None:
    fake_bin, call_log = _fake_sudo(tmp_path)
    root = tmp_path / "link-root"
    root.mkdir()
    root.chmod(0o555)
    try:
        result = _host(f"--root={root}", "--no-sync", env=_path_with(fake_bin))
    finally:
        root.chmod(0o755)

    assert result.returncode != 0
    assert (
        f"sudo mkdir -p {root} && sudo chown {_id('user')}:{_id('group')} {root}"
        in result.stderr
    )
    assert not call_log.exists(), "the installer invoked sudo"
    assert list(root.iterdir()) == []


def test_host_creates_the_tool_directories_under_a_writable_root(tmp_path: Path) -> None:
    root = tmp_path / "link-root"
    root.mkdir()
    assert_ok(_install(root))
    assert sorted(p.name for p in (root / "anvil").iterdir()) == ["versions"]
    assert (_tree(root) / "VERSION").read_text().strip() == VERSION


def test_host_install_is_not_stopped_by_a_symlinked_scratch_dir_or_root(
    tmp_path: Path,
) -> None:
    """#1560's symlink refusal guards copy mode's managed destinations only.

    A host install writes to its own staging tree and the link root, and
    either may sit behind a symlink: macOS routes $TMPDIR through the
    `/var` symlink, and `/opt/agent-tools` may itself be one. The shared
    copy helpers carry that guard, so it must stand down under --host.
    """

    real_scratch = tmp_path / "real-scratch"
    real_scratch.mkdir()
    scratch = tmp_path / "scratch"
    scratch.symlink_to(real_scratch, target_is_directory=True)
    real_root = tmp_path / "real-root"
    real_root.mkdir()
    root = tmp_path / "link-root"
    root.symlink_to(real_root, target_is_directory=True)
    env = dict(os.environ)
    env["TMPDIR"] = str(scratch)

    result = _install(root, env=env)

    assert_ok(result)
    assert "symlinked destination" not in result.stdout + result.stderr
    assert (_tree(real_root) / "VERSION").read_text().strip() == VERSION
    assert list(real_scratch.iterdir()) == []


# ---------------------------------------------------------------------------
# C4 -- --dry-run
# ---------------------------------------------------------------------------


def test_dry_run_prints_the_plan_and_writes_nothing(tmp_path: Path) -> None:
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    env = dict(os.environ)
    env["TMPDIR"] = str(scratch)
    root = tmp_path / "link-root"
    root.mkdir()

    result = _host(f"--root={root}", "--channel", "stable", "--dry-run", env=env)

    assert_ok(result)
    assert f"[dry-run]   version tree:     {_tree(root)}" in result.stdout
    assert f"skills/<name>/ x {len(_shipped_skills())}" in result.stdout
    assert f"channel stable: (none) -> versions/{VERSION}" in result.stdout
    assert "DRY-RUN: no files were written" in result.stdout
    # Copy-mode-only stages (the #1560 symlink pre-flight among them) never
    # run for a host install, which has no consumer to inspect.
    assert "symlinked managed destination" not in result.stdout + result.stderr
    assert list(root.iterdir()) == []
    assert list(scratch.iterdir()) == []


def test_dry_run_on_an_installed_tree_plans_no_write(tmp_path: Path, nosync_root: Path) -> None:
    # A repeat run with --channel would verify the tree and move the pointer;
    # the dry run only prints both.
    result = _install(nosync_root, "--channel", "stable", "--dry-run")
    assert_ok(result)
    assert "verifies it byte-identical and writes nothing" in result.stdout
    assert f"channel stable: (none) -> versions/{VERSION}" in result.stdout
    assert _channels(nosync_root) == {}

    result = _install(nosync_root, "--dry-run")
    assert_ok(result)
    assert "verifies it byte-identical and writes nothing" in result.stdout


def test_dry_run_on_a_missing_root_still_plans_and_writes_nothing(tmp_path: Path) -> None:
    root = tmp_path / "link-root"
    result = _host(f"--root={root}", "--dry-run")
    assert_ok(result)
    assert str(_tree(root)) in result.stdout
    assert f"sudo mkdir -p {root} && sudo chown {_id('user')}:{_id('group')} {root}" in (
        result.stderr
    )
    assert not root.exists()


# ---------------------------------------------------------------------------
# L2 -- channels
# ---------------------------------------------------------------------------


def test_installing_a_version_does_not_activate_it_unless_a_channel_is_named(
    tmp_path: Path,
) -> None:
    root = tmp_path / "link-root"
    root.mkdir()
    assert_ok(_install(root))
    assert _channels(root) == {}

    # --channel on a repeat run activates the verified tree.
    assert_ok(_install(root, "--channel", "canary"))
    assert _channels(root) == {"canary": f"versions/{VERSION}"}
    assert (root / "anvil" / "canary").resolve() == _tree(root).resolve()

    # --channel on a first install activates it too.
    fresh = tmp_path / "link-root-fresh"
    fresh.mkdir()
    assert_ok(_install(fresh, "--channel", "stable"))
    assert _channels(fresh) == {"stable": f"versions/{VERSION}"}


def test_activate_swaps_a_b_a_and_leaves_both_trees_untouched(two_version_root: Path) -> None:
    root = two_version_root
    _clear_channels(root)
    _ensure_second_tree(root)
    link = root / "anvil" / "stable"
    marker = _mark(root)

    for version in (SECOND_VERSION, VERSION, SECOND_VERSION):
        assert_ok(_activate(root, version, "stable"))
        assert os.readlink(link) == f"versions/{version}"
        assert link.resolve() == _tree(root, version).resolve()

    assert _newer_than(root / "anvil" / "versions", marker) == []
    assert _staging_leftovers(root) == []


def test_activating_an_unknown_version_fails_and_leaves_pointers_untouched(
    two_version_root: Path,
) -> None:
    root = two_version_root
    _clear_channels(root)
    _ensure_second_tree(root)
    assert_ok(_activate(root, SECOND_VERSION, "stable"))
    before = _channels(root)

    result = _activate(root, "9.9.9", "canary")
    assert result.returncode != 0, result.stdout
    assert "is not installed" in result.stderr
    assert _channels(root) == before
    assert _staging_leftovers(root) == []

    # The same request under --dry-run reports the failure rather than a plan.
    result = _host(f"--root={root}", "--activate", "9.9.9", "--channel", "canary", "--dry-run")
    assert result.returncode != 0, result.stdout
    assert _channels(root) == before


def test_activate_refuses_to_replace_a_non_symlink_channel_path(two_version_root: Path) -> None:
    root = two_version_root
    _clear_channels(root)
    occupied = root / "anvil" / "stable"
    occupied.mkdir()
    (occupied / "keep").write_text("x")
    try:
        result = _activate(root, VERSION, "stable")
        assert result.returncode != 0, result.stdout
        assert "not a symlink" in result.stderr
        assert (occupied / "keep").read_text() == "x"
    finally:
        shutil.rmtree(occupied)
    assert _staging_leftovers(root) == []


def test_list_prints_each_version_with_its_channels(two_version_root: Path) -> None:
    root = two_version_root
    _clear_channels(root)
    _ensure_second_tree(root)
    assert_ok(_activate(root, SECOND_VERSION, "stable"))
    assert_ok(_activate(root, VERSION, "canary"))
    assert_ok(_activate(root, VERSION, "qa"))

    result = _host(f"--root={root}", "--list")
    assert_ok(result)
    rows = {
        line.split()[0]: line
        for line in result.stdout.splitlines()
        if line.strip() and line.strip()[0].isdigit()
    }
    assert set(rows) == {SECOND_VERSION, VERSION}
    assert "stable" in rows[SECOND_VERSION]
    assert "canary" not in rows[SECOND_VERSION] and "qa" not in rows[SECOND_VERSION]
    assert "canary" in rows[VERSION] and "qa" in rows[VERSION]
    assert "stable" not in rows[VERSION]

    assert_ok(_activate(root, VERSION, "stable"))
    result = _host(f"--root={root}", "--list")
    assert_ok(result)
    assert f"{SECOND_VERSION}" in result.stdout and "(no channel)" in result.stdout


def test_list_on_a_root_with_nothing_installed_is_not_an_error(tmp_path: Path) -> None:
    root = tmp_path / "link-root"
    root.mkdir()
    result = _host(f"--root={root}", "--list")
    assert_ok(result)
    assert "no anvil version is installed" in result.stdout


def test_list_names_a_channel_pointing_at_a_missing_version(two_version_root: Path) -> None:
    root = two_version_root
    _clear_channels(root)
    second = _ensure_second_tree(root)
    assert_ok(_activate(root, SECOND_VERSION, "stable"))
    shutil.rmtree(second)

    result = _host(f"--root={root}", "--list")
    assert_ok(result)
    assert "channel stable points at a version that is not installed" in (
        result.stdout + result.stderr
    )
    assert f"versions/{SECOND_VERSION}" in result.stdout + result.stderr


def test_prune_removes_only_the_trees_no_channel_points_at(two_version_root: Path) -> None:
    root = two_version_root
    _clear_channels(root)
    second = _ensure_second_tree(root)
    assert_ok(_activate(root, VERSION, "stable"))

    marker = _mark(root)
    dry = _host(f"--root={root}", "--prune", "--dry-run")
    assert_ok(dry)
    assert f"[dry-run] remove {second}" in dry.stdout
    assert f"keeping v{VERSION} (stable)" in dry.stdout
    assert second.is_dir()
    assert _newer_than(root, marker) == []

    result = _host(f"--root={root}", "--prune")
    assert_ok(result)
    assert not second.exists()
    assert (_tree(root) / "VERSION").is_file()
    assert _channels(root) == {"stable": f"versions/{VERSION}"}

    result = _host(f"--root={root}", "--prune")
    assert_ok(result)
    assert "nothing to prune" in result.stdout
    assert (_tree(root) / "VERSION").is_file()


def test_prune_refuses_when_no_channel_points_at_any_version(two_version_root: Path) -> None:
    root = two_version_root
    _clear_channels(root)
    second = _ensure_second_tree(root)

    for extra in ([], ["--dry-run"]):
        result = _host(f"--root={root}", "--prune", *extra)
        assert result.returncode != 0, result.stdout
        assert "refusing to prune" in result.stderr
        assert second.is_dir()
        assert (_tree(root) / "VERSION").is_file()


# ---------------------------------------------------------------------------
# L2 -- a channel is whatever resolves to the tree, however it is spelled
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("target", "via_symlink"),
    [
        pytest.param("versions/./{v}", False, id="dot"),
        pytest.param("versions/{v}/", False, id="trailing-slash"),
        pytest.param("versions/../versions/{v}", False, id="dotdot"),
        pytest.param("{root}/anvil/versions/{v}", False, id="absolute"),
        pytest.param("{root}/anvil/versions/{v}", True, id="symlinked-root"),
    ],
)
def test_a_channel_counts_however_its_target_is_spelled(
    two_version_root: Path, tmp_path: Path, target: str, via_symlink: bool
) -> None:
    """#1566: --prune deletes every tree no channel resolves to, so the
    reference scan may not rely on the one spelling ``host_activate`` writes.

    A hand-made channel may spell the same directory with a ``.`` or ``..``
    segment, a trailing slash, an absolute path, or the physical path of a
    link root that ``--root`` reaches through a symlink.
    """

    root = two_version_root
    _clear_channels(root)
    second = _ensure_second_tree(root)
    tool_dir = root / "anvil"
    (tool_dir / "stable").symlink_to(f"versions/{VERSION}")
    (tool_dir / "keep").symlink_to(target.format(root=root, v=SECOND_VERSION))
    assert (tool_dir / "keep").is_dir()
    before = _channels(root)
    cli_root = tmp_path / "link-root"
    if via_symlink:
        cli_root.symlink_to(root, target_is_directory=True)
    else:
        cli_root = root

    listed = _host(f"--root={cli_root}", "--list")
    assert_ok(listed)
    rows = _version_rows(listed)
    assert "keep" in rows[SECOND_VERSION]
    assert "stable" in rows[VERSION]
    assert "not installed" not in listed.stdout + listed.stderr

    result = _host(f"--root={cli_root}", "--prune")
    assert_ok(result)
    assert f"keeping v{SECOND_VERSION} (keep)" in result.stdout
    assert f"keeping v{VERSION} (stable)" in result.stdout
    assert "nothing to prune" in result.stdout
    assert second.is_dir()
    assert (_tree(root) / "VERSION").is_file()
    assert _channels(root) == before


def test_channels_resolving_to_no_installed_version_neither_protect_nor_block_prune(
    two_version_root: Path, tmp_path: Path
) -> None:
    # The other direction of #1566: a channel whose target is gone, and one
    # that resolves to a directory that is no version tree, keep nothing from
    # --prune and do not stop it.
    root = two_version_root
    _clear_channels(root)
    second = _ensure_second_tree(root)
    tool_dir = root / "anvil"
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (tool_dir / "stable").symlink_to(f"versions/{VERSION}")
    (tool_dir / "dangling").symlink_to(tmp_path / "nowhere")
    (tool_dir / "outside").symlink_to(elsewhere)
    before = _channels(root)

    listed = _host(f"--root={root}", "--list")
    assert_ok(listed)
    assert "channel dangling points at a version that is not installed" in listed.stdout
    rows = _version_rows(listed)
    assert set(rows) == {SECOND_VERSION, VERSION}
    assert all("dangling" not in row and "outside" not in row for row in rows.values())

    result = _host(f"--root={root}", "--prune")
    assert_ok(result)
    assert f"removed {second}" in result.stdout
    assert not second.exists()
    assert (_tree(root) / "VERSION").is_file()
    assert elsewhere.is_dir()
    assert _channels(root) == before


# ---------------------------------------------------------------------------
# L4 -- the relocatable venv
# ---------------------------------------------------------------------------


def test_synced_tree_imports_from_outside_the_source_repo_and_writes_nothing(
    tmp_path: Path, synced_root: Path
) -> None:
    tree = _tree(synced_root)
    python = tree / ".venv" / "bin" / "python"
    outside = tmp_path / "unrelated"
    outside.mkdir()

    site = subprocess.run(
        [str(python), "-c", 'import sysconfig; print(sysconfig.get_paths()["purelib"])'],
        capture_output=True,
        text=True,
        cwd=outside,
    )
    assert_ok(site)
    site_dir = Path(site.stdout.strip()).resolve()
    venv = (tree / ".venv").resolve()
    assert site_dir.is_relative_to(venv)

    # `anvil` is resolved through a .pth naming the tree's final path, never
    # through an editable install of the staging dir.
    assert (site_dir / "anvil.pth").read_text().strip() == str(tree.resolve())
    assert not list(site_dir.glob("__editable__*anvil*"))
    activate = (tree / ".venv" / "bin" / "activate").read_text()
    assert f"VIRTUAL_ENV='{tree.resolve() / '.venv'}'" in activate
    staged = subprocess.run(
        ["grep", "-rlF", "-e", f".tmp-{VERSION}-", str(tree)], capture_output=True, text=True
    )
    assert staged.returncode == 1 and staged.stdout == "", staged.stdout

    subprocess.run(["chmod", "-R", "a-w", str(tree)], check=True)
    try:
        marker = _mark(synced_root)
        env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
        probe = (
            "import anvil, anvil.lib, pydantic, yaml;"
            " from anvil.lib.render_gate import gate;"
            " import anvil.skills.memo.lib.citation_coverage;"
            " print(anvil.__file__); print(pydantic.__file__); print(gate.__module__)"
        )
        imported = subprocess.run(
            [str(python), "-c", probe], capture_output=True, text=True, cwd=outside, env=env
        )
        assert_ok(imported)
        anvil_file, pydantic_file, gate_module = imported.stdout.strip().splitlines()
        assert Path(anvil_file).resolve() == (tree / "anvil" / "__init__.py").resolve()
        assert Path(pydantic_file).resolve().is_relative_to(venv)
        assert gate_module == "anvil.lib.render_gate.gate"

        # The documented direct-invocation path (#743) from an unrelated cwd.
        cli = subprocess.run(
            [str(python), str(tree / "skills" / "memo" / "lib" / "citation_coverage.py"), "--help"],
            capture_output=True,
            text=True,
            cwd=outside,
            env=env,
        )
        assert_ok(cli)

        assert _newer_than(synced_root, marker) == []
    finally:
        subprocess.run(["chmod", "-R", "u+w", str(tree)], check=True)


def test_synced_repeat_run_reports_the_tree_unchanged(synced_root: Path) -> None:
    marker = _mark(synced_root)
    result = _host(f"--root={synced_root}")
    assert_ok(result)
    assert "byte-identical" in result.stdout
    assert _newer_than(synced_root, marker) == []
