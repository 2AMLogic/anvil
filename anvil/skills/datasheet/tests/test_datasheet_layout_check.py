"""Unit tests for ``anvil/skills/datasheet/lib/layout_check.py`` (issue #1775).

The page-layout pre-flight reads the compiled PDF through
``pdftotext -bbox-layout`` and the LaTeX source for heading titles and
caption order. These tests build the poppler XML by hand (the fixtures need
no TeX toolchain) and drive the pure core, pinning each positive and negative
case named in the issue's acceptance criteria:

- a ``Figure N`` caption alone at the top of a page is an **error** unless
  its figure is on the same page (a float box, a caption written above its
  graphic, or free vertical space above the caption);
- a section / subsection heading or a ``Table N`` title as a page's lowest
  body line is an **error** (contents page included; table-of-contents
  entries and captions written below their table are not);
- a non-last page under 60% full is an **advisory** that never blocks, with
  the footer excluded and figure pages exempt;
- no PDF / no ``pdftotext`` / no source records a skip note and never fails.

Distinct filename per the #58 packaging convention; ``__init__.py`` chain in
this tests/ directory.
"""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from xml.sax.saxutils import escape as _escape

_REPO_ROOT = Path(__file__).resolve().parents[4]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from anvil.skills.datasheet.lib.layout_check import (  # noqa: E402
    FILL_MIN,
    SEV_ADVISORY,
    SEV_ERROR,
    _artwork_rows,
    analyze,
    check_page_layout,
    extract_artwork,
    main,
    mark_footers,
    parse_bbox_layout,
    parse_source,
)


# ---------------------------------------------------------------------------
# Fixture builders: poppler ``-bbox-layout`` XHTML, line by line.
# ---------------------------------------------------------------------------

_TOP = 54.0  # first body line of a full page (US Letter, 10pt)
_PITCH = 12.0
_LINE_H = 11.6
_FOOTER_Y = 756.7
_FOOTER_H = 9.25


def _xml(*pages, width=612.0, height=792.0) -> bytes:
    """Build ``pdftotext -bbox-layout`` output from per-page line lists.

    Each page is a list of ``(y_min, text)`` pairs; the line's ``yMax`` is
    ``y_min + 11.6`` unless a third tuple element gives it explicitly.
    """
    out = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.0 Transitional//EN" '
        '"http://www.w3.org/TR/xhtml1/DTD/xhtml1-transitional.dtd">',
        '<html xmlns="http://www.w3.org/1999/xhtml">',
        "<head><title></title>" '<meta name="Producer" content="xdvipdfmx"/></head>',
        "<body>",
        "<doc>",
    ]
    for lines in pages:
        out.append(f'<page width="{width:.6f}" height="{height:.6f}">')
        for spec in lines:
            y_min, text = spec[0], spec[1]
            y_max = spec[2] if len(spec) > 2 else y_min + _LINE_H
            words = " ".join(
                f'<word xMin="68.4" yMin="{y_min}" xMax="200" yMax="{y_max}">'
                f"{_escape(word)}</word>"
                for word in text.split()
            )
            out.append(
                f'<flow><block xMin="68.4" yMin="{y_min}" xMax="540" yMax="{y_max}">'
                f'<line xMin="68.4" yMin="{y_min}" xMax="540" yMax="{y_max}">'
                f"{words}</line></block></flow>"
            )
        out.append("</page>")
    out.append("</doc></body></html>")
    return "".join(out).encode("utf-8")


def _lines(first_y, count, text="Body text line."):
    """``count`` body lines from ``first_y`` on a 12pt pitch."""
    return [(first_y + i * _PITCH, text) for i in range(count)]


def _full_page(first_text="Body text line."):
    """A page of body text from the top margin down to a full page."""
    return [(_TOP, first_text)] + _lines(_TOP + _PITCH, 54)


def _short_page(last_y, first_text="Body text line."):
    """A page whose body text stops at ``last_y`` (under-filled)."""
    count = max(1, int((last_y - _TOP) / _PITCH) + 1)
    return [(_TOP, first_text)] + _lines(_TOP + _PITCH, count - 1)


def _with_footer(*pages):
    """Append the two footer lines (left rev block + right page x / y)."""
    return [
        list(page)
        + [
            (
                _FOOTER_Y,
                "Test Co — AX101-OD Rev 0.1 — June 2026",
                _FOOTER_Y + _FOOTER_H,
            ),
            (_FOOTER_Y, "2 / 7", _FOOTER_Y + _FOOTER_H),
        ]
        for page in pages
    ]


def _run(pages, tex, **kwargs):
    kwargs.setdefault("artwork", {})  # rendered, and no graphics on any page
    return analyze(parse_bbox_layout(_xml(*pages)), tex, **kwargs)


def _kinds(result, severity=None):
    return [
        f.kind for f in result.findings if severity is None or f.severity == severity
    ]


# Sources -------------------------------------------------------------------

_TEX_CAPTION_BELOW_GRAPHIC = r"""
\section{Functional Description}
Body prose.
\begin{specbox}
\includegraphics[width=0.8\textwidth]{figures/block-diagram.pdf}
\captionof{figure}{Block diagram.}
\end{specbox}
More prose.
"""

_TEX_CAPTION_ABOVE_GRAPHIC = r"""
\captionof{figure}{Block diagram.}
\includegraphics[width=0.8\textwidth]{figures/block-diagram.pdf}
"""

_TEX_FLOAT_CAPTION = r"""
\begin{figure}[t]\centering
\includegraphics[width=0.8\textwidth]{figures/block-diagram.pdf}
\caption{Block diagram.}
\end{figure}
"""

_TEX_FIGUREBLOCK = r"""
\begin{figureblock}
\includegraphics[width=0.8\textwidth]{figures/block-diagram.pdf}
\caption{Block diagram.}
\end{figureblock}
"""

_TEX_TABLE_TITLE_ABOVE = r"""
\section{Specifications}
\captionof{table}{Absolute maximum ratings.}
\begin{specbox}
\begin{tabularx}{\textwidth}{X l l}
\toprule
Supply voltage & 0.7 & V \\
\bottomrule
\end{tabularx}
\end{specbox}
"""

_TEX_TABLE_TITLE_BELOW = r"""
\begin{specbox}
\begin{tabularx}{\textwidth}{X l l}
\toprule
Supply voltage & 0.7 & V \\
\bottomrule
\end{tabularx}
\end{specbox}
\captionof{table}{Absolute maximum ratings.}
"""

_TEX_TABLE_FLOAT = r"""
\begin{table}[h]
\caption{Absolute maximum ratings.}
\begin{tabular}{l l}
Supply voltage & 0.7 \\
\end{tabular}
\end{table}
"""

_TEX_SECTION = "\\section{Specifications}\nBody prose.\n"

_TEX_SUBSECTION_STAR = "\\subsection*{Key Features}\n\\begin{itemize}\n\\item One\n"


class TestStrandedFigureCaption(unittest.TestCase):
    def test_caption_at_top_with_figure_on_previous_page_is_error(self):
        # The figure filled the bottom of page 1; its caption was pushed
        # alone to the top of page 2.
        pages = [_short_page(600.0), _full_page("Figure 1: Block diagram.")]
        result = _run(pages, _TEX_CAPTION_BELOW_GRAPHIC)
        errors = [f for f in result.findings if f.severity == SEV_ERROR]
        self.assertEqual([f.kind for f in errors], ["stranded_caption"])
        self.assertEqual(errors[0].page, 2)
        self.assertIn("Figure 1", errors[0].message)

    def test_caption_below_figure_on_same_page_is_not_reported(self):
        # pdftotext cannot see the graphic: the caption is the first TEXT
        # line on the page; the rendering shows the figure above it.
        page_2 = [(300.0, "Figure 1: Block diagram.")] + _lines(312.0, 34)
        result = _run(
            [_full_page(), page_2],
            _TEX_CAPTION_BELOW_GRAPHIC,
            artwork={2: list(range(60, 290))},
        )
        self.assertEqual(_kinds(result, SEV_ERROR), [])

    def test_float_caption_at_page_top_is_not_reported(self):
        # A float box is unbreakable: the figure is necessarily above the
        # caption on the same page even when the caption opens the text.
        pages = [_short_page(600.0), _full_page("Figure 1: Block diagram.")]
        result = _run(pages, _TEX_FLOAT_CAPTION)
        self.assertEqual(_kinds(result, SEV_ERROR), [])

    def test_figureblock_caption_at_page_top_is_not_reported(self):
        pages = [_short_page(600.0), _full_page("Figure 1: Block diagram.")]
        result = _run(pages, _TEX_FIGUREBLOCK)
        self.assertEqual(_kinds(result, SEV_ERROR), [])

    def test_caption_above_figure_is_not_reported(self):
        # Caption-above-figure convention: the caption opens the page and
        # the graphic follows it on the same page.
        pages = [_short_page(600.0), _full_page("Figure 1: Block diagram.")]
        result = _run(pages, _TEX_CAPTION_ABOVE_GRAPHIC)
        self.assertEqual(_kinds(result, SEV_ERROR), [])

    def test_unresolvable_caption_is_skipped_with_note(self):
        # No figure caption in the source at all: the caption-above
        # convention cannot be excluded, so no error — a note instead.
        pages = [_short_page(600.0), _full_page("Figure 1: Block diagram.")]
        result = _run(pages, _TEX_SECTION)
        self.assertEqual(_kinds(result, SEV_ERROR), [])
        self.assertTrue(any("Figure 1" in n for n in result.notes), result.notes)

    def test_prose_starting_with_figure_n_is_not_reported(self):
        pages = [_full_page(), _full_page("Figure 3 shows the datapath in detail.")]
        result = _run(pages, _TEX_SECTION)
        self.assertEqual(_kinds(result, SEV_ERROR), [])


class TestStrandedHeading(unittest.TestCase):
    def test_section_heading_as_lowest_line_is_error(self):
        pages = [_lines(_TOP, 54) + [(702.0, "3 Specifications")]]
        result = _run(pages, _TEX_SECTION)
        errors = [f for f in result.findings if f.severity == SEV_ERROR]
        self.assertEqual([f.kind for f in errors], ["stranded_heading"])
        self.assertEqual(errors[0].page, 1)
        self.assertIn("Specifications", errors[0].message)

    def test_starred_subsection_heading_as_lowest_line_is_error(self):
        pages = [_lines(_TOP, 54) + [(702.0, "Key Features")]]
        result = _run(pages, _TEX_SUBSECTION_STAR)
        self.assertIn("stranded_heading", _kinds(result, SEV_ERROR))

    def test_wrapped_heading_two_lines_is_error(self):
        tex = "\\section{Device Family \\& Ordering Information}\nBody.\n"
        pages = [
            _lines(_TOP, 54)
            + [(702.0, "2 Device Family &"), (714.0, "Ordering Information")]
        ]
        result = _run(pages, tex)
        self.assertEqual(_kinds(result, SEV_ERROR), ["stranded_heading"])

    def test_latex_escaped_and_case_folded_title_matches(self):
        tex = "\\section{DC / Electrical Characteristics (2.5\\,V)}\nBody.\n"
        pages = [
            _lines(_TOP, 54) + [(702.0, "4.3 DC / ELECTRICAL CHARACTERISTICS (2.5 V)")]
        ]
        result = _run(pages, tex)
        self.assertIn("stranded_heading", _kinds(result, SEV_ERROR))

    def test_heading_not_lowest_is_not_reported(self):
        pages = [_lines(_TOP, 20) + [(300.0, "3 Specifications")] + _lines(312.0, 34)]
        result = _run(pages, _TEX_SECTION)
        self.assertEqual(_kinds(result, SEV_ERROR), [])

    def test_body_text_lowest_is_not_reported(self):
        result = _run([_full_page()], _TEX_SECTION)
        self.assertEqual(_kinds(result, SEV_ERROR), [])

    def test_heading_unknown_to_the_source_is_not_reported(self):
        # The lowest line reads like a heading but is not one of the
        # source's section titles (a hand-set bold line).
        pages = [_lines(_TOP, 54) + [(702.0, "Revision History")]]
        result = _run(pages, _TEX_SECTION)
        self.assertEqual(_kinds(result, SEV_ERROR), [])


class TestContentsPage(unittest.TestCase):
    _TEX = (
        "\\section{Specifications}\nprose\n"
        "\\section{Pin Configuration and Functions}\nprose\n"
    )

    def test_stranded_heading_below_contents_is_reported(self):
        entries = [
            (66.0 + i * _PITCH, f"{i + 1} Entry {i + 1} . . . . . . . . . {i + 2}")
            for i in range(53)
        ]
        pages = [[(_TOP, "Contents")] + entries[:-1] + [(702.0, "2 Specifications")]]
        result = _run(pages, self._TEX)
        self.assertEqual(_kinds(result, SEV_ERROR), ["stranded_heading"])

    def test_toc_entry_with_leaders_as_lowest_line_is_not_reported(self):
        # The lowest contents entry carries the title of a real section
        # but is a contents line (dot leaders + page number), not a heading.
        entries = [
            (66.0 + i * _PITCH, f"{i + 1} Entry {i + 1} . . . . . . . . . {i + 2}")
            for i in range(53)
        ]
        entries[-1] = (
            702.0,
            "3 Pin Configuration and Functions . . . . . . . . . . . . . . 4",
        )
        pages = [[(_TOP, "Contents")] + entries]
        result = _run(pages, self._TEX)
        self.assertEqual(_kinds(result, SEV_ERROR), [])


class TestTableTitle(unittest.TestCase):
    def test_table_title_as_lowest_line_is_error(self):
        pages = [_lines(_TOP, 54) + [(702.0, "Table 1: Absolute maximum ratings.")]]
        result = _run(pages, _TEX_TABLE_TITLE_ABOVE)
        errors = [f for f in result.findings if f.severity == SEV_ERROR]
        self.assertEqual([f.kind for f in errors], ["stranded_table_title"])
        self.assertIn("Table 1", errors[0].message)

    def test_caption_written_below_its_table_is_not_reported(self):
        pages = [_lines(_TOP, 54) + [(702.0, "Table 1: Absolute maximum ratings.")]]
        result = _run(pages, _TEX_TABLE_TITLE_BELOW)
        self.assertEqual(_kinds(result, SEV_ERROR), [])

    def test_table_float_title_as_lowest_line_is_not_reported(self):
        # A float box is unbreakable; a ``Table N`` line at the bottom of a
        # float page is a caption written below its table.
        pages = [_lines(_TOP, 54) + [(702.0, "Table 1: Absolute maximum ratings.")]]
        result = _run(pages, _TEX_TABLE_FLOAT)
        self.assertEqual(_kinds(result, SEV_ERROR), [])

    def test_prose_starting_with_table_n_is_not_reported(self):
        pages = [
            _lines(_TOP, 54)
            + [(702.0, "Table 3 lists the register map for the block.")]
        ]
        result = _run(pages, _TEX_TABLE_TITLE_ABOVE)
        self.assertEqual(_kinds(result, SEV_ERROR), [])

    def test_unresolvable_table_title_is_skipped_with_note(self):
        pages = [_lines(_TOP, 54) + [(702.0, "Table 2: Ordering information.")]]
        result = _run(pages, _TEX_TABLE_TITLE_ABOVE)
        self.assertEqual(_kinds(result, SEV_ERROR), [])
        self.assertTrue(any("Table 2" in n for n in result.notes), result.notes)


class TestUnderfilledPage(unittest.TestCase):
    def test_underfilled_non_last_page_is_advisory_and_non_blocking(self):
        pages = [_full_page(), _short_page(300.0), _full_page()]
        result = _run(pages, _TEX_SECTION)
        advisories = [f for f in result.findings if f.severity == SEV_ADVISORY]
        self.assertEqual([f.kind for f in advisories], ["underfilled_page"])
        self.assertEqual(advisories[0].page, 2)
        self.assertTrue(result.passed)
        fill = {p["page"]: p["fill"] for p in result.page_fill}
        self.assertLess(fill[2], FILL_MIN)
        self.assertGreater(fill[1], 0.9)

    def test_footer_does_not_count_toward_fill(self):
        # Every page carries a footer at the bottom margin; the body of
        # page 2 still stops at 40%, and the footer is never the lowest
        # body line.
        pages = _with_footer(_full_page(), _short_page(300.0), _full_page())
        result = _run(pages, _TEX_SECTION)
        self.assertEqual(
            [f.page for f in result.findings if f.kind == "underfilled_page"], [2]
        )
        self.assertEqual(_kinds(result, SEV_ERROR), [])

    def test_last_page_underfilled_is_not_reported(self):
        result = _run([_full_page(), _short_page(200.0)], _TEX_SECTION)
        self.assertNotIn("underfilled_page", _kinds(result))

    def test_figure_page_is_not_reported(self):
        # Page 2 is mostly a figure: its only text is the caption, so it
        # reads as a few percent full to pdftotext.
        pages = [_full_page(), [(_TOP, "Figure 1: Block diagram.")], _full_page()]
        result = _run(pages, _TEX_FLOAT_CAPTION, artwork={2: list(range(79, 578))})
        self.assertNotIn("underfilled_page", _kinds(result))

    def test_artwork_extent_counts_toward_fill(self):
        pages = [_full_page(), _short_page(300.0), _full_page()]
        result = _run(pages, _TEX_SECTION, artwork={2: list(range(320, 640))})
        self.assertNotIn("underfilled_page", _kinds(result))

    def test_full_pages_produce_no_findings(self):
        pages = _with_footer(_full_page(), _full_page(), _full_page())
        result = _run(pages, _TEX_SECTION)
        self.assertEqual(result.findings, [])


class TestFooterDetection(unittest.TestCase):
    def test_footer_detected_and_excluded(self):
        pages = _with_footer(_full_page(), _short_page(300.0), _full_page())
        parsed = parse_bbox_layout(_xml(*pages))
        y, count = mark_footers(parsed)
        self.assertAlmostEqual(y, _FOOTER_Y, places=1)
        self.assertEqual(count, 3)
        for page, raw in zip(parsed, pages):
            self.assertEqual(len(page.body), len(raw) - 2)

    def test_repeated_body_line_is_not_mistaken_for_a_footer(self):
        # No footer in the document: the lowest body line ends both pages at
        # one y, but sits one pitch below its neighbour, not a margin gap.
        parsed = parse_bbox_layout(_xml(_full_page(), _full_page()))
        self.assertEqual(mark_footers(parsed), (None, 0))
        self.assertEqual([len(p.body) for p in parsed], [55, 55])

    def test_single_page_lowest_line_is_not_a_footer(self):
        parsed = parse_bbox_layout(_xml(_full_page()))
        self.assertEqual(mark_footers(parsed), (None, 0))

    def test_footer_needs_a_margin_gap_below_the_body(self):
        # Same y on two pages, but only one line pitch below the text: body.
        pages = [
            _full_page() + [(714.0, "Last line.")],
            _full_page() + [(714.0, "Last line.")],
        ]
        parsed = parse_bbox_layout(_xml(*pages))
        self.assertEqual(mark_footers(parsed), (None, 0))


class TestSkipAndDegradation(unittest.TestCase):
    def test_missing_pdf_skips_without_failing(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = check_page_layout(
                Path(tmp) / "datasheet.pdf", tex_source=_TEX_SECTION
            )
        self.assertIsNotNone(result.skipped_reason)
        self.assertEqual(result.findings, [])
        self.assertTrue(result.passed)

    def test_missing_pdftotext_skips_without_failing(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf = Path(tmp) / "datasheet.pdf"
            pdf.write_bytes(b"%PDF-1.4\n%%EOF\n")
            result = check_page_layout(
                pdf,
                tex_source=_TEX_SECTION,
                pdftotext_path=str(Path(tmp) / "no-pdftotext"),
            )
        self.assertIsNotNone(result.skipped_reason)
        self.assertTrue(result.passed)

    def test_no_source_keeps_fill_advisory_and_skips_heading_check(self):
        pages = [
            _lines(_TOP, 54) + [(702.0, "3 Specifications")],
            _short_page(200.0),
            _full_page(),
        ]
        result = _run(pages, None)
        self.assertEqual([f.kind for f in result.findings], ["underfilled_page"])
        self.assertTrue(any("source" in n for n in result.notes), result.notes)

    def test_no_body_text_skips(self):
        pages = _with_footer([], [], [])
        result = analyze(parse_bbox_layout(_xml(*pages)), _TEX_SECTION)
        self.assertEqual(result.findings, [])
        self.assertTrue(any("no body" in n.lower() for n in result.notes), result.notes)


def _pgm(width, height, *boxes, shade=0):
    """A white page with filled ``(x0, y0, x1, y1)`` boxes, as ``pdftoppm -gray``."""
    pixels = bytearray(b"\xff" * (width * height))
    for x0, y0, x1, y1 in boxes:
        for y in range(y0, y1):
            pixels[y * width + x0 : y * width + x1] = bytes([shade]) * (x1 - x0)
    return b"P5\n%d %d\n255\n" % (width, height) + bytes(pixels)


class TestArtwork(unittest.TestCase):
    def _rows(self, data):
        page = parse_bbox_layout(_xml([(75.0, "Figure 1: Pulse.", 83.0)]))[0]
        return _artwork_rows(data, page)

    def test_graphic_counts_and_text_is_masked(self):
        data = _pgm(612, 792, (100, 50, 117, 60), (70, 76, 190, 82))
        self.assertEqual(self._rows(data), list(range(50, 60)))

    def test_box_fill_and_accent_bar_are_not_artwork(self):
        fill = _pgm(612, 792, (60, 54, 550, 74), shade=247)  # F5F7FA
        self.assertEqual(self._rows(fill), [])
        self.assertEqual(self._rows(_pgm(612, 792, (60, 54, 62, 74))), [])

    def test_small_graphic_just_above_the_caption_clears_the_error(self):
        pages = [_short_page(600.0), [(75.0, "Figure 1: Pulse.")]]
        result = _run(
            pages, _TEX_CAPTION_BELOW_GRAPHIC, artwork={2: list(range(50, 60))}
        )
        self.assertEqual(_kinds(result, SEV_ERROR), [])

    def test_without_rendering_evidence_nothing_is_blocked_or_advised(self):
        pages = [_short_page(300.0), _full_page("Figure 1: Block diagram.")]
        result = _run(pages, _TEX_CAPTION_BELOW_GRAPHIC, artwork=None)
        self.assertEqual(result.findings, [])
        self.assertTrue(any("pdftoppm" in n for n in result.notes), result.notes)

    def test_small_logo_does_not_fill_a_page(self):
        pages = [[(_TOP, "Two short lines.")], _full_page()]
        result = _run(pages, _TEX_SECTION, artwork={1: list(range(70, 78))})
        self.assertEqual(_kinds(result), ["underfilled_page"])

    @unittest.skipIf(sys.platform == "win32", "needs a POSIX shebang")
    def test_rendered_pages_are_read_back_by_page_number(self):
        # A stand-in pdftoppm writing zero-padded names, as poppler does.
        with tempfile.TemporaryDirectory() as tmp:
            pdf = Path(tmp) / "datasheet.pdf"
            pdf.write_bytes(b"%PDF-1.4\n%%EOF\n")
            (Path(tmp) / "one.pgm").write_bytes(_pgm(20, 20, (0, 3, 20, 5)))
            fake = Path(tmp) / "pdftoppm"
            fake.write_text(
                f"#!{sys.executable}\nimport shutil, sys\n"
                f"shutil.copy({str(Path(tmp) / 'one.pgm')!r}, "
                "sys.argv[-1] + '-01.pgm')\n"
            )
            fake.chmod(0o755)
            pages = parse_bbox_layout(_xml([], width=20, height=20))
            rows = extract_artwork(pdf, pages, pdftoppm_path=str(fake))
        self.assertEqual(rows, {1: [3, 4]})

    def test_missing_pdftoppm_yields_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf = Path(tmp) / "datasheet.pdf"
            pdf.write_bytes(b"%PDF-1.4\n%%EOF\n")
            missing = str(Path(tmp) / "no-pdftoppm")
            self.assertIsNone(extract_artwork(pdf, [], pdftoppm_path=missing))


class TestContentsAndBottomRow(unittest.TestCase):
    def test_toc_page_number_in_a_separate_box_is_not_a_heading(self):
        tex = "\\tableofcontents\\clearpage\n\\section{Timing}\nBody.\n"
        pages = [_lines(_TOP, 4) + [(120.0, "2 Timing"), (120.0, "2")]]
        self.assertEqual(_kinds(_run(pages, tex)), [])

    def test_one_row_table_under_its_caption_is_not_stranded(self):
        pages = [
            _lines(_TOP, 54)
            + [(702.0, "Table 1: Absolute maximum ratings.")]
            + [(714.0, "Supply voltage"), (714.0, "0.7 V")]
        ]
        self.assertEqual(_kinds(_run(pages, _TEX_TABLE_TITLE_ABOVE)), [])
        pages[0][-2:] = [(714.0, "Supply voltage 0.7 V")]
        self.assertEqual(_kinds(_run(pages, _TEX_TABLE_TITLE_ABOVE)), [])

    def test_wrapped_table_title_is_still_stranded(self):
        pages = [
            _lines(_TOP, 54)
            + [(702.0, "Table 1: Absolute maxi-"), (714.0, "mum ratings.")]
        ]
        result = _run(pages, _TEX_TABLE_TITLE_ABOVE)
        self.assertEqual(_kinds(result), ["stranded_table_title"])

    def test_formatted_section_title_matches(self):
        tex = "\\section{\\textbf{Timing}}\\newpage\n"
        self.assertEqual(parse_source(tex).headings, ("timing",))
        pages = [_lines(_TOP, 54) + [(702.0, "1 Timing")]]
        self.assertEqual(_kinds(_run(pages, tex)), ["stranded_heading"])


class TestSectionNumberedIdentifiers(unittest.TestCase):
    def test_dotted_figure_and_table_captions(self):
        tex = "\\section{One}\n\\includegraphics{a}\n\\captionof{figure}{Pulse.}\n"
        pages = [_short_page(600.0), _full_page("Figure 1.1: Pulse.")]
        self.assertEqual(_kinds(_run(pages, tex), SEV_ERROR), ["stranded_caption"])
        tex = "\\section{One}\n\\captionof{table}{Specifications.}\n"
        pages = [_lines(_TOP, 54) + [(702.0, "Table 1.1: Specifications.")]]
        self.assertEqual(_kinds(_run(pages, tex)), ["stranded_table_title"])

    def test_dotted_prose_is_not_a_title(self):
        pages = [_lines(_TOP, 54) + [(702.0, "Table 1.2 gives timing limits.")]]
        result = _run(pages, _TEX_TABLE_TITLE_ABOVE)
        self.assertEqual(_kinds(result), [])
        self.assertEqual([n for n in result.notes if "Table" in n], [])


class TestCaptionPairing(unittest.TestCase):
    def test_consecutive_figures_keep_their_own_graphic(self):
        for gap in ("\n", "\n\n"):
            tex = (
                f"\\includegraphics{{a}}{gap}\\captionof{{figure}}{{A}}\n\n"
                "Prose.\n\n"
                f"\\includegraphics{{b}}{gap}\\captionof{{figure}}{{B}}\n"
            )
            self.assertEqual([s.above for s in parse_source(tex).figures], [False] * 2)

    def test_consecutive_captions_above_their_figures(self):
        tex = (
            "\\captionof{figure}{A}\n\\includegraphics{a}\n\nProse.\n\n"
            "\\captionof{figure}{B}\n\\includegraphics{b}\n"
        )
        self.assertEqual([s.above for s in parse_source(tex).figures], [True] * 2)

    def test_consecutive_captions_above_their_tables(self):
        pair = "\\captionof{table}{%s}\n\\begin{tabular}{l}x\\end{tabular}\n"
        tex = pair % "A" + "\nProse.\n\n" + pair % "B"
        self.assertEqual([s.below for s in parse_source(tex).tables], [False] * 2)
        pages = [_lines(_TOP, 54) + [(702.0, "Table 2: B")]]
        self.assertEqual(_kinds(_run(pages, tex)), ["stranded_table_title"])


class TestSourceParsing(unittest.TestCase):
    def test_headings_and_caption_sites_in_document_order(self):
        tex = (
            "\\section{One}\n"
            "\\subsection*{Two}\n"
            "\\begin{figure}[h]\\includegraphics{a.pdf}\\caption{A}\\end{figure}\n"
            "\\begin{figure}[h]\\caption{B}\\includegraphics{b.pdf}\\end{figure}\n"
            "\\captionof{figure}{C}\n"
            "\\begin{specbox}\\begin{tabularx}{\\textwidth}{X}\\end{tabularx}"
            "\\captionof{table}{T}\\end{specbox}\n"
            "\\section{Three}\n"
            "\\begin{table}\\caption{U}\\begin{tabular}{l}\\end{tabular}\\end{table}\n"
        )
        info = parse_source(tex)
        self.assertEqual(info.headings, ("one", "two", "three"))
        self.assertEqual([s.number for s in info.figures], [1, 2, 3])
        self.assertEqual([s.above for s in info.figures], [False, True, False])
        self.assertEqual([s.atomic for s in info.figures], [True, True, False])
        self.assertEqual([s.number for s in info.tables], [1, 2])
        self.assertEqual([s.below for s in info.tables], [True, False])
        self.assertEqual([s.atomic for s in info.tables], [False, True])

    def test_commented_out_captions_and_headings_are_ignored(self):
        tex = (
            "% \\section{Old Title}\n"
            "\\section{Real Title}\n"
            "% \\captionof{figure}{Draft figure.}\n"
            "\\captionof{figure}{Kept figure.}\n"
        )
        info = parse_source(tex)
        self.assertEqual(info.headings, ("real title",))
        self.assertEqual(len(info.figures), 1)

    def test_empty_source_has_no_headings_or_captions(self):
        info = parse_source("Just prose, no structure.\n")
        self.assertEqual(info.headings, ())
        self.assertEqual(info.figures, ())
        self.assertEqual(info.tables, ())


# A verbatim excerpt of real poppler output (24.02, ``pdftotext -bbox-layout``
# on an XeLaTeX-built proposal), trimmed to two lines of one page. Exercised
# to pin the format the parser consumes: the XHTML doctype, the ``<meta>``
# tags in ``<head>``, the namespace, and the ``ﬁ`` ligature codepoint that
# ``-bbox-layout`` emits inside words.
_POPPLER_SAMPLE = """<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.0 Transitional//EN" "http://www.w3.org/TR/xhtml1/DTD/xhtml1-transitional.dtd"><html xmlns="http://www.w3.org/1999/xhtml">
<head>
<title></title>
<meta name="Creator" content="LaTeX with hyperref"/>
<meta name="Producer" content="xdvipdfmx (20260317)"/>
</head>
<body>
<doc>
  <page width="612.000000" height="792.000000">
    <flow>
      <block xMin="68.400000" yMin="53.938099" xMax="146.586681" yMax="61.908199">
        <line xMin="68.400000" yMin="53.938099" xMax="146.586681" yMax="61.908199">
          <word xMin="68.400000" yMin="53.938099" xMax="85.663237" yMax="61.908199">2AM</word>
          <word xMin="88.476662" yMin="53.938099" xMax="112.745636" yMax="61.908199">LOGIC</word>
          <word xMin="115.567052" yMin="53.938099" xMax="146.586681" yMax="61.908199">STUDIO</word>
        </line>
      </block>
    </flow>
    <flow>
      <block xMin="68.005000" yMin="91.976652" xMax="265.493000" yMax="105.911936">
        <line xMin="68.005000" yMin="91.976652" xMax="265.493000" yMax="105.911936">
          <word xMin="68.005000" yMin="91.976652" xMax="75.949303" yMax="105.911936">A</word>
          <word xMin="79.296154" yMin="91.976652" xMax="122.471716" yMax="105.911936">hair-thin</word>
          <word xMin="125.818567" yMin="91.976652" xMax="149.496641" yMax="105.911936">ﬁber</word>
          <word xMin="152.831581" yMin="91.976652" xMax="195.316334" yMax="105.911936">network</word>
        </line>
      </block>
    </flow>
  </page>
</doc>
</body>
</html>
"""


class TestParsePopplerOutput(unittest.TestCase):
    def test_verbatim_poppler_sample_parses(self):
        pages = parse_bbox_layout(_POPPLER_SAMPLE.encode("utf-8"))
        self.assertEqual(len(pages), 1)
        page = pages[0]
        self.assertEqual((page.number, page.width, page.height), (1, 612.0, 792.0))
        self.assertEqual(
            [line.text for line in page.lines],
            ["2AM LOGIC STUDIO", "A hair-thin ﬁber network"],
        )
        self.assertAlmostEqual(page.lines[0].y_min, 53.938099)
        self.assertAlmostEqual(page.lines[0].y_max, 61.908199)
        self.assertAlmostEqual(page.lines[1].x_min, 68.005)

    def test_ligature_codepoint_survives_the_parser(self):
        # pdftotext emits U+FB01 verbatim; normalization happens at match
        # time (NFKC folds it to ``fi``), not in the parser.
        pages = parse_bbox_layout(_POPPLER_SAMPLE.encode("utf-8"))
        self.assertIn("ﬁ", pages[0].lines[1].text)

    def test_empty_page_has_no_lines(self):
        pages = parse_bbox_layout(_xml([]))
        self.assertEqual(len(pages), 1)
        self.assertEqual(pages[0].lines, [])


class TestResultShapeAndCli(unittest.TestCase):
    def test_to_dict_shape(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = check_page_layout(
                Path(tmp) / "datasheet.pdf", tex_source=_TEX_SECTION
            )
        payload = result.to_dict()
        for key in (
            "check",
            "pdf_path",
            "pages",
            "passed",
            "skipped_reason",
            "notes",
            "page_fill",
            "findings",
        ):
            self.assertIn(key, payload)
        self.assertEqual(payload["check"], "page_layout")
        self.assertTrue(payload["passed"])
        self.assertEqual(payload["findings"], [])
        json.dumps(payload)  # JSON-serializable for _gate.json

    def test_passed_is_false_only_with_error_findings(self):
        advisory_only = _run([_short_page(300.0), _full_page()], _TEX_SECTION)
        self.assertEqual([f.severity for f in advisory_only.findings], [SEV_ADVISORY])
        self.assertTrue(advisory_only.passed)
        with_error = analyze(
            parse_bbox_layout(_xml(_lines(_TOP, 54) + [(702.0, "3 Specifications")])),
            _TEX_SECTION,
        )
        self.assertEqual([f.severity for f in with_error.findings], [SEV_ERROR])
        self.assertFalse(with_error.passed)
        payload = with_error.to_dict()
        self.assertEqual(payload["findings"][0]["kind"], "stranded_heading")

    def test_main_missing_pdf_exits_zero_with_skip_note(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main([str(Path(tmp) / "datasheet.pdf")])
        self.assertEqual(code, 0)
        self.assertIn("skipped_reason", out.getvalue())


if __name__ == "__main__":
    unittest.main()
