"""Unit tests for ``anvil/lib/prose_diff.py`` (issue #925).

Covers the word-level diff engine and the self-contained HTML renderer:

- identical text -> no diff (nothing marked changed);
- a pure rewrap (same words, different line breaks) -> a minimal diff,
  NOT a false-positive full-line/full-paragraph replacement — this is the
  whole reason the module diffs word tokens instead of lines;
- insertions and deletions render on the correct side only;
- non-ASCII / emoji tokens tokenize and diff without raising;
- the rendered HTML is self-contained (no CDN `<link>`/`<script src="http">`);
- the overlay note rendering (anchored + unanchored), every note shown
  exactly once -- inline only when its line has a row in that pane, else
  in that side's document-level section with its location (issue #1651);
- stdlib-only import discipline.

Test filename is distinct per the #58 packaging convention.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import Optional

import pytest

from anvil.lib.prose_diff import (
    FileDiff,
    OverlayNote,
    diff_prose,
    render_files_html,
    render_html,
    single_sided_prose,
)


# ---------------------------------------------------------------------------
# Core diff behavior
# ---------------------------------------------------------------------------


def test_identical_text_has_no_diff() -> None:
    text = "The quick brown fox jumps over the lazy dog.\nSecond line here.\n"
    result = diff_prose(text, text)

    assert result.identical is True
    assert result.left.changed_line_count == 0
    assert result.right.changed_line_count == 0
    assert "<del>" not in "".join(ln.html for ln in result.left.lines)
    assert "<ins>" not in "".join(ln.html for ln in result.right.lines)


def test_single_sided_prose_shows_text_with_nothing_marked() -> None:
    result = single_sided_prose("Appendix text.\nMore.\n")

    assert result.identical is True
    assert [line.html for line in result.right.lines] == [
        line.html for line in result.left.lines
    ]
    assert "Appendix text." in result.right.lines[0].html
    assert "<del>" not in "".join(ln.html for ln in result.left.lines)
    assert "<ins>" not in "".join(ln.html for ln in result.right.lines)


def test_pure_rewrap_is_a_minimal_diff_not_a_full_replacement() -> None:
    """A reflow (same words, new line breaks) must not read as a
    wholesale line-for-line replacement — the motivating friction from
    the issue. Word content is unchanged, so any token-level marking
    should be limited to whitespace tokens at the rewrap boundary, and
    the overwhelming majority of words on both sides must be unmarked.
    """

    left = (
        "The quick brown fox jumps over the lazy dog while the sun sets "
        "slowly behind the hills.\n"
    )
    right = (
        "The quick brown fox jumps over the lazy dog while the sun\n"
        "sets slowly behind the hills.\n"
    )

    result = diff_prose(left, right)

    assert result.identical is False

    left_html = "".join(ln.html for ln in result.left.lines)
    right_html = "".join(ln.html for ln in result.right.lines)

    # No whole-word content was deleted or inserted -- only whitespace
    # rearranged around the new line break. A false-positive full-line
    # replacement would mark every word `<del>`/`<ins>`; assert that is
    # NOT the case by requiring the marked spans (if any) contain no
    # alphabetic word characters.
    for tag in ("del", "ins"):
        for match in re.findall(rf"<{tag}>(.*?)</{tag}>", left_html + right_html):
            assert not re.search(r"[A-Za-z]", match), (
                f"expected only whitespace to be marked, got <{tag}>{match!r}"
            )


def test_insertion_marks_only_the_new_side() -> None:
    # "end." stays intact on both sides so the inserted word does not
    # shift trailing punctuation onto a neighboring token.
    left = "One two three end.\n"
    right = "One two three four end.\n"

    result = diff_prose(left, right)

    left_html = "".join(ln.html for ln in result.left.lines)
    right_html = "".join(ln.html for ln in result.right.lines)

    assert "<del>" not in left_html
    assert "<ins>four" in right_html


def test_deletion_marks_only_the_old_side() -> None:
    left = "One two three four end.\n"
    right = "One two three end.\n"

    result = diff_prose(left, right)

    left_html = "".join(ln.html for ln in result.left.lines)
    right_html = "".join(ln.html for ln in result.right.lines)

    assert "<ins>" not in right_html
    assert "<del>four" in left_html


def test_empty_inputs_are_identical() -> None:
    result = diff_prose("", "")
    assert result.identical is True
    assert result.left.lines == []
    assert result.right.lines == []


def test_non_ascii_and_emoji_tokens_do_not_raise() -> None:
    left = "Café naïve résumé \U0001f600 done.\n"
    right = "Café naïve résumé \U0001f389 done.\n"

    result = diff_prose(left, right)

    assert result.identical is False
    left_html = "".join(ln.html for ln in result.left.lines)
    right_html = "".join(ln.html for ln in result.right.lines)
    assert "\U0001f600" in left_html or "&#128512;" in left_html or "\U0001f600" in left.encode().decode()
    assert "Café" in left_html
    assert "Café" in right_html


def test_line_numbers_are_independent_per_side() -> None:
    left = "a\nb\nc\n"
    right = "a\nb\nc\nd\n"

    result = diff_prose(left, right)

    assert [ln.line for ln in result.left.lines] == [1, 2, 3]
    assert [ln.line for ln in result.right.lines] == [1, 2, 3, 4]
    assert result.right.lines[-1].changed is True


# ---------------------------------------------------------------------------
# HTML rendering
# ---------------------------------------------------------------------------


def test_render_html_is_self_contained() -> None:
    result = diff_prose("hello world\n", "hello there\n")
    page = render_html(result, left_label="v1", right_label="v2")

    assert "<!DOCTYPE html>" in page
    # No CDN / external resource references.
    assert "<script" not in page
    assert not re.search(r'<link[^>]+href="https?://', page)
    assert not re.search(r'src="https?://', page)
    assert "v1" in page and "v2" in page


def test_render_html_escapes_content() -> None:
    result = diff_prose("<b>bold</b>\n", "<i>italic</i>\n")
    page = render_html(result)

    assert "<b>bold</b>" not in page
    assert "&lt;b&gt;bold&lt;/b&gt;" in page or "&lt;i&gt;italic&lt;/i&gt;" in page


def test_render_html_identical_notes_no_diff() -> None:
    result = diff_prose("same text\n", "same text\n")
    page = render_html(result)
    assert "identical" in page.lower()


def test_render_html_overlay_anchored_and_unanchored() -> None:
    result = diff_prose("first line\n", "first line changed\n")
    right_overlay = [
        OverlayNote(line=1, severity="warning", message="passive voice", source="rhetoric_lint"),
        OverlayNote(line=None, severity="info", message="dim 9 score: 6/7", source="review:9_rhetorical_economy"),
    ]

    page = render_html(result, right_overlay=right_overlay)

    assert "passive voice" in page
    assert "dim 9 score" in page
    assert "Document-level notes" in page


def _rail_and_panes(page: str) -> "tuple[str, str]":
    """Split a rendered page into (document-level sections, the two panes)."""

    rail, sep, panes = page.partition('<main class="panes">')
    assert sep, "page has no panes"
    return rail, panes


def test_render_html_note_past_the_last_row_is_document_level() -> None:
    # Issue #1651: a note whose line has no row in its pane used to be
    # rendered nowhere -- the inline pass found no row to attach it to and
    # the document-level section listed only ``line=None`` notes.
    result = diff_prose("one\ntwo\n", "one\ntwo changed\n")
    right_overlay = [
        OverlayNote(
            line=2,
            severity="minor",
            message="on a real row",
            source="review:review",
            location="body.md:L2",
        ),
        OverlayNote(
            line=40,
            severity="major",
            message="past the end",
            source="review:review",
            location="body.md:L40-L42",
        ),
    ]

    page = render_html(result, right_overlay=right_overlay)
    rail, panes = _rail_and_panes(page)

    assert page.count("on a real row") == 1
    assert "on a real row" in panes
    assert page.count("past the end") == 1
    assert "past the end" in rail
    assert "Document-level notes (after)" in rail
    assert "Document-level notes (before)" not in rail
    # The demoted note keeps its location so the passage can still be found.
    assert "body.md:L40-L42" in rail


def test_render_html_document_level_note_without_location_names_its_line() -> None:
    # Line 2 is blank, so the left pane has rows 1 and 3 only.
    result = diff_prose("a\n\nb\n", "a\n\nb\n")
    assert [ln.line for ln in result.left.lines] == [1, 3]
    left_overlay = [
        OverlayNote(
            line=2,
            severity="warning",
            message="note on a rowless line",
            source="rhetoric_lint",
        )
    ]

    page = render_html(result, left_overlay=left_overlay)
    rail, panes = _rail_and_panes(page)

    assert page.count("note on a rowless line") == 1
    assert "note on a rowless line" in rail
    assert "Document-level notes (before)" in rail
    assert "line 2" in rail
    assert "note on a rowless line" not in panes


def test_render_html_no_overlay_degrades_gracefully() -> None:
    result = diff_prose("a\n", "b\n")
    page = render_html(result)  # no overlay at all
    assert "<!DOCTYPE html>" in page
    assert "Document-level notes" not in page


# ---------------------------------------------------------------------------
# Multi-file pages (issue #1663)
# ---------------------------------------------------------------------------


_IDENTICAL = "identical — no differences"


def _file(left: str, right: str, path: Optional[str] = None, **kwargs) -> FileDiff:
    return FileDiff(result=diff_prose(left, right), path=path, **kwargs)


def _blocks(page: str) -> list:
    """The per-file ``<main class="panes">`` blocks of a multi-file page."""

    return page.split('<main class="panes')[1:]


def _subtitle(page: str) -> str:
    return re.search(r'<p class="subtitle">(.*?)</p>', page).group(1)


def test_render_files_html_names_each_file_and_marks_the_changed_one() -> None:
    page = render_files_html(
        [
            _file("\\documentclass{article}\n", "\\documentclass{article}\n", "main.tex"),
            _file(
                "The result is provisional.\n",
                "The result is confirmed.\n",
                "sections/results.tex",
            ),
        ],
        left_label="acme.1",
        right_label="acme.2",
    )

    assert (
        '<h2 class="file">main.tex<span class="status">unchanged</span></h2>' in page
    )
    assert (
        '<h2 class="file">sections/results.tex<span class="status">changed</span>'
        "</h2>" in page
    )
    main_block, results_block = _blocks(page)
    assert "<del>" not in main_block and "<ins>" not in main_block
    assert re.search(
        r"<del>[^<]*provisional", results_block.split('pane-left">')[1]
    )
    assert re.search(
        r"<ins>[^<]*confirmed", results_block.split('pane-right">')[1]
    )
    assert _IDENTICAL not in page
    assert "2 files compared, 1 changed" in page


def test_render_files_html_keeps_line_numbers_local_to_each_file() -> None:
    page = render_files_html(
        [
            _file("a\nb\nc\nd\ne\n", "a\nb\nc\nd\ne\n", "main.tex"),
            _file("x\ny\n", "x\nz\n", "sections/late.tex"),
        ]
    )

    first, second = _blocks(page)
    # Each pane numbers its own file from 1: the late edit is line 2 of
    # its file, not line 7 of a concatenation.
    assert re.findall(r'data-line="(\d+)"', first) == [str(n) for n in range(1, 6)] * 2
    assert re.findall(r'data-line="(\d+)"', second) == ["1", "2", "1", "2"]
    assert 'class="line changed" data-line="2"' in second.split('pane-right">')[1]


def test_render_files_html_one_file_is_the_single_file_page() -> None:
    result = diff_prose("hello world\n", "hello there\n")
    overlay = [OverlayNote(line=1, severity="warning", message="note", source="test")]

    page = render_files_html(
        [FileDiff(result, right_overlay=overlay)], left_label="v1", right_label="v2"
    )

    assert page == render_html(
        result, left_label="v1", right_label="v2", right_overlay=overlay
    )
    assert 'class="file"' not in page
    assert "word-level diff (side-by-side)" in page
    # A lone TeX master is the same page: one file needs no heading.
    named = render_files_html([FileDiff(result, path="main.tex")])
    assert named == render_html(result)


def test_render_files_html_verdict_covers_every_file() -> None:
    same = "same text\n"
    both_identical = [
        _file(same, same, "main.tex"),
        _file(same, same, "sections/results.tex"),
    ]

    identical_page = render_files_html(both_identical)
    assert _IDENTICAL in identical_page
    assert "2 files compared" in identical_page
    assert not re.search(r"<del>|<ins>", identical_page)

    edited_page = render_files_html(
        [both_identical[0], _file(same, "edited\n", "sections/results.tex")]
    )
    assert _IDENTICAL not in edited_page


def test_render_files_html_unread_sources_withhold_the_identical_verdict() -> None:
    unread = ["sections/results, included from main.tex, not found on this side"]
    sections = [_file("same\n", "same\n", "main.tex")]

    left_page = render_files_html(sections, left_unread=unread)
    assert _IDENTICAL not in left_page
    assert "comparison incomplete" in left_page
    assert "Sources not compared (before)" in left_page
    assert "Sources not compared (after)" not in left_page
    assert unread[0] in left_page

    right_page = render_files_html(sections, right_unread=unread)
    assert "Sources not compared (after)" in right_page
    assert "Sources not compared (before)" not in right_page

    complete_page = render_files_html(sections)
    assert _IDENTICAL in complete_page
    assert "Sources not compared" not in complete_page


def test_render_files_html_unread_sources_qualify_a_differring_page() -> None:
    page = render_files_html(
        [_file("old\n", "new\n", "main.tex")], right_unread=["sections/gone"]
    )

    assert "word-level diff (side-by-side)" in page
    assert "comparison incomplete" in page


def test_render_files_html_names_a_file_missing_on_one_side() -> None:
    page = render_files_html(
        [
            _file("same\n", "same\n", "main.tex"),
            FileDiff(
                diff_prose("", "new section\n"), "sections/new.tex", left_present=False
            ),
        ]
    )

    added = _blocks(page)[1]
    assert (
        '<h2 class="file">sections/new.tex<span class="status">added</span></h2>'
        in added
    )
    left_pane, right_pane = added.split('pane-left">')[1].split('pane-right">')
    assert "not present on this side" in left_pane
    assert "<ins>new" not in left_pane
    assert "not present on this side" not in right_pane
    assert "<ins>new" in right_pane

    removed = render_files_html(
        [
            _file("same\n", "same\n", "main.tex"),
            FileDiff(
                diff_prose("old section\n", ""), "sections/old.tex", right_present=False
            ),
        ]
    )
    removed_block = _blocks(removed)[1]
    assert (
        '<h2 class="file">sections/old.tex<span class="status">removed</span></h2>'
        in removed_block
    )
    left_pane, right_pane = removed_block.split('pane-left">')[1].split('pane-right">')
    assert "not present on this side" not in left_pane
    assert "<del>old" in left_pane
    assert "not present on this side" in right_pane


def test_render_files_html_an_added_empty_file_is_still_a_difference() -> None:
    page = render_files_html(
        [
            _file("same\n", "same\n", "main.tex"),
            FileDiff(diff_prose("", ""), "sections/empty.tex", left_present=False),
        ]
    )

    assert (
        '<h2 class="file">sections/empty.tex<span class="status">added</span></h2>'
        in page
    )
    assert "1 changed" in page
    assert _IDENTICAL not in page


def test_render_files_html_names_the_side_that_could_not_read_a_file() -> None:
    same = "same text\n"
    sections = [
        _file(same, same, "main.tex"),
        _file(
            "",
            "appendix\n",
            "sections/appendix.tex",
            left_present=False,
            left_unavailable=True,
        ),
        _file(
            "notes\n",
            "",
            "sections/notes.tex",
            right_present=False,
            right_unavailable=True,
        ),
    ]

    page = render_files_html(sections)

    appendix, notes = _blocks(page)[1:]
    assert (
        '<h2 class="file">sections/appendix.tex'
        '<span class="status">unavailable before</span></h2>'
        in appendix
    )
    assert appendix.startswith(' status-unavailable">')
    left_pane, right_pane = appendix.split('pane-left">')[1].split('pane-right">')
    assert "could not be read on this side" in left_pane
    assert "<ins>appendix" not in left_pane
    assert "could not be read on this side" not in right_pane
    assert "not present on this side" not in right_pane
    assert "<ins>appendix" in right_pane
    assert (
        '<h2 class="file">sections/notes.tex'
        '<span class="status">unavailable after</span></h2>'
        in notes
    )
    left_pane, right_pane = notes.split('pane-left">')[1].split('pane-right">')
    assert "<del>notes" in left_pane
    assert "could not be read on this side" in right_pane
    assert "not present on this side" not in page
    assert _IDENTICAL not in page
    assert "comparison incomplete" in page
    assert "1 file compared, 2 unavailable" in page


def test_render_files_html_counts_a_file_unreadable_on_both_sides_once() -> None:
    page = render_files_html(
        [
            _file("same\n", "edited\n", "main.tex"),
            FileDiff(
                diff_prose("", ""),
                "sections/appendix.tex",
                left_present=False,
                right_present=False,
                left_unavailable=True,
                right_unavailable=True,
            ),
        ]
    )

    appendix = _blocks(page)[1]
    assert (
        '<h2 class="file">sections/appendix.tex'
        '<span class="status">unavailable before and after</span></h2>'
        in appendix
    )
    left_pane, right_pane = appendix.split('pane-left">')[1].split('pane-right">')
    assert "could not be read on this side" in left_pane
    assert "could not be read on this side" in right_pane
    assert (
        "word-level diff (side-by-side) · 1 file compared, 1 changed, 1 unavailable"
        in page
    )
    assert "— comparison incomplete" in page


def test_render_files_html_keeps_a_one_sided_file_added_when_unreadable() -> None:
    """A section only the newer version reaches was still added, whatever
    its file's readability; it counts as a change and is compared."""

    added = render_files_html(
        [
            _file("same\n", "same\n", "main.tex"),
            FileDiff(
                diff_prose("", ""),
                "sections/new.tex",
                left_present=False,
                right_present=False,
                right_unavailable=True,
            ),
        ]
    )
    new = _blocks(added)[1]
    assert (
        '<h2 class="file">sections/new.tex<span class="status">added</span></h2>'
        in new
    )
    left_pane, right_pane = new.split('pane-left">')[1].split('pane-right">')
    assert "not present on this side" in left_pane
    assert "could not be read on this side" in right_pane
    assert _subtitle(added) == (
        "word-level diff (side-by-side) · 2 files compared, 1 changed"
    )


def test_render_files_html_anchors_a_note_inside_its_own_file() -> None:
    note = OverlayNote(line=2, severity="warning", message="weak claim", source="test")

    page = render_files_html(
        [
            _file("l1\nl2\n", "l1\nl2\n", "first.tex"),
            FileDiff(
                diff_prose("l1\nl2\n", "l1\nl2\n"), "second.tex", right_overlay=[note]
            ),
        ]
    )

    first, second = _blocks(page)
    assert "weak claim" not in first
    right_pane = second.split('pane-right">')[1]
    assert re.search(
        r'class="line" data-line="2"><span class="ln">2</span>.*weak claim',
        right_pane,
        re.DOTALL,
    )


def test_render_files_html_shows_every_unanchored_note_once() -> None:
    past_end = OverlayNote(line=9, severity="warning", message="past end", source="test")
    absent = OverlayNote(line=1, severity="info", message="no pane", source="test")

    page = render_files_html(
        [
            _file("a\n", "a\n", "main.tex"),
            FileDiff(
                diff_prose("gone\n", "new\n"),
                "added.tex",
                left_present=False,
                left_overlay=[absent],
                right_overlay=[past_end],
            ),
        ]
    )

    assert page.count("past end") == 1
    assert page.count("no pane") == 1
    rail = page.split("<main")[0]
    assert "past end" in rail and "no pane" in rail


def test_render_files_html_is_self_contained_and_escapes_paths() -> None:
    page = render_files_html(
        [
            _file("a\n", "a\n", "main.tex"),
            _file("a\n", "b\n", '<script src="http://x/y">.tex'),
        ]
    )

    assert "<script" not in page
    assert "&lt;script" in page
    assert not re.search(r'src="https?://', page)


def test_render_files_html_without_a_file_is_an_error() -> None:
    with pytest.raises(ValueError):
        render_files_html([])


# ---------------------------------------------------------------------------
# Stdlib-only import discipline
# ---------------------------------------------------------------------------


def test_prose_diff_imports_are_stdlib_only() -> None:
    """Guards the module's headline constraint: no third-party imports.

    Parses the module source with ``ast`` (rather than introspecting
    ``sys.modules`` after import, which could hide a lazily-imported
    third-party dependency) and asserts every top-level import root is
    either stdlib or the module's own package.
    """

    src_path = (
        Path(__file__).resolve().parents[2] / "anvil" / "lib" / "prose_diff.py"
    )
    tree = ast.parse(src_path.read_text(encoding="utf-8"))

    _STDLIB_ROOTS = {"difflib", "html", "re", "dataclasses", "typing", "__future__"}

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                assert root in _STDLIB_ROOTS, f"unexpected import: {alias.name}"
        elif isinstance(node, ast.ImportFrom):
            if node.module is None:
                continue
            root = node.module.split(".")[0]
            assert root in _STDLIB_ROOTS, f"unexpected import from: {node.module}"
