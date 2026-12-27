"""Page-layout pre-flight for the ``anvil:datasheet`` skill (issue #1775).

A datasheet can compile with no warnings and still lay out badly: a figure's
caption alone at the top of the next page, a section heading or a table title
alone at the bottom of a page, several pages about half empty because a page
break was forced before each section. The render gate covers overfull boxes
and dropped glyphs; ``float_proximity`` covers how far a float sits from its
first mention. Nothing looked at where the lines of a finished page sit.
This module does.

Data source
-----------

The compiled PDF and the LaTeX source, no VLM:

- ``<stem>.pdf`` through ``pdftotext -bbox-layout``: per page, every text
  line's bounding box. Poppler's coordinates have their origin at the top
  left of the page and grow downward, so the line with the greatest ``yMax``
  is the lowest line and the one with the least ``yMin`` opens the page.
- ``datasheet.tex``: the section / subsection titles (``-bbox-layout`` gives
  no font information, so a heading cannot be recognized by shape) and the
  caption sites in document order, which tell a caption written above its
  graphic from one written below it. Only the master file is read; the
  datasheet body is single-file (``datasheet-review`` step 3).

Findings
--------

==========================================  ========
Condition                                   Severity
==========================================  ========
first body line is a ``Figure N`` caption   error
whose figure is on the previous page
lowest body line is a section or            error
subsection heading
lowest body line is a ``Table N`` title      error
non-last page under 60% full                advisory
==========================================  ========

The lowest line is judged on every page, the contents page included (a
heading stranded below the table of contents is a real defect). A line that
carries dot leaders and a trailing page number is a contents entry, not a
heading, and is skipped.

Heuristic and its limits
------------------------

``pdftotext`` does not see graphics. A page with a figure at the top and its
caption below it has the caption as its first text line, which is the correct
layout, so "caption opens the page" alone is not an error. The caption is
reported only when nothing can be above it on that page:

- the source shows the caption inside a ``figure`` float or a ``figureblock``
  (both unbreakable boxes: the figure is on the same page by construction);
- the source shows the caption written *above* its graphic
  (``\\captionof{figure}{...}`` before ``\\includegraphics``); or
- the caption sits more than about three line heights below the top of the
  text area, leaving room for the figure.

A caption that cannot be matched to the source (fewer figure captions than
the PDF shows) is not reported; a note records it. The same reasoning applies
to table titles: a float cannot split, and a caption written below its
``tabular`` legitimately ends a page, so only a non-float caption that
precedes its table is reported. Body prose that merely begins with
``Table N`` / ``Figure N`` has no label punctuation after the number and is
never reported.

Page fill is the fraction of the text area between the top of the body text
and the page's lowest body line, with the running footer excluded (the line
that is lowest, at one constant ``y``, on at least two pages and at least
half of them, and more than one and a half line heights below the body; a
one-page document has no repeated line, so nothing is excluded there). The
text area's bottom is the lower of the fullest page observed and a symmetric
``height - top`` estimate. A page holding a ``Figure N`` caption line or a
raster image (``pdfimages -list``; vector graphics are invisible to it) is
taken to be filled by the figure and is not reported, nor is the last page,
nor a page with no text at all. Running headers are not excluded (the class
sets none); the contents page is judged like any other.

Posture: errors block, advisories do not; fail-open
----------------------------------------------------

``passed`` is ``False`` only when an ``error`` finding was recorded;
``datasheet-review`` treats that as a failed gate. The ``advisory`` finding
is written to ``_gate.json`` for the reviewer and never blocks. With no PDF,
no ``pdftotext`` or unparseable output the result carries ``skipped_reason``
and no findings. With no source, the heading and caption checks are skipped
(a note says so) and the fill advisory still runs.

Skill-local per the lib-promotion rule. Pure stdlib — no third-party deps.
"""

from __future__ import annotations

import json
import re
import shutil
import statistics
import subprocess
import sys
import unicodedata
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, Sequence

__all__ = [
    "CHECK_NAME",
    "FILL_MIN",
    "SEV_ADVISORY",
    "SEV_ERROR",
    "CaptionSite",
    "LayoutFinding",
    "LayoutLine",
    "LayoutPage",
    "LayoutResult",
    "SourceInfo",
    "analyze",
    "check_page_layout",
    "extract_bbox_layout",
    "main",
    "mark_footers",
    "parse_bbox_layout",
    "parse_source",
    "raster_pages",
]

CHECK_NAME = "page_layout"
FILL_MIN = 0.60  # a non-last page under this fraction of the text area is advisory
TOP_BAND_LINES = 3.0  # "nothing above it": caption within N line heights of the top
MIN_TOP_BAND_PT = 18.0
FOOTER_TOLERANCE_PT = 1.0
FOOTER_MIN_SHARE = 0.5  # the footer is the lowest line on at least this share of pages
FOOTER_GAP_LINES = 1.5  # ... and more than this many line heights below the body

SEV_ERROR = "error"
SEV_ADVISORY = "advisory"

KIND_STRANDED_CAPTION = "stranded_caption"
KIND_STRANDED_HEADING = "stranded_heading"
KIND_STRANDED_TABLE_TITLE = "stranded_table_title"
KIND_UNDERFILLED_PAGE = "underfilled_page"

REASON_NO_PDF = "no compiled PDF found"
REASON_NO_PDFTOTEXT = "pdftotext unavailable or failed on the PDF"
REASON_NO_PAGES = "pdftotext produced no pages"
REASON_NO_BODY = "no body text on any page: nothing to judge"
NOTE_NO_SOURCE = "no LaTeX source: heading and caption checks skipped"


#
# Result types.
#


@dataclass(frozen=True)
class LayoutLine:
    """One ``<line>`` of the bbox layout: its box and its words joined by spaces."""

    y_min: float
    y_max: float
    x_min: float
    x_max: float
    text: str

    @property
    def height(self) -> float:
        return self.y_max - self.y_min


@dataclass
class LayoutPage:
    """One ``<page>``: its size and its lines sorted top to bottom.

    ``footer`` holds the running-footer lines :func:`mark_footers` excluded;
    ``body`` is every other line.
    """

    number: int
    width: float
    height: float
    lines: list[LayoutLine]
    footer: list[LayoutLine] = field(default_factory=list)

    @property
    def body(self) -> list[LayoutLine]:
        return [line for line in self.lines if line not in self.footer]


@dataclass(frozen=True)
class CaptionSite:
    """One caption in the source.

    ``number`` is its 1-based figure / table number (document order).
    ``above``: a figure caption written before its graphic. ``below``: a
    table caption written after its ``tabular``. ``atomic``: the caption sits
    inside a ``figure`` / ``figureblock`` / ``table`` environment, which
    LaTeX sets as one unbreakable box.
    """

    number: int
    above: bool = False
    below: bool = False
    atomic: bool = False


@dataclass(frozen=True)
class SourceInfo:
    """What :func:`parse_source` reads from the ``.tex`` body."""

    headings: tuple[str, ...] = ()  # normalized section / subsection titles
    figures: tuple[CaptionSite, ...] = ()
    tables: tuple[CaptionSite, ...] = ()


@dataclass(frozen=True)
class LayoutFinding:
    """One layout hit. ``severity`` is ``"error"`` or ``"advisory"``."""

    severity: str
    kind: str
    page: int
    message: str

    def to_dict(self) -> dict:
        return {
            "severity": self.severity,
            "kind": self.kind,
            "page": self.page,
            "message": self.message,
        }


@dataclass
class LayoutResult:
    """Outcome of one page-layout pass. JSON-serializable for ``_gate.json``.

    ``passed`` is ``True`` iff no ``error`` finding was recorded; advisories
    never fail it. ``skipped_reason`` is set when nothing could be judged.
    """

    pdf_path: Optional[str] = None
    pages: int = 0
    findings: list[LayoutFinding] = field(default_factory=list)
    skipped_reason: Optional[str] = None
    notes: list[str] = field(default_factory=list)
    page_fill: list[dict] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return not any(f.severity == SEV_ERROR for f in self.findings)

    def to_dict(self) -> dict:
        return {
            "check": CHECK_NAME,
            "pdf_path": self.pdf_path,
            "pages": self.pages,
            "passed": self.passed,
            "skipped_reason": self.skipped_reason,
            "notes": list(self.notes),
            "page_fill": list(self.page_fill),
            "findings": [f.to_dict() for f in self.findings],
        }


#
# ``pdftotext -bbox-layout``: invocation and parsing.
#


def extract_bbox_layout(
    pdf_path: Path, *, pdftotext_path: Optional[str] = None
) -> Optional[bytes]:
    """Return ``pdftotext -bbox-layout <pdf> -`` output, or ``None``.

    ``None`` (not raise) when ``pdftotext`` is unavailable, the PDF is
    missing, or the subprocess fails — the graceful-degrade contract of
    :func:`anvil.lib.render_gate.probes._extract_pdf_text`.
    """
    exe = pdftotext_path or shutil.which("pdftotext")
    pdf_path = Path(pdf_path)
    if exe is None or not pdf_path.is_file():
        return None
    try:
        proc = subprocess.run(
            [exe, "-bbox-layout", str(pdf_path), "-"],
            capture_output=True,
            check=False,
            timeout=120,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    return proc.stdout


def raster_pages(pdf_path: Path, *, pdfimages_path: Optional[str] = None) -> set[int]:
    """Pages (1-based) that carry a raster image, per ``pdfimages -list``.

    Empty when ``pdfimages`` is unavailable or fails. Vector graphics are
    not listed by ``pdfimages``, so an empty set proves nothing.
    """
    exe = pdfimages_path or shutil.which("pdfimages")
    pdf_path = Path(pdf_path)
    if exe is None or not pdf_path.is_file():
        return set()
    try:
        proc = subprocess.run(
            [exe, "-list", str(pdf_path)],
            capture_output=True,
            text=True,
            check=False,
            timeout=120,
        )
    except (OSError, subprocess.SubprocessError):
        return set()
    if proc.returncode != 0:
        return set()
    pages: set[int] = set()
    for raw in proc.stdout.splitlines():
        first = raw.strip().split(None, 1)[:1]
        if first and first[0].isdigit():
            pages.add(int(first[0]))
    return pages


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def parse_bbox_layout(xml: bytes | str) -> list[LayoutPage]:
    """Parse ``pdftotext -bbox-layout`` XHTML into per-page line boxes.

    The document is ``<html><body><doc><page>…</page>…</doc>```: each
    ``<page>`` carries ``width`` / ``height`` in points and, through
    ``<flow>/<block>``, its ``<line>`` elements with the ``<word>`` children
    whose text is joined by single spaces. Word text is kept verbatim
    (poppler emits ligature codepoints such as ``ﬁ``); normalization happens
    at match time.
    """
    if isinstance(xml, str):
        xml = xml.encode("utf-8")
    root = ET.fromstring(xml)
    pages: list[LayoutPage] = []
    for number, el in enumerate(
        (e for e in root.iter() if _local(e.tag) == "page"), start=1
    ):
        lines: list[LayoutLine] = []
        for line_el in el.iter():
            if _local(line_el.tag) != "line":
                continue
            words = [w.text or "" for w in line_el if _local(w.tag) == "word"]
            lines.append(
                LayoutLine(
                    y_min=float(line_el.get("yMin", "0")),
                    y_max=float(line_el.get("yMax", "0")),
                    x_min=float(line_el.get("xMin", "0")),
                    x_max=float(line_el.get("xMax", "0")),
                    text=" ".join(words).strip(),
                )
            )
        lines.sort(key=lambda line: (line.y_min, line.x_min))
        pages.append(
            LayoutPage(
                number=number,
                width=float(el.get("width", "0")),
                height=float(el.get("height", "0")),
                lines=lines,
            )
        )
    return pages


def mark_footers(pages: Sequence[LayoutPage]) -> tuple[Optional[float], int]:
    """Tag the running footer on every page; return ``(y, pages it is lowest on)``.

    The footer is the line with the greatest ``yMin`` on a page, at one
    constant ``y`` on every page that carries it. That ``y`` is the most
    common value of the per-page lowest line (rounded to 0.1pt), accepted
    only when it is the lowest line on at least two pages and on at least
    half of them, and when the gap between it and the body above it is more
    than one and a half line heights on those pages — a footer sits in the
    bottom margin, while a body line that happens to end the same number of
    pages at one ``y`` sits one pitch below its neighbour. ``(None, 0)`` when
    no such line exists: nothing is excluded (a one-page document can never
    tell a footer from its last body line this way).
    """
    lowest = [round(max(line.y_min for line in p.lines), 1) for p in pages if p.lines]
    if not lowest:
        return None, 0
    y, count = Counter(lowest).most_common(1)[0]
    if count < 2 or count < len(pages) * FOOTER_MIN_SHARE:
        return None, 0
    gaps: list[float] = []
    heights: list[float] = []
    for page in pages:
        candidates = [
            line for line in page.lines if abs(line.y_min - y) <= FOOTER_TOLERANCE_PT
        ]
        if not candidates:
            continue
        heights.extend(line.height for line in candidates)
        above = [line for line in page.lines if line.y_max <= y]
        if above:
            gaps.append(y - max(line.y_max for line in above))
    if gaps:
        line_height = statistics.median(heights) if heights else 12.0
        if statistics.median(gaps) < FOOTER_GAP_LINES * max(line_height, 1.0):
            return None, 0
    for page in pages:
        page.footer = [
            line for line in page.lines if abs(line.y_min - y) <= FOOTER_TOLERANCE_PT
        ]
    return y, count


#
# The LaTeX source: headings and caption sites.
#

# An unescaped ``%`` starts a LaTeX comment (the same rule as
# ``anvil/lib/tex_includes.py``); masked rather than deleted so positions
# stay stable.
_COMMENT_RE = re.compile(r"(?<!\\)%[^\n]*")
_TOKEN_RE = re.compile(
    r"\\(?P<cmd>section|subsection|captionof|caption|includegraphics|begin|end)"
    r"(?![A-Za-z])"
)
_FLOAT_ENVS = {
    "figure": "figure",
    "figure*": "figure",
    "figureblock": "figure",
    "table": "table",
    "table*": "table",
}
_TABULAR_END_RE = re.compile(
    r"^(?:tabular\*?|tabularx|longtable|xltabular|tabularray)$"
)
_PARAGRAPH_BREAK_RE = re.compile(r"\n[ \t]*\n")

_CAPTION_PUNCT = r"[:.|—–]"
_FIG_CAPTION_RE = re.compile(
    rf"^\s*(?:Figure|Fig\.?)\s+(\d+(?:\.\d+)*)\s*{_CAPTION_PUNCT}", re.IGNORECASE
)
_TABLE_CAPTION_RE = re.compile(
    rf"^\s*Table\s+(\d+(?:\.\d+)*)\s*{_CAPTION_PUNCT}", re.IGNORECASE
)
_TOC_ENTRY_RE = re.compile(r"(?:\.\s*){3,}\s*\d+\s*$")
_HEADING_PREFIX_RE = r"(?:(?:\d+(?:\.\d+)*|[a-z])\s+)?"

_LABEL_RE = re.compile(r"\\label\{[^{}]*\}")
_DASH_RE = re.compile(r"—|–")
_DASH_RUN_RE = re.compile(r"-{2,}")
_COMMAND_RE = re.compile(r"\\[A-Za-z]+\*?")
_QUOTES_RE = re.compile(r"[\"'`‘’“”]")
_ESCAPES = {
    r"\&": "&",
    r"\%": "%",
    r"\_": "",
    r"\$": "",
    r"\#": "#",
    r"\,": " ",
    r"\;": " ",
    r"\!": "",
    r"\ ": " ",
    "~": " ",
}


def _norm(text: str) -> str:
    r"""Fold a PDF line or a LaTeX title to a comparable form.

    NFKC (ligatures such as ``ﬁ`` → ``fi``), dashes to ``-``, LaTeX escapes
    and commands dropped (brace content kept, ``\label{}`` removed), quotes
    dropped, casefolded, whitespace collapsed, and surrounding punctuation
    stripped.
    """
    text = unicodedata.normalize("NFKC", text)
    text = _LABEL_RE.sub("", text)
    for src, dst in _ESCAPES.items():
        text = text.replace(src, dst)
    text = _DASH_RE.sub("-", text)
    text = _DASH_RUN_RE.sub("-", text)
    text = text.replace("{", "").replace("}", "")
    text = text.replace("$", "").replace("_", "")
    text = _COMMAND_RE.sub(" ", text)
    text = text.replace("\\", "")
    text = _QUOTES_RE.sub("", text)
    text = text.casefold()
    text = re.sub(r"\s+", " ", text).strip()
    return text.strip(" .,;:!?")


@dataclass
class _Event:
    kind: str  # heading | begin | end | graphic | caption | tabular_end
    pos: int
    pos_end: int
    payload: str = ""


def _mask_comments(text: str) -> str:
    def blank(m: "re.Match[str]") -> str:
        return "".join(c if c == "\n" else " " for c in m.group(0))

    return _COMMENT_RE.sub(blank, text)


def _read_group(text: str, i: int) -> tuple[Optional[str], str, int]:
    """Read the group at ``i`` (after whitespace).

    Returns ``( opener, content, end )`` with ``opener`` one of ``"{"``, ``"["``
    or ``None`` when no group starts at ``i``.

    Handles nested groups and ``\\{`` / ``\\}`` escapes.
    """
    n = len(text)
    while i < n and text[i].isspace():
        i += 1
    if i >= n or text[i] not in "{[":
        return None, "", i
    opener = text[i]
    closer = "}" if opener == "{" else "]"
    depth = 0
    j = i
    while j < n:
        c = text[j]
        if c == "\\":
            j += 2
            continue
        if c == opener:
            depth += 1
        elif c == closer:
            depth -= 1
            if depth == 0:
                return opener, text[i + 1 : j], j + 1
        j += 1
    return opener, text[i + 1 :], n


def _read_groups(
    text: str, i: int, *, optional_bracket: bool
) -> tuple[Optional[str], list[str], int]:
    """Read a command's arguments from ``i``: an optional ``[...]``, then ``{...}`` groups.

    Returns ``(starred, groups, end)``: ``starred`` is ``"*"`` when the
    command is starred (``\\section*``, ``\\caption*``), else ``None``.
    """
    n = len(text)
    while i < n and text[i].isspace():
        i += 1
    starred = "*" if i < n and text[i] == "*" else None
    if starred:
        i += 1
    opener, content, end = _read_group(text, i)
    if opener == "[" and optional_bracket:
        opener, content, end = _read_group(text, end)
    groups: list[str] = []
    while opener == "{":
        groups.append(content)
        opener, content, end = _read_group(text, end)
    return starred, groups, end


def _scan_events(masked: str) -> list[_Event]:
    events: list[_Event] = []
    for m in _TOKEN_RE.finditer(masked):
        cmd = m.group("cmd")
        starred, groups, end = _read_groups(masked, m.end(), optional_bracket=True)
        pos = m.start()
        if cmd in ("section", "subsection") and groups:
            events.append(_Event("heading", pos, end, _norm(groups[0])))
        elif cmd == "captionof" and groups:
            kind = groups[0].strip()
            events.append(
                _Event("caption", pos, end, kind if kind in ("figure", "table") else "")
            )
        elif cmd == "caption" and not starred:
            # ``\caption*`` is unnumbered: it takes no number and no site.
            events.append(_Event("caption", pos, end))
        elif cmd == "includegraphics":
            events.append(_Event("graphic", pos, end))
        elif cmd == "begin" and groups:
            env = groups[0].strip()
            if env == "tikzpicture":
                events.append(_Event("graphic", pos, end))
            elif env in _FLOAT_ENVS:
                events.append(_Event("begin", pos, end, env))
        elif cmd == "end" and groups:
            env = groups[0].strip()
            if env in _FLOAT_ENVS:
                events.append(_Event("end", pos, end, env))
            elif _TABULAR_END_RE.match(env):
                events.append(_Event("tabular_end", pos, end, env))
    return events


def _caption_above_graphic(events: Sequence[_Event], idx: int) -> bool:
    """Does a graphic follow the caption at ``idx`` before the next caption, heading or
    container end?"""
    for ev in events[idx + 1 :]:
        if ev.kind == "graphic":
            return True
        if ev.kind in ("caption", "heading", "begin", "end"):
            return False
    return False


def _caption_below_table(
    events: Sequence[_Event], idx: int, masked: str, *, atomic: bool
) -> bool:
    """Does a ``tabular`` end between the caption at ``idx`` and the boundary before it?

    Boundaries are the previous caption, heading, or container begin / end.
    Outside a container a paragraph break is a boundary too: a caption that
    opens a new paragraph after an earlier table is above its own table.
    """
    prev_end = events[idx].pos
    for ev in reversed(events[:idx]):
        if ev.kind == "tabular_end":
            return True
        if ev.kind in ("caption", "heading", "begin", "end"):
            return False
        if not atomic and _PARAGRAPH_BREAK_RE.search(masked[ev.pos_end : prev_end]):
            return False
        prev_end = ev.pos
    return False


def parse_source(tex_source: str) -> SourceInfo:
    """Read section / subsection titles and caption sites from ``datasheet.tex`` text.

    Captions are numbered per kind in document order (the figure and table
    counters). A ``\\caption`` takes its kind from the enclosing
    ``figure`` / ``figureblock`` / ``table`` environment; outside one it has
    no kind and is not counted (``\\captionof{figure|table}`` carries its
    own).
    """
    masked = _mask_comments(tex_source)
    events = _scan_events(masked)
    headings: list[str] = []
    stack: list[str] = []
    figures: list[CaptionSite] = []
    tables: list[CaptionSite] = []
    for idx, ev in enumerate(events):
        if ev.kind == "heading":
            if ev.payload:
                headings.append(ev.payload)
            continue
        if ev.kind == "begin":
            stack.append(_FLOAT_ENVS[ev.payload])
            continue
        if ev.kind == "end":
            kind = _FLOAT_ENVS[ev.payload]
            if kind in stack:
                del stack[len(stack) - 1 - stack[::-1].index(kind) :]
            continue
        if ev.kind != "caption":
            continue
        kind = ev.payload or (stack[-1] if stack else "")
        atomic = bool(stack)
        if kind == "figure":
            figures.append(
                CaptionSite(
                    number=len(figures) + 1,
                    above=_caption_above_graphic(events, idx),
                    atomic=atomic,
                )
            )
        elif kind == "table":
            tables.append(
                CaptionSite(
                    number=len(tables) + 1,
                    below=_caption_below_table(events, idx, masked, atomic=atomic),
                    atomic=atomic,
                )
            )
    return SourceInfo(
        headings=tuple(headings), figures=tuple(figures), tables=tuple(tables)
    )


#
# The pure core.
#


def _match_heading(text: str, titles: Sequence[str]) -> Optional[str]:
    """Return the title ``text`` (normalized) equals, with or without its number."""
    for title in titles:
        if title and re.fullmatch(_HEADING_PREFIX_RE + re.escape(title), text):
            return title
    return None


def _site(sites: Sequence[CaptionSite], number: int) -> Optional[CaptionSite]:
    if 1 <= number <= len(sites):
        return sites[number - 1]
    return None


def _lowest_line(body: Sequence[LayoutLine]) -> LayoutLine:
    return max(body, key=lambda line: (line.y_max, line.y_min))


def _first_line(body: Sequence[LayoutLine]) -> LayoutLine:
    return min(body, key=lambda line: (line.y_min, line.x_min))


def _check_lowest(
    page: LayoutPage,
    body: Sequence[LayoutLine],
    source: SourceInfo,
    findings: list[LayoutFinding],
    notes: list[str],
) -> None:
    lowest = _lowest_line(body)
    candidates = [lowest.text]
    if len(body) >= 2:
        above = [line for line in body if line.y_max <= lowest.y_min]
        if above:
            prev = max(above, key=lambda line: line.y_max)
            if lowest.y_min - prev.y_max < 0.6 * max(lowest.height, 1.0):
                candidates.append(f"{prev.text} {lowest.text}")
    for at, raw in enumerate(candidates):
        if at == 0 and _TOC_ENTRY_RE.search(raw):
            return  # a contents entry (dot leaders + page number), not a heading
        text = _norm(raw)
        if not text:
            continue
        m = _TABLE_CAPTION_RE.match(raw)
        if m:
            number = int(m.group(1))
            site = _site(source.tables, number)
            if site is None:
                notes.append(
                    f"page {page.number}: Table {number} title could not be matched "
                    "to the source; stranded-title check skipped"
                )
            elif not site.below and not site.atomic:
                findings.append(
                    LayoutFinding(
                        severity=SEV_ERROR,
                        kind=KIND_STRANDED_TABLE_TITLE,
                        page=page.number,
                        message=(
                            f"Table {number} title is the lowest line of page "
                            f"{page.number}: the table starts on the next page"
                        ),
                    )
                )
            return
        title = _match_heading(text, source.headings)
        if title is not None:
            findings.append(
                LayoutFinding(
                    severity=SEV_ERROR,
                    kind=KIND_STRANDED_HEADING,
                    page=page.number,
                    message=(
                        f"Section heading {raw.strip()!r} is the lowest line of "
                        f"page {page.number}: its text starts on the next page"
                    ),
                )
            )
            return


def _check_first(
    page: LayoutPage,
    body: Sequence[LayoutLine],
    source: SourceInfo,
    body_top: float,
    findings: list[LayoutFinding],
    notes: list[str],
) -> None:
    first = _first_line(body)
    m = _FIG_CAPTION_RE.match(first.text)
    if not m:
        return
    number = int(m.group(1))
    site = _site(source.figures, number)
    if site is None:
        notes.append(
            f"page {page.number}: Figure {number} caption could not be matched "
            "to the source; stranded-caption check skipped"
        )
        return
    if site.atomic or site.above:
        return
    band = max(TOP_BAND_LINES * first.height, MIN_TOP_BAND_PT)
    if first.y_min - body_top <= band:
        findings.append(
            LayoutFinding(
                severity=SEV_ERROR,
                kind=KIND_STRANDED_CAPTION,
                page=page.number,
                message=(
                    f"Figure {number} caption opens page {page.number} with nothing "
                    "above it: its figure is on the previous page (or missing)"
                ),
            )
        )


def analyze(
    pages: Sequence[LayoutPage],
    tex_source: Optional[str],
    *,
    raster_pages: set[int] = frozenset(),
    fill_min: float = FILL_MIN,
) -> LayoutResult:
    """Pure core: findings for parsed pages, a LaTeX source and raster pages.

    Call :func:`mark_footers` first. ``tex_source=None`` skips the heading
    and caption checks. See the module docstring for the heuristics.
    """
    result = LayoutResult(pages=len(pages))
    for page in pages:
        page.footer = []  # idempotent across re-analysis
    footer_y, footer_count = mark_footers(pages)
    if footer_y is not None:
        result.notes.append(
            f"footer excluded at y={footer_y:.1f}pt (lowest line on "
            f"{footer_count} of {len(pages)} pages)"
        )
    body_pages = [p for p in pages if p.body]
    if not body_pages:
        result.skipped_reason = REASON_NO_BODY
        result.notes.append(REASON_NO_BODY)
        return result
    source: Optional[SourceInfo] = None
    if tex_source is None:
        result.notes.append(NOTE_NO_SOURCE)
    else:
        source = parse_source(tex_source)
    body_top = min(p.body[0].y_min for p in body_pages)
    fullest = [
        max(line.y_max for line in p.body) for p in body_pages if p is not pages[-1]
    ]
    observed_bottom = max(fullest) if fullest else 0.0
    body_bottom = max(observed_bottom, max(p.height - body_top for p in pages))
    span = body_bottom - body_top
    last_page = pages[-1].number
    figure_pages = {
        p.number
        for p in pages
        if any(_FIG_CAPTION_RE.match(line.text) for line in p.body)
    } | set(raster_pages)
    for page in pages:
        body = page.body
        if not body:
            continue
        lowest = _lowest_line(body)
        fill = (lowest.y_max - body_top) / span if span > 0 else 1.0
        result.page_fill.append({"page": page.number, "fill": round(fill, 3)})
        if (
            page.number != last_page
            and fill < fill_min
            and page.number not in figure_pages
        ):
            result.findings.append(
                LayoutFinding(
                    severity=SEV_ADVISORY,
                    kind=KIND_UNDERFILLED_PAGE,
                    page=page.number,
                    message=(
                        f"Page {page.number} is {fill * 100:.1f}% full (under "
                        f"{fill_min * 100:.0f}%): a forced page break, or a "
                        "heading guard or an unbreakable block, pushed content "
                        "to the next page"
                    ),
                )
            )
        if source is not None:
            _check_lowest(page, body, source, result.findings, result.notes)
            _check_first(page, body, source, body_top, result.findings, result.notes)
    return result


def check_page_layout(
    pdf_path: Path,
    *,
    tex_source: Optional[str] = None,
    source_path: Optional[Path] = None,
    pdftotext_path: Optional[str] = None,
    pdfimages_path: Optional[str] = None,
) -> LayoutResult:
    """Run the page-layout check against a compiled PDF; fails open.

    ``tex_source`` is the ``datasheet.tex`` text; ``source_path`` reads it
    from disk when the text is not given. With no PDF, no ``pdftotext`` or
    unparseable output the result carries ``skipped_reason`` and no
    findings.
    """
    pdf_path = Path(pdf_path)
    result = LayoutResult(pdf_path=str(pdf_path))
    if not pdf_path.is_file():
        result.skipped_reason = REASON_NO_PDF
        return result
    xml = extract_bbox_layout(pdf_path, pdftotext_path=pdftotext_path)
    if xml is None:
        result.skipped_reason = REASON_NO_PDFTOTEXT
        return result
    try:
        pages = parse_bbox_layout(xml)
    except ET.ParseError as exc:
        result.skipped_reason = f"pdftotext output could not be parsed: {exc}"
        return result
    if not pages:
        result.skipped_reason = REASON_NO_PAGES
        return result
    if tex_source is None and source_path is not None and Path(source_path).is_file():
        tex_source = Path(source_path).read_text(encoding="utf-8", errors="replace")
    core = analyze(
        pages,
        tex_source,
        raster_pages=raster_pages(pdf_path, pdfimages_path=pdfimages_path),
    )
    result.pages = core.pages
    result.findings = core.findings
    result.notes = core.notes
    result.page_fill = core.page_fill
    result.skipped_reason = core.skipped_reason
    return result


def _build_cli_parser():
    import argparse

    p = argparse.ArgumentParser(
        prog="python -m anvil.skills.datasheet.lib.layout_check",
        description=(
            "Deterministic page-layout pre-flight: reports stranded figure "
            "captions, stranded headings and table titles (errors), and "
            "under-filled pages (advisory). Fails open without a PDF or pdftotext. "
            "Exit 1 signals an error finding; advisories exit 0."
        ),
    )
    p.add_argument("pdf", help="Path to the compiled datasheet PDF.")
    p.add_argument(
        "--source", metavar="TEX", default=None, help="LaTeX source (datasheet.tex)."
    )
    return p


def main(argv: Optional[list[str]] = None) -> int:
    """CLI entry point. ``0`` passed / skipped / advisory only, ``1`` error findings."""
    args = _build_cli_parser().parse_args(argv)
    result = check_page_layout(
        Path(args.pdf), source_path=Path(args.source) if args.source else None
    )
    print(json.dumps(result.to_dict(), indent=2))
    if result.skipped_reason:
        print(f"page_layout: skipped ({result.skipped_reason})", file=sys.stderr)
    return 0 if result.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
