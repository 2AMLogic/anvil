"""Regression tests: the copy-mode installer refuses symlinked destinations.

Issue #1560 -- the first sub-issue of the linked-install-mode epic (#1559,
AC3): "The copy installer refuses to replace a symlinked directory with a copy
rather than doing it silently."

On ``origin/main`` @ ``0024825a`` (2026-12-01) ``scripts/install-anvil.sh`` did
``rm -rf "$dst" && mkdir -p "$dst" && cp -R "$src/." "$dst/"`` and a dozen other
``cp`` / ``cat >`` / ``rm -rf`` writes with no symlink checks. A consumer that
had a managed destination linked to a shared tree -- the layout #1559 specifies
for linked mode (``.anvil/anvil``, ``.anvil/skills``, ``.anvil/roles``,
``.anvil/scripts``, ``.anvil/.venv``, ``.agents/skills/anvil``,
``.claude/skills/anvil-<skill>``, ``.claude/agents/anvil``) -- and then ran the
copy installer got the link silently replaced by a copy, or worse, the shared
tree written into or deleted through the link.

The fix has two layers, both pinned here:

1. **A preflight (Stage 4.5)** that runs before the confirmation prompt and
   before any mutating stage. It walks every managed destination and each
   ancestor strictly below ``$TARGET`` and refuses -- exit 1, error on stderr
   naming the symlink -- if any is a symlink. Because it runs first, nothing is
   written at all: not ``.anvil/anvil``, not ``CLAUDE.md``, nothing.
2. **Defensive ``-L`` guards** inside every low-level copy / replace / prune /
   write helper, so a symlink the preflight could not foresee (a removed skill's
   shim dir, computed from the prior manifest at Stage 7.6) is still refused at
   the point of action instead of being deleted or written through.

Boundary the tests pin on purpose: only paths strictly below ``$TARGET`` are
inspected. ``$TARGET`` itself and everything above it may be a symlink (macOS
``/tmp -> /private/tmp``, ``/var -> /private/var``), so a symlinked ``$TARGET``
parent installs cleanly.

The installer is exercised end-to-end via ``subprocess`` (pattern mirrors
``test_install_skill_removal_prune.py``). Distinct filename per the #58
packaging convention.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from pathlib import Path

import pytest

from anvil.lib.testing import assert_ok as _assert_ok

REPO_ROOT = Path(__file__).resolve().parents[2]
INSTALLER = REPO_ROOT / "scripts" / "install-anvil.sh"

# The linked-mode layout (#1559) puts a directory symlink at each of these
# managed destinations. Every one of them is also a copy-mode write target
# (``.anvil/.venv`` via ``uv sync``), so copy mode must refuse all of them --
# unconditionally, including under ``--no-sync`` / ``--dry-run`` where
# ``.venv`` would not be written in that run: a link there marks a linked
# layout, which copy mode cannot manage at all.
LINKED_LAYOUT_DIRS = (
    ".anvil/anvil",
    ".anvil/skills",
    ".anvil/roles",
    ".anvil/scripts",
    ".anvil/.venv",
    ".agents/skills/anvil",
    ".claude/agents/anvil",
)

# Ancestors the installer ``mkdir -p``s through on the way to a leaf write.
# A symlink here means the leaf would land inside the link target.
ANCESTOR_DIRS = (
    ".claude/skills",
    ".claude",
    ".agents/skills",
    ".agents",
    ".anvil/anvil/skills",
    ".anvil/anvil/templates",
    ".anvil/themes",
    ".anvil/voice",
)

# Leaf files the installer overwrites with ``cat >`` or ``cp``; a symlink here
# would be written through into whatever it points at.
FILE_DESTINATIONS = (
    ".anvil/CLAUDE.md",
    ".anvil/pyproject.toml",
    ".anvil/scripts/resync-installed.sh",
    ".claude/skills/anvil-memo/SKILL.md",
    ".claude/agents/anvil-memo-drafter.md",
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _run(target: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """Real install; ``--no-sync`` keeps the run independent of uv."""

    return subprocess.run(
        ["bash", str(INSTALLER), "-y", "--no-sync", *args, str(target)],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
    )


def _run_dry(target: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """``--dry-run`` install (no ``-y`` needed)."""

    return subprocess.run(
        ["bash", str(INSTALLER), "--dry-run", "--no-sync", *args, str(target)],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
    )


def _snapshot(root: Path) -> dict[str, str]:
    """Map every entry under ``root`` to a stable descriptor.

    Symlinks are recorded as ``symlink -> <readlink>`` and never followed, so
    a link that was replaced by a copy, re-pointed, or deleted is visible, and
    nothing written *through* the link into its target escapes the comparison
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


def _plant_dir_symlink(target: Path, rel: str, shared: Path) -> tuple[Path, Path]:
    """Make ``target/<rel>`` a directory symlink to a fresh shared directory.

    The shared directory carries a sentinel file so the tests can prove the
    installer neither wrote into nor deleted through the link.
    """

    link = target / rel
    real = shared / rel.replace("/", "__")
    real.mkdir(parents=True)
    (real / "SENTINEL.txt").write_text(
        f"shared payload behind {rel}\n", encoding="utf-8"
    )
    link.parent.mkdir(parents=True, exist_ok=True)
    os.symlink(real, link)
    return link, real


def _plant_file_symlink(target: Path, rel: str, shared: Path) -> tuple[Path, Path]:
    """Make ``target/<rel>`` a file symlink to a fresh shared file."""

    link = target / rel
    real = shared / (rel.replace("/", "__") + ".txt")
    real.parent.mkdir(parents=True, exist_ok=True)
    real.write_text(f"shared file behind {rel}\n", encoding="utf-8")
    link.parent.mkdir(parents=True, exist_ok=True)
    os.symlink(real, link)
    return link, real


def _assert_refused(
    result: subprocess.CompletedProcess[str],
    link: Path,
    *,
    target: Path,
    target_before: dict[str, str],
    shared: Path,
    shared_before: dict[str, str],
) -> None:
    """Non-zero exit, symlink path named on stderr, zero mutation anywhere."""

    assert result.returncode != 0, (
        f"installer succeeded despite symlinked destination {link}:\n"
        f"--- stdout ---\n{result.stdout}\n--- stderr ---\n{result.stderr}"
    )
    assert str(link) in result.stderr, (
        f"error does not name the symlink path {link}:\n{result.stderr}"
    )
    assert "symlink" in result.stderr.lower(), (
        f"error does not say it refused a symlink:\n{result.stderr}"
    )
    assert link.is_symlink(), f"symlink {link} was replaced by a copy or removed"
    assert _snapshot(target) == target_before, (
        "consumer tree was mutated despite the refusal\n"
        f"before: {target_before}\nafter:  {_snapshot(target)}"
    )
    assert _snapshot(shared) == shared_before, (
        "the symlink's target tree was mutated despite the refusal\n"
        f"before: {shared_before}\nafter:  {_snapshot(shared)}"
    )


def _assert_preflight_refused(
    target: Path,
    link: Path,
    result: subprocess.CompletedProcess[str],
    *,
    target_before: dict[str, str],
    shared: Path,
    shared_before: dict[str, str],
) -> None:
    """The refusal came from the Stage 4.5 preflight: no mutating stage ran."""

    _assert_refused(
        result,
        link,
        target=target,
        target_before=target_before,
        shared=shared,
        shared_before=shared_before,
    )
    assert "Stage 5:" not in result.stdout, (
        f"installer proceeded past the preflight into a mutating stage:\n{result.stdout}"
    )


# ---------------------------------------------------------------------------
# Layer 1: the preflight refuses every linked-layout destination before any
# mutating stage runs
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("rel", LINKED_LAYOUT_DIRS)
def test_preflight_refuses_symlinked_linked_layout_dir(
    tmp_path: Path, rel: str
) -> None:
    """Each directory the linked layout symlinks is refused by copy mode.

    A real install (``--skills=memo``) must exit non-zero naming the link and
    leave both the consumer tree and the shared tree byte-identical. For the
    late-stage destinations (``.anvil/scripts`` is written at Stage 8.7,
    ``.anvil/.venv`` at Stage 10.5) this is what proves the check is a
    *preflight*: had it run at the point of write, Stages 5-8 would already
    have landed.
    """

    target = tmp_path / "target"
    target.mkdir()
    shared = tmp_path / "shared"
    link, _ = _plant_dir_symlink(target, rel, shared)
    target_before, shared_before = _snapshot(target), _snapshot(shared)

    result = _run(target, "--skills=memo")

    _assert_preflight_refused(
        target,
        link,
        result,
        target_before=target_before,
        shared=shared,
        shared_before=shared_before,
    )


def test_preflight_refuses_symlinked_anvil_root_dir(tmp_path: Path) -> None:
    """A symlinked ``.anvil/`` itself is refused (everything below is a link)."""

    target = tmp_path / "target"
    target.mkdir()
    shared = tmp_path / "shared"
    link, _ = _plant_dir_symlink(target, ".anvil", shared)
    target_before, shared_before = _snapshot(target), _snapshot(shared)

    result = _run(target, "--skills=memo")

    _assert_preflight_refused(
        target,
        link,
        result,
        target_before=target_before,
        shared=shared,
        shared_before=shared_before,
    )
    # ``CLAUDE.md``/``AGENTS.md`` (Stage 8) were not created either.
    assert not (target / "CLAUDE.md").exists()
    assert not (target / "AGENTS.md").exists()


@pytest.mark.parametrize("skill", ["memo", "help"])
def test_preflight_refuses_symlinked_claude_shim_dir(
    tmp_path: Path, skill: str
) -> None:
    """``.claude/skills/anvil-<skill>/`` symlinks are refused for every skill.

    ``help`` is the always-on carve-out (#728): it is selected even under
    ``--skills=memo``, and its shim dir is guarded like any other.
    """

    target = tmp_path / "target"
    target.mkdir()
    shared = tmp_path / "shared"
    link, _ = _plant_dir_symlink(target, f".claude/skills/anvil-{skill}", shared)
    target_before, shared_before = _snapshot(target), _snapshot(shared)

    result = _run(target, "--skills=memo")

    _assert_preflight_refused(
        target,
        link,
        result,
        target_before=target_before,
        shared=shared,
        shared_before=shared_before,
    )


def test_preflight_refuses_symlinked_codex_shim_dir(tmp_path: Path) -> None:
    """``.agents/skills/anvil-<skill>/`` symlinks are refused too (#1003 twin)."""

    target = tmp_path / "target"
    target.mkdir()
    shared = tmp_path / "shared"
    link, _ = _plant_dir_symlink(target, ".agents/skills/anvil-memo", shared)
    target_before, shared_before = _snapshot(target), _snapshot(shared)

    result = _run(target, "--skills=memo")

    _assert_preflight_refused(
        target,
        link,
        result,
        target_before=target_before,
        shared=shared,
        shared_before=shared_before,
    )


@pytest.mark.parametrize("rel", ANCESTOR_DIRS)
def test_preflight_refuses_symlinked_ancestor(tmp_path: Path, rel: str) -> None:
    """A symlinked *ancestor* of a managed destination is refused.

    ``rel`` is not itself written by the installer; it is a directory the
    installer ``mkdir -p``s through (or ``cp``s into) on the way to a leaf.
    Without the ancestor walk the leaf would be created inside the link
    target, so the shared tree must stay byte-identical.
    """

    target = tmp_path / "target"
    target.mkdir()
    shared = tmp_path / "shared"
    link, _ = _plant_dir_symlink(target, rel, shared)
    target_before, shared_before = _snapshot(target), _snapshot(shared)

    result = _run(target, "--skills=memo")

    _assert_preflight_refused(
        target,
        link,
        result,
        target_before=target_before,
        shared=shared,
        shared_before=shared_before,
    )


@pytest.mark.parametrize("rel", FILE_DESTINATIONS)
def test_preflight_refuses_symlinked_file_destination(
    tmp_path: Path, rel: str
) -> None:
    """A symlinked leaf file is refused: ``cat >``/``cp`` would write through it."""

    target = tmp_path / "target"
    target.mkdir()
    shared = tmp_path / "shared"
    link, _ = _plant_file_symlink(target, rel, shared)
    target_before, shared_before = _snapshot(target), _snapshot(shared)

    result = _run(target, "--skills=memo")

    _assert_preflight_refused(
        target,
        link,
        result,
        target_before=target_before,
        shared=shared,
        shared_before=shared_before,
    )


# ---------------------------------------------------------------------------
# --dry-run refuses too, and --force does not override the refusal
# ---------------------------------------------------------------------------


def test_dry_run_refuses_symlinked_destination(tmp_path: Path) -> None:
    """``--dry-run`` refuses rather than previewing a clean copy install."""

    target = tmp_path / "target"
    target.mkdir()
    shared = tmp_path / "shared"
    link, _ = _plant_dir_symlink(target, ".anvil/skills", shared)
    target_before, shared_before = _snapshot(target), _snapshot(shared)

    result = _run_dry(target, "--skills=memo")

    _assert_preflight_refused(
        target,
        link,
        result,
        target_before=target_before,
        shared=shared,
        shared_before=shared_before,
    )
    assert "[dry-run] install" not in result.stdout, (
        f"dry-run previewed copy actions past a symlinked destination:\n{result.stdout}"
    )


def test_force_does_not_override_symlink_refusal(tmp_path: Path) -> None:
    """``--force`` is about consumer-edited *files*, not about the layout."""

    target = tmp_path / "target"
    target.mkdir()
    shared = tmp_path / "shared"
    link, _ = _plant_dir_symlink(target, ".anvil/skills", shared)
    target_before, shared_before = _snapshot(target), _snapshot(shared)

    result = _run(target, "--force", "--skills=memo")

    _assert_preflight_refused(
        target,
        link,
        result,
        target_before=target_before,
        shared=shared,
        shared_before=shared_before,
    )


# ---------------------------------------------------------------------------
# Edge cases: dangling symlink, read-only target
# ---------------------------------------------------------------------------


def test_dangling_symlink_at_managed_destination_is_refused(tmp_path: Path) -> None:
    """A dangling symlink is still a symlink: refused, and never materialised.

    ``[[ -e ]]`` is false for a dangling link, so without the ``-L`` check
    ``copy_tree``'s ``mkdir -p`` would have tried to create through it.
    """

    target = tmp_path / "target"
    target.mkdir()
    shared = tmp_path / "shared"
    shared.mkdir()
    link = target / ".anvil" / "skills"
    link.parent.mkdir(parents=True)
    os.symlink(shared / "does-not-exist", link)
    target_before, shared_before = _snapshot(target), _snapshot(shared)

    result = _run(target, "--skills=memo")

    _assert_preflight_refused(
        target,
        link,
        result,
        target_before=target_before,
        shared=shared,
        shared_before=shared_before,
    )
    assert not (shared / "does-not-exist").exists(), (
        "the installer created the dangling symlink's target"
    )


def test_symlink_to_readonly_target_dir_is_refused(tmp_path: Path) -> None:
    """A link to a read-only directory is refused cleanly with zero writes.

    The refusal is a preflight, so the installer never even reaches the
    ``Permission denied`` it would otherwise hit mid-install.
    """

    target = tmp_path / "target"
    target.mkdir()
    shared = tmp_path / "shared"
    link, real = _plant_dir_symlink(target, ".anvil/anvil", shared)
    os.chmod(real, 0o555)
    try:
        target_before, shared_before = _snapshot(target), _snapshot(shared)

        result = _run(target, "--skills=memo")

        _assert_preflight_refused(
            target,
            link,
            result,
            target_before=target_before,
            shared=shared,
            shared_before=shared_before,
        )
        assert not (real / "lib").exists(), "framework lib was copied into the link target"
    finally:
        os.chmod(real, 0o755)


# ---------------------------------------------------------------------------
# Boundary: only paths strictly below $TARGET are inspected
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("target_is_link", [True, False], ids=["target", "parent"])
def test_symlinked_target_or_its_parent_is_allowed(
    tmp_path: Path, target_is_link: bool
) -> None:
    """A symlink at ``$TARGET`` or above it installs cleanly.

    Mirrors macOS temp paths (``/tmp -> /private/tmp``): the guard walks from
    each destination up to ``$TARGET`` and stops there, so the consumer's own
    path may legitimately contain symlinks. ``target`` passes the symlink
    itself as the repo; ``parent`` passes a real directory reached through a
    symlinked parent.
    """

    real = tmp_path / "real"
    real.mkdir()
    alias = tmp_path / "alias"
    os.symlink(real, alias, target_is_directory=True)
    if target_is_link:
        target = alias
        real_target = real
    else:
        (real / "repo").mkdir()
        target = alias / "repo"
        real_target = real / "repo"

    result = _run(target, "--skills=memo")

    _assert_ok(result)
    assert "Stage 4.5:" in result.stdout, (
        f"expected the symlink preflight banner:\n{result.stdout}"
    )
    # The install landed in the real tree, reached through the alias.
    assert (real_target / ".anvil" / "skills" / "memo" / "SKILL.md").is_file()
    assert (target / ".anvil" / "skills" / "memo" / "SKILL.md").is_file()


def test_plain_install_is_unaffected(tmp_path: Path) -> None:
    """A normal (non-symlinked) install passes the preflight unchanged."""

    target = tmp_path / "target"
    target.mkdir()

    result = _run(target, "--skills=memo")

    _assert_ok(result)
    assert "Stage 4.5:" in result.stdout
    assert (target / ".anvil" / "skills" / "memo" / "SKILL.md").is_file()
    assert (target / ".claude" / "skills" / "anvil-memo" / "SKILL.md").is_file()
    assert "error" not in result.stderr.lower()


# ---------------------------------------------------------------------------
# Layer 2: the defensive guard at Stage 7.6 (a symlink the preflight cannot
# foresee -- a removed skill's shim dir, computed from the prior manifest)
# ---------------------------------------------------------------------------


def test_removed_skill_prune_refuses_symlinked_shim_dir(tmp_path: Path) -> None:
    """Stage 7.6's ``rm -rf`` never deletes a symlinked shim directory.

    ``--skills=memo,paper`` cannot know about ``fake-removed``, so the Stage
    4.5 preflight has no reason to inspect ``.claude/skills/anvil-fake-removed``.
    The prune's own guard must: it refuses before any family is removed, so
    the link survives and its target is untouched.
    """

    target = tmp_path / "target"
    target.mkdir()
    _assert_ok(_run(target, "--skills=memo,paper"))

    manifest = target / ".anvil" / "install-metadata.json"
    data = json.loads(manifest.read_text(encoding="utf-8"))
    data["installed_skills"].append("fake-removed")
    manifest.write_text(json.dumps(data, indent=2), encoding="utf-8")

    shared = tmp_path / "shared"
    link, real = _plant_dir_symlink(
        target, ".claude/skills/anvil-fake-removed", shared
    )
    shared_before = _snapshot(shared)

    result = _run(target, "--skills=memo,paper")

    assert result.returncode != 0, (
        f"prune removed a symlinked shim directory instead of refusing:\n"
        f"--- stdout ---\n{result.stdout}\n--- stderr ---\n{result.stderr}"
    )
    assert str(link) in result.stderr, (
        f"error does not name the symlink path {link}:\n{result.stderr}"
    )
    assert link.is_symlink(), "the prune deleted the symlink"
    assert os.readlink(link) == str(real), "the symlink was re-pointed"
    assert _snapshot(shared) == shared_before, (
        "the prune wrote into or deleted through the symlink"
    )
    assert (real / "SENTINEL.txt").is_file()
