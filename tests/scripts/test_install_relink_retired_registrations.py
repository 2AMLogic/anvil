"""Re-linking a linked consumer retires registrations the new channel dropped (issue #1618).

``install.sh --link`` derives its link set from the *destination* channel
(``scripts/README.md`` "The linked layout"), so re-linking an already-linked
consumer to a channel that ships fewer skills used to plan nothing for the
skills that went: ``.claude/skills/anvil-<skill>`` and
``.agents/skills/anvil-<skill>`` stayed behind, still resolving through the
*previous* channel while ``.anvil/skills`` had moved on. The command stayed
discoverable with no skill body behind it, and ``uninstall-anvil.sh`` then
refused the consumer, because a link that is not into the recorded channel is
not one it will remove.

The re-link now retires exactly the per-skill links Anvil itself wrote. The
ownership test is the link's own text against the *prior* manifest: a depth-one
``anvil-*`` symlink whose target is precisely
``<prior link_root>/anvil/<prior channel>/{claude,codex}-skills/<same name>``.
Reading only the link text means a dangling registration is recognised the same
way, and anything else at those paths -- a consumer's own symlink, a real
directory, a link into the channel under another name -- is left alone.

The fixture is a real ``--host --no-sync`` tree copied into two version trees:
``wide`` ships two skills, ``narrow`` ships one of them. An empty ``.venv``
satisfies the ``--link`` preflight (the convention ``test_uninstall_anvil.py``
set), so this module needs no ``uv``.
"""

from __future__ import annotations

import hashlib
import json
import os
import pty
import select
import shutil
import subprocess
from pathlib import Path

import pytest

from anvil.lib.testing import assert_ok, tree_hash

REPO_ROOT = Path(__file__).resolve().parents[2]
INSTALLER = REPO_ROOT / "scripts" / "install-anvil.sh"
UNINSTALLER = REPO_ROOT / "scripts" / "uninstall-anvil.sh"
VERSION = (REPO_ROOT / "VERSION").read_text().strip()

# Two channels over two scratch version trees: `wide` ships both skills,
# `narrow` only the one that survives the switch.
WIDE = "wide"
NARROW = "narrow"
WIDE_VERSION = "0.0.1"
NARROW_VERSION = "0.0.2"
KEPT_SKILL = "paper"
RETIRED_SKILL = "memo"
CHANNEL_SKILLS = {WIDE: (RETIRED_SKILL, KEPT_SKILL), NARROW: (KEPT_SKILL,)}
CHANNEL_VERSIONS = {WIDE: WIDE_VERSION, NARROW: NARROW_VERSION}
FIXED_LINKS = {
    ".anvil/anvil": "anvil",
    ".anvil/skills": "skills",
    ".anvil/roles": "roles",
    ".anvil/scripts": "scripts",
    ".anvil/.venv": ".venv",
    ".claude/agents/anvil": "agents",
}
# The two depth-one registrations of one skill, as `consumer directory ->
# channel subdirectory`.
REGISTRATION_DIRS = {".claude/skills": "claude-skills", ".agents/skills": "codex-skills"}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    """Run the installer non-interactively (``-y <args>``) and capture output."""

    return subprocess.run(
        ["bash", str(INSTALLER), "-y", *args],
        check=False,
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
        stdin=subprocess.DEVNULL,
    )


def _link(
    root: Path, consumer: Path, channel: str, *extra: str
) -> subprocess.CompletedProcess[str]:
    return _run(f"--link={channel}", f"--root={root}", *extra, str(consumer))


def _uninstall(
    consumer: Path, *extra: str, script: Path | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(script or consumer / ".anvil/scripts/uninstall-anvil.sh"), "--yes", *extra],
        check=False,
        capture_output=True,
        text=True,
        cwd=consumer,
        stdin=subprocess.DEVNULL,
    )


def _tree(root: Path, version: str) -> Path:
    return root / "anvil" / "versions" / version


def _keep_only(tree: Path, skills: tuple[str, ...]) -> None:
    """Prune a copied version tree down to ``skills``: bodies and both shim sets."""

    for body in (tree / "skills").iterdir():
        if body.is_dir() and body.name not in skills:
            shutil.rmtree(body)
    shims = {f"anvil-{skill}" for skill in skills}
    for sub in REGISTRATION_DIRS.values():
        for shim in (tree / sub).glob("anvil-*"):
            if shim.name not in shims:
                shutil.rmtree(shim)


def _build_root(root: Path) -> Path:
    """A link root holding the two scratch version trees, one channel on each.

    ``--host`` never creates the root itself (L1), so it is made here.
    """

    root.mkdir(exist_ok=True)
    assert_ok(_run("--host", "--no-sync", f"--root={root}"))
    installed = _tree(root, VERSION)
    for channel, version in CHANNEL_VERSIONS.items():
        tree = _tree(root, version)
        shutil.copytree(installed, tree, symlinks=True)
        (tree / ".venv").mkdir()
        (tree / "VERSION").write_text(f"{version}\n")
        _keep_only(tree, CHANNEL_SKILLS[channel])
        assert_ok(_run("--host", f"--root={root}", "--activate", version, "--channel", channel))
    return root


def _registrations(root: Path, channel: str, skill: str) -> dict[str, str]:
    """The two registration links of ``skill``, as `consumer path -> readlink`."""

    return {
        f"{parent}/anvil-{skill}": str(root / "anvil" / channel / sub / f"anvil-{skill}")
        for parent, sub in REGISTRATION_DIRS.items()
    }


def _expected_links(root: Path, channel: str, skills: tuple[str, ...]) -> dict[str, str]:
    """Every link the layout writes for ``skills``, as `consumer path -> readlink`."""

    out = {rel: str(root / "anvil" / channel / sub) for rel, sub in FIXED_LINKS.items()}
    for skill in skills:
        out.update(_registrations(root, channel, skill))
    return out


def _links(consumer: Path) -> dict[str, str]:
    """Every symlink under ``consumer`` as `relative path -> readlink`, never followed."""

    out: dict[str, str] = {}
    for dirpath, dirnames, filenames in os.walk(consumer, followlinks=False):
        for name in sorted(dirnames) + sorted(filenames):
            path = Path(dirpath) / name
            if path.is_symlink():
                out[path.relative_to(consumer).as_posix()] = os.readlink(path)
    return out


def _snapshot(root: Path) -> dict[str, str]:
    """Map every entry under ``root`` to a stable descriptor; links never followed."""

    out: dict[str, str] = {}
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


def _host_state(root: Path) -> dict[str, str]:
    """Both scratch version trees and every channel pointer of ``root``."""

    state = {version: tree_hash(_tree(root, version)) for version in CHANNEL_VERSIONS.values()}
    for entry in sorted((root / "anvil").iterdir()):
        if entry.is_symlink():
            state[f"channel:{entry.name}"] = os.readlink(entry)
    return state


def _metadata(consumer: Path) -> dict:
    return json.loads((consumer / ".anvil" / "install-metadata.json").read_text())


def _removal_line(rel: str, target: str) -> str:
    return f"remove {rel} -> {target} (retired registration"


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def two_channel_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """One link root for the module: ``wide`` ships two skills, ``narrow`` one."""

    return _build_root(tmp_path_factory.mktemp("link-root"))


@pytest.fixture
def wide_consumer(tmp_path: Path, two_channel_root: Path) -> Path:
    """A scratch consumer linked to the two-skill channel."""

    consumer = tmp_path / "consumer"
    consumer.mkdir()
    assert_ok(_link(two_channel_root, consumer, WIDE))
    assert _links(consumer) == _expected_links(two_channel_root, WIDE, CHANNEL_SKILLS[WIDE])
    return consumer


# ---------------------------------------------------------------------------
# The two-channel switch: dry-run, apply, uninstall
# ---------------------------------------------------------------------------


def test_relink_dry_run_reports_both_retired_registrations_and_writes_nothing(
    two_channel_root: Path, wide_consumer: Path
) -> None:
    before = _snapshot(wide_consumer)
    host_before = _host_state(two_channel_root)

    result = _link(two_channel_root, wide_consumer, NARROW, "--dry-run")

    assert_ok(result)
    for rel, target in _registrations(two_channel_root, WIDE, RETIRED_SKILL).items():
        assert _removal_line(rel, target) in result.stdout, rel
    # The skill the new channel still ships is re-pointed, not retired.
    for rel, target in _registrations(two_channel_root, NARROW, KEPT_SKILL).items():
        assert f"re-link {rel} -> {target}" in result.stdout, rel
        assert f"remove {rel} " not in result.stdout, rel
    assert "DRY-RUN: no files were written" in result.stdout
    assert _snapshot(wide_consumer) == before
    assert _host_state(two_channel_root) == host_before


def test_relink_removes_both_retired_registrations_and_uninstalls_cleanly(
    two_channel_root: Path, wide_consumer: Path
) -> None:
    host_before = _host_state(two_channel_root)

    result = _link(two_channel_root, wide_consumer, NARROW)

    assert_ok(result)
    # Exactly the narrow channel's layout: the kept skill routes through the
    # new channel and no link into the previous one survives.
    assert _links(wide_consumer) == _expected_links(
        two_channel_root, NARROW, CHANNEL_SKILLS[NARROW]
    )
    for rel in _registrations(two_channel_root, WIDE, RETIRED_SKILL):
        assert not os.path.lexists(wide_consumer / rel), rel
        assert f"removed {rel} (retired registration" in result.stdout, rel
    assert _metadata(wide_consumer)["channel"] == NARROW
    assert (wide_consumer / ".anvil" / "skills" / KEPT_SKILL / "SKILL.md").is_file()
    assert _host_state(two_channel_root) == host_before

    # A second run finds nothing left to retire.
    again = _link(two_channel_root, wide_consumer, NARROW)
    assert_ok(again)
    assert "retired registration" not in again.stdout

    # The uninstaller accepts the tree: every remaining link is into the
    # channel the manifest names.
    removed = _uninstall(wide_consumer)
    assert_ok(removed)
    assert _links(wide_consumer) == {}
    assert _host_state(two_channel_root) == host_before


@pytest.mark.parametrize("parent", REGISTRATION_DIRS)
def test_failed_registration_scan_preserves_the_linked_consumer(
    two_channel_root: Path, wide_consumer: Path, parent: str
) -> None:
    before = _snapshot(wide_consumer)
    directory = wide_consumer / parent
    mode = directory.stat().st_mode
    try:
        directory.chmod(0o300)
        if os.access(directory, os.R_OK):
            pytest.skip("this user can list a directory with no read permission")
        result = _link(two_channel_root, wide_consumer, NARROW)
    finally:
        directory.chmod(mode)

    assert result.returncode != 0, result.stdout
    assert parent in result.stderr
    assert _snapshot(wide_consumer) == before


def test_partial_destination_listing_leaves_the_linked_consumer_untouched(
    two_channel_root: Path, wide_consumer: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Simulate a directory read that reports an error after returning a valid entry.
    before = _snapshot(wide_consumer)
    real_find = shutil.which("find")
    assert real_find is not None
    monkeypatch.setenv("REAL_FIND", real_find)
    shims = two_channel_root / "anvil" / NARROW / "claude-skills"
    monkeypatch.setenv("PARTIAL_SCAN_DIR", str(shims.resolve()))
    find = tmp_path / "find"
    find.write_text(
        "#!/bin/sh\n"
        'if [ "$1" = "$PARTIAL_SCAN_DIR" ]; then\n'
        '    "$REAL_FIND" "$@"\n'
        "    exit 1\n"
        "fi\n"
        'exec "$REAL_FIND" "$@"\n'
    )
    find.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")

    result = _link(two_channel_root, wide_consumer, NARROW)

    assert result.returncode != 0, result.stdout
    assert str(shims) in result.stderr
    assert _snapshot(wide_consumer) == before


def test_relink_from_slash_root_uses_the_recorded_link_spelling(
    two_channel_root: Path, wide_consumer: Path
) -> None:
    # Recreate what --root=/ writes without needing a system-wide host install.
    manifest = wide_consumer / ".anvil/install-metadata.json"
    metadata = _metadata(wide_consumer)
    metadata["link_root"] = "/"
    manifest.write_text(json.dumps(metadata))
    for parent, sub in REGISTRATION_DIRS.items():
        link = wide_consumer / parent / f"anvil-{RETIRED_SKILL}"
        link.unlink()
        link.symlink_to(f"//anvil/{WIDE}/{sub}/{link.name}")

    assert_ok(_link(two_channel_root, wide_consumer, NARROW))
    assert _links(wide_consumer) == _expected_links(
        two_channel_root, NARROW, CHANNEL_SKILLS[NARROW]
    )


@pytest.mark.parametrize("root_name", ["Atelier Montréal", 'Tools "Studio"', r"Tools\Studio"])
def test_relink_decodes_manifest_strings_and_uninstalls(
    two_channel_root: Path, tmp_path: Path, root_name: str
) -> None:
    root = tmp_path / root_name
    shutil.copytree(two_channel_root, root, symlinks=True)
    consumer = tmp_path / "consumer"
    consumer.mkdir()
    assert_ok(_link(root, consumer, WIDE))
    assert _links(consumer) == _expected_links(root, WIDE, CHANNEL_SKILLS[WIDE])

    manifest = consumer / ".anvil/install-metadata.json"
    recorded = _metadata(consumer)
    assert recorded["link_root"] == str(root)
    # Another JSON writer may escape characters even when the decoded values
    # are unchanged. Ownership must depend on the values, not their spelling.
    encoded = json.dumps(recorded).replace('"linked"', r'"\u006cinked"')
    manifest.write_text(encoded.replace('"wide"', r'"\u0077ide"') + "\n")
    assert _metadata(consumer) == recorded
    _check_channel_scripts(consumer, root)
    before = _snapshot(consumer)
    host_before = _host_state(root)

    dry = _link(root, consumer, NARROW, "--dry-run")
    assert_ok(dry)
    for rel, target in _registrations(root, WIDE, RETIRED_SKILL).items():
        assert _removal_line(rel, target) in dry.stdout, rel
    assert _snapshot(consumer) == before

    assert_ok(_link(root, consumer, NARROW))
    assert _links(consumer) == _expected_links(root, NARROW, CHANNEL_SKILLS[NARROW])
    recorded = _metadata(consumer)
    assert recorded["link_root"] == str(root)
    assert recorded["channel"] == NARROW
    manifest.write_text(json.dumps(recorded) + "\n")
    assert_ok(_uninstall(consumer))
    assert _links(consumer) == {}
    assert _host_state(root) == host_before


def _legacy_consumer(root: Path, consumer: Path) -> Path:
    consumer.mkdir()
    assert_ok(_link(root, consumer, WIDE))
    manifest = consumer / ".anvil/install-metadata.json"
    # The 0.11.80 heredoc interpolated this path verbatim between JSON quotes.
    data = _metadata(consumer)
    text = json.dumps(data, indent=2).replace(json.dumps(str(root)), f'"{root}"')
    manifest.write_text(text + "\n")
    return consumer


@pytest.mark.parametrize(
    ("name", "compatible"),
    [(r"Tools\new", False), ('Tools "Studio"', False), ("Atelier Montréal", True)],
)
def test_relink_checks_the_destination_uninstallers_manifest_reader(
    two_channel_root: Path, tmp_path: Path, name: str, compatible: bool
) -> None:
    root = tmp_path / name
    shutil.copytree(two_channel_root, root, symlinks=True)
    scripts = root / "anvil" / NARROW / "scripts"
    (scripts / "read-linked-manifest.py").unlink()
    # The part of the 0.11.83 uninstall preview affected by the manifest writer:
    # it reads the literal field and checks links against the resulting channel.
    (scripts / "uninstall-anvil.sh").write_text(
        r"""#!/usr/bin/env bash
set -eu
[[ "$*" == "--yes --dry-run" ]]
consumer="${BASH_SOURCE[0]%/.anvil/scripts/*}"
manifest="$consumer/.anvil/install-metadata.json"
root="$(sed -n 's/^  "link_root": "\([^"]*\)".*/\1/p' "$manifest")"
channel="$(sed -n 's/^  "channel": "\([^"]*\)".*/\1/p' "$manifest")"
[[ "$(readlink "$consumer/.anvil/scripts")" == "${root%/}/anvil/$channel/scripts" ]]
"""
    )
    consumer = _legacy_consumer(root, tmp_path / "consumer")
    before = _snapshot(consumer)
    host_before = _host_state(root)

    for flags in [("--dry-run",), ()]:
        result = _link(root, consumer, NARROW, *flags)
        if compatible:
            assert_ok(result)
        else:
            assert result.returncode != 0, result.stdout
            assert f"channel '{NARROW}'" in result.stderr
            assert "uninstall" in result.stderr and "update" in result.stderr
        if flags or not compatible:
            assert _snapshot(consumer) == before

    expected = NARROW if compatible else WIDE
    assert _links(consumer) == _expected_links(root, expected, CHANNEL_SKILLS[expected])
    assert_ok(_uninstall(consumer, "--dry-run"))
    assert _host_state(root) == host_before


@pytest.mark.parametrize(
    ("name", "formatting"),
    [
        (r"Tools\new", "original"),
        (r"Tools\new", "crlf"),
        (r"Tools\new", "compact"),
        (r"Tools\Studio", "original"),
        ('Tools "Studio"', "original"),
    ],
)
def test_upgrade_from_legacy_manifest(
    two_channel_root: Path, tmp_path: Path, name: str, formatting: str
) -> None:
    root = tmp_path / name
    shutil.copytree(two_channel_root, root, symlinks=True)
    consumer = _legacy_consumer(root, tmp_path / "consumer")
    manifest = consumer / ".anvil/install-metadata.json"
    if formatting == "crlf":
        manifest.write_bytes(manifest.read_bytes().replace(b"\n", b"\r\n"))
    elif formatting == "compact":
        manifest.write_text(json.dumps(_metadata(consumer), separators=(",", ":"), sort_keys=True))
    before = _snapshot(consumer)
    host_before = _host_state(root)

    dry = _link(root, consumer, NARROW, "--dry-run")
    assert_ok(dry)
    for rel, target in _registrations(root, WIDE, RETIRED_SKILL).items():
        assert _removal_line(rel, target) in dry.stdout, rel
    assert_ok(_uninstall(consumer, "--dry-run"))
    assert _snapshot(consumer) == before

    assert_ok(_link(root, consumer, NARROW))
    assert _links(consumer) == _expected_links(root, NARROW, CHANNEL_SKILLS[NARROW])
    assert _metadata(consumer)["link_root"] == str(root)
    assert_ok(_uninstall(consumer))
    assert _links(consumer) == {}
    assert _host_state(root) == host_before


@pytest.mark.parametrize(
    ("name", "escape_slashes"), [(r"Tools\new", True), (r"Tools\u0061", False)]
)
def test_relink_recovers_a_legacy_root_after_its_spelling_was_rewritten(
    two_channel_root: Path, tmp_path: Path, name: str, escape_slashes: bool
) -> None:
    root = tmp_path / name
    shutil.copytree(two_channel_root, root, symlinks=True)
    consumer = _legacy_consumer(root, tmp_path / "consumer")
    manifest = consumer / ".anvil/install-metadata.json"
    text = json.dumps(json.loads(manifest.read_text()))
    if escape_slashes:
        text = text.replace("/", r"\/")
    manifest.write_text(text)
    assert json.loads(text)["link_root"] != str(root)
    before = _snapshot(consumer)
    host_before = _host_state(root)

    dry = _link(root, consumer, NARROW, "--dry-run")
    assert_ok(dry)
    for rel, target in _registrations(root, WIDE, RETIRED_SKILL).items():
        assert _removal_line(rel, target) in dry.stdout, rel
    assert _snapshot(consumer) == before

    assert_ok(_link(root, consumer, NARROW))
    assert _links(consumer) == _expected_links(root, NARROW, CHANNEL_SKILLS[NARROW])
    assert _metadata(consumer)["link_root"] == str(root)
    assert_ok(_uninstall(consumer))
    assert _links(consumer) == {}
    assert _host_state(root) == host_before


@pytest.mark.parametrize("evidence", ["conflicting", "absent"])
def test_ambiguous_compact_legacy_root_stops_before_writes(
    two_channel_root: Path, tmp_path: Path, evidence: str
) -> None:
    root = tmp_path / r"Tools\new"
    shutil.copytree(two_channel_root, root, symlinks=True)
    consumer = _legacy_consumer(root, tmp_path / "consumer")
    manifest = consumer / ".anvil/install-metadata.json"
    manifest.write_text(json.dumps(_metadata(consumer), separators=(",", ":")))
    if evidence == "conflicting":
        link = consumer / ".anvil/skills"
        link.unlink()
        # JSON decoding turns the legacy path's literal backslash-n into a newline.
        decoded_root = Path(str(root).replace(r"\n", "\n"))
        link.symlink_to(decoded_root / "anvil" / WIDE / "skills")
    else:
        for rel in FIXED_LINKS:
            (consumer / rel).unlink()
    before = _snapshot(consumer)

    for flags in [("--dry-run",), ()]:
        result = _link(root, consumer, NARROW, *flags)
        assert result.returncode != 0
        assert "link_root" in result.stderr
        assert _snapshot(consumer) == before


def _check_channel_scripts(consumer: Path, root: Path) -> None:
    before = _snapshot(consumer)
    resync = subprocess.run(
        [consumer / ".anvil/scripts/resync-installed.sh", "--dry-run"],
        cwd=consumer,
        capture_output=True,
        text=True,
        check=False,
    )
    assert_ok(resync)
    assert WIDE_VERSION in resync.stdout
    stale = subprocess.run(
        [REPO_ROOT / "scripts/check-install-staleness.sh", consumer, "--json"],
        cwd=consumer,
        capture_output=True,
        text=True,
        check=False,
    )
    assert_ok(stale)
    report = json.loads(stale.stdout)
    assert report["link_root"] == str(root)
    assert report["anvil_version"] == WIDE_VERSION
    assert report["uniformly_current"]
    assert _snapshot(consumer) == before


def test_channel_checks_work_with_an_installer_written_unicode_root(
    two_channel_root: Path, tmp_path: Path
) -> None:
    root = tmp_path / "Atelier Montréal"
    shutil.copytree(two_channel_root, root, symlinks=True)
    consumer = tmp_path / "consumer"
    consumer.mkdir()
    assert_ok(_link(root, consumer, WIDE))
    # Older channel scripts use the literal UTF-8 spelling as the path.
    assert str(root) in (consumer / ".anvil/install-metadata.json").read_text()
    _check_channel_scripts(consumer, root)


def test_uninstall_uses_the_recorded_slash_root_spelling(
    two_channel_root: Path, wide_consumer: Path
) -> None:
    manifest = wide_consumer / ".anvil/install-metadata.json"
    recorded = _metadata(wide_consumer)
    recorded["link_root"] = "/"
    manifest.write_text(json.dumps(recorded))
    for rel, target in _links(wide_consumer).items():
        link = wide_consumer / rel
        link.unlink()
        link.symlink_to(target.replace(str(two_channel_root) + "/anvil/", "//anvil/", 1))

    # The simulated //anvil host does not exist, so use the checkout entry point.
    assert_ok(_uninstall(wide_consumer, str(wide_consumer), script=UNINSTALLER))
    assert _links(wide_consumer) == {}


def test_relink_across_link_roots_reads_the_prior_manifests_root(
    two_channel_root: Path, wide_consumer: Path, tmp_path: Path
) -> None:
    # Channel pointers are relative (`versions/<version>`), so a copy of the
    # root is a second, independent link root.
    other = tmp_path / "other-root"
    shutil.copytree(two_channel_root, other, symlinks=True)
    host_before = _host_state(two_channel_root)

    result = _link(other, wide_consumer, NARROW)

    assert_ok(result)
    assert _links(wide_consumer) == _expected_links(other, NARROW, CHANNEL_SKILLS[NARROW])
    assert _metadata(wide_consumer)["link_root"] == str(other)
    assert _host_state(two_channel_root) == host_before


@pytest.mark.parametrize("destination", ["different-root", "decoded-root"])
def test_interrupted_cross_root_relink_with_ambiguous_legacy_manifest(
    two_channel_root: Path, tmp_path: Path, destination: str
) -> None:
    prior = tmp_path / r"Tools\u0061"
    shutil.copytree(two_channel_root, prior, symlinks=True)
    consumer = _legacy_consumer(prior, tmp_path / "consumer")
    recorded = _metadata(consumer)
    assert recorded["link_root"] == str(tmp_path / "Toolsa")
    root = Path(recorded["link_root"]) if destination == "decoded-root" else two_channel_root
    if destination == "decoded-root":
        shutil.copytree(two_channel_root, root, symlinks=True)

    # An older installer stopped after moving the fixed links and before
    # replacing the registrations or writing the destination manifest.
    for rel, sub in FIXED_LINKS.items():
        link = consumer / rel
        link.unlink()
        link.symlink_to(root / "anvil" / NARROW / sub)
    before = _snapshot(consumer)

    for flags in [("--dry-run",), ()]:
        result = _link(root, consumer, NARROW, *flags)
        assert result.returncode != 0, result.stdout
        assert "link_root" in result.stderr
        assert _snapshot(consumer) == before

    # With the original root explicitly recorded, the same partial switch
    # is recoverable, even though every fixed link now points elsewhere.
    recorded["link_root"] = str(prior)
    (consumer / ".anvil/install-metadata.json").write_text(json.dumps(recorded))
    dry = _link(root, consumer, NARROW, "--dry-run")
    assert_ok(dry)
    for rel, target in _registrations(prior, WIDE, RETIRED_SKILL).items():
        assert _removal_line(rel, target) in dry.stdout
    assert_ok(_link(root, consumer, NARROW))
    assert _links(consumer) == _expected_links(root, NARROW, CHANNEL_SKILLS[NARROW])
    assert_ok(_uninstall(consumer))


# ---------------------------------------------------------------------------
# Ownership controls
# ---------------------------------------------------------------------------


def test_relink_retires_a_dangling_registration_after_the_channel_itself_moved(
    tmp_path: Path,
) -> None:
    # An upgrade is one pointer move on the machine: the consumer's links keep
    # their text while the skill behind two of them is gone. The next explicit
    # --link over the SAME channel retires them by that text alone.
    root = _build_root(tmp_path / "link-root-moving")
    consumer = tmp_path / "consumer"
    consumer.mkdir()
    assert_ok(_link(root, consumer, WIDE))
    assert_ok(_run("--host", f"--root={root}", "--activate", NARROW_VERSION, "--channel", WIDE))
    dangling = _registrations(root, WIDE, RETIRED_SKILL)
    for rel in dangling:
        assert (consumer / rel).is_symlink() and not (consumer / rel).exists(), rel

    dry = _link(root, consumer, WIDE, "--dry-run")
    assert_ok(dry)
    for rel, target in dangling.items():
        assert _removal_line(rel, target) in dry.stdout, rel
    assert set(dangling) <= set(_links(consumer))

    assert_ok(_link(root, consumer, WIDE))

    assert _links(consumer) == _expected_links(root, WIDE, CHANNEL_SKILLS[NARROW])
    assert_ok(_uninstall(consumer))


def test_relink_leaves_consumer_owned_registrations_alone(
    two_channel_root: Path, wide_consumer: Path, tmp_path: Path
) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "SKILL.md").write_text("mine\n")
    channel_dir = two_channel_root / "anvil" / WIDE
    # A consumer's own symlink under the anvil- prefix, pointing outside the channel.
    own_link = wide_consumer / ".claude" / "skills" / "anvil-my-custom"
    own_link.symlink_to(elsewhere, target_is_directory=True)
    # A link INTO the previous channel that is not this registration's expected
    # target (another name; the other harness's shim directory): --link did not
    # write either, so neither is Anvil's to remove.
    borrowed = wide_consumer / ".claude" / "skills" / "anvil-borrowed"
    borrowed.symlink_to(
        channel_dir / "claude-skills" / f"anvil-{KEPT_SKILL}", target_is_directory=True
    )
    crossed = wide_consumer / ".agents" / "skills" / "anvil-crossed"
    crossed.symlink_to(channel_dir / "claude-skills" / "anvil-crossed", target_is_directory=True)
    # A real registration directory, and a consumer skill outside the prefix.
    own_dir = wide_consumer / ".agents" / "skills" / "anvil-local"
    own_dir.mkdir()
    (own_dir / "SKILL.md").write_text("local\n")
    unrelated = wide_consumer / ".claude" / "skills" / "team-notes"
    unrelated.mkdir()
    (unrelated / "SKILL.md").write_text("notes\n")
    kept = {
        path.relative_to(wide_consumer).as_posix()
        for path in (own_link, borrowed, crossed, own_dir, unrelated)
    }
    for parent, sub in REGISTRATION_DIRS.items():
        suffixed = wide_consumer / parent / "anvil-newline"
        suffixed.symlink_to(f"{channel_dir}/{sub}/{suffixed.name}\n")
        kept.add(suffixed.relative_to(wide_consumer).as_posix())
    before = {
        rel: desc
        for rel, desc in _snapshot(wide_consumer).items()
        if any(rel == keep or rel.startswith(f"{keep}/") for keep in kept)
    }
    host_before = _host_state(two_channel_root)

    dry = _link(two_channel_root, wide_consumer, NARROW, "--dry-run")
    assert_ok(dry)
    for rel in kept:
        assert f"remove {rel}" not in dry.stdout, rel

    result = _link(two_channel_root, wide_consumer, NARROW)

    assert_ok(result)
    after = _snapshot(wide_consumer)
    assert {rel: after.get(rel) for rel in before} == before
    assert (elsewhere / "SKILL.md").read_text() == "mine\n"
    # The registrations --link itself wrote for the retired skill still go.
    for rel in _registrations(two_channel_root, WIDE, RETIRED_SKILL):
        assert not os.path.lexists(wide_consumer / rel), rel
    assert _host_state(two_channel_root) == host_before


@pytest.mark.parametrize(
    "change", ["retarget-registrations", "move-destination", "relink-consumer"]
)
def test_relink_rechecks_plan_after_confirmation(
    two_channel_root: Path, tmp_path: Path, change: str
) -> None:
    root = tmp_path / "link-root"
    shutil.copytree(two_channel_root, root, symlinks=True)
    consumer = tmp_path / "consumer"
    consumer.mkdir()
    assert_ok(_link(root, consumer, WIDE))
    before = _snapshot(consumer)
    links = _registrations(root, WIDE, RETIRED_SKILL)
    master, slave = pty.openpty()
    try:
        with subprocess.Popen(
            [
                "bash",
                str(INSTALLER),
                f"--link={NARROW}",
                f"--root={root}",
                str(consumer),
            ],
            stdin=slave,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        ) as process:
            try:
                assert process.stdout is not None
                output = b""
                while b"Proceed? [y/N]" not in output:
                    assert select.select([process.stdout], [], [], 30)[0], output
                    chunk = os.read(process.stdout.fileno(), 4096)
                    assert chunk, output
                    output += chunk

                if change == "move-destination":
                    assert_ok(
                        _run(
                            "--host",
                            f"--root={root}",
                            "--activate",
                            WIDE_VERSION,
                            "--channel",
                            NARROW,
                        )
                    )
                elif change == "relink-consumer":
                    assert_ok(
                        _run(
                            "--host",
                            f"--root={root}",
                            "--activate",
                            WIDE_VERSION,
                            "--channel",
                            "other-wide",
                        )
                    )
                    assert_ok(_link(root, consumer, "other-wide"))
                    assert _metadata(consumer)["channel"] == "other-wide"
                    before = _snapshot(consumer)
                else:
                    for rel, target in links.items():
                        path = consumer / rel
                        path.unlink()
                        path.symlink_to(target + "\n")
                os.write(master, b"y\n")
                tail, _ = process.communicate(timeout=30)
                returncode = process.returncode
                output += tail
            finally:
                if process.poll() is None:
                    process.kill()
    finally:
        os.close(master)
        os.close(slave)

    if change == "move-destination":
        assert returncode != 0, output
        assert b"channel 'narrow' changed" in output and b"rerun --link" in output
        assert _snapshot(consumer) == before
        assert_ok(_link(root, consumer, NARROW))
        assert _links(consumer) == _expected_links(root, NARROW, CHANNEL_SKILLS[WIDE])
        assert_ok(_uninstall(consumer, "--dry-run"))
    elif change == "relink-consumer":
        assert returncode != 0, output
        assert b"rerun --link" in output
        assert _snapshot(consumer) == before
        assert _links(consumer) == _expected_links(root, "other-wide", CHANNEL_SKILLS[WIDE])
        assert_ok(_uninstall(consumer, "--dry-run"))
        assert_ok(_link(root, consumer, NARROW))
        assert _links(consumer) == _expected_links(root, NARROW, CHANNEL_SKILLS[NARROW])
        assert_ok(_uninstall(consumer))
    else:
        assert returncode == 0, output
        assert _metadata(consumer)["channel"] == NARROW
        for rel, target in links.items():
            assert os.readlink(consumer / rel) == target + "\n"


def test_leftovers_of_an_earlier_cross_channel_relink_go_after_a_round_trip(
    two_channel_root: Path, wide_consumer: Path
) -> None:
    # The state an installer without this fix left behind: the manifest already
    # records `narrow`, and the retired skill's links still point into `wide`.
    assert_ok(_link(two_channel_root, wide_consumer, NARROW))
    leftovers = _registrations(two_channel_root, WIDE, RETIRED_SKILL)
    for rel, target in leftovers.items():
        (wide_consumer / rel).symlink_to(target, target_is_directory=True)

    # Ownership is the PRIOR manifest's channel, not any channel under the
    # root: against `narrow` these are not provably Anvil's, so they stay.
    stay = _link(two_channel_root, wide_consumer, NARROW)
    assert_ok(stay)
    assert "retired registration" not in stay.stdout
    assert leftovers.items() <= _links(wide_consumer).items()

    # Re-linking to the previous channel adopts them; the way back retires them.
    assert_ok(_link(two_channel_root, wide_consumer, WIDE))
    assert _links(wide_consumer) == _expected_links(two_channel_root, WIDE, CHANNEL_SKILLS[WIDE])
    assert_ok(_link(two_channel_root, wide_consumer, NARROW))
    assert _links(wide_consumer) == _expected_links(
        two_channel_root, NARROW, CHANNEL_SKILLS[NARROW]
    )
    assert_ok(_uninstall(wide_consumer))


def test_relink_retires_nothing_when_the_prior_manifest_names_no_channel(
    two_channel_root: Path, wide_consumer: Path
) -> None:
    # Without the prior root and channel no link can be told from one of the
    # consumer's own, so the retired registrations stay rather than be guessed at.
    manifest = wide_consumer / ".anvil" / "install-metadata.json"
    recorded = json.loads(manifest.read_text())
    del recorded["channel"]
    manifest.write_text(json.dumps(recorded, indent=2) + "\n")

    result = _link(two_channel_root, wide_consumer, NARROW)

    assert_ok(result)
    links = _links(wide_consumer)
    for rel, target in _registrations(two_channel_root, WIDE, RETIRED_SKILL).items():
        assert links[rel] == target, rel
    assert "retired registration" not in result.stdout
