"""``install-anvil.sh --check-deps`` reports the installed Mermaid CLI release
against the releases Anvil verified (issue #1769).

Mermaid CLI 12 removed the ``--width`` / ``--height`` flags the shared
renderer used to send, and an unversioned ``npm install -g
@mermaid-js/mermaid-cli`` resolves to 12.x. The dependency check is where a
fresh install learns whether its ``mmdc`` is one Anvil has verified, so it
names the installed release and compares it with ``MMDC_VERIFIED_VERSIONS``
in ``anvil/lib/render.py``. These tests keep the two lists in sync and pin
the three outcomes (verified release, other release, missing) against a fake
``mmdc`` on ``PATH`` — no Node, no Chromium.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

from anvil.lib.render import MMDC_VERIFIED_VERSIONS

REPO_ROOT = Path(__file__).resolve().parents[2]
INSTALLER = REPO_ROOT / "scripts" / "install-anvil.sh"


def _check_deps(path: str | None = None) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    if path is not None:
        env["PATH"] = path
    return subprocess.run(
        ["bash", str(INSTALLER), "--check-deps"],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
        env=env,
    )


def _fake_mmdc(bin_dir: Path, version: str) -> str:
    """Put an ``mmdc`` that only answers ``--version`` on a controlled PATH."""
    bin_dir.mkdir()
    script = bin_dir / "mmdc"
    script.write_text(f"#!/bin/sh\necho '{version}'\n", encoding="utf-8")
    script.chmod(0o755)
    return f"{bin_dir}{os.pathsep}{os.environ['PATH']}"


def _path_without(name: str, tmp_path: Path) -> str:
    """``PATH`` with every ``name`` executable removed (other tools kept).

    A directory that holds ``name`` is replaced by a temp directory of
    symlinks to its other entries, so the rest of the toolchain survives.
    """
    kept: list[str] = []
    for index, entry in enumerate(os.environ["PATH"].split(os.pathsep)):
        directory = Path(entry) if entry else None
        if directory is not None and (directory / name).exists():
            clean = tmp_path / f"clean-{index}"
            clean.mkdir()
            for exe in directory.iterdir():
                if exe.name != name:
                    (clean / exe.name).symlink_to(exe)
            kept.append(str(clean))
        elif entry:
            kept.append(entry)
    return os.pathsep.join(kept)


def _mmdc_lines(result: subprocess.CompletedProcess[str]) -> str:
    return "\n".join(
        line
        for line in (result.stdout + result.stderr).splitlines()
        if "mmdc" in line
    )


def test_installer_verified_list_matches_the_renderer() -> None:
    """The installer hardcodes its list; it must not drift from the one the
    renderer's flag selection and error message are built on."""
    match = re.search(r'local mmdc_verified="([^"]+)"', INSTALLER.read_text())
    assert match is not None, (
        "install-anvil.sh no longer declares `local mmdc_verified=...` in "
        "check_renderer_deps; update this test alongside the change"
    )
    assert tuple(match.group(1).split()) == MMDC_VERIFIED_VERSIONS


def test_verified_release_is_reported_as_such(tmp_path: Path) -> None:
    for version in MMDC_VERIFIED_VERSIONS:
        path = _fake_mmdc(tmp_path / f"bin-{version}", version)
        lines = _mmdc_lines(_check_deps(path))
        assert f"v{version}" in lines, lines
        assert "verified release" in lines, lines
        assert "not a verified release" not in lines, lines


def test_other_release_is_flagged_not_verified(tmp_path: Path) -> None:
    lines = _mmdc_lines(_check_deps(_fake_mmdc(tmp_path / "bin", "13.0.0")))
    assert "v13.0.0" in lines, lines
    assert "not a verified release" in lines, lines
    for version in MMDC_VERIFIED_VERSIONS:
        assert version in lines, lines


def test_missing_mmdc_names_the_verified_releases(tmp_path: Path) -> None:
    """With no ``mmdc`` on PATH the remediation still names what to install."""
    lines = _mmdc_lines(_check_deps(_path_without("mmdc", tmp_path)))
    assert "mmdc MISSING" in lines, lines
    assert "@mermaid-js/mermaid-cli" in lines, lines
    for version in MMDC_VERIFIED_VERSIONS:
        assert version in lines, lines
