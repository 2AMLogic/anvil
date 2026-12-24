"""Regression tests: the consumer-side ``.anvil/scripts/resync-installed.sh`` (#894 — C7).

Anvil is a COPY installer, so a fix merged to the source repo's ``main``
does not reach an already-installed consumer until the installer is
re-run. ``scripts/resync-installed.sh`` (shipped into a consumer at
``.anvil/scripts/resync-installed.sh`` by ``install-anvil.sh``'s Stage 8.7)
closes that gap: it resolves the recorded Anvil source checkout (sidecar
``.anvil/.install-local.json`` first, then the legacy inline
``install-metadata.json`` field, matching the resolution order
``.claude/commands/repo/update-tools.md`` documents), reads the currently
installed skill set from the tracked manifest, and re-invokes that source's
own ``install-anvil.sh`` with exactly that skill set and no ``--force`` — the
existing hash-tracked "preserve consumer edits" contract IS the
non-destructive refresh; passing back the recorded skill set unchanged means
the installer's Stage 7.6 removed-skill prune can never fire.

These tests exercise a REAL install (subprocess against
``scripts/install-anvil.sh``) into a tmp target, then invoke the resync
script that install wrote at ``.anvil/scripts/resync-installed.sh`` (its
resolved Anvil source is this checkout, since that's what performed the
real install). Distinct filename per the #58 packaging convention.

Linked mode (issue #1563, ``L7``): a LINKED consumer holds no copy to
refresh -- ``install.sh --link`` points it at a channel under a link root --
so the resync script only checks that the channel still satisfies the repo
and writes nothing. Those cases build the two things the script reads in
that mode (the ``L5`` manifest and the channel's ``VERSION`` /
``layout_version`` files) directly, as ``test_check_install_staleness.py``
does, so no ``--host`` install is needed; the consumer's ``.anvil/scripts``
is a real symlink into the channel's ``scripts/`` holding a copy of this
checkout's resync script, which is how a linked consumer invokes it.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from anvil.lib.testing import assert_ok as _assert_ok

REPO_ROOT = Path(__file__).resolve().parents[2]
INSTALLER = REPO_ROOT / "scripts" / "install-anvil.sh"
RESYNC = REPO_ROOT / "scripts" / "resync-installed.sh"
STALENESS = REPO_ROOT / "scripts" / "check-install-staleness.sh"
CHANNEL = "stable"
CHANNEL_VERSION = "0.11.61"


def _install(target: Path, *, skills: str = "memo,help") -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(INSTALLER), "-y", "--no-sync", f"--skills={skills}", str(target)],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
    )


def _resync(target: Path, *args: str) -> subprocess.CompletedProcess[str]:
    script = target / ".anvil" / "scripts" / "resync-installed.sh"
    return subprocess.run(
        ["bash", str(script), *args],
        capture_output=True,
        text=True,
        cwd=target,
    )


def _installed_skills(target: Path) -> list[str]:
    manifest = json.loads(
        (target / ".anvil" / "install-metadata.json").read_text()
    )
    return manifest["installed_skills"]


# ---------------------------------------------------------------------------
# The installer ships the resync script
# ---------------------------------------------------------------------------


def test_installer_ships_resync_script(tmp_path: Path) -> None:
    """Every install writes an executable ``.anvil/scripts/resync-installed.sh``."""
    target = tmp_path / "ships-resync"
    target.mkdir()

    result = _install(target)
    _assert_ok(result)

    script = target / ".anvil" / "scripts" / "resync-installed.sh"
    assert script.is_file(), f"resync script not written; stdout:\n{result.stdout}"
    assert script.stat().st_mode & 0o111, "resync script must be executable"


# ---------------------------------------------------------------------------
# --dry-run: reports planned changes, writes nothing
# ---------------------------------------------------------------------------


def test_dry_run_reports_and_writes_nothing(tmp_path: Path) -> None:
    """``--dry-run`` relays the underlying installer's dry-run preview and mutates nothing."""
    target = tmp_path / "dry-run"
    target.mkdir()
    _assert_ok(_install(target))

    manifest_path = target / ".anvil" / "install-metadata.json"
    before = manifest_path.read_text()
    before_mtime = manifest_path.stat().st_mtime_ns

    result = _resync(target, "--dry-run")
    assert result.returncode == 0, (
        f"--dry-run should exit 0:\n--- stdout ---\n{result.stdout}\n--- stderr ---\n{result.stderr}"
    )
    assert "[dry-run]" in result.stdout, (
        f"expected the underlying installer's dry-run markers; got:\n{result.stdout}"
    )
    assert "no files were written" in result.stdout, (
        f"expected the dry-run-honesty summary line; got:\n{result.stdout}"
    )

    after = manifest_path.read_text()
    assert after == before, "resync --dry-run modified install-metadata.json"
    assert manifest_path.stat().st_mtime_ns == before_mtime, (
        "resync --dry-run touched install-metadata.json's mtime"
    )


# ---------------------------------------------------------------------------
# A real (non-dry-run) resync never uninstalls
# ---------------------------------------------------------------------------


def test_resync_never_uninstalls(tmp_path: Path) -> None:
    """A real resync preserves the full previously-installed skill set."""
    target = tmp_path / "never-uninstalls"
    target.mkdir()
    _assert_ok(_install(target, skills="memo,help"))

    before_skills = set(_installed_skills(target))
    assert before_skills == {"memo", "help"}
    for skill in before_skills:
        assert (target / ".anvil" / "skills" / skill).is_dir()
        assert (target / ".claude" / "skills" / f"anvil-{skill}").is_dir()

    result = _resync(target)
    assert result.returncode == 0, (
        f"resync failed:\n--- stdout ---\n{result.stdout}\n--- stderr ---\n{result.stderr}"
    )

    after_skills = set(_installed_skills(target))
    assert after_skills == before_skills, (
        f"resync changed the installed skill set: {before_skills} -> {after_skills}"
    )
    for skill in before_skills:
        assert (target / ".anvil" / "skills" / skill).is_dir(), (
            f"resync removed .anvil/skills/{skill}/"
        )
        assert (target / ".claude" / "skills" / f"anvil-{skill}").is_dir(), (
            f"resync removed .claude/skills/anvil-{skill}/"
        )


# ---------------------------------------------------------------------------
# Consumer-modified skills stay in the set (issue #1666)
#
# The manifest keeps two disjoint lists: `installed_skills` (bodies this
# source last copied) and `skipped_overrides` (consumer-modified bodies the
# installer preserved instead). Both are on disk, so both go back to the
# installer. Reading `installed_skills` alone dropped a frozen skill from
# the manifest for good -- and, on the narrowed install that followed, let
# Stage 7.5's agent prune delete its `anvil-<skill>-*.md` registrations.
# ---------------------------------------------------------------------------


def _freeze(target: Path, *skills: str) -> dict:
    """Edit each skill's SKILL.md, re-install, and return the manifest.

    The installer then records every named skill under `skipped_overrides`.
    """

    for skill in skills:
        skill_md = target / ".anvil" / "skills" / skill / "SKILL.md"
        skill_md.write_text(skill_md.read_text() + f"\n<!-- house note: {skill} -->\n")
    _assert_ok(_install(target, skills="memo,essay,help"))
    return json.loads((target / ".anvil" / "install-metadata.json").read_text())


def _staleness(target: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(STALENESS), str(target)],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
    )


def test_resync_keeps_a_consumer_modified_skill_in_the_manifest(tmp_path: Path) -> None:
    """A skill under ``skipped_overrides`` is still on disk: a resync keeps
    offering it to the installer, which skips it again and carries its hash
    and version forward, so the staleness check keeps naming it."""

    target = tmp_path / "consumer-modified"
    target.mkdir()
    _assert_ok(_install(target, skills="memo,essay,help"))
    before = _freeze(target, "essay")
    assert before["installed_skills"] == ["memo", "help"]
    assert before["skipped_overrides"] == ["essay"]

    result = _resync(target)
    assert result.returncode == 0, (
        f"resync failed:\n--- stdout ---\n{result.stdout}\n--- stderr ---\n{result.stderr}"
    )

    after = json.loads((target / ".anvil" / "install-metadata.json").read_text())
    assert after["skipped_overrides"] == ["essay"], (
        f"resync dropped the consumer-modified skill from the manifest: {after}"
    )
    assert after["installed_skills"] == ["memo", "help"]
    assert after["skill_hashes"]["essay"] == before["skill_hashes"]["essay"]
    assert after["skill_versions"]["essay"] == before["skill_versions"]["essay"]

    # The consumer's edit is untouched, and so are the skill's registrations.
    assert "<!-- house note: essay -->" in (
        target / ".anvil" / "skills" / "essay" / "SKILL.md"
    ).read_text()
    agents = sorted(p.name for p in (target / ".claude" / "agents").glob("anvil-essay-*.md"))
    assert agents, "resync pruned the consumer-modified skill's agent registrations"
    assert (target / ".claude" / "skills" / "anvil-essay").is_dir()
    assert (target / ".agents" / "skills" / "anvil-essay").is_dir()

    staleness = _staleness(target)
    assert staleness.returncode == 1, staleness.stdout
    assert "essay" in staleness.stdout


def test_resync_runs_when_every_selected_skill_is_consumer_modified(tmp_path: Path) -> None:
    """With every skill frozen the manifest's ``installed_skills`` is empty.
    Resync runs from the two lists together and reports the frozen skills
    instead of refusing with "nothing to resync"."""

    target = tmp_path / "all-consumer-modified"
    target.mkdir()
    _assert_ok(_install(target, skills="memo,essay,help"))
    before = _freeze(target, "memo", "essay", "help")
    assert before["installed_skills"] == []
    assert set(before["skipped_overrides"]) == {"memo", "essay", "help"}

    result = _resync(target)
    assert result.returncode == 0, (
        f"resync failed:\n--- stdout ---\n{result.stdout}\n--- stderr ---\n{result.stderr}"
    )
    assert "nothing to resync" not in (result.stdout + result.stderr)
    assert "skipped overrides:" in result.stdout, result.stdout

    after = json.loads((target / ".anvil" / "install-metadata.json").read_text())
    assert set(after["skipped_overrides"]) == {"memo", "essay", "help"}
    assert after["skill_hashes"] == before["skill_hashes"]
    assert after["skill_versions"] == before["skill_versions"]

    staleness = _staleness(target)
    assert staleness.returncode == 1, staleness.stdout
    for skill in ("memo", "essay", "help"):
        assert skill in staleness.stdout


@pytest.mark.parametrize("missing", [True, False], ids=["missing", "non-array"])
def test_resync_refuses_incomplete_skill_selection(tmp_path: Path, missing: bool) -> None:
    """An override alone cannot establish the selection from an incomplete manifest."""
    target = tmp_path / "incomplete-skill-selection"
    target.mkdir()
    _assert_ok(_install(target, skills="memo,essay,help"))
    manifest = _freeze(target, "essay")
    assert manifest["installed_skills"] == ["memo", "help"]
    assert manifest["skipped_overrides"] == ["essay"]
    if missing:
        del manifest["installed_skills"]
    else:
        manifest["installed_skills"] = None

    manifest_path = target / ".anvil" / "install-metadata.json"
    manifest_path.write_text(json.dumps(manifest))
    before_manifest = manifest_path.read_bytes()
    before_mtime = manifest_path.stat().st_mtime_ns
    agents_dir = target / ".claude" / "agents"
    before_agents = {path.name: path.read_bytes() for path in agents_dir.glob("anvil-memo-*.md")}
    assert before_agents, "test needs memo agent registrations to preserve"

    result = _resync(target)

    assert result.returncode == 1, result.stdout + result.stderr
    assert "has no installed_skills array" in result.stderr
    assert "running:" not in result.stdout
    assert manifest_path.read_bytes() == before_manifest
    assert manifest_path.stat().st_mtime_ns == before_mtime
    assert {path.name: path.read_bytes() for path in agents_dir.glob("anvil-memo-*.md")} == before_agents


def test_resync_refuses_when_both_manifest_lists_are_empty(tmp_path: Path) -> None:
    """The "nothing to resync" refusal stays for a manifest that names no
    skill in either list."""

    target = tmp_path / "nothing-to-resync"
    target.mkdir()
    _assert_ok(_install(target))
    manifest_path = target / ".anvil" / "install-metadata.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["installed_skills"] = []
    manifest["skipped_overrides"] = []
    manifest_path.write_text(json.dumps(manifest))

    result = _resync(target)

    assert result.returncode == 1, result.stdout + result.stderr
    assert "nothing to resync" in (result.stdout + result.stderr)


# ---------------------------------------------------------------------------
# --quiet suppresses per-stage noise but still reports the summary
# ---------------------------------------------------------------------------


def test_quiet_flag_suppresses_stage_noise(tmp_path: Path) -> None:
    """``--quiet`` output is a strict subset of the verbose output's lines."""
    target = tmp_path / "quiet"
    target.mkdir()
    _assert_ok(_install(target))

    verbose = _resync(target)
    assert verbose.returncode == 0, verbose.stderr

    quiet = _resync(target, "--quiet")
    assert quiet.returncode == 0, quiet.stderr

    assert len(quiet.stdout.splitlines()) < len(verbose.stdout.splitlines()), (
        "quiet output should be shorter than the verbose output:\n"
        f"--- verbose ---\n{verbose.stdout}\n--- quiet ---\n{quiet.stdout}"
    )
    assert "resync complete" in quiet.stdout


def test_quiet_resync_reports_how_to_retry_failed_dependency_sync(tmp_path, monkeypatch):
    target = tmp_path / "consumer"
    target.mkdir()
    _assert_ok(_install(target))
    fake_uv = tmp_path / "uv"
    fake_uv.write_text("#!/bin/sh\nexit 1\n")
    fake_uv.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")

    result = _resync(target, "--quiet")
    _assert_ok(result)
    assert "uv sync exited non-zero" in result.stdout
    assert "uv sync --project .anvil" in result.stdout


# ---------------------------------------------------------------------------
# Sidecar-then-inline fallback resolution
# ---------------------------------------------------------------------------


def test_resolves_source_from_sidecar_by_default(tmp_path: Path) -> None:
    """A fresh (post-#894) install resolves its source via the sidecar."""
    target = tmp_path / "sidecar-resolve"
    target.mkdir()
    _assert_ok(_install(target))

    result = _resync(target, "--dry-run")
    assert result.returncode == 0, result.stderr
    assert "via sidecar" in result.stdout, (
        f"expected sidecar-first resolution; got:\n{result.stdout}"
    )
    assert str(REPO_ROOT) in result.stdout


def test_falls_back_to_legacy_inline_source_field(tmp_path: Path) -> None:
    """A pre-#894 install (no sidecar, anvil_source inline in the manifest) still resolves."""
    target = tmp_path / "legacy-fallback"
    target.mkdir()
    _assert_ok(_install(target))

    sidecar_path = target / ".anvil" / ".install-local.json"
    manifest_path = target / ".anvil" / "install-metadata.json"
    sidecar = json.loads(sidecar_path.read_text())
    manifest = json.loads(manifest_path.read_text())

    # Simulate the pre-#894 shape: anvil_source inline in the tracked
    # manifest, no sidecar at all.
    manifest["anvil_source"] = sidecar["anvil_source"]
    manifest["install_date"] = sidecar["install_date"]
    manifest_path.write_text(json.dumps(manifest))
    sidecar_path.unlink()

    result = _resync(target, "--dry-run")
    assert result.returncode == 0, (
        f"resync should still resolve the source via the legacy inline field:\n"
        f"--- stdout ---\n{result.stdout}\n--- stderr ---\n{result.stderr}"
    )
    assert "via legacy inline field" in result.stdout, (
        f"expected the legacy inline fallback to be reported; got:\n{result.stdout}"
    )
    assert str(REPO_ROOT) in result.stdout


def test_errors_clearly_when_source_unresolvable(tmp_path: Path) -> None:
    """No sidecar and no inline field -> a clear error, not a crash."""
    target = tmp_path / "unresolvable"
    target.mkdir()
    _assert_ok(_install(target))

    (target / ".anvil" / ".install-local.json").unlink()
    manifest_path = target / ".anvil" / "install-metadata.json"
    manifest = json.loads(manifest_path.read_text())
    manifest.pop("anvil_source", None)
    manifest_path.write_text(json.dumps(manifest))

    result = _resync(target, "--dry-run")
    assert result.returncode != 0, (
        f"expected a non-zero exit when the source is unresolvable; got:\n{result.stdout}"
    )
    combined = result.stdout + result.stderr
    assert "could not resolve" in combined, (
        f"expected a clear 'could not resolve' error; got:\n{combined}"
    )


# ---------------------------------------------------------------------------
# Linked mode (issue #1563): nothing to refresh, and the consumer root (L4)
# ---------------------------------------------------------------------------


def _linked_consumer(
    tmp_path: Path,
    *,
    name: str = "consumer",
    channel: str = CHANNEL,
    channel_version: str = CHANNEL_VERSION,
    channel_layout: int = 3,
    layout: int = 3,
    min_version: str = "0.11.60",
    with_channel: bool = True,
) -> tuple[Path, Path]:
    """Build a linked consumer and return ``(link_root, consumer)``.

    The manifest is the ``L5`` shape ``install.sh --link`` writes, with no
    ``anvil_source``, no ``installed_skills`` and no sidecar -- everything
    the copy-mode path of the script looks for is deliberately absent.
    """

    link_root = tmp_path / "link-root"
    channel_dir = link_root / "anvil" / channel
    if with_channel:
        # Several consumers may share one link root: build the channel once.
        scripts = channel_dir / "scripts"
        scripts.mkdir(parents=True, exist_ok=True)
        if not (scripts / "resync-installed.sh").exists():
            (channel_dir / "VERSION").write_text(channel_version + "\n")
            (channel_dir / "layout_version").write_text(f"{channel_layout}\n")
            shutil.copy(RESYNC, scripts / "resync-installed.sh")
    consumer = tmp_path / name
    anvil = consumer / ".anvil"
    anvil.mkdir(parents=True)
    (anvil / "install-metadata.json").write_text(
        json.dumps(
            {
                "mode": "linked",
                "link_root": str(link_root),
                "channel": channel,
                "layout_version": layout,
                "min_version": min_version,
            }
        )
    )
    if with_channel:
        (anvil / "scripts").symlink_to(channel_dir / "scripts")
    return link_root, consumer


def _state(*roots: Path) -> dict[str, str]:
    """Every entry below ``roots`` as ``path -> descriptor``; links never followed.

    A link is recorded with its readlink text, a file with its mtime and
    bytes, a directory as ``<dir>`` -- so a link replaced by a copy, a file
    rewritten in place, or a directory appearing are all visible, and nothing
    written *through* a link into its target escapes the comparison.
    """

    out: dict[str, str] = {}
    for root in roots:
        for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
            for entry in sorted(dirnames) + sorted(filenames):
                path = Path(dirpath) / entry
                if path.is_symlink():
                    out[str(path)] = f"symlink -> {os.readlink(path)}"
                elif path.is_dir():
                    out[str(path)] = "<dir>"
                else:
                    out[str(path)] = f"{path.stat().st_mtime_ns} {path.read_bytes().hex()}"
    return out


def _linked_resync(script: Path, cwd: Path, *args: str, env: dict | None = None):
    return subprocess.run(
        ["bash", str(script), *args],
        capture_output=True,
        text=True,
        cwd=cwd,
        env={**os.environ, **(env or {})},
        stdin=subprocess.DEVNULL,
    )


def _mark(root: Path) -> Path:
    """Stamp a file *now*, outside ``root``; anything written under it is newer."""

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


def test_linked_resync_exits_zero_and_writes_nothing(tmp_path: Path) -> None:
    """A linked consumer has nothing to refresh: exit 0, no file touched.

    Invoked the way a consumer does -- through ``.anvil/scripts/``, itself a
    symlink into the channel -- with neither a sidecar nor an
    ``installed_skills`` list present, which the copy-mode path would need.
    """

    link_root, consumer = _linked_consumer(tmp_path)
    before = _state(consumer, link_root)

    result = _linked_resync(
        consumer / ".anvil" / "scripts" / "resync-installed.sh", consumer
    )

    assert result.returncode == 0, (
        f"--- stdout ---\n{result.stdout}\n--- stderr ---\n{result.stderr}"
    )
    assert "linked: nothing to refresh" in result.stdout, result.stdout
    assert CHANNEL_VERSION in result.stdout, result.stdout
    assert "error" not in (result.stdout + result.stderr).lower()
    assert _state(consumer, link_root) == before


@pytest.mark.parametrize("flag", ["--dry-run", "--quiet"])
def test_linked_resync_flags_are_accepted_and_still_write_nothing(
    tmp_path: Path, flag: str
) -> None:
    link_root, consumer = _linked_consumer(tmp_path)
    before = _state(consumer, link_root)

    result = _linked_resync(
        consumer / ".anvil" / "scripts" / "resync-installed.sh", consumer, flag
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert "linked: nothing to refresh" in result.stdout, result.stdout
    assert _state(consumer, link_root) == before


def test_linked_resync_through_the_symlinked_script_on_a_read_only_link_root(
    tmp_path: Path,
) -> None:
    """The L4 spot-check: a ``chmod -R a-w`` link root, ``find <root> -newer`` empty."""

    link_root, consumer = _linked_consumer(tmp_path)
    subprocess.run(["chmod", "-R", "a-w", str(link_root)], check=True)
    try:
        marker = _mark(link_root)
        # cwd is nowhere near the consumer: the root comes from the script's
        # own path through .anvil/scripts, not from the working directory.
        result = _linked_resync(
            consumer / ".anvil" / "scripts" / "resync-installed.sh", tmp_path
        )

        assert result.returncode == 0, result.stdout + result.stderr
        assert _newer_than(link_root, marker) == []
    finally:
        subprocess.run(["chmod", "-R", "u+w", str(link_root)], check=True)


def test_linked_resync_refuses_a_layout_mismatch_and_names_it(tmp_path: Path) -> None:
    link_root, consumer = _linked_consumer(tmp_path, layout=2, channel_layout=3)
    before = _state(consumer, link_root)

    result = _linked_resync(RESYNC, consumer)

    assert result.returncode == 2, result.stdout + result.stderr
    assert "layout_version" in result.stderr, result.stderr
    assert "2" in result.stderr and "3" in result.stderr, result.stderr
    assert "install.sh --link" in result.stderr, (
        f"the refusal must say how to adopt the channel's layout:\n{result.stderr}"
    )
    assert _state(consumer, link_root) == before


def test_linked_resync_refuses_a_channel_below_min_version(tmp_path: Path) -> None:
    link_root, consumer = _linked_consumer(
        tmp_path, channel_version="0.11.59", min_version="0.11.60"
    )
    before = _state(consumer, link_root)

    result = _linked_resync(RESYNC, consumer)

    assert result.returncode == 2, result.stdout + result.stderr
    assert "min_version" in result.stderr, result.stderr
    assert "0.11.59" in result.stderr and "0.11.60" in result.stderr, result.stderr
    assert "install.sh --host" in result.stderr, (
        f"the refusal must say how to move the channel:\n{result.stderr}"
    )
    assert _state(consumer, link_root) == before


def test_linked_resync_compares_versions_numerically(tmp_path: Path) -> None:
    """0.11.10 >= 0.11.9: a plain string comparison would get this backwards."""

    _, consumer = _linked_consumer(
        tmp_path, channel_version="0.11.10", min_version="0.11.9"
    )

    result = _linked_resync(RESYNC, consumer)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("shape", ["missing", "dangling", "no-layout-file"])
def test_linked_resync_refuses_an_unusable_channel_naming_both_fixes(
    tmp_path: Path, shape: str
) -> None:
    link_root, consumer = _linked_consumer(
        tmp_path, channel="canary", with_channel=(shape != "missing")
    )
    channel_dir = link_root / "anvil" / "canary"
    if shape == "missing":
        channel_dir.parent.mkdir(parents=True)
    elif shape == "dangling":
        shutil.rmtree(channel_dir)
        channel_dir.symlink_to(link_root / "anvil" / "versions" / "0.0.1")
    else:
        (channel_dir / "layout_version").unlink()
    before = _state(tmp_path)

    result = _linked_resync(RESYNC, consumer)

    assert result.returncode == 2, result.stdout + result.stderr
    assert str(channel_dir) in result.stderr, result.stderr
    assert "install.sh --host" in result.stderr, result.stderr
    assert "install.sh --link" in result.stderr, result.stderr
    assert _state(tmp_path) == before


def test_linked_resync_refuses_a_manifest_that_cannot_name_its_channel(
    tmp_path: Path,
) -> None:
    link_root, consumer = _linked_consumer(tmp_path)
    manifest = consumer / ".anvil" / "install-metadata.json"
    data = json.loads(manifest.read_text())
    del data["channel"]
    manifest.write_text(json.dumps(data))

    result = _linked_resync(RESYNC, consumer)

    assert result.returncode == 2, result.stdout + result.stderr
    assert "channel" in result.stderr, result.stderr


def test_linked_resync_refuses_when_the_channel_is_dangling_through_the_scripts_link(
    tmp_path: Path,
) -> None:
    """The channel was pruned: every payload link, ``.anvil/scripts`` included, dangles."""

    link_root, consumer = _linked_consumer(tmp_path)
    shutil.rmtree(link_root / "anvil" / CHANNEL)
    before = _state(tmp_path)

    result = _linked_resync(RESYNC, consumer)

    assert result.returncode == 2, result.stdout + result.stderr
    assert str(link_root / "anvil" / CHANNEL) in result.stderr, result.stderr
    assert _state(tmp_path) == before


# How the consumer root is found when no path is passed (INSTALLER-CONTRACT
# L4): CLAUDE_PROJECT_DIR, then the logical directory the script was invoked
# from when that is <root>/.anvil/scripts, then the git toplevel, then pwd.
# Each case has two linked consumers under one link root and asserts which
# one the script reported, so the order is tested and not just the outcome.


def test_linked_resync_resolves_the_root_from_claude_project_dir(tmp_path: Path) -> None:
    _, first = _linked_consumer(tmp_path, name="consumer-a")
    _, second = _linked_consumer(tmp_path, name="consumer-b")

    result = _linked_resync(RESYNC, second, env={"CLAUDE_PROJECT_DIR": str(first)})

    assert result.returncode == 0, result.stdout + result.stderr
    assert str(first) in result.stdout, result.stdout
    assert str(second) not in result.stdout, (
        f"CLAUDE_PROJECT_DIR must win over the working directory:\n{result.stdout}"
    )


def test_linked_resync_ignores_claude_project_dir_without_an_anvil_dir(
    tmp_path: Path,
) -> None:
    """A ``CLAUDE_PROJECT_DIR`` that holds no ``.anvil/`` is not this consumer's root."""

    _, first = _linked_consumer(tmp_path, name="consumer-a")
    _, second = _linked_consumer(tmp_path, name="consumer-b")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()

    result = _linked_resync(
        second / ".anvil" / "scripts" / "resync-installed.sh",
        first,
        env={"CLAUDE_PROJECT_DIR": str(elsewhere)},
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert str(second) in result.stdout, (
        f"the script's own .anvil/scripts directory must name the root:\n{result.stdout}"
    )
    assert str(first) not in result.stdout, result.stdout


def test_linked_resync_resolves_the_root_from_its_logical_script_dir(tmp_path: Path) -> None:
    """``cd -L`` / ``pwd -L``: a consumer reached through a symlinked parent keeps that path."""

    _, consumer = _linked_consumer(tmp_path, name="consumer-a")
    _, other = _linked_consumer(tmp_path, name="consumer-b")
    alias = tmp_path / "alias"
    alias.symlink_to(other)

    result = _linked_resync(alias / ".anvil" / "scripts" / "resync-installed.sh", consumer)

    assert result.returncode == 0, result.stdout + result.stderr
    assert str(alias) in result.stdout, (
        f"the logical path the script was invoked through must be kept:\n{result.stdout}"
    )
    assert str(other) not in result.stdout, (
        f"the physical path behind the symlink must not replace the logical one:\n{result.stdout}"
    )
    assert str(consumer) not in result.stdout, (
        f"the working directory must not win over the script's own location:\n{result.stdout}"
    )


def test_linked_resync_resolves_the_root_from_the_git_toplevel(tmp_path: Path) -> None:
    """Run from a subdirectory of a git repo that holds ``.anvil/``."""

    _, consumer = _linked_consumer(tmp_path, name="consumer-a")
    _, other = _linked_consumer(tmp_path, name="consumer-b")
    for repo in (consumer, other):
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
    nested = consumer / "docs" / "deep"
    nested.mkdir(parents=True)

    result = _linked_resync(RESYNC, nested)

    assert result.returncode == 0, result.stdout + result.stderr
    assert str(consumer) in result.stdout, (
        f"the git toplevel holding .anvil/ must be the root:\n{result.stdout}"
    )
    assert str(other) not in result.stdout, result.stdout


def test_linked_resync_falls_back_to_the_working_directory(tmp_path: Path) -> None:
    """No ``CLAUDE_PROJECT_DIR``, no ``.anvil/scripts`` location, no git: pwd is the root."""

    _, consumer = _linked_consumer(tmp_path, name="consumer-a")
    _, other = _linked_consumer(tmp_path, name="consumer-b")

    result = _linked_resync(RESYNC, consumer)

    assert result.returncode == 0, result.stdout + result.stderr
    assert str(consumer) in result.stdout, result.stdout
    assert str(other) not in result.stdout, result.stdout
