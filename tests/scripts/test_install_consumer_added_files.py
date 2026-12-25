"""A file the consumer adds under ``.anvil/skills/<skill>/`` is the consumer's (issue #1637).

Anvil documents per-project customization as "add a file inside the installed
skill directory" (``voice.md``, ``rubric.overrides.md``,
``rubrics/<venue>.yaml``, ``templates/<theme>.css``). The copy installer
hashed every file in that directory, so the first added file made the skill
read as consumer-modified: from then on every install skipped the skill's
body, and the only way forward, ``--force``, deleted the added file.

The installer now records the body files it wrote for each skill (the
manifest's ``skill_files``), hashes only those, and replaces only those: an
edited or deleted shipped file still skips the skill as before, a file Anvil
did not write is never hashed and never removed, and a consumer file at a
path a later release starts shipping counts as a modification.

The existing contract for edited shipped files is pinned by
``test_install_hash_upgrade.py``, which must pass unchanged; this module
covers what is new. Invocations go through the real installer, as in that
module.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from anvil.lib.testing import assert_ok

REPO_ROOT = Path(__file__).resolve().parents[2]
INSTALLER = REPO_ROOT / "scripts" / "install-anvil.sh"
STALENESS = REPO_ROOT / "scripts" / "check-install-staleness.sh"
SKILL = "memo"
# The documented drop-ins, plus an open-ended name in a directory of its own.
ADDED_FILES = {
    "voice.md": b"# house voice\n",
    "rubric.overrides.md": b"# house rubric\n",
    "templates/house-theme.css": b"/* house */\n",
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _run(*args: str, installer: Path = INSTALLER) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(installer), *args],
        capture_output=True,
        text=True,
        cwd=installer.parent.parent,
        stdin=subprocess.DEVNULL,
    )


def _install(target: Path, *extra: str, installer: Path = INSTALLER) -> subprocess.CompletedProcess[str]:
    return _run("-y", "--no-sync", *extra, str(target), installer=installer)


def _checkout(dst: Path) -> Path:
    """A second Anvil checkout the installer can install from.

    The installer resolves its source from its own path, so a copy of the
    tree stands in for "a later release".
    """

    dst.mkdir(parents=True)
    shutil.copytree(REPO_ROOT / "anvil", dst / "anvil", symlinks=True)
    for name in ("CLAUDE.md", "VERSION"):
        shutil.copy(REPO_ROOT / name, dst / name)
    (dst / "scripts").mkdir()
    shutil.copy(INSTALLER, dst / "scripts" / "install-anvil.sh")
    return dst


def _body(root: Path) -> Path:
    return root / "anvil" / "skills" / SKILL


def _skill(target: Path, name: str = SKILL) -> Path:
    return target / ".anvil" / "skills" / name


def _manifest_path(target: Path) -> Path:
    return target / ".anvil" / "install-metadata.json"


def _manifest(target: Path) -> dict:
    return json.loads(_manifest_path(target).read_text())


def _body_files(skill_dir: Path) -> list[str]:
    """Body files relative to the skill directory, the set the installer records."""

    out = []
    for path in sorted(skill_dir.rglob("*")):
        rel = path.relative_to(skill_dir)
        if (
            path.is_file()
            and rel.parts[0] != "lib"
            and "__pycache__" not in rel.parts
            and path.suffix != ".pyc"
            and path.name != ".DS_Store"
        ):
            out.append(rel.as_posix())
    return out


def _tree(root: Path) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def _add_consumer_files(target: Path) -> dict[str, bytes]:
    for rel, data in ADDED_FILES.items():
        path = _skill(target) / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return {rel: (_skill(target) / rel).read_bytes() for rel in ADDED_FILES}


def _assert_added_files_intact(target: Path) -> None:
    for rel, data in ADDED_FILES.items():
        path = _skill(target) / rel
        assert path.is_file(), f"consumer-added {rel} was removed"
        assert path.read_bytes() == data, f"consumer-added {rel} was changed"


def _staleness(target: Path) -> int:
    return subprocess.run(
        ["bash", str(STALENESS), str(target)], capture_output=True, text=True
    ).returncode


def _strip_file_lists(target: Path) -> None:
    """Rewrite the manifest in the shape written before ``skill_files`` existed."""

    path = _manifest_path(target)
    legacy = json.loads(path.read_text())
    legacy.pop("skill_files", None)
    path.write_text(json.dumps(legacy, indent=2) + "\n")


def _output(result: subprocess.CompletedProcess[str]) -> str:
    return result.stdout + result.stderr


# ---------------------------------------------------------------------------
# The manifest records what Anvil wrote
# ---------------------------------------------------------------------------


def test_fresh_install_records_the_shipped_file_list(tmp_path: Path) -> None:
    target = tmp_path / "consumer"
    target.mkdir()

    assert_ok(_install(target, f"--skills={SKILL}"))

    manifest = _manifest(target)
    recorded = manifest["skill_files"][SKILL]
    assert sorted(recorded) == _body_files(_skill(target)), (
        "skill_files does not list exactly the body files the installer wrote"
    )
    assert "SKILL.md" in recorded
    assert not any(path.startswith("lib/") for path in recorded), (
        "lib/ is unconditional code, not part of the recorded body"
    )
    # The recorded hash is the digest of exactly those files, so an install
    # that adds none reads the same as it did before this change.
    assert manifest["skill_hashes"][SKILL] == _shell_dir_hash(_skill(target))


def _shell_dir_hash(skill_dir: Path) -> str:
    inner = subprocess.run(
        "find . -type f -not -path \"./lib/*\" -not -path \"./lib\" "
        "-not -path '*/__pycache__/*' -not -name '*.pyc' -not -name '.DS_Store' "
        "-print0 | LC_ALL=C sort -z | xargs -0 shasum -a 256",
        shell=True,
        cwd=skill_dir,
        capture_output=True,
        text=True,
        check=True,
    )
    outer = subprocess.run(
        ["shasum", "-a", "256"], input=inner.stdout, capture_output=True, text=True, check=True
    )
    return outer.stdout.split()[0]


# ---------------------------------------------------------------------------
# A file Anvil did not write is not a modification
# ---------------------------------------------------------------------------


def test_consumer_added_files_do_not_freeze_the_skill(tmp_path: Path) -> None:
    target = tmp_path / "consumer"
    target.mkdir()

    assert_ok(_install(target, f"--skills={SKILL}"))
    _add_consumer_files(target)

    second = _install(target, f"--skills={SKILL}")

    assert_ok(second)
    out = _output(second)
    assert "skipped: consumer-modified" not in out, out
    assert "already installed and unchanged" in out, out
    assert f"keeps {len(ADDED_FILES)} consumer-added file(s)" in out, out
    manifest = _manifest(target)
    assert SKILL in manifest["installed_skills"]
    assert manifest["skipped_overrides"] == []
    _assert_added_files_intact(target)
    assert _staleness(target) == 0, _output(
        subprocess.run(["bash", str(STALENESS), str(target)], capture_output=True, text=True)
    )

    # A third run changes nothing: same manifest bytes, same files.
    manifest_before = _manifest_path(target).read_bytes()
    tree_before = _tree(target / ".anvil" / "skills")
    assert_ok(_install(target, f"--skills={SKILL}"))
    assert _manifest_path(target).read_bytes() == manifest_before
    assert _tree(target / ".anvil" / "skills") == tree_before


def test_consumer_added_files_survive_a_source_upgrade(tmp_path: Path) -> None:
    target = tmp_path / "consumer"
    target.mkdir()
    older = _checkout(tmp_path / "older")
    newer = _checkout(tmp_path / "newer")
    (_body(older) / "SKILL.md").write_text("<!-- release 1 -->\n")
    (_body(newer) / "SKILL.md").write_text("<!-- release 2 -->\n")
    shipped_new = _body(newer) / "commands" / "memo-house.md"
    shipped_new.write_text("<!-- shipped in release 2 -->\n")

    assert_ok(_install(target, f"--skills={SKILL}", installer=older / "scripts" / "install-anvil.sh"))
    added = _add_consumer_files(target)
    mtime_before = {
        rel: (_skill(target) / rel).stat().st_mtime_ns for rel in ("SKILL.md", *ADDED_FILES)
    }

    preview = _install(
        target,
        "--dry-run",
        f"--skills={SKILL}",
        installer=newer / "scripts" / "install-anvil.sh",
    )
    assert_ok(preview)
    assert (
        "[auto-upgrade (unmodified-since-install; "
        f"keeps {len(ADDED_FILES)} consumer-added file(s))]" in preview.stdout
    ), preview.stdout
    assert "skipped: consumer-modified" not in _output(preview)
    assert {
        rel: (_skill(target) / rel).stat().st_mtime_ns for rel in mtime_before
    } == mtime_before, "--dry-run wrote to the skill directory"

    upgrade = _install(target, f"--skills={SKILL}", installer=newer / "scripts" / "install-anvil.sh")

    assert_ok(upgrade)
    assert "skipped: consumer-modified" not in _output(upgrade)
    assert (_skill(target) / "SKILL.md").read_text() == "<!-- release 2 -->\n", (
        "the unmodified shipped body was not upgraded to release 2"
    )
    assert (_skill(target) / "commands" / "memo-house.md").read_text() == (
        "<!-- shipped in release 2 -->\n"
    )
    for rel, data in added.items():
        assert (_skill(target) / rel).read_bytes() == data, f"consumer-added {rel} did not survive"
    manifest = _manifest(target)
    assert SKILL in manifest["installed_skills"]
    assert "commands/memo-house.md" in manifest["skill_files"][SKILL]
    assert not (set(manifest["skill_files"][SKILL]) & set(ADDED_FILES)), (
        "consumer-added files were recorded as shipped"
    )
    assert sorted(manifest["skill_files"][SKILL]) == _body_files(_body(newer))


def test_upgrade_removes_a_file_the_new_source_retired_and_keeps_the_consumer_s(
    tmp_path: Path,
) -> None:
    target = tmp_path / "consumer"
    target.mkdir()
    older = _checkout(tmp_path / "older")
    newer = _checkout(tmp_path / "newer")
    retired = _body(older) / "assets" / "legacy" / "only.md"
    retired.parent.mkdir(parents=True)
    retired.write_text("<!-- retired in release 2 -->\n")

    assert_ok(_install(target, f"--skills={SKILL}", installer=older / "scripts" / "install-anvil.sh"))
    _add_consumer_files(target)
    assert (_skill(target) / "assets" / "legacy" / "only.md").is_file()

    assert_ok(_install(target, f"--skills={SKILL}", installer=newer / "scripts" / "install-anvil.sh"))

    assert not (_skill(target) / "assets" / "legacy" / "only.md").exists(), (
        "a file the previous install shipped and the new source retired was left behind"
    )
    assert not (_skill(target) / "assets").exists(), (
        "the directory that held only the retired file was left behind"
    )
    _assert_added_files_intact(target)
    assert (_skill(target) / "templates").is_dir()


def test_force_keeps_consumer_added_files(tmp_path: Path) -> None:
    target = tmp_path / "consumer"
    target.mkdir()

    assert_ok(_install(target, f"--skills={SKILL}"))
    _add_consumer_files(target)
    body = _skill(target) / "SKILL.md"
    shipped = body.read_bytes()
    body.write_bytes(shipped + b"\n<!-- consumer edit -->\n")

    skipped = _install(target, f"--skills={SKILL}")
    assert_ok(skipped)
    assert "skipped: consumer-modified .anvil/skills/memo" in _output(skipped)
    assert SKILL in _manifest(target)["skipped_overrides"]
    _assert_added_files_intact(target)

    forced = _install(target, "--force", f"--skills={SKILL}")

    assert_ok(forced)
    assert body.read_bytes() == shipped, "--force did not restore the consumer-edited shipped file"
    _assert_added_files_intact(target)
    manifest = _manifest(target)
    assert SKILL in manifest["installed_skills"]
    assert manifest["skipped_overrides"] == []


def test_a_deleted_shipped_file_still_skips_the_skill(tmp_path: Path) -> None:
    target = tmp_path / "consumer"
    target.mkdir()

    assert_ok(_install(target, f"--skills={SKILL}"))
    _add_consumer_files(target)
    rubric = _skill(target) / "rubric.md"
    assert rubric.is_file()
    rubric.unlink()

    second = _install(target, f"--skills={SKILL}")

    assert_ok(second)
    assert "skipped: consumer-modified .anvil/skills/memo" in _output(second)
    assert not rubric.exists(), "the installer rewrote a shipped file inside a skipped skill"
    assert SKILL in _manifest(target)["skipped_overrides"]
    _assert_added_files_intact(target)


def test_a_consumer_file_at_a_path_the_new_source_ships_is_a_modification(
    tmp_path: Path,
) -> None:
    target = tmp_path / "consumer"
    target.mkdir()
    newer = _checkout(tmp_path / "newer")
    colliding = _body(newer) / "templates" / "house-theme.css"
    colliding.parent.mkdir(parents=True, exist_ok=True)
    colliding.write_text("/* shipped */\n")

    assert_ok(_install(target, f"--skills={SKILL}"))
    added = _add_consumer_files(target)
    before = _tree(target / ".anvil" / "skills")

    preview = _install(
        target, "--dry-run", f"--skills={SKILL}", installer=newer / "scripts" / "install-anvil.sh"
    )
    assert_ok(preview)
    assert _tree(target / ".anvil" / "skills") == before, "--dry-run wrote to the skill bodies"

    skipped = _install(target, f"--skills={SKILL}", installer=newer / "scripts" / "install-anvil.sh")

    assert_ok(skipped)
    out = _output(skipped)
    assert "skipped: consumer-modified .anvil/skills/memo" in out, out
    assert "re-run with --force to overwrite" in out, out
    assert ".anvil/skills/memo/templates/house-theme.css" in out, (
        "the skip did not name the consumer file the new release collides with"
    )
    assert "now ships" in out, out
    assert _tree(target / ".anvil" / "skills") == before, (
        "a skipped install changed the skill bodies"
    )
    assert SKILL in _manifest(target)["skipped_overrides"]

    forced = _install(
        target, "--force", f"--skills={SKILL}", installer=newer / "scripts" / "install-anvil.sh"
    )

    assert_ok(forced)
    assert (_skill(target) / "templates" / "house-theme.css").read_text() == "/* shipped */\n"
    for rel in ("voice.md", "rubric.overrides.md"):
        assert (_skill(target) / rel).read_bytes() == added[rel]
    assert SKILL in _manifest(target)["installed_skills"]


# ---------------------------------------------------------------------------
# Installs made before the file list existed
# ---------------------------------------------------------------------------


def test_legacy_manifest_with_an_unmodified_body_upgrades_and_records_the_list(
    tmp_path: Path,
) -> None:
    target = tmp_path / "consumer"
    target.mkdir()
    newer = _checkout(tmp_path / "newer")
    (_body(newer) / "SKILL.md").write_text("<!-- release 2 -->\n")

    assert_ok(_install(target, f"--skills={SKILL}"))
    _strip_file_lists(target)
    assert "skill_files" not in _manifest(target)

    upgrade = _install(target, f"--skills={SKILL}", installer=newer / "scripts" / "install-anvil.sh")

    assert_ok(upgrade)
    assert "skipped: consumer-modified" not in _output(upgrade)
    assert (_skill(target) / "SKILL.md").read_text() == "<!-- release 2 -->\n"
    manifest = _manifest(target)
    assert SKILL in manifest["installed_skills"]
    assert sorted(manifest["skill_files"][SKILL]) == _body_files(_skill(target))


def test_legacy_manifest_with_an_added_file_upgrades_by_the_shipped_paths(
    tmp_path: Path,
) -> None:
    target = tmp_path / "consumer"
    target.mkdir()
    newer = _checkout(tmp_path / "newer")
    (_body(newer) / "SKILL.md").write_text("<!-- release 2 -->\n")

    assert_ok(_install(target, f"--skills={SKILL}"))
    added = _add_consumer_files(target)
    _strip_file_lists(target)

    upgrade = _install(target, f"--skills={SKILL}", installer=newer / "scripts" / "install-anvil.sh")

    assert_ok(upgrade)
    out = _output(upgrade)
    assert "skipped: consumer-modified" not in out, out
    assert "legacy install, no recorded hash" not in out, out
    assert (_skill(target) / "SKILL.md").read_text() == "<!-- release 2 -->\n"
    for rel, data in added.items():
        assert (_skill(target) / rel).read_bytes() == data, f"consumer-added {rel} did not survive"
    manifest = _manifest(target)
    assert SKILL in manifest["installed_skills"]
    assert not (set(manifest["skill_files"][SKILL]) & set(ADDED_FILES))


def test_legacy_manifest_with_an_edited_shipped_file_still_skips(
    tmp_path: Path,
) -> None:
    target = tmp_path / "consumer"
    target.mkdir()
    newer = _checkout(tmp_path / "newer")
    (_body(newer) / "SKILL.md").write_text("<!-- release 2 -->\n")

    assert_ok(_install(target, f"--skills={SKILL}"))
    _add_consumer_files(target)
    body = _skill(target) / "SKILL.md"
    edited = body.read_bytes() + b"\n<!-- consumer edit -->\n"
    body.write_bytes(edited)
    _strip_file_lists(target)

    skipped = _install(target, f"--skills={SKILL}", installer=newer / "scripts" / "install-anvil.sh")

    assert_ok(skipped)
    out = _output(skipped)
    assert "skipped: consumer-modified .anvil/skills/memo" in out, out
    assert "legacy install, no recorded hash" not in out, out
    assert body.read_bytes() == edited

    forced = _install(
        target, "--force", f"--skills={SKILL}", installer=newer / "scripts" / "install-anvil.sh"
    )

    assert_ok(forced)
    assert body.read_text() == "<!-- release 2 -->\n"
    # An install that cannot say which files it wrote removes none: --force
    # overwrites the paths the source ships and leaves the rest.
    _assert_added_files_intact(target)
    assert SKILL in _manifest(target)["installed_skills"]


def test_force_on_a_tree_with_no_manifest_keeps_the_paths_the_source_does_not_ship(
    tmp_path: Path,
) -> None:
    target = tmp_path / "consumer"
    target.mkdir()
    foreign = _skill(target) / "SKILL.md"
    foreign.parent.mkdir(parents=True)
    foreign.write_text("Consumer-owned memo instructions.\n")
    kept = _skill(target) / "notes.md"
    kept.write_text("mine\n")

    result = _install(target, "--force", f"--skills={SKILL}")

    assert_ok(result)
    assert kept.read_text() == "mine\n"
    assert SKILL in _manifest(target)["installed_skills"]
    assert "notes.md" not in _manifest(target)["skill_files"][SKILL]


def test_skipped_skill_carries_its_file_list_forward(tmp_path: Path) -> None:
    target = tmp_path / "consumer"
    target.mkdir()

    assert_ok(_install(target, f"--skills={SKILL}"))
    recorded = _manifest(target)["skill_files"][SKILL]
    body = _skill(target) / "SKILL.md"
    body.write_bytes(body.read_bytes() + b"\n<!-- consumer edit -->\n")

    assert_ok(_install(target, f"--skills={SKILL}"))

    manifest = _manifest(target)
    assert SKILL in manifest["skipped_overrides"]
    assert manifest["skill_files"][SKILL] == recorded, (
        "a skipped skill lost its recorded file list; the next install could no "
        "longer tell a consumer file from a shipped one"
    )
    assert SKILL in manifest["skill_hashes"]


# ---------------------------------------------------------------------------
# Matching content, type transitions and symlinks
# ---------------------------------------------------------------------------


def _installer(checkout: Path) -> Path:
    return checkout / "scripts" / "install-anvil.sh"


def test_a_matching_consumer_file_is_not_adopted_and_later_removed(tmp_path: Path) -> None:
    target = tmp_path / "consumer"
    target.mkdir()
    ships = _checkout(tmp_path / "ships")
    retires = _checkout(tmp_path / "retires")
    (_body(ships) / "templates" / "compact").write_text("same bytes\n")

    assert_ok(_install(target, f"--skills={SKILL}"))
    mine = _skill(target) / "templates" / "compact"
    mine.write_text("same bytes\n")

    second = _install(target, f"--skills={SKILL}", installer=_installer(ships))

    assert_ok(second)
    assert "skipped: consumer-modified .anvil/skills/memo" in _output(second)
    assert "templates/compact" not in _manifest(target)["skill_files"][SKILL]

    assert_ok(_install(target, f"--skills={SKILL}", installer=_installer(retires)))
    assert mine.read_text() == "same bytes\n"

    forced = _install(target, "--force", f"--skills={SKILL}", installer=_installer(ships))
    assert_ok(forced)
    assert "templates/compact" in _manifest(target)["skill_files"][SKILL]


def _dir_to_file(tmp_path: Path) -> tuple[Path, Path, Path]:
    target = tmp_path / "consumer"
    target.mkdir()
    older = _checkout(tmp_path / "older")
    newer = _checkout(tmp_path / "newer")
    nested = _body(older) / "templates" / "compact" / "deep" / "default.md"
    nested.parent.mkdir(parents=True)
    nested.write_text("old\n")
    (_body(newer) / "templates" / "compact").write_text("new\n")
    assert_ok(_install(target, f"--skills={SKILL}", installer=_installer(older)))
    return target, newer, _skill(target) / "templates" / "compact"


def test_a_shipped_directory_can_become_a_file(tmp_path: Path) -> None:
    target, newer, path = _dir_to_file(tmp_path)

    upgrade = _install(target, f"--skills={SKILL}", installer=_installer(newer))

    assert_ok(upgrade)
    assert path.is_file() and path.read_text() == "new\n"
    assert "templates/compact" in _manifest(target)["skill_files"][SKILL]


def test_a_directory_holding_consumer_content_is_preserved_even_with_force(
    tmp_path: Path,
) -> None:
    target, newer, path = _dir_to_file(tmp_path)
    (path / "mine.md").write_text("mine\n")
    before = _tree(_skill(target))
    recorded = _manifest(target)["skill_files"][SKILL]

    for extra in ((), ("--force",)):
        result = _install(target, *extra, f"--skills={SKILL}", installer=_installer(newer))
        assert_ok(result)
        assert "templates/compact blocks a path" in _output(result)
        assert _tree(_skill(target)) == before
        assert SKILL in _manifest(target)["skipped_overrides"]
        assert _manifest(target)["skill_files"][SKILL] == recorded


def test_a_failed_copy_does_not_publish_a_manifest(tmp_path: Path) -> None:
    target = tmp_path / "consumer"
    target.mkdir()
    newer = _checkout(tmp_path / "newer")
    (_body(newer) / "SKILL.md").write_text("<!-- release 2 -->\n")
    assert_ok(_install(target, f"--skills={SKILL}"))
    manifest_before = _manifest_path(target).read_bytes()
    shim = tmp_path / "bin"
    shim.mkdir()
    (shim / "cp").write_text('#!/bin/sh\ncase "$*" in *-Rf*) exit 1 ;; esac\nexec /bin/cp "$@"\n')
    (shim / "cp").chmod(0o755)

    result = subprocess.run(
        ["bash", str(_installer(newer)), "-y", "--no-sync", f"--skills={SKILL}", str(target)],
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        env={**os.environ, "PATH": f"{shim}{os.pathsep}{os.environ['PATH']}"},
    )

    assert result.returncode != 0
    assert "manifest not updated" in _output(result)
    assert _manifest_path(target).read_bytes() == manifest_before


@pytest.mark.parametrize("linked_path", ["SKILL.md", "templates"])
def test_a_consumer_symlink_at_a_shipped_path_is_not_written_through(
    tmp_path: Path, linked_path: str
) -> None:
    target = tmp_path / "consumer"
    target.mkdir()
    newer = _checkout(tmp_path / "newer")
    (_body(newer) / "SKILL.md").write_text("<!-- release 2 -->\n")
    assert_ok(_install(target, f"--skills={SKILL}"))
    link = _skill(target) / linked_path
    shared = tmp_path / "shared"
    shutil.move(str(link), str(shared))
    link.symlink_to(shared)
    before = shared.read_bytes() if shared.is_file() else _tree(shared)

    for extra in ((), ("--force",)):
        assert_ok(_install(target, *extra, f"--skills={SKILL}", installer=_installer(newer)))
        assert (shared.read_bytes() if shared.is_file() else _tree(shared)) == before
        # --force replaces a file link; a directory link it leaves alone.
        assert link.is_symlink() == (not extra or linked_path == "templates")


def test_a_consumer_symlink_elsewhere_is_kept(tmp_path: Path) -> None:
    target = tmp_path / "consumer"
    target.mkdir()
    assert_ok(_install(target, f"--skills={SKILL}"))
    voice = tmp_path / "house-voice.md"
    voice.write_text("house\n")
    (_skill(target) / "voice.md").symlink_to(voice)

    result = _install(target, f"--skills={SKILL}")

    assert_ok(result)
    assert "keeps 1 consumer-added file(s)" in _output(result)
    assert (_skill(target) / "voice.md").is_symlink()
