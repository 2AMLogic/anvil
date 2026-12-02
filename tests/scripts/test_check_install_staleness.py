"""Regression tests for ``scripts/check-install-staleness.sh`` (issue #1320).

The script is the "am I actually current?" read site that
``/repo:update-tools`` lacked: it reads a consumer's
``.anvil/install-metadata.json`` and reports whether every installed skill's
body is at the recorded top-level ``anvil_version``, or whether some are frozen
behind it because a prior install declined to overwrite consumer-modified
files.

Contract under test:

* exit ``0`` — uniformly current (``skipped_overrides`` empty)
* exit ``1`` — N skill(s) frozen behind, each named with its ``skill_versions``
  value (or ``unknown`` for a pre-#633 manifest)
* exit ``2`` — could not evaluate (no manifest, no ``anvil_version``)

A linked consumer (``install.sh --link``, issue #1562) records no version at
all: its manifest names a channel under a link root and the channel decides
the version (issue #1563). For ``mode: "linked"`` the script therefore reads
``<link_root>/anvil/<channel>/VERSION`` and ``layout_version`` and judges the
consumer against the manifest's ``layout_version`` and ``min_version``:

* exit ``0`` — current: same ``layout_version`` and channel ``VERSION >= min_version``
* exit ``1`` — behind: the ``layout_version`` differs or ``VERSION < min_version``
* exit ``2`` — could not evaluate: the channel is missing / dangling, or the
  linked manifest lacks a field

The manifest is written directly rather than produced by a full installer run:
these cases are about the *parse and verdict*, and the installer's own
manifest-writing contract is covered by ``test_install_staleness_report.py``.
That keeps the suite fast and lets the pre-#633 / malformed shapes be
constructed exactly. The linked cases build the channel's two files the same
way, so no ``--host`` install is needed.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
CHECK = REPO_ROOT / "scripts" / "check-install-staleness.sh"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(CHECK), *args],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
    )


def _write_manifest(target: Path, manifest: dict, *, pretty: bool = False) -> Path:
    anvil = target / ".anvil"
    anvil.mkdir(parents=True, exist_ok=True)
    path = anvil / "install-metadata.json"
    path.write_text(
        json.dumps(manifest, indent=2 if pretty else None) + "\n",
    )
    return path


def _manifest(
    *,
    version: str = "0.11.6",
    commit: str = "abc1234",
    installed: list[str] | None = None,
    skipped: list[str] | None = None,
    skill_versions: dict[str, str] | None = None,
) -> dict:
    out = {
        "anvil_version": version,
        "commit": commit,
        "layout_version": 2,
        "installed_skills": installed if installed is not None else ["memo", "deck"],
        "skipped_overrides": skipped or [],
        "skill_hashes": {},
        "lib_hash": "",
    }
    if skill_versions is not None:
        out["skill_versions"] = skill_versions
    return out


def _write_channel(
    root: Path, *, version: str = "0.11.61", layout: int = 3, channel: str = "stable"
) -> Path:
    """The two files of ``<root>/anvil/<channel>`` a linked check reads."""

    channel_dir = root / "anvil" / channel
    channel_dir.mkdir(parents=True)
    (channel_dir / "VERSION").write_text(version + "\n")
    (channel_dir / "layout_version").write_text(f"{layout}\n")
    return channel_dir


def _linked_manifest(
    *, link_root: Path, channel: str = "stable", layout: int = 3, min_version: str = "0.11.60"
) -> dict:
    """The ``L5`` manifest ``install.sh --link`` writes (issue #1562)."""

    return {
        "mode": "linked",
        "link_root": str(link_root),
        "channel": channel,
        "layout_version": layout,
        "min_version": min_version,
    }


# ---------------------------------------------------------------------------
# Verdict cases
# ---------------------------------------------------------------------------


def test_uniformly_current_exits_zero(tmp_path: Path) -> None:
    """No skipped overrides → exit 0 and no frozen-skill wording."""

    _write_manifest(
        tmp_path,
        _manifest(skill_versions={"memo": "0.11.6", "deck": "0.11.6"}),
    )

    result = _run(str(tmp_path))
    assert result.returncode == 0, result.stdout + result.stderr
    assert "0.11.6" in result.stdout
    assert "all 2 installed skill(s) at 0.11.6" in result.stdout, result.stdout
    assert "frozen" not in result.stdout, (
        f"a uniformly-current tree reported frozen skills:\n{result.stdout}"
    )


def test_one_of_several_frozen_exits_one_and_names_the_skill(tmp_path: Path) -> None:
    """The reported incident's shape: version matches, content does not."""

    _write_manifest(
        tmp_path,
        _manifest(
            version="0.11.6",
            installed=["deck"],
            skipped=["memo"],
            skill_versions={"memo": "0.10.1", "deck": "0.11.6"},
        ),
    )

    result = _run(str(tmp_path))
    assert result.returncode == 1, (
        "a tree with a frozen skill must not report exit 0 (the bare 'current' "
        f"this script exists to remove):\n{result.stdout}{result.stderr}"
    )
    assert "NOT uniformly current" in result.stdout, result.stdout
    assert "1 of 2" in result.stdout, result.stdout
    assert "memo" in result.stdout and "0.10.1" in result.stdout, result.stdout
    # The skill that upgraded cleanly is never named — the report lists the
    # frozen skills only, so a mention of `deck` anywhere is a false positive.
    assert "deck" not in result.stdout, (
        f"an up-to-date skill was reported as frozen:\n{result.stdout}"
    )


def test_all_skills_frozen(tmp_path: Path) -> None:
    """Edge case: every skill skipped — the whole tree is behind."""

    _write_manifest(
        tmp_path,
        _manifest(
            installed=[],
            skipped=["memo", "deck", "help"],
            skill_versions={"memo": "0.10.1", "deck": "0.10.1", "help": "0.9.0"},
        ),
    )

    result = _run(str(tmp_path))
    assert result.returncode == 1
    assert "3 of 3" in result.stdout, result.stdout
    for skill, ver in (("memo", "0.10.1"), ("deck", "0.10.1"), ("help", "0.9.0")):
        assert skill in result.stdout, result.stdout
        assert ver in result.stdout, result.stdout


def test_legacy_manifest_without_skill_versions_reports_unknown(
    tmp_path: Path,
) -> None:
    """A pre-#633 manifest degrades to 'unknown' — never a guess, never a crash."""

    _write_manifest(
        tmp_path,
        _manifest(version="0.11.6", installed=["deck"], skipped=["memo"]),
    )

    result = _run(str(tmp_path))
    assert result.returncode == 1, result.stdout + result.stderr
    assert "unknown" in result.stdout, (
        f"legacy manifest did not degrade to 'unknown':\n{result.stdout}"
    )
    assert "memo                     frozen at unknown" in result.stdout, result.stdout
    assert "frozen at 0.11.6" not in result.stdout, (
        "the top-level anvil_version was substituted for a missing per-skill "
        f"version — the exact conflation #1320 is about:\n{result.stdout}"
    )


def test_pretty_printed_manifest_parses_identically(tmp_path: Path) -> None:
    """The parse must not depend on one-line vs. indented JSON.

    A consumer, an editor, or another tool may have reformatted the manifest;
    the installer's own readers flatten newlines first for exactly this reason.
    """

    _write_manifest(
        tmp_path,
        _manifest(
            installed=["deck"],
            skipped=["memo"],
            skill_versions={"memo": "0.10.1", "deck": "0.11.6"},
        ),
        pretty=True,
    )

    result = _run(str(tmp_path))
    assert result.returncode == 1, result.stdout + result.stderr
    assert "memo" in result.stdout and "0.10.1" in result.stdout, result.stdout


# ---------------------------------------------------------------------------
# Could-not-evaluate cases
# ---------------------------------------------------------------------------


def test_missing_manifest_exits_two(tmp_path: Path) -> None:
    """Not an anvil install → 'could not evaluate', never a false 'current'."""

    result = _run(str(tmp_path))
    assert result.returncode == 2, result.stdout + result.stderr
    assert "could not evaluate" in result.stderr, result.stderr


def test_manifest_without_anvil_version_exits_two(tmp_path: Path) -> None:
    """A manifest missing the version field cannot be judged — say so."""

    manifest = _manifest()
    manifest.pop("anvil_version")
    _write_manifest(tmp_path, manifest)

    result = _run(str(tmp_path))
    assert result.returncode == 2, result.stdout + result.stderr
    assert "anvil_version" in result.stderr, result.stderr


# ---------------------------------------------------------------------------
# Output modes
# ---------------------------------------------------------------------------


def test_json_mode_emits_parseable_output(tmp_path: Path) -> None:
    """``--json`` is the shape a tool (e.g. /repo:update-tools) consumes."""

    _write_manifest(
        tmp_path,
        _manifest(
            version="0.11.6",
            installed=["deck"],
            skipped=["memo"],
            skill_versions={"memo": "0.10.1", "deck": "0.11.6"},
        ),
    )

    result = _run(str(tmp_path), "--json")
    assert result.returncode == 1, result.stdout + result.stderr
    payload = json.loads(result.stdout)
    assert payload["anvil_version"] == "0.11.6"
    assert payload["uniformly_current"] is False
    assert payload["frozen_count"] == 1
    assert payload["skill_count"] == 2
    assert payload["frozen_skills"] == [{"skill": "memo", "frozen_at": "0.10.1"}]


def test_json_mode_on_a_clean_install(tmp_path: Path) -> None:
    """The empty ``frozen_skills`` array must still be valid JSON."""

    _write_manifest(
        tmp_path, _manifest(skill_versions={"memo": "0.11.6", "deck": "0.11.6"})
    )

    result = _run(str(tmp_path), "--json")
    assert result.returncode == 0, result.stdout + result.stderr
    payload = json.loads(result.stdout)
    assert payload["uniformly_current"] is True
    assert payload["frozen_skills"] == []
    assert payload["frozen_count"] == 0


def test_quiet_mode_is_exit_code_only(tmp_path: Path) -> None:
    """``--quiet`` suppresses the report but keeps the verdict."""

    _write_manifest(
        tmp_path,
        _manifest(
            installed=["deck"], skipped=["memo"], skill_versions={"memo": "0.10.1"}
        ),
    )

    result = _run(str(tmp_path), "--quiet")
    assert result.returncode == 1
    assert result.stdout.strip() == "", (
        f"--quiet still printed a report:\n{result.stdout}"
    )


def test_script_never_writes_to_the_target(tmp_path: Path) -> None:
    """Strictly read-only: the manifest's bytes and mtime are untouched.

    The script is invoked against live consumer repos by an "am I current"
    check; a read site that mutates what it inspects would be a far worse
    defect than the one it fixes.
    """

    manifest_path = _write_manifest(
        tmp_path,
        _manifest(
            installed=["deck"], skipped=["memo"], skill_versions={"memo": "0.10.1"}
        ),
    )
    before_bytes = manifest_path.read_bytes()
    before_mtime = manifest_path.stat().st_mtime_ns
    before_tree = sorted(p.relative_to(tmp_path) for p in tmp_path.rglob("*"))

    assert _run(str(tmp_path)).returncode == 1

    assert manifest_path.read_bytes() == before_bytes
    assert manifest_path.stat().st_mtime_ns == before_mtime
    assert sorted(p.relative_to(tmp_path) for p in tmp_path.rglob("*")) == before_tree


def test_unknown_option_exits_two(tmp_path: Path) -> None:
    """Bad args are a 'could not evaluate', not a silent pass."""

    result = _run(str(tmp_path), "--no-such-flag")
    assert result.returncode == 2, result.stdout + result.stderr


# ---------------------------------------------------------------------------
# Linked mode (issue #1563): the channel decides the version
# ---------------------------------------------------------------------------


def test_linked_current_exits_zero(tmp_path: Path) -> None:
    """Same layout, channel VERSION >= min_version -> exit 0, no frozen wording."""

    link_root = tmp_path / "link-root"
    _write_channel(link_root, version="0.11.61")
    consumer = tmp_path / "consumer"
    _write_manifest(consumer, _linked_manifest(link_root=link_root, min_version="0.11.60"))

    result = _run(str(consumer))
    assert result.returncode == 0, result.stdout + result.stderr
    assert "0.11.61" in result.stdout
    assert "linked" in result.stdout, result.stdout
    assert "frozen" not in result.stdout, (
        f"a current linked consumer reported frozen skills:\n{result.stdout}"
    )


def test_linked_version_equal_to_min_version_is_current(tmp_path: Path) -> None:
    """`>=` is the contract: the min_version itself is still current."""

    link_root = tmp_path / "link-root"
    _write_channel(link_root, version="0.11.60")
    consumer = tmp_path / "consumer"
    _write_manifest(consumer, _linked_manifest(link_root=link_root, min_version="0.11.60"))

    assert _run(str(consumer)).returncode == 0


def test_linked_compares_versions_numerically(tmp_path: Path) -> None:
    """0.11.10 >= 0.11.9: a plain string comparison would get this backwards."""

    link_root = tmp_path / "link-root"
    _write_channel(link_root, version="0.11.10")
    consumer = tmp_path / "consumer"
    _write_manifest(consumer, _linked_manifest(link_root=link_root, min_version="0.11.9"))

    assert _run(str(consumer)).returncode == 0


def test_linked_pretty_printed_manifest_parses_identically(tmp_path: Path) -> None:
    """The unquoted integer ``layout_version`` must parse in indented JSON too."""

    link_root = tmp_path / "link-root"
    _write_channel(link_root)
    consumer = tmp_path / "consumer"
    _write_manifest(
        consumer, _linked_manifest(link_root=link_root), pretty=True
    )

    assert _run(str(consumer)).returncode == 0


def test_linked_layout_mismatch_exits_one(tmp_path: Path) -> None:
    """The consumer was linked at another layout than the channel carries."""

    link_root = tmp_path / "link-root"
    _write_channel(link_root, layout=3)
    consumer = tmp_path / "consumer"
    _write_manifest(consumer, _linked_manifest(link_root=link_root, layout=2))

    result = _run(str(consumer))
    assert result.returncode == 1, (
        "a layout_version mismatch must not report exit 0:\n"
        f"{result.stdout}{result.stderr}"
    )
    assert "layout_version" in result.stdout, result.stdout
    assert "2" in result.stdout and "3" in result.stdout, result.stdout
    assert "install.sh --link" in result.stdout, (
        f"the report must say how to adopt the channel's layout:\n{result.stdout}"
    )


def test_linked_min_version_behind_exits_one(tmp_path: Path) -> None:
    """The channel points at a version older than this repo is known to work with."""

    link_root = tmp_path / "link-root"
    _write_channel(link_root, version="0.11.59")
    consumer = tmp_path / "consumer"
    _write_manifest(consumer, _linked_manifest(link_root=link_root, min_version="0.11.60"))

    result = _run(str(consumer))
    assert result.returncode == 1, result.stdout + result.stderr
    assert "min_version" in result.stdout, result.stdout
    assert "0.11.59" in result.stdout and "0.11.60" in result.stdout, result.stdout
    assert "install.sh --host" in result.stdout, (
        f"the report must say how to move the channel:\n{result.stdout}"
    )


@pytest.mark.parametrize(
    "shape",
    ["missing-root", "missing-channel", "dangling-channel", "no-version-file"],
)
def test_linked_channel_unresolvable_exits_two(tmp_path: Path, shape: str) -> None:
    """A channel that cannot be read is 'could not evaluate', never a verdict."""

    link_root = tmp_path / "link-root"
    consumer = tmp_path / "consumer"
    if shape == "dangling-channel":
        _write_channel(link_root)
        dangling = link_root / "anvil" / "canary"
        dangling.symlink_to(link_root / "anvil" / "versions" / "9.9.9")
        channel = "canary"
    elif shape == "no-version-file":
        _write_channel(link_root)
        (link_root / "anvil" / "stable" / "VERSION").unlink()
        channel = "stable"
    elif shape == "missing-channel":
        _write_channel(link_root)
        channel = "canary"
    else:
        channel = "stable"
    _write_manifest(consumer, _linked_manifest(link_root=link_root, channel=channel))

    result = _run(str(consumer))
    assert result.returncode == 2, (
        f"{shape}: an unresolvable channel must be exit 2:\n{result.stdout}{result.stderr}"
    )
    assert "could not evaluate" in result.stderr, result.stderr


@pytest.mark.parametrize("missing", ["link_root", "channel", "layout_version", "min_version"])
def test_linked_manifest_missing_a_field_exits_two(tmp_path: Path, missing: str) -> None:
    """A linked manifest that cannot name its channel cannot be judged."""

    link_root = tmp_path / "link-root"
    _write_channel(link_root)
    manifest = _linked_manifest(link_root=link_root)
    manifest.pop(missing)
    consumer = tmp_path / "consumer"
    _write_manifest(consumer, manifest)

    result = _run(str(consumer))
    assert result.returncode == 2, result.stdout + result.stderr
    assert "could not evaluate" in result.stderr, result.stderr
    assert missing in result.stderr, result.stderr


def test_linked_json_mode_emits_parseable_output(tmp_path: Path) -> None:
    """``--json`` keeps the copy-mode verdict key and adds the linked facts."""

    link_root = tmp_path / "link-root"
    _write_channel(link_root, version="0.11.61")
    consumer = tmp_path / "consumer"
    _write_manifest(consumer, _linked_manifest(link_root=link_root, min_version="0.11.60"))

    result = _run(str(consumer), "--json")
    assert result.returncode == 0, result.stdout + result.stderr
    payload = json.loads(result.stdout)
    assert payload["mode"] == "linked"
    assert payload["anvil_version"] == "0.11.61"
    assert payload["channel"] == "stable"
    assert payload["link_root"] == str(link_root)
    assert payload["layout_version"] == 3
    assert payload["min_version"] == "0.11.60"
    assert payload["uniformly_current"] is True
    assert payload["problems"] == []


def test_linked_json_mode_on_a_behind_consumer(tmp_path: Path) -> None:
    """Each difference is one entry in ``problems``."""

    link_root = tmp_path / "link-root"
    _write_channel(link_root, version="0.11.59", layout=4)
    consumer = tmp_path / "consumer"
    _write_manifest(consumer, _linked_manifest(link_root=link_root, layout=3))

    result = _run(str(consumer), "--json")
    assert result.returncode == 1, result.stdout + result.stderr
    payload = json.loads(result.stdout)
    assert payload["uniformly_current"] is False
    assert payload["anvil_version"] == "0.11.59"
    assert payload["channel_layout_version"] == 4
    assert len(payload["problems"]) == 2, payload["problems"]
    assert any("layout_version" in p for p in payload["problems"])
    assert any("min_version" in p for p in payload["problems"])


@pytest.mark.parametrize(
    ("layout", "version", "expected"),
    [(3, "0.11.61", 0), (2, "0.11.61", 1), (3, "0.11.59", 1)],
)
def test_linked_quiet_mode_is_exit_code_only(
    tmp_path: Path, layout: int, version: str, expected: int
) -> None:
    """``--quiet`` suppresses the report but keeps the verdict, as in copy mode."""

    link_root = tmp_path / "link-root"
    _write_channel(link_root, version=version)
    consumer = tmp_path / "consumer"
    _write_manifest(
        consumer, _linked_manifest(link_root=link_root, layout=layout, min_version="0.11.60")
    )

    result = _run(str(consumer), "--quiet")
    assert result.returncode == expected, result.stdout + result.stderr
    assert result.stdout.strip() == "", f"--quiet still printed a report:\n{result.stdout}"


def test_linked_quiet_mode_suppresses_the_could_not_evaluate_message(tmp_path: Path) -> None:
    consumer = tmp_path / "consumer"
    _write_manifest(
        consumer, _linked_manifest(link_root=tmp_path / "nowhere")
    )

    result = _run(str(consumer), "--quiet")
    assert result.returncode == 2
    assert result.stdout.strip() == "" and result.stderr.strip() == "", (
        f"--quiet still printed:\n{result.stdout}{result.stderr}"
    )


def _files_state(*roots: Path) -> dict[str, tuple[bytes, int]]:
    """Every regular file below ``roots``: relative path -> (bytes, mtime_ns)."""

    out: dict[str, tuple[bytes, int]] = {}
    for root in roots:
        for path in sorted(root.rglob("*")):
            if path.is_file():
                out[str(path)] = (path.read_bytes(), path.stat().st_mtime_ns)
    return out


def test_linked_check_never_writes_to_the_consumer_or_the_link_root(tmp_path: Path) -> None:
    """Strictly read-only on both sides of the link (L4: nothing under the link root)."""

    link_root = tmp_path / "link-root"
    _write_channel(link_root)
    consumer = tmp_path / "consumer"
    _write_manifest(consumer, _linked_manifest(link_root=link_root))
    before = _files_state(consumer, link_root)

    for args in ([], ["--json"], ["--quiet"]):
        assert _run(str(consumer), *args).returncode == 0
    behind = tmp_path / "behind"
    _write_manifest(behind, _linked_manifest(link_root=link_root, layout=2))
    assert _run(str(behind)).returncode == 1
    assert _run(str(tmp_path / "nowhere"), "--json").returncode == 2

    assert _files_state(consumer, link_root) == before
