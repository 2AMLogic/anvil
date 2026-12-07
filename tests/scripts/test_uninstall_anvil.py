"""Uninstalling a LINKED Anvil install: ``scripts/uninstall-anvil.sh`` and
``install.sh --uninstall`` (issue #1563, ``L7`` of linked install mode 4 of 4).

A linked consumer (``install.sh --link``, issue #1562) holds no copy of the
Anvil payload: every payload directory is a symlink into
``<link-root>/anvil/<channel>/``. Uninstalling it is removing those links and
the installer-written files around them -- never a copied tree -- and the
tests here drive a real ``--host`` tree and a real ``--link`` consumer:

* every payload symlink goes, with the linked manifest, the generated
  pyproject / lock file and the Anvil block in ``CLAUDE.md`` / ``AGENTS.md``;
* consumer-owned content stays: ``.anvil/themes/``, ``.anvil/voice/``,
  ``.anvil/.gitignore``, other sections of the merged files, other skills
  and agents;
* the link root is never touched (``find <link-root> -newer <marker>`` empty);
* a COPY install is refused outright, as is a linked-layout path that turned
  into a real directory or file -- nothing is removed in either case;
* ``--dry-run`` prints the plan and writes nothing; ``install.sh --uninstall``
  dispatches here.

Each version tree must carry a ``.venv`` before anything links to it, which
needs ``uv``. The uninstaller never enters the venv, so the roots here are
``--no-sync`` installs with an empty ``.venv`` added: that satisfies the
``--link`` preflight and keeps this module uv-free.
"""

from __future__ import annotations

import hashlib
import json
import os
import pty
import select
import shutil
import stat
import subprocess
import time
from pathlib import Path

import pytest

from anvil.lib.testing import assert_ok, tree_hash

REPO_ROOT = Path(__file__).resolve().parents[2]
INSTALLER = REPO_ROOT / "scripts" / "install-anvil.sh"
UNINSTALLER = REPO_ROOT / "scripts" / "uninstall-anvil.sh"
VERSION = (REPO_ROOT / "VERSION").read_text().strip()
CHANNEL = "stable"
# The six fixed links, as `consumer path -> channel subdirectory`; the
# per-skill Claude and Antigravity/Codex shims are appended from the shipped
# skill set, which is what the channel ships too.
FIXED_LINKS = {
    ".anvil/anvil": "anvil",
    ".anvil/skills": "skills",
    ".anvil/roles": "roles",
    ".anvil/scripts": "scripts",
    ".anvil/.venv": ".venv",
    ".claude/agents/anvil": "agents",
}
CONSUMER_EDITS = (".anvil/themes/starter/CONSUMER.txt", ".anvil/voice/CONSUMER.md")
CONSUMER_APPENDS = (".gitignore", ".anvil/.gitignore")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _shipped_skills() -> list[str]:
    return sorted(p.parent.name for p in (REPO_ROOT / "anvil" / "skills").glob("*/SKILL.md"))


def _run(*args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    """Run the installer non-interactively (``-y <args>``) and capture output."""

    return subprocess.run(
        ["bash", str(INSTALLER), "-y", *args],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
        env={**os.environ, **(env or {})},
        stdin=subprocess.DEVNULL,
    )


def _host(root: Path) -> subprocess.CompletedProcess[str]:
    """A venv-less host install on ``stable`` whose tree ``--link`` accepts."""

    result = _run("--host", "--no-sync", f"--root={root}", "--channel", CHANNEL)
    if result.returncode == 0:
        (_tree(root) / ".venv").mkdir()
    return result


def _link(root: Path, consumer: Path) -> subprocess.CompletedProcess[str]:
    return _run("--link", f"--root={root}", str(consumer))


def _uninstall(
    *args: str,
    script: Path = UNINSTALLER,
    cwd: Path = REPO_ROOT,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(script), *args],
        capture_output=True,
        text=True,
        cwd=cwd,
        env={**os.environ, **(env or {})},
        stdin=subprocess.DEVNULL,
    )


def _links(consumer: Path) -> dict[str, str]:
    """Every symlink under ``consumer`` as `relative path -> readlink`, never followed."""

    out: dict[str, str] = {}
    for dirpath, dirnames, filenames in os.walk(consumer, followlinks=False):
        for name in sorted(dirnames) + sorted(filenames):
            path = Path(dirpath) / name
            if path.is_symlink():
                out[path.relative_to(consumer).as_posix()] = os.readlink(path)
    return out


def _expected_links(root: Path) -> dict[str, str]:
    out = {rel: str(root / "anvil" / CHANNEL / sub) for rel, sub in FIXED_LINKS.items()}
    for skill in _shipped_skills():
        out[f".claude/skills/anvil-{skill}"] = str(
            root / "anvil" / CHANNEL / "claude-skills" / f"anvil-{skill}"
        )
        out[f".agents/skills/anvil-{skill}"] = str(
            root / "anvil" / CHANNEL / "codex-skills" / f"anvil-{skill}"
        )
    return out


def _link_root_of(consumer: Path) -> Path:
    metadata = json.loads((consumer / ".anvil" / "install-metadata.json").read_text())
    return Path(metadata["link_root"])


def _snapshot(root: Path) -> dict[str, str]:
    """Map every entry under ``root`` to a stable descriptor; links never followed."""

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


def _tree(root: Path) -> Path:
    return root / "anvil" / "versions" / VERSION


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


def _plant_consumer_edits(consumer: Path) -> dict[str, bytes]:
    for rel in CONSUMER_EDITS:
        (consumer / rel).parent.mkdir(parents=True, exist_ok=True)
        (consumer / rel).write_bytes(b"my notes\n")
    for rel in CONSUMER_APPENDS:
        with (consumer / rel).open("ab") as handle:
            handle.write(b"# consumer line -- keep me\n")
    return {rel: (consumer / rel).read_bytes() for rel in CONSUMER_EDITS + CONSUMER_APPENDS}


# ---------------------------------------------------------------------------
# Shared installs
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def link_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A link root with this checkout's tree installed on ``stable``."""

    root = tmp_path_factory.mktemp("link-root")
    assert_ok(_host(root))
    return root


@pytest.fixture
def linked_consumer(tmp_path: Path, link_root: Path) -> Path:
    consumer = tmp_path / "consumer"
    consumer.mkdir()
    assert_ok(_link(link_root, consumer))
    return consumer


@pytest.fixture
def copy_consumer(tmp_path: Path) -> Path:
    """A copy install: the uninstaller must refuse it and delete nothing."""

    consumer = tmp_path / "consumer"
    consumer.mkdir()
    assert_ok(_run("--no-sync", "--skills=memo,deck", str(consumer)))
    return consumer


# ---------------------------------------------------------------------------
# The host tree ships the uninstaller
# ---------------------------------------------------------------------------


def test_host_tree_ships_the_uninstaller(link_root: Path) -> None:
    """``host_build_payload`` copies ``scripts/uninstall-anvil.sh`` beside the resync script."""

    scripts = _tree(link_root) / "scripts"
    shipped = scripts / "uninstall-anvil.sh"
    assert shipped.read_bytes() == UNINSTALLER.read_bytes()
    assert stat.S_IMODE(shipped.stat().st_mode) == 0o755
    assert (scripts / "resync-installed.sh").is_file()


# ---------------------------------------------------------------------------
# L7 -- what goes, what stays
# ---------------------------------------------------------------------------


def test_uninstall_removes_every_payload_link_and_the_linked_metadata(
    link_root: Path, linked_consumer: Path
) -> None:
    assert _links(linked_consumer) == _expected_links(link_root)
    (linked_consumer / ".anvil" / "uv.lock").write_text("lock\n")

    result = _uninstall(str(linked_consumer))

    assert result.returncode == 0, result.stdout + result.stderr
    assert "uninstalled" in result.stdout, result.stdout
    assert _links(linked_consumer) == {}
    for rel in (
        ".anvil/install-metadata.json",
        ".anvil/pyproject.toml",
        ".anvil/uv.lock",
        "CLAUDE.md",
        "AGENTS.md",
    ):
        assert not (linked_consumer / rel).exists(), rel
    for rel in (".anvil/themes", ".anvil/voice", ".anvil/.gitignore"):
        assert (linked_consumer / rel).exists(), rel
    for rel in (".agents", ".claude"):
        assert not (linked_consumer / rel).exists(), f"an empty {rel}/ skeleton was left behind"


def test_uninstall_preserves_consumer_owned_files(linked_consumer: Path) -> None:
    edits = _plant_consumer_edits(linked_consumer)
    for rel in (".claude/skills/other-skill/SKILL.md", ".agents/skills/other/SKILL.md"):
        (linked_consumer / rel).parent.mkdir(parents=True)
        (linked_consumer / rel).write_text("---\nname: other\n---\n")
    (linked_consumer / ".claude" / "agents" / "other-agent.md").write_text("# mine\n")
    (linked_consumer / "README.md").write_text("consumer repo\n")
    # The Anvil block in the middle of a file the consumer owns, on both sides.
    for name in ("CLAUDE.md", "AGENTS.md"):
        merged = (linked_consumer / name).read_text()
        begin = merged.index("<!-- BEGIN ANVIL -->")
        end = merged.index("<!-- END ANVIL -->") + len("<!-- END ANVIL -->\n")
        (linked_consumer / name).write_text(
            "# Consumer notes\n\nkeep me\n\n" + merged[begin:end] + "after the block\n"
        )

    result = _uninstall(str(linked_consumer))

    assert result.returncode == 0, result.stdout + result.stderr
    for name in ("CLAUDE.md", "AGENTS.md"):
        text = (linked_consumer / name).read_text()
        assert text == "# Consumer notes\n\nkeep me\n\nafter the block\n", name
    for rel in (".claude/skills/other-skill/SKILL.md", ".agents/skills/other/SKILL.md"):
        assert (linked_consumer / rel).is_file(), rel
    assert (linked_consumer / ".claude" / "agents" / "other-agent.md").read_text() == "# mine\n"
    assert (linked_consumer / "README.md").is_file()
    for rel, content in edits.items():
        assert content in (linked_consumer / rel).read_bytes(), rel
    assert _links(linked_consumer) == {}
    assert not (linked_consumer / ".anvil" / "install-metadata.json").exists()


def test_uninstall_restores_a_merged_file_to_its_pre_install_bytes(tmp_path: Path) -> None:
    """An append-merged file loses the blank line the merge added, nothing else."""

    root = tmp_path / "link-root"
    root.mkdir()
    assert_ok(_host(root))
    consumer = tmp_path / "consumer"
    consumer.mkdir()
    (consumer / "CLAUDE.md").write_text("# Notes\n\nfirst\n")
    assert_ok(_link(root, consumer))
    assert "<!-- BEGIN ANVIL -->" in (consumer / "CLAUDE.md").read_text()

    result = _uninstall(str(consumer))

    assert result.returncode == 0, result.stdout + result.stderr
    assert (consumer / "CLAUDE.md").read_text() == "# Notes\n\nfirst\n"


def test_uninstall_never_touches_the_link_root(link_root: Path, linked_consumer: Path) -> None:
    before = tree_hash(_tree(link_root))
    marker = _mark(link_root)

    result = _uninstall(str(linked_consumer))

    assert result.returncode == 0, result.stdout + result.stderr
    assert _newer_than(link_root, marker) == []
    assert tree_hash(_tree(link_root)) == before
    assert (link_root / "anvil" / CHANNEL).is_symlink()


def test_uninstall_dry_run_prints_the_plan_and_writes_nothing(linked_consumer: Path) -> None:
    (linked_consumer / ".anvil" / "uv.lock").write_text("lock\n")
    before = _snapshot(linked_consumer)

    result = _uninstall("--dry-run", str(linked_consumer))

    assert result.returncode == 0, result.stdout + result.stderr
    assert "DRY-RUN" in result.stdout, result.stdout
    planned = (
        ".anvil/anvil",
        ".anvil/skills",
        ".agents/skills/anvil-memo",
        ".claude/skills/anvil-memo",
        ".anvil/install-metadata.json",
        ".anvil/pyproject.toml",
        ".anvil/uv.lock",
        "CLAUDE.md",
        "AGENTS.md",
    )
    for rel in planned:
        assert f"[dry-run] remove {rel}" in result.stdout, (
            f"{rel} missing from the plan:\n{result.stdout}"
        )
    assert _snapshot(linked_consumer) == before


# ---------------------------------------------------------------------------
# Refusals -- nothing is removed
# ---------------------------------------------------------------------------


def test_uninstall_refuses_a_copy_install_without_deleting_anything(copy_consumer: Path) -> None:
    before = _snapshot(copy_consumer)

    result = _uninstall(str(copy_consumer))

    assert result.returncode == 1, result.stdout + result.stderr
    assert "copy" in result.stderr.lower(), result.stderr
    assert _snapshot(copy_consumer) == before
    assert (copy_consumer / ".anvil" / "skills" / "memo" / "SKILL.md").is_file()


def test_uninstall_refuses_a_real_directory_at_a_linked_path(linked_consumer: Path) -> None:
    roles = linked_consumer / ".anvil" / "roles"
    roles.unlink()
    roles.mkdir()
    (roles / "MINE.md").write_text("consumer edit\n")
    # Snapshotted after the swap: the real directory is not a link any more.
    expected = _links(linked_consumer)

    result = _uninstall(str(linked_consumer))

    assert result.returncode == 1, result.stdout + result.stderr
    assert ".anvil/roles" in result.stderr, result.stderr
    assert (roles / "MINE.md").read_text() == "consumer edit\n"
    assert _links(linked_consumer) == expected, "a refusal must remove nothing"


def test_uninstall_refuses_a_regular_file_at_a_linked_path(linked_consumer: Path) -> None:
    venv = linked_consumer / ".anvil" / ".venv"
    venv.unlink()
    venv.write_text("not a venv\n")
    expected = _links(linked_consumer)

    result = _uninstall(str(linked_consumer))

    assert result.returncode == 1, result.stdout + result.stderr
    assert ".anvil/.venv" in result.stderr, result.stderr
    assert venv.read_text() == "not a venv\n"
    assert _links(linked_consumer) == expected, "a refusal must remove nothing"


def test_uninstall_refuses_a_skill_shim_that_is_not_a_link_into_the_channel(
    tmp_path: Path, linked_consumer: Path
) -> None:
    shim = linked_consumer / ".claude" / "skills" / "anvil-memo"
    shim.unlink()
    shim.symlink_to(tmp_path / "elsewhere")
    # Still a symlink, just not Anvil's: it must survive the refusal.
    expected = _links(linked_consumer)

    result = _uninstall(str(linked_consumer))

    assert result.returncode == 1, result.stdout + result.stderr
    assert ".claude/skills/anvil-memo" in result.stderr, result.stderr
    assert shim.is_symlink()
    assert _links(linked_consumer) == expected, "a refusal must remove nothing"

def test_uninstall_refuses_a_file_with_an_unterminated_anvil_block(linked_consumer: Path) -> None:
    agents = linked_consumer / "AGENTS.md"
    agents.write_text(
        agents.read_text().replace("<!-- END ANVIL -->\n", "") + "# consumer notes after it\n"
    )
    expected = _links(linked_consumer)

    result = _uninstall(str(linked_consumer))

    assert result.returncode == 1, result.stdout + result.stderr
    assert "AGENTS.md" in result.stderr, result.stderr
    assert "# consumer notes after it" in agents.read_text()
    assert _links(linked_consumer) == expected, "a refusal must remove nothing"


def test_uninstall_without_an_install_exits_two(tmp_path: Path) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    result = _uninstall(str(empty))
    assert result.returncode == 2, result.stdout + result.stderr
    assert "nothing to uninstall" in result.stderr, result.stderr

    (empty / ".anvil").mkdir()
    result = _uninstall(str(empty))
    assert result.returncode == 2, result.stdout + result.stderr
    assert "nothing to uninstall" in result.stderr, result.stderr


@pytest.mark.parametrize("spelling", ["trailing-slash", "relative"])
def test_uninstall_accepts_a_target_path_in_either_spelling(
    linked_consumer: Path, spelling: str
) -> None:
    """The root is normalised to one absolute spelling before any path is built from it."""

    if spelling == "trailing-slash":
        result = _uninstall(f"{linked_consumer}/")
    else:
        result = _uninstall(linked_consumer.name, cwd=linked_consumer.parent)

    assert result.returncode == 0, result.stdout + result.stderr
    assert _links(linked_consumer) == {}
    assert not (linked_consumer / ".anvil" / "install-metadata.json").exists()


def test_uninstall_rejects_unknown_arguments(linked_consumer: Path) -> None:
    result = _uninstall("--force", str(linked_consumer))
    assert result.returncode == 1, result.stdout + result.stderr
    assert "unknown argument" in result.stderr, result.stderr
    assert _links(linked_consumer) == _expected_links(_link_root_of(linked_consumer))


# ---------------------------------------------------------------------------
# Absent and dangling things are tolerated
# ---------------------------------------------------------------------------


def test_uninstall_tolerates_a_missing_agents_link_and_a_pruned_channel(
    tmp_path: Path,
) -> None:
    """The agents link is optional, and a pruned channel must not block the cleanup."""

    root = tmp_path / "link-root"
    root.mkdir()
    assert_ok(_host(root))
    consumer = tmp_path / "consumer"
    consumer.mkdir()
    assert_ok(_link(root, consumer))
    (consumer / ".claude" / "agents" / "anvil").unlink()
    channel = root / "anvil" / CHANNEL
    channel.unlink()
    shutil.rmtree(_tree(root))
    assert all(not (consumer / rel).exists() for rel in FIXED_LINKS)

    result = _uninstall(str(consumer))

    assert result.returncode == 0, result.stdout + result.stderr
    assert _links(consumer) == {}
    assert not (consumer / ".anvil" / "install-metadata.json").exists()
    assert "dangling" in result.stdout, (
        f"the report must say the channel was not there:\n{result.stdout}"
    )


# ---------------------------------------------------------------------------
# INSTALLER-CONTRACT L4 -- how the consumer root is found
# ---------------------------------------------------------------------------


def test_uninstall_through_the_symlinked_script_resolves_its_own_consumer(
    link_root: Path, tmp_path: Path
) -> None:
    """Invoked as ``<consumer>/.anvil/scripts/uninstall-anvil.sh`` from anywhere."""

    target, other = tmp_path / "one", tmp_path / "two"
    for consumer in (target, other):
        consumer.mkdir()
        assert_ok(_link(link_root, consumer))

    result = _uninstall(
        "--yes", script=target / ".anvil" / "scripts" / "uninstall-anvil.sh", cwd=tmp_path
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert _links(target) == {}
    assert _links(other) == _expected_links(link_root)
    assert (other / ".anvil" / "install-metadata.json").is_file()


def test_uninstall_resolves_the_root_from_claude_project_dir(
    link_root: Path, tmp_path: Path
) -> None:
    first, second = tmp_path / "one", tmp_path / "two"
    for consumer in (first, second):
        consumer.mkdir()
        assert_ok(_link(link_root, consumer))

    result = _uninstall("--yes", cwd=second, env={"CLAUDE_PROJECT_DIR": str(first)})

    assert result.returncode == 0, result.stdout + result.stderr
    assert _links(first) == {}
    assert _links(second) == _expected_links(link_root)


# ---------------------------------------------------------------------------
# Confirmation prompt (a TTY only), and the installer's --uninstall dispatch
# ---------------------------------------------------------------------------


def _uninstall_on_a_pty(consumer: Path, reply: str) -> subprocess.CompletedProcess[str]:
    """Run the uninstaller with a terminal on stdin, so it prompts, and answer it."""

    master, slave = pty.openpty()
    try:
        process = subprocess.Popen(
            ["bash", str(UNINSTALLER), str(consumer)],
            stdin=slave,
            stdout=slave,
            stderr=slave,
            cwd=REPO_ROOT,
        )
        os.close(slave)
        os.write(master, f"{reply}\n".encode())
        output = b""
        deadline = time.time() + 60
        while True:
            ready, _, _ = select.select([master], [], [], 1)
            if not ready:
                if time.time() > deadline:
                    process.kill()
                    break
                continue
            try:
                chunk = os.read(master, 4096)
            except OSError:
                break
            if not chunk:
                break
            output += chunk
        return subprocess.CompletedProcess(
            process.args, process.wait(timeout=30), output.decode(errors="replace"), ""
        )
    finally:
        os.close(master)


def test_uninstall_prompts_on_a_tty_and_honours_a_no(linked_consumer: Path) -> None:
    expected = _links(linked_consumer)

    result = _uninstall_on_a_pty(linked_consumer, "n")

    assert "Proceed?" in result.stdout, result.stdout
    assert "cancelled" in result.stdout, result.stdout
    assert _links(linked_consumer) == expected
    assert (linked_consumer / ".anvil" / "install-metadata.json").is_file()


def test_uninstall_prompts_on_a_tty_and_honours_a_yes(linked_consumer: Path) -> None:
    result = _uninstall_on_a_pty(linked_consumer, "y")

    assert "Proceed?" in result.stdout, result.stdout
    assert result.returncode == 0, result.stdout
    assert _links(linked_consumer) == {}


def test_install_uninstall_dispatches_to_the_uninstaller(link_root: Path, tmp_path: Path) -> None:
    consumer = tmp_path / "consumer"
    consumer.mkdir()
    assert_ok(_link(link_root, consumer))
    before = _snapshot(consumer)

    preview = _run("--uninstall", "--dry-run", str(consumer))
    assert_ok(preview)
    assert "[dry-run] remove .anvil/anvil" in preview.stdout, preview.stdout
    assert _snapshot(consumer) == before

    result = _run("--uninstall", str(consumer))
    assert_ok(result)
    assert _links(consumer) == {}
    assert not (consumer / ".anvil" / "install-metadata.json").exists()


def test_install_uninstall_relays_the_uninstallers_refusal(copy_consumer: Path) -> None:
    before = _snapshot(copy_consumer)

    result = _run("--uninstall", str(copy_consumer))

    assert result.returncode == 1, result.stdout + result.stderr
    assert "copy" in result.stderr.lower(), result.stderr
    assert _snapshot(copy_consumer) == before


@pytest.mark.parametrize(
    ("args", "with_consumer", "message"),
    [
        (["--host"], True, "mutually exclusive"),
        (["--link"], True, "mutually exclusive"),
        (["--copy"], True, "mutually exclusive"),
        (
            ["--skills=memo"],
            True,
            "--skills= is a copy-mode flag and is not valid with --uninstall",
        ),
        (["--force"], True, "--force is a copy-mode flag and is not valid with --uninstall"),
        (
            ["--fix-tracked"],
            True,
            "--fix-tracked is a copy-mode flag and is not valid with --uninstall",
        ),
        (["--no-sync"], True, "--no-sync is a copy-mode flag and is not valid with --uninstall"),
        (["--root=/opt/2amlogic"], True, "--root requires --host or --link"),
        ([], False, "--uninstall requires the consumer repository"),
    ],
)
def test_uninstall_flag_takes_no_other_mode_or_copy_flag(
    link_root: Path, linked_consumer: Path, args: list[str], with_consumer: bool, message: str
) -> None:
    consumer_args = [str(linked_consumer)] if with_consumer else []

    result = _run("--uninstall", *args, *consumer_args)

    assert result.returncode != 0, result.stdout
    assert message in result.stderr, result.stderr
    assert _links(linked_consumer) == _expected_links(link_root), (
        "a refused invocation must remove nothing"
    )


def test_help_documents_uninstall() -> None:
    result = subprocess.run(
        ["bash", str(INSTALLER), "--help"], capture_output=True, text=True, check=True
    )
    assert "--uninstall <consumer>" in result.stdout
    assert "install-anvil.sh --uninstall /tmp/test-repo" in result.stdout

    result = _uninstall("--help")
    assert_ok(result)
    assert "uninstall-anvil.sh" in result.stdout
    assert "Exit codes" in result.stdout


def test_uninstall_cleans_legacy_depth2_agents_anvil_symlink(
    link_root: Path, linked_consumer: Path
) -> None:
    """A legacy layout-3 ``.agents/skills/anvil`` link is also removed cleanly."""

    for p in list((linked_consumer / ".agents" / "skills").glob("anvil-*")):
        p.unlink()
    legacy = linked_consumer / ".agents" / "skills" / "anvil"
    legacy.symlink_to(link_root / "anvil" / CHANNEL / "codex-skills", target_is_directory=True)

    result = _uninstall(str(linked_consumer))
    assert result.returncode == 0, result.stdout + result.stderr
    assert _links(linked_consumer) == {}
    assert not (linked_consumer / ".agents").exists()
