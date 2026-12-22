"""Tests for `anvil:diff`'s input-mode resolution (issue #925).

Covers ``resolve_body_file``, ``enumerate_versions``,
``resolve_version_pair`` (including the pinned-``.latest``-symlink case
via ``anvil.lib.latest_resolution``), ``resolve_deslop_pair``, and the
issue #1628 output guard (``version_dir_inputs``, ``deslop_inputs``,
``check_output_path``).

Test filename is distinct per the #58 packaging convention.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from _diff_skill_lib import sources


def _make_version(thread_dir: Path, slug: str, n: int, body: str) -> Path:
    version_dir = thread_dir / f"{slug}.{n}"
    version_dir.mkdir(parents=True, exist_ok=True)
    (version_dir / f"{slug}.md").write_text(body, encoding="utf-8")
    return version_dir


# ---------------------------------------------------------------------------
# resolve_body_file
# ---------------------------------------------------------------------------


def test_resolve_body_file_finds_markdown(tmp_path: Path) -> None:
    version_dir = _make_version(tmp_path, "acme", 1, "hello\n")
    found = sources.resolve_body_file(version_dir)
    assert found == version_dir / "acme.md"


def test_resolve_body_file_finds_tex_when_no_markdown(tmp_path: Path) -> None:
    version_dir = tmp_path / "spec.2"
    version_dir.mkdir()
    (version_dir / "spec.tex").write_text("\\section{X}\n", encoding="utf-8")
    found = sources.resolve_body_file(version_dir)
    assert found == version_dir / "spec.tex"


def test_resolve_body_file_falls_back_to_largest_candidate(tmp_path: Path) -> None:
    version_dir = tmp_path / "thing.1"
    version_dir.mkdir()
    (version_dir / "small.md").write_text("x\n", encoding="utf-8")
    (version_dir / "bigger.md").write_text("x" * 500 + "\n", encoding="utf-8")
    found = sources.resolve_body_file(version_dir, slug="thing")
    assert found == version_dir / "bigger.md"


def test_resolve_body_file_returns_none_when_nothing_found(tmp_path: Path) -> None:
    version_dir = tmp_path / "empty.1"
    version_dir.mkdir()
    assert sources.resolve_body_file(version_dir) is None


def test_resolve_body_file_missing_dir_returns_none(tmp_path: Path) -> None:
    assert sources.resolve_body_file(tmp_path / "nope.1") is None


# ---------------------------------------------------------------------------
# enumerate_versions
# ---------------------------------------------------------------------------


def test_enumerate_versions_sorted(tmp_path: Path) -> None:
    _make_version(tmp_path, "acme", 1, "v1\n")
    _make_version(tmp_path, "acme", 3, "v3\n")
    _make_version(tmp_path, "acme", 2, "v2\n")
    assert sources.enumerate_versions(tmp_path, "acme") == [1, 2, 3]


def test_enumerate_versions_missing_thread_dir(tmp_path: Path) -> None:
    assert sources.enumerate_versions(tmp_path / "nope", "acme") == []


def test_enumerate_versions_ignores_critic_siblings(tmp_path: Path) -> None:
    _make_version(tmp_path, "acme", 1, "v1\n")
    (tmp_path / "acme.1.review").mkdir()
    assert sources.enumerate_versions(tmp_path, "acme") == [1]


# ---------------------------------------------------------------------------
# resolve_version_pair
# ---------------------------------------------------------------------------


def test_resolve_version_pair_defaults_to_latest_and_previous(tmp_path: Path) -> None:
    _make_version(tmp_path, "acme", 1, "v1\n")
    _make_version(tmp_path, "acme", 2, "v2\n")
    _make_version(tmp_path, "acme", 3, "v3\n")

    left, right = sources.resolve_version_pair(tmp_path, "acme")
    assert left.name == "acme.2"
    assert right.name == "acme.3"


def test_resolve_version_pair_explicit_from_to(tmp_path: Path) -> None:
    _make_version(tmp_path, "acme", 1, "v1\n")
    _make_version(tmp_path, "acme", 2, "v2\n")
    _make_version(tmp_path, "acme", 3, "v3\n")

    left, right = sources.resolve_version_pair(tmp_path, "acme", from_n=1, to_n=3)
    assert left.name == "acme.1"
    assert right.name == "acme.3"


def test_resolve_version_pair_honors_pinned_latest_symlink(tmp_path: Path) -> None:
    _make_version(tmp_path, "acme", 1, "v1\n")
    _make_version(tmp_path, "acme", 2, "v2\n")
    _make_version(tmp_path, "acme", 3, "v3\n")
    # Pin .latest at v2 even though v3 exists (issue #288's load-bearing
    # AC, re-verified here through resolve_version_pair's default path).
    os.symlink("acme.2", tmp_path / "acme.latest")

    left, right = sources.resolve_version_pair(tmp_path, "acme")
    assert right == tmp_path / "acme.latest"
    assert left.name == "acme.1"


def test_resolve_version_pair_no_versions_raises(tmp_path: Path) -> None:
    with pytest.raises(sources.VersionPairError):
        sources.resolve_version_pair(tmp_path, "acme")


def test_resolve_version_pair_single_version_requires_explicit_from(
    tmp_path: Path,
) -> None:
    _make_version(tmp_path, "acme", 1, "v1\n")
    with pytest.raises(sources.VersionPairError):
        sources.resolve_version_pair(tmp_path, "acme")


def test_resolve_version_pair_explicit_missing_from_raises(tmp_path: Path) -> None:
    _make_version(tmp_path, "acme", 1, "v1\n")
    with pytest.raises(sources.VersionPairError):
        sources.resolve_version_pair(tmp_path, "acme", from_n=99, to_n=1)


def test_resolve_version_pair_explicit_missing_to_raises(tmp_path: Path) -> None:
    _make_version(tmp_path, "acme", 1, "v1\n")
    with pytest.raises(sources.VersionPairError):
        sources.resolve_version_pair(tmp_path, "acme", to_n=99)


# ---------------------------------------------------------------------------
# resolve_version_dir
# ---------------------------------------------------------------------------


def test_resolve_version_dir_passes_numbered_dir_through(tmp_path: Path) -> None:
    version_dir = _make_version(tmp_path, "acme", 3, "v3\n")
    assert sources.resolve_version_dir(version_dir) == version_dir


def test_resolve_version_dir_follows_symlink_to_numbered_target(tmp_path: Path) -> None:
    target = _make_version(tmp_path, "acme", 3, "v3\n")
    os.symlink("acme.3", tmp_path / "acme.latest")
    base = sources.resolve_version_dir(tmp_path / "acme.latest")
    assert base == target.resolve()
    assert base.name == "acme.3"


def test_resolve_version_dir_keeps_real_latest_directory(tmp_path: Path) -> None:
    latest = tmp_path / "acme.latest"
    latest.mkdir()
    assert sources.resolve_version_dir(latest) == latest


def test_resolve_version_dir_dangling_symlink_falls_back(tmp_path: Path) -> None:
    latest = tmp_path / "acme.latest"
    os.symlink("acme.9", latest)
    assert sources.resolve_version_dir(latest) == latest


def test_resolve_version_dir_falls_back_when_target_stat_is_denied(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = _make_version(tmp_path, "acme", 3, "v3\n").resolve()
    latest = tmp_path / "acme.latest"
    latest.symlink_to(target)

    def deny_directory_check(path: Path) -> bool:
        assert path == target
        raise PermissionError(path)

    monkeypatch.setattr(Path, "is_dir", deny_directory_check)
    assert sources.resolve_version_dir(latest) == latest


# ---------------------------------------------------------------------------
# resolve_deslop_pair
# ---------------------------------------------------------------------------


def test_resolve_deslop_pair(tmp_path: Path) -> None:
    origin = tmp_path / "index.md"
    origin.write_text("Sloppy prose.\n", encoding="utf-8")

    thread_dir = tmp_path / "scratch" / "index"
    emit_dir = thread_dir / "emit"
    emit_dir.mkdir(parents=True)
    (emit_dir / "cleaned.txt").write_text("Clean prose.\n", encoding="utf-8")
    (emit_dir / "rationale.md").write_text(
        "# Deslop rationale\n\n- Tightened the opener.\n", encoding="utf-8"
    )

    resolved_origin, cleaned, rationale = sources.resolve_deslop_pair(
        thread_dir, origin
    )
    assert resolved_origin == origin
    assert cleaned == emit_dir / "cleaned.txt"
    assert rationale == emit_dir / "rationale.md"


def test_resolve_deslop_pair_missing_cleaned_raises(tmp_path: Path) -> None:
    origin = tmp_path / "index.md"
    origin.write_text("x\n", encoding="utf-8")
    with pytest.raises(sources.VersionPairError):
        sources.resolve_deslop_pair(tmp_path / "scratch", origin)


def test_resolve_deslop_pair_missing_origin_raises(tmp_path: Path) -> None:
    thread_dir = tmp_path / "scratch"
    emit_dir = thread_dir / "emit"
    emit_dir.mkdir(parents=True)
    (emit_dir / "cleaned.txt").write_text("clean\n", encoding="utf-8")
    with pytest.raises(sources.VersionPairError):
        sources.resolve_deslop_pair(thread_dir, tmp_path / "missing.md")


def test_resolve_deslop_pair_no_rationale_is_none(tmp_path: Path) -> None:
    origin = tmp_path / "index.md"
    origin.write_text("x\n", encoding="utf-8")
    thread_dir = tmp_path / "scratch"
    emit_dir = thread_dir / "emit"
    emit_dir.mkdir(parents=True)
    (emit_dir / "cleaned.txt").write_text("y\n", encoding="utf-8")

    _, _, rationale = sources.resolve_deslop_pair(thread_dir, origin)
    assert rationale is None


# ---------------------------------------------------------------------------
# Output guard: version_dir_inputs / deslop_inputs / check_output_path (#1628)
# ---------------------------------------------------------------------------


def _protected_names(inputs) -> list:
    return sorted(item.path.name for item in inputs)


@pytest.mark.parametrize("relative", [False, True])
def test_version_dir_inputs_cover_the_dir_and_every_sibling(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, relative: bool
) -> None:
    version_dir = _make_version(tmp_path, "acme", 2, "body\n")
    (tmp_path / "acme.2.review").mkdir()
    (tmp_path / "acme.2.review" / "_review.json").write_text("{}", encoding="utf-8")
    # No recognizable review payload: discover_critics would skip it, but a
    # `<thread>.{N}.<tag>/` sibling is immutable whatever it holds.
    (tmp_path / "acme.2.handout").mkdir()
    # Not siblings of acme.2: another version, a sibling of another
    # version, a two-segment tag, and a plain file with a sibling's name.
    _make_version(tmp_path, "acme", 20, "other\n")
    (tmp_path / "acme.20.review").mkdir()
    (tmp_path / "acme.2.review.bak").mkdir()
    (tmp_path / "acme.2.html").write_text("<html>", encoding="utf-8")

    if relative:
        monkeypatch.chdir(tmp_path)
        version_dir = Path(version_dir.name)
    inputs = sources.version_dir_inputs(version_dir)

    assert _protected_names(inputs) == ["acme.2", "acme.2.handout", "acme.2.review"]
    assert all(item.tree for item in inputs)


def test_version_dir_inputs_follow_a_latest_symlink(tmp_path: Path) -> None:
    _make_version(tmp_path, "acme", 2, "body\n")
    (tmp_path / "acme.2.review").mkdir()
    try:
        os.symlink("acme.2", tmp_path / "acme.latest")
        os.symlink("acme.2.review", tmp_path / "acme.latest.review")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not supported on this filesystem")

    inputs = sources.version_dir_inputs(tmp_path / "acme.latest")

    assert _protected_names(inputs) == [
        "acme.2",
        "acme.2.review",
        "acme.latest",
        "acme.latest.review",
    ]


def test_deslop_inputs_name_origin_cleaned_and_the_rationale_slot(
    tmp_path: Path,
) -> None:
    origin = tmp_path / "index.md"
    thread_dir = tmp_path / "scratch"

    inputs = sources.deslop_inputs(thread_dir, origin)

    assert [item.path for item in inputs] == [
        origin,
        thread_dir / "emit" / "cleaned.txt",
        thread_dir / "emit" / "rationale.md",
    ]
    assert not any(item.tree for item in inputs)


def test_check_output_path_allows_a_destination_outside_the_inputs(
    tmp_path: Path,
) -> None:
    version_dir = _make_version(tmp_path, "acme", 2, "body\n")
    body = version_dir / "acme.md"
    protected = [
        sources.ProtectedInput(body, "body file"),
        *sources.version_dir_inputs(version_dir),
    ]

    # Beside the version dir, a similarly-named sibling FILE, a missing
    # parent directory, and a prefix-only name match are all fine.
    for out in (
        tmp_path / "report.html",
        tmp_path / "acme.2.html",
        tmp_path / "missing-dir" / "report.html",
        tmp_path / "acme.22" / "report.html",
    ):
        sources.check_output_path(out, protected)


def test_check_output_path_refuses_a_protected_file_and_names_it(
    tmp_path: Path,
) -> None:
    left = tmp_path / "before.md"
    left.write_text("a\n", encoding="utf-8")

    with pytest.raises(sources.OutputConflictError) as excinfo:
        sources.check_output_path(
            tmp_path / "sub" / ".." / "before.md",
            [sources.ProtectedInput(left, "left input file")],
        )

    message = str(excinfo.value)
    assert str(left) in message
    assert "left input file" in message
    assert "--out" in message


def test_check_output_path_refuses_a_protected_file_that_does_not_exist_yet(
    tmp_path: Path,
) -> None:
    slot = tmp_path / "emit" / "rationale.md"

    with pytest.raises(sources.OutputConflictError):
        sources.check_output_path(slot, [sources.ProtectedInput(slot, "rationale")])


def test_check_output_path_refuses_anything_at_or_under_a_protected_tree(
    tmp_path: Path,
) -> None:
    version_dir = _make_version(tmp_path, "acme", 2, "body\n")
    protected = sources.version_dir_inputs(version_dir)

    for out in (
        version_dir,
        version_dir / "new.html",
        version_dir / "not-yet" / "deeper" / "new.html",
        tmp_path / "acme.2" / ".." / "acme.2" / "new.html",
    ):
        with pytest.raises(sources.OutputConflictError) as excinfo:
            sources.check_output_path(out, protected)
        assert str(version_dir) in str(excinfo.value)


def test_check_output_path_sees_through_symlinks_and_hard_links(
    tmp_path: Path,
) -> None:
    version_dir = _make_version(tmp_path, "acme", 2, "body\n")
    body = version_dir / "acme.md"
    outside = tmp_path / "outside"
    outside.mkdir()
    try:
        os.symlink(version_dir, outside / "dir-link")
        os.symlink(body, outside / "file-link.md")
        os.symlink(version_dir / "pending.html", outside / "dangling.html")
        os.link(body, outside / "hard-link.md")
    except (OSError, NotImplementedError):
        pytest.skip("links not supported on this filesystem")
    protected = [
        sources.ProtectedInput(body, "body file"),
        *sources.version_dir_inputs(version_dir),
    ]

    for out in (
        outside / "dir-link" / "new.html",
        outside / "file-link.md",
        outside / "dangling.html",
        outside / "hard-link.md",
    ):
        with pytest.raises(sources.OutputConflictError):
            sources.check_output_path(out, protected)
