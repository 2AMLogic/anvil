"""Tests for ``anvil/lib/float_proximity.py`` (issue #1398).

Synthetic aux + per-page PDF-text pairs: near / far / cross-section floats,
multi-ref floats, ``figure*``-style numbering, appendix floats, printed-page
offset, and fail-open when the aux/PDF is missing. The ``\\include`` layout
(#1646) splits the same entries across ``\\@input``-referenced child aux files.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from anvil.lib import float_proximity as fp
from anvil.lib.critics import discover_critics
from anvil.lib.review_schema import Review

_AUX = r"""
\@writefile{toc}{\contentsline {section}{\numberline {1}Intro}{1}{section.1}\protected@file@percent }
\@writefile{lot}{\contentsline {table}{\numberline {1}{\ignorespaces Costs}}{1}{table.caption.1}\protected@file@percent }
\@writefile{toc}{\contentsline {section}{\numberline {2}Method}{3}{section.2}\protected@file@percent }
\@writefile{lof}{\contentsline {figure}{\numberline {1}{\ignorespaces Near}}{3}{figure.caption.2}\protected@file@percent }
\@writefile{toc}{\contentsline {section}{\numberline {3}Results}{6}{section.3}\protected@file@percent }
\@writefile{lof}{\contentsline {figure}{\numberline {2}{\ignorespaces Cross}}{6}{figure.caption.3}\protected@file@percent }
\@writefile{toc}{\contentsline {section}{\numberline {A}Extra}{8}{section.A}\protected@file@percent }
\@writefile{lof}{\contentsline {figure}{\numberline {3}{\ignorespaces App}}{8}{figure.caption.4}\protected@file@percent }
"""

_PAGES = [
    "Intro text.\nTable 1: Costs\n",  # 1: Table 1 caption
    "Filler.\n",  # 2
    "As Figure 1 shows, it is good.\nFigure 1: Near\n",  # 3
    "Method text mentions Table 1 here.\n",  # 4: first ref of Table 1
    "Method text, see Fig. 2 for cross.\n",  # 5
    "Results.\nFigure 2: Cross\n",  # 6
    "More.\n",  # 7
    "Appendix.\nFigure 3: App\nSee Figure 3.\n",  # 8
]


def test_parse_aux():
    floats, sections = fp.parse_aux(_AUX)
    assert [(f.kind, f.number, f.aux_page) for f in floats] == [
        ("table", "1", 1), ("figure", "1", 3), ("figure", "2", 6), ("figure", "3", 8)
    ]
    assert sections == [("1", 1), ("2", 3), ("3", 6), ("A", 8)]
    assert [f.section for f in floats] == ["1", "2", "3", "A"]


_AUX_NO_HYPERREF = r"""
\@writefile{toc}{\contentsline {section}{\numberline {2}Method}{3}}
\@writefile{lof}{\contentsline {figure}{\numberline {1}{\ignorespaces Near}}{3}}
\@writefile{lot}{\contentsline {table}{\numberline {1}{\ignorespaces Costs}}{iv}}
"""


def test_parse_aux_without_hyperref():
    floats, sections = fp.parse_aux(_AUX_NO_HYPERREF)
    assert [(f.kind, f.number, f.aux_page) for f in floats] == [("figure", "1", 3)]
    assert sections == [("2", 3)]  # roman-page table still dropped


def test_parse_aux_hyperref_page_not_label():
    floats, _ = fp.parse_aux(_AUX.splitlines()[4])  # Figure 1, hyperref shape
    assert [(f.number, f.aux_page) for f in floats] == [("1", 3)]


def test_parse_aux_mixed_shapes():
    floats, sections = fp.parse_aux(_AUX + _AUX_NO_HYPERREF.replace("{1}{", "{9}{"))
    assert {f.aux_page for f in floats if f.number == "9"} == {3}
    assert len(floats) == 5 and len(sections) == 5


def test_far_near_cross_and_appendix():
    hits, unmatched = fp.analyze(_AUX, _PAGES)
    by = {h.name: h for h in hits}
    assert set(by) == {"Table 1", "Figure 2"}  # Figure 1 near; Figure 3 appendix
    assert by["Table 1"].float_page == 1 and by["Table 1"].ref_page == 4
    assert "3 pages" in by["Table 1"].reasons[0]
    assert any("section 3" in r and "section 2" in r for r in by["Figure 2"].reasons)
    assert unmatched == []


def test_multi_ref_uses_first_reference_only():
    pages = list(_PAGES)
    pages[1] = "Early mention of Table 1 on page two.\n"
    hits, _ = fp.analyze(_AUX, pages)
    assert "Table 1" not in {h.name for h in hits}


def test_caption_line_is_not_a_reference():
    # Float on page 1; only the caption mentions it -> unmatched, not reported.
    pages = list(_PAGES)
    pages[3] = "Nothing here.\n"
    hits, unmatched = fp.analyze(_AUX, pages)
    assert "Table 1" in unmatched and "Table 1" not in {h.name for h in hits}


def test_printed_page_offset_is_absorbed():
    pages = ["Cover page.\n"] + _PAGES  # pdf index = printed + 1
    hits, _ = fp.analyze(_AUX, pages)
    assert {h.name for h in hits} == {"Table 1", "Figure 2"}
    assert {h.name: h.float_page for h in hits}["Table 1"] == 2


_AUX_MIDPAGE = r"""
\@writefile{toc}{\contentsline {section}{\numberline {1}Intro}{1}{section.1}}
\@writefile{toc}{\contentsline {section}{\numberline {2}Method}{2}{section.2}}
\@writefile{lot}{\contentsline {table}{\numberline {1}{\ignorespaces Top}}{3}{table.caption.1}}
\@writefile{toc}{\contentsline {section}{\numberline {3}Results}{3}{section.3}}
"""


def test_float_above_midpage_section_heading_keeps_its_section():
    # Table 1 is written in section 2 and renders at the top of page 3, above
    # the heading of section 3 that starts lower on the same page.
    pages = ["Intro.\n", "Method text, see Table 1.\n", "Table 1: Top\n\n3 Results\n", "More.\n"]
    floats, _ = fp.parse_aux(_AUX_MIDPAGE)
    assert floats[0].section == "2"
    hits, _ = fp.analyze(_AUX_MIDPAGE, pages)
    assert [h for h in hits if any("section" in r for r in h.reasons)] == []


def test_float_before_first_section_falls_back_to_page():
    aux = r"\@writefile{lot}{\contentsline {table}{\numberline {1}{\ignorespaces T}}{1}{table.1}}" + _AUX_MIDPAGE
    floats, _ = fp.parse_aux(aux)
    assert floats[0].section is None
    hits, unmatched = fp.analyze(aux, ["Table 1: T\n", "x\n", "Table 1 again\n"])
    assert unmatched == [] and [h.float_section for h in hits] == ["1"]  # page-based fallback


_GLOSSARY_AUX = r"""
\@writefile{toc}{\contentsline {section}{\numberline {1}Intro}{1}{section.1}}
\@writefile{lot}{\contentsline {table}{\numberline {1}{\ignorespaces Names}}{1}{table.caption.1}}
\@writefile{lof}{\contentsline {figure}{\numberline {1}{\ignorespaces Plot}}{3}{figure.caption.2}}
"""


def test_mention_inside_another_float_is_not_first_reference():
    pages = [
        "Intro prose that runs across the full width, as Table 1 lists the names.\n\n"
        "Table 1: Names of the quantities\n\nSymbol\nFig. 1a\nsee Figure 1\n",
        "Filler prose that runs across the full width of the text block here.\n",
        "As Figure 1 shows in this long line of ordinary running prose text.\nFigure 1: Plot\n",
    ]
    hits, unmatched = fp.analyze(_GLOSSARY_AUX, pages)
    assert hits == [] and unmatched == []  # first ref is page 3, not the glossary on page 1


def test_line_initial_wrapped_mention_does_not_move_caption_page():
    aux = r"""
\@writefile{toc}{\contentsline {section}{\numberline {1}Intro}{1}{section.1}}
\@writefile{lot}{\contentsline {table}{\numberline {1}{\ignorespaces One}}{1}{table.caption.1}}
\@writefile{lot}{\contentsline {table}{\numberline {5}{\ignorespaces Five}}{3}{table.caption.5}}
"""
    pages = [
        "Table 1: One\n",
        "The shift is re-fitted in the second stage of the long analysis described in\n"
        "Table 5. The shift is re-fitted per case and reported for every run.\n",
        "Table 5: Five\n",
    ]
    captions, _, offset = fp._resolve_captions(fp.parse_aux(aux)[0], pages)
    assert {f.number: p for f, p in captions.items()} == {"1": 1, "5": 3} and offset == 0
    hits, _ = fp.analyze(aux, pages)
    assert hits == []  # mention on page 2 is next to the caption on page 3


def _version(tmp_path: Path) -> Path:
    v = tmp_path / "paper" / "paper.1"
    v.mkdir(parents=True)
    (v / "main.tex").write_text("\\documentclass{article}\n", encoding="utf-8")
    return v


def test_fail_open_without_aux_or_pdf(tmp_path):
    v = _version(tmp_path)
    r = fp.check_float_proximity(v)
    assert r.skipped_reason == fp.REASON_NO_AUX and r.passed()
    (v / "main.aux").write_text(_AUX, encoding="utf-8")
    assert fp.check_float_proximity(v).skipped_reason == fp.REASON_NO_PDF


def test_file_entry_point_and_sidecar(tmp_path, monkeypatch):
    v = _version(tmp_path)
    (v / "main.aux").write_text(_AUX, encoding="utf-8")
    (v / "main.pdf").write_bytes(b"%PDF")
    monkeypatch.setattr(fp, "_extract_pdf_text", lambda p: "\f".join(_PAGES) + "\f")
    r = fp.check_float_proximity(v)
    assert {h.name for h in r.hits} == {"Table 1", "Figure 2"}
    out = fp.write_review_dir(v, r)
    assert out == v.parent / f"{v.name}.floats" / "_review.json"
    review = Review.model_validate_json(out.read_text(encoding="utf-8"))
    assert review.critical_flags == [] and review.scores[0].score is None
    assert {f.severity for f in review.findings} == {"minor"}
    assert out.parent in discover_critics(v)


def test_skipped_sidecar_states_note(tmp_path):
    v = _version(tmp_path)
    out = fp.write_review_dir(v, fp.check_float_proximity(v))
    review = Review.model_validate_json(out.read_text(encoding="utf-8"))
    assert review.findings == [] and "skipped" in review.scores[0].justification


# --- \include layout (#1646) -------------------------------------------------------
# \include{sections/x} leaves the section's entries in sections/x.aux and only a
# \@input{sections/x.aux} line in the master .aux.

_AUX_LINES = [line for line in _AUX.strip("\n").splitlines() if line.strip()]
# 0 section 1 | 1 Table 1 | 2 section 2 | 3 Figure 1 | 4 section 3
# 5 Figure 2  | 6 section A | 7 Figure 3

_INCLUDE_LAYOUT = {
    "main.aux": _AUX_LINES[:2] + [r"\@input{sections/method.aux}", r"\@input{sections/results.aux}"],
    "sections/method.aux": _AUX_LINES[2:4],
    "sections/results.aux": _AUX_LINES[4:6] + [r"\@input{sections/appendix.aux}"],
    "sections/appendix.aux": _AUX_LINES[6:8],
}


def _write_aux_layout(v: Path, files: dict) -> None:
    for rel, lines in files.items():
        p = v / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("\\relax\n" + "\n".join(lines) + "\n", encoding="utf-8")


def _shapes(result):
    return (
        [(h.name, h.float_page, h.ref_page, h.float_section, h.ref_section, h.reasons) for h in result.hits],
        list(result.unmatched),
    )


@pytest.mark.parametrize("out", ["", "build"])
def test_include_layout_reports_what_the_inline_aux_reports(tmp_path, monkeypatch, out):
    monkeypatch.setattr(fp, "_extract_pdf_text", lambda p: "\f".join(_PAGES) + "\f")
    inline = _version(tmp_path / "inline")
    (inline / "main.aux").write_text(_AUX, encoding="utf-8")
    (inline / "main.pdf").write_bytes(b"%PDF")
    split = _version(tmp_path / "split")
    layout = {f"{out}/{k}" if out else k: v for k, v in _INCLUDE_LAYOUT.items()}
    _write_aux_layout(split, layout)  # out=build: an -output-directory=build compile
    (split / out / "main.pdf").write_bytes(b"%PDF")
    expected = _shapes(fp.check_float_proximity(inline))
    assert [h[:5] for h in expected[0]] == [("Table 1", 1, 4, "1", "2"), ("Figure 2", 6, 5, "3", "2")]
    result = fp.check_float_proximity(split)
    assert _shapes(result) == expected and result.missing_aux == []


def test_unreferenced_aux_file_contributes_nothing(tmp_path, monkeypatch):
    pages = list(_PAGES)
    pages[1] = "Figure 9: Old\n"
    pages[5] = (
        "Results.\nFigure 2: Cross\n\n"
        "As Figure 9 shows, the fitted curve keeps rising across the whole measured band here.\n"
    )
    monkeypatch.setattr(fp, "_extract_pdf_text", lambda p: "\f".join(pages) + "\f")
    v = _version(tmp_path)
    _write_aux_layout(v, _INCLUDE_LAYOUT)
    (v / "main.pdf").write_bytes(b"%PDF")
    expected = _shapes(fp.check_float_proximity(v))
    # An .aux left by an earlier build: nothing in the tree references it.
    (v / "sections" / "old.aux").write_text(
        r"\@writefile{lof}{\contentsline {figure}{\numberline {9}{\ignorespaces Old}}{2}{figure.caption.9}}" + "\n",
        encoding="utf-8",
    )
    assert _shapes(fp.check_float_proximity(v)) == expected  # Figure 9 ignored
    # Referenced from the master (in section 2), the same entry is a finding, so
    # the ignore is not vacuous.
    main = v / "main.aux"
    main.write_text(
        main.read_text(encoding="utf-8").replace(
            r"\@input{sections/results.aux}",
            "\\@input{sections/old.aux}\n" + r"\@input{sections/results.aux}",
        ),
        encoding="utf-8",
    )
    assert {h.name for h in fp.check_float_proximity(v).hits} == {"Table 1", "Figure 2", "Figure 9"}


def test_unreadable_included_aux_is_surfaced_and_review_continues(tmp_path, monkeypatch):
    monkeypatch.setattr(fp, "_extract_pdf_text", lambda p: "\f".join(_PAGES) + "\f")
    v = _version(tmp_path)
    layout = dict(_INCLUDE_LAYOUT)
    layout["main.aux"] = layout["main.aux"] + [r"\@input{sections/gone.aux}"]
    _write_aux_layout(v, layout)  # sections/gone.aux is referenced but was never written
    (v / "main.pdf").write_bytes(b"%PDF")
    r = fp.check_float_proximity(v)
    assert r.skipped_reason is None and r.missing_aux == ["sections/gone.aux"]
    assert {h.name for h in r.hits} == {"Table 1", "Figure 2"}  # the readable part is still scanned
    assert r.to_json()["missing_aux"] == ["sections/gone.aux"]
    out = fp.write_review_dir(v, r)
    review = Review.model_validate_json(out.read_text(encoding="utf-8"))
    assert "sections/gone.aux" in review.scores[0].justification
    assert len(review.findings) == 2 and {f.severity for f in review.findings} == {"minor"}


def test_cli_names_an_unreadable_included_aux_and_still_exits_advisory(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(fp, "_extract_pdf_text", lambda p: "\f".join(_PAGES) + "\f")
    v = _version(tmp_path)
    (v / "main.aux").write_text("\\relax\n\\@input{sections/gone.aux}\n", encoding="utf-8")
    (v / "main.pdf").write_bytes(b"%PDF")
    assert fp.main([str(v)]) == 0  # skipped, never an error exit: paper review continues
    err = capsys.readouterr().err
    assert fp.REASON_NO_FLOATS in err and "sections/gone.aux" in err


@pytest.mark.parametrize("parent", ["main.aux", "sections/results.aux"])
@pytest.mark.parametrize("operation", ["resolve", "is_file", "read_text"])
def test_cli_keeps_readable_findings_on_child_permission_error(
    tmp_path, monkeypatch, capsys, parent, operation
):
    v = _version(tmp_path)
    target = "sections/denied.aux"
    layout = dict(_INCLUDE_LAYOUT)
    layout[parent] = [rf"\@input{{{target}}}", *layout[parent]]
    layout[target] = []
    _write_aux_layout(v, layout)
    (v / "main.pdf").write_bytes(b"%PDF")
    monkeypatch.setattr(fp, "_extract_pdf_text", lambda p: "\f".join(_PAGES))
    original = getattr(Path, operation)

    def deny_target(path, *args, **kwargs):
        if path == v / target:
            raise PermissionError(target)
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, operation, deny_target)
    assert fp.main([str(v), "--write-review"]) == 1
    captured = capsys.readouterr()
    result = json.loads(captured.out)
    assert result["missing_aux"] == [target]
    assert target in captured.err
    assert [hit["float"] for hit in result["hits"]] == ["Table 1", "Figure 2"]
    sidecar = v.parent / f"{v.name}.floats" / "_review.json"
    review = Review.model_validate_json(sidecar.read_text(encoding="utf-8"))
    assert target in review.scores[0].justification
    assert [f.evidence_span for f in review.findings] == [
        f"{v.name}: Table 1 (page 1)",
        f"{v.name}: Figure 2 (page 6)",
    ]


def test_read_aux_tree_follows_references_in_order_only(tmp_path):
    job = tmp_path / "job"
    (job / "sections").mkdir(parents=True)
    (job / "main.aux").write_text(
        "M1\n\\@input{sections/a.aux}\nM2\n\\@input{sections/gone.aux}\nM3\n", encoding="utf-8"
    )
    (job / "sections" / "a.aux").write_text(
        "A1\n\\@input{sections/b.aux}\nA2\n\\@input{main.aux}\n", encoding="utf-8"
    )
    (job / "sections" / "b.aux").write_text("B1\n", encoding="utf-8")
    (job / "sections" / "old.aux").write_text("OLD\n", encoding="utf-8")
    text, missing = fp.read_aux_tree(job / "main.aux", root=job)
    assert re.findall(r"M1|A1|B1|A2|M2|M3|OLD", text) == ["M1", "A1", "B1", "A2", "M2", "M3"]
    assert missing == ["sections/gone.aux"]


def test_read_aux_tree_stays_inside_the_compilation_tree(tmp_path):
    job = tmp_path / "job"
    job.mkdir()
    (tmp_path / "outside.aux").write_text("OUTSIDE\n", encoding="utf-8")
    (job / "main.aux").write_text("\\@input{../outside.aux}\n", encoding="utf-8")
    text, missing = fp.read_aux_tree(job / "main.aux", root=job)
    assert "OUTSIDE" not in text and missing == ["../outside.aux"]

