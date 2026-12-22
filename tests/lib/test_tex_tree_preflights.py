r"""Split-file LaTeX coverage for the pending-marker and numeric-consistency
preflights (issue #1634).

``paper-review`` step 4 reviews ``main.tex`` plus every ``\input`` /
``\include`` child. Both preflights read only the entry file, so a paper
split across section files passed the pending gate with a ``[PENDING
<source>]`` marker still in a child, and lost the cross-section numeric
warnings. The fixtures are the issue's reproduction: one paper written
inline, and the same text reached through ``\input``.

Covered for each preflight: the split layout reports what the inline
layout reports and cites the child file and line; a nested include; a
commented-out include; suppression that stays inside its own file; and
unchanged output for a single-file ``.tex`` body and a Markdown body.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict

import pytest

from anvil.lib import numeric_consistency, pending_marker
from anvil.lib.convergence import (
    PENDING_DEPENDENCY_FLAG_TYPE,
    blocking_critical_flags,
)
from anvil.lib.numeric_consistency import (
    QUOTED_VARIANT,
    SEVERITY_INFO,
    SEVERITY_WARNING,
    UNBRIDGED_HEADLINE_PAIR,
    UNBRIDGED_POPULATION,
    check_numeric_consistency,
)
from anvil.lib.pending_marker import check_pending_markers
from anvil.lib.review_schema import Review

PREAMBLE = "\\documentclass{article}\n\\begin{document}\n"
END = "\\end{document}\n"

INTRO = (
    "\\section{Intro}\n\n"
    "Mean turbulence intensity reached 3.14 \\% downstream.\n"
)
DISCUSSION = (
    "\\section{Discussion}\n\n"
    "Mean turbulence intensity reached 3.1 \\% downstream.\n"
    "The bench value is [PENDING bench].\n"
)
DISCUSSION_MEASURED = DISCUSSION.replace("[PENDING bench]", "41 kPa")

INLINE = {"main.tex": PREAMBLE + INTRO + "\n" + DISCUSSION + END}
SPLIT = {
    "main.tex": (
        PREAMBLE + "\\input{sections/intro}\n\n\\input{sections/discussion}\n" + END
    ),
    "sections/intro.tex": INTRO,
    "sections/discussion.tex": DISCUSSION,
}

DISABLE_PENDING = "% <!-- anvil-lint-disable: pending_marker -->\n"
DISABLE_NUMERIC = "% <!-- anvil-lint-disable: numeric_consistency -->\n"


def _thread(tmp_path: Path, files: Dict[str, str], *, slug: str = "turb") -> Path:
    """Write ``<slug>/<slug>.1/`` with ``files`` and a BRIEF declaring ``bench``."""
    thread = tmp_path / slug
    version_dir = thread / f"{slug}.1"
    for rel, text in files.items():
        path = version_dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    (thread / "BRIEF.md").write_text(
        "---\npending_sources:\n  - bench\n---\n# Brief\n", encoding="utf-8"
    )
    return version_dir


def _review(version_dir: Path, suffix: str) -> Review:
    sidecar = version_dir.parent / f"{version_dir.name}.{suffix}" / "_review.json"
    return Review.model_validate(json.loads(sidecar.read_text(encoding="utf-8")))


@pytest.mark.parametrize(
    ("prefix", "row_ending"),
    [
        pytest.param(r"\input{row}", "", id="adjacent-unterminated"),
        pytest.param(r"\input{row}", "\n", id="adjacent-terminated"),
        pytest.param(r"Control & reference \\", "", id="from-parent"),
        pytest.param(r"\input{row}\input{empty}", "", id="after-empty-include"),
    ],
)
def test_include_preserves_child_comment_boundary(
    tmp_path: Path, capsys, prefix: str, row_ending: str
) -> None:
    # The row terminator from either the parent or an adjacent child
    # must not escape the percent delimiter in note.tex.
    files = {
        "main.tex": (
            PREAMBLE + "\\section{Intro}\n\n" + prefix + r"\input{note}" + "\n\n"
            "\\section{Discussion}\n\n"
            "Mean turbulence intensity reached 3.1 \\% downstream.\n" + END
        ),
        "row.tex": r"Control & reference \\" + row_ending,
        "empty.tex": "",
        "note.tex": "% Mean turbulence intensity reached 3.14 \\% downstream. [PENDING bench]\n",
    }
    version_dir = _thread(tmp_path, files)
    pending_exit = pending_marker.main([str(version_dir), "--write-review"])
    pending = json.loads(capsys.readouterr().out)
    numeric_exit = numeric_consistency.main([str(version_dir), "--write-review"])
    numeric = json.loads(capsys.readouterr().out)

    assert (pending_exit, numeric_exit) == (0, 0)
    assert pending["markers"] == []
    assert pending["resolved_sources"] == ["bench"]
    assert _review(version_dir, "pending").critical_flags == []
    assert numeric["numbers_extracted"] == 1
    assert numeric["findings"] == []
    assert _review(version_dir, "numeric").findings == []


# ---------------------------------------------------------------------------
# Pending-marker gate
# ---------------------------------------------------------------------------


class TestPendingGateAcrossIncludes:
    def test_inline_and_split_layouts_agree(self, tmp_path: Path, capsys) -> None:
        for name, files in (("inline", INLINE), ("split", SPLIT)):
            version_dir = _thread(tmp_path / name, files)
            assert pending_marker.main([str(version_dir), "--write-review"]) == 1, name
            payload = json.loads(capsys.readouterr().out)
            assert payload["outstanding_sources"] == ["bench"], name
            assert payload["resolved_sources"] == [], name
            assert payload["pass"] is False, name
            flags = _review(version_dir, "pending").critical_flags
            assert [f.type for f in flags] == [PENDING_DEPENDENCY_FLAG_TYPE], name
            # Still a terminal-state condition, never a blocking flag.
            assert blocking_critical_flags(flags) == [], name

    def test_split_layout_cites_the_child_file_and_line(self, tmp_path: Path) -> None:
        version_dir = _thread(tmp_path, SPLIT)
        result = check_pending_markers(version_dir)
        assert [(m.source, m.path, m.line) for m in result.markers] == [
            ("bench", "sections/discussion.tex", 4)
        ]
        payload = result.to_json()
        assert payload["body_path"] == "main.tex"
        assert payload["files"] == [
            "main.tex",
            "sections/intro.tex",
            "sections/discussion.tex",
        ]
        assert payload["markers"] == [
            {
                "source": "bench",
                "raw": "[PENDING bench]",
                "path": "sections/discussion.tex",
                "line": 4,
                "suppressed": False,
            }
        ]
        pending_marker.write_review_dir(version_dir, result)
        review = _review(version_dir, "pending")
        assert [f.evidence_span for f in review.findings] == [
            "sections/discussion.tex:L4"
        ]
        assert [f.evidence_span for f in review.critical_flags] == [
            "sections/discussion.tex:L4"
        ]

    def test_measured_value_in_the_child_clears_the_gate(
        self, tmp_path: Path, capsys
    ) -> None:
        files = dict(SPLIT, **{"sections/discussion.tex": DISCUSSION_MEASURED})
        version_dir = _thread(tmp_path, files)
        assert pending_marker.main([str(version_dir), "--write-review"]) == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload["outstanding_sources"] == []
        assert payload["resolved_sources"] == ["bench"]
        assert payload["pass"] is True
        assert _review(version_dir, "pending").critical_flags == []

    def test_same_named_entry_and_child_have_distinct_evidence(self, tmp_path: Path) -> None:
        version_dir = _thread(tmp_path, {
            "doc/main.tex": "[PENDING rig]\n\\input{../main}\n",
            "main.tex": "[PENDING bench]\n",
        })
        result = check_pending_markers(version_dir, body=Path("doc/main.tex"))
        assert result.files == ["doc/main.tex", "main.tex"]
        assert result.body_path == "doc/main.tex"
        pending_marker.write_review_dir(version_dir, result)
        assert [f.evidence_span for f in _review(version_dir, "pending").findings] == [
            "doc/main.tex:L1", "main.tex:L1"
        ]

    def test_inline_markers_keep_file_local_suppression(self, tmp_path: Path) -> None:
        version_dir = _thread(tmp_path, {
            "main.tex": DISABLE_PENDING + r"[PENDING first] \input{mid} [PENDING last]",
            "mid.tex": "[PENDING bench]",
        })
        result = check_pending_markers(version_dir)
        assert [(m.path, m.line, m.suppressed) for m in result.markers] == [
            ("main.tex", 2, True), ("mid.tex", 1, False), ("main.tex", 2, True)
        ]
        assert result.outstanding_sources == ["bench"]

    def test_nested_include_is_scanned(self, tmp_path: Path) -> None:
        files = {
            "main.tex": PREAMBLE + "\\input{sections/results}\n" + END,
            "sections/results.tex": (
                "\\section{Results}\n\n\\input{sections/results-table}\n"
            ),
            "sections/results-table.tex": "Row one.\nPeak load is [PENDING: rig-run].\n",
        }
        result = check_pending_markers(_thread(tmp_path, files))
        assert [(m.source, m.path, m.line) for m in result.markers] == [
            ("rig-run", "sections/results-table.tex", 2)
        ]
        assert not result.passed()

    def test_commented_out_include_is_not_scanned(self, tmp_path: Path) -> None:
        files = {
            "main.tex": PREAMBLE + "% \\input{sections/dropped}\nBody.\n" + END,
            "sections/dropped.tex": "Old text with [PENDING ghost].\n",
        }
        result = check_pending_markers(_thread(tmp_path, files))
        assert result.markers == []
        assert result.passed()
        assert "files" not in result.to_json()

    def test_directive_in_the_child_suppresses_its_marker(self, tmp_path: Path) -> None:
        files = dict(
            SPLIT,
            **{
                "sections/discussion.tex": DISCUSSION.replace(
                    "The bench value", DISABLE_PENDING + "The bench value"
                )
            },
        )
        result = check_pending_markers(_thread(tmp_path, files))
        assert [(m.path, m.line, m.suppressed) for m in result.markers] == [
            ("sections/discussion.tex", 5, True)
        ]
        assert result.passed()
        assert result.resolved_sources == ["bench"]

    def test_directive_does_not_reach_into_another_file(self, tmp_path: Path) -> None:
        # Each directive sits directly above the marker in reading order,
        # but in a different file from it.
        files = {
            "main.tex": (
                PREAMBLE
                + DISABLE_PENDING
                + "\\input{sections/first}\n"
                + "\\input{sections/second}\n"
                + "\\input{sections/third}\n"
                + END
            ),
            "sections/first.tex": "Load is [PENDING alpha].\n",
            "sections/second.tex": "Second section.\n" + DISABLE_PENDING,
            "sections/third.tex": "Drift is [PENDING beta].\n",
        }
        result = check_pending_markers(_thread(tmp_path, files))
        assert [(m.source, m.path, m.suppressed) for m in result.markers] == [
            ("alpha", "sections/first.tex", False),
            ("beta", "sections/third.tex", False),
        ]
        assert result.outstanding_sources == ["alpha", "beta"]

    def test_single_file_tex_output_is_unchanged(self, tmp_path: Path) -> None:
        version_dir = _thread(tmp_path, INLINE)
        result = check_pending_markers(version_dir)
        assert result.to_json() == {
            "check": "pending_marker",
            "version_dir": "turb.1",
            "body_path": "main.tex",
            "markers": [
                {
                    "source": "bench",
                    "raw": "[PENDING bench]",
                    "line": 10,
                    "suppressed": False,
                }
            ],
            "outstanding_sources": ["bench"],
            "suppressed_count": 0,
            "expected_sources": ["bench"],
            "resolved_sources": [],
            "pass": False,
        }
        pending_marker.write_review_dir(version_dir, result)
        review = _review(version_dir, "pending")
        assert [f.evidence_span for f in review.findings] == ["main.tex:L10"]
        assert [f.evidence_span for f in review.critical_flags] == ["main.tex:L10"]

    def test_markdown_body_does_not_follow_includes(self, tmp_path: Path) -> None:
        files = {
            "turb.md": "# Notes\n\n\\input{sections/discussion}\n\nDone.\n",
            "sections/discussion.tex": DISCUSSION,
        }
        result = check_pending_markers(_thread(tmp_path, files))
        assert result.body_path == "turb.md"
        assert result.markers == []
        assert "files" not in result.to_json()

    def test_unterminated_row_keeps_parent_comment_boundary(
        self, tmp_path: Path, capsys
    ) -> None:
        # A child ending in a backslash with no final newline must not make
        # the parent's ``%`` read as an escaped percent sign.
        parent = (
            PREAMBLE + "\\begin{tabular}{ll}\n"
            "\\input{row}% [PENDING bench]\n\\end{tabular}\n" + END
        )
        for name, row in (("bare", "Control & 42 \\\\"), ("nl", "Control & 42 \\\\\n")):
            version_dir = _thread(tmp_path / name, {"main.tex": parent, "row.tex": row})
            assert pending_marker.main([str(version_dir), "--write-review"]) == 0, name
            payload = json.loads(capsys.readouterr().out)
            assert payload["resolved_sources"] == ["bench"], name
            assert payload["outstanding_sources"] == [], name


# ---------------------------------------------------------------------------
# Numeric-consistency check
# ---------------------------------------------------------------------------

ABSTRACT_PAIR = "\\section{Abstract}\n\nThe headline errors are 2.68/4.10 for lift drag.\n"
RESULTS_PAIR = "\\section{Results}\n\nThe headline errors are 2.70/4.11 for lift drag.\n"


class TestNumericCheckAcrossIncludes:
    def test_unterminated_row_keeps_parent_comment_boundary(
        self, tmp_path: Path, capsys
    ) -> None:
        parent = INLINE["main.tex"].replace(
            "\\section{Intro}\n\nMean turbulence intensity reached 3.14 \\% downstream.\n",
            "\\section{Intro}\n\n\\input{row}% Mean turbulence intensity reached 3.14 \\% downstream.\n",
        )
        assert "\\input{row}%" in parent
        counts = []
        for name, row in (("bare", "Control & 42 \\\\"), ("nl", "Control & 42 \\\\\n")):
            version_dir = _thread(tmp_path / name, {"main.tex": parent, "row.tex": row})
            assert numeric_consistency.main([str(version_dir)]) == 0, name
            payload = json.loads(capsys.readouterr().out)
            assert payload["findings"] == [], name
            counts.append(payload["numbers_extracted"])
        # The unterminated row extracts exactly what the terminated one does.
        assert counts[0] == counts[1], counts


    def test_value_in_inline_include_keeps_unit_and_source(self, tmp_path: Path, capsys) -> None:
        files = {
            "doc/main.tex": INLINE["main.tex"].replace("3.14", r"\input{../main}"),
            "main.tex": "3.14",
        }
        version_dir = _thread(tmp_path, files)
        assert numeric_consistency.main([
            str(version_dir), "--body", "doc/main.tex", "--write-review"
        ]) == 1
        payload = json.loads(capsys.readouterr().out)
        assert payload["numbers_extracted"] == 2
        assert payload["files"] == ["doc/main.tex", "main.tex"]
        finding, = payload["findings"]
        assert finding["code"] == QUOTED_VARIANT
        assert "main.tex:L1, a different section" in finding["message"]
        assert _review(version_dir, "numeric").findings[0].evidence_span == "doc/main.tex:L9"

    def test_inline_include_cites_value_in_child(self, tmp_path: Path) -> None:
        files = {
            "main.tex": INLINE["main.tex"].replace("3.14", r"\input{mean}"),
            "mean.tex": "3.14",
        }
        result = check_numeric_consistency(_thread(tmp_path, files))
        finding, = result.findings
        assert finding.code == QUOTED_VARIANT
        assert "mean.tex:L1" in finding.message
        assert (finding.path, finding.line, finding.suppressed) == ("main.tex", 9, False)

        # A directive in the master immediately above the inclusion only
        # covers the master fragments on that line. Moving the directive
        # to the value's file suppresses the same mismatch.
        files["main.tex"] = files["main.tex"].replace(
            "Mean turbulence", DISABLE_NUMERIC + "Mean turbulence", 1
        )
        result = check_numeric_consistency(_thread(tmp_path, files))
        assert result.findings[0].suppressed is False
        files["mean.tex"] = DISABLE_NUMERIC + "3.14\n"
        result = check_numeric_consistency(_thread(tmp_path, files))
        assert result.findings[0].suppressed is True
        assert "mean.tex:L2" in result.findings[0].message

    def test_inline_and_split_layouts_agree(self, tmp_path: Path, capsys) -> None:
        for name, files in (("inline", INLINE), ("split", SPLIT)):
            version_dir = _thread(tmp_path / name, files)
            assert numeric_consistency.main([str(version_dir), "--write-review"]) == 1, name
            payload = json.loads(capsys.readouterr().out)
            assert payload["numbers_extracted"] == 2, name
            assert [f["code"] for f in payload["findings"]] == [QUOTED_VARIANT], name
            assert payload["findings"][0]["severity"] == SEVERITY_WARNING, name
            # Paper keeps the advisory wiring: a minor finding, no flag.
            review = _review(version_dir, "numeric")
            assert [f.severity for f in review.findings] == ["minor"], name
            assert review.critical_flags == [], name

    def test_split_layout_cites_the_child_file_and_line(self, tmp_path: Path) -> None:
        version_dir = _thread(tmp_path, SPLIT)
        result = check_numeric_consistency(version_dir)
        assert [(f.code, f.path, f.line) for f in result.findings] == [
            (QUOTED_VARIANT, "sections/discussion.tex", 3)
        ]
        payload = result.to_json()
        assert payload["body_path"] == "main.tex"
        assert payload["files"] == [
            "main.tex",
            "sections/intro.tex",
            "sections/discussion.tex",
        ]
        assert payload["findings"][0]["path"] == "sections/discussion.tex"
        assert payload["findings"][0]["message"] == (
            "'3.1' % (sections/discussion.tex:L3) quotes the same quantity as "
            "'3.14' % (sections/intro.tex:L3, a different section) at a "
            "different rounding or range; shared context: downstream, "
            "intensity, mean, reached, turbulence."
        )
        numeric_consistency.write_review_dir(version_dir, result)
        assert [f.evidence_span for f in _review(version_dir, "numeric").findings] == [
            "sections/discussion.tex:L3"
        ]

    def test_blocking_flag_cites_the_child_file(self, tmp_path: Path) -> None:
        version_dir = _thread(tmp_path, SPLIT)
        result = check_numeric_consistency(version_dir)
        assert [f.evidence_span for f in result.to_critical_flags()] == [
            "sections/discussion.tex:L3"
        ]

    def test_arithmetic_claim_in_a_child_cites_the_child(self, tmp_path: Path) -> None:
        # The scores are named in the master, the claim about them in the
        # child's first paragraph: one paragraph apart in reading order.
        files = {
            "main.tex": (
                PREAMBLE
                + "Scores were 70, 56 and 54 across the three runs.\n\n"
                + "\\input{sections/claim}\n"
                + END
            ),
            "sections/claim.tex": "Setup note.\nThat is a 70-point spread.\n",
        }
        result = check_numeric_consistency(_thread(tmp_path, files))
        assert [(f.code, f.path, f.line) for f in result.findings] == [
            (UNBRIDGED_POPULATION, "sections/claim.tex", 2)
        ]

    def test_child_body_under_a_master_heading_keeps_its_section(
        self, tmp_path: Path
    ) -> None:
        # The headings live in the master and the Intro body in a child.
        # Read file by file, or with the child appended after the master,
        # the two mentions never land in different sections.
        files = {
            "main.tex": (
                PREAMBLE
                + "\\section{Intro}\n\n\\input{sections/intro-body}\n\n"
                + "\\section{Discussion}\n\n"
                + "Mean turbulence intensity reached 3.1 \\% downstream.\n"
                + END
            ),
            "sections/intro-body.tex": (
                "Mean turbulence intensity reached 3.14 \\% downstream.\n"
            ),
        }
        result = check_numeric_consistency(_thread(tmp_path, files))
        assert [(f.code, f.path, f.line) for f in result.findings] == [
            (QUOTED_VARIANT, "main.tex", 9)
        ]
        assert "sections/intro-body.tex:L1" in result.findings[0].message

    def test_unbridged_headline_pair_across_files(self, tmp_path: Path) -> None:
        files = {
            "main.tex": (
                PREAMBLE + "\\input{sections/abstract}\n\n\\input{sections/results}\n" + END
            ),
            "sections/abstract.tex": ABSTRACT_PAIR,
            "sections/results.tex": RESULTS_PAIR,
        }
        result = check_numeric_consistency(_thread(tmp_path, files))
        assert [(f.code, f.path, f.line) for f in result.findings] == [
            (UNBRIDGED_HEADLINE_PAIR, "sections/results.tex", 3)
        ]
        assert "sections/abstract.tex:L3" in result.findings[0].message

    def test_bridge_between_includes_silences_the_pair(self, tmp_path: Path) -> None:
        # The bridging sentence is master text between the two includes.
        # It bridges only when it is read between the two values.
        files = {
            "main.tex": (
                PREAMBLE
                + "\\input{sections/abstract}\n\n"
                + "The values below are rounded differently.\n\n"
                + "\\input{sections/results}\n"
                + END
            ),
            "sections/abstract.tex": ABSTRACT_PAIR,
            "sections/results.tex": RESULTS_PAIR,
        }
        result = check_numeric_consistency(_thread(tmp_path, files))
        assert result.findings == []
        assert result.passed()

    def test_bridge_inside_the_later_child_silences_the_pair(
        self, tmp_path: Path
    ) -> None:
        files = {
            "main.tex": (
                PREAMBLE + "\\input{sections/abstract}\n\\input{sections/results}\n" + END
            ),
            "sections/abstract.tex": ABSTRACT_PAIR,
            "sections/results.tex": RESULTS_PAIR.replace(
                "The headline errors",
                "Earlier 2.68 became 2.70 after the rerun. The headline errors",
            ),
        }
        assert check_numeric_consistency(_thread(tmp_path, files)).findings == []

    def test_nested_include_is_compared(self, tmp_path: Path) -> None:
        files = {
            "main.tex": (
                PREAMBLE + "\\input{sections/intro}\n\\input{sections/discussion}\n" + END
            ),
            "sections/intro.tex": INTRO,
            "sections/discussion.tex": (
                "\\section{Discussion}\n\n\\input{sections/discussion-body}\n"
            ),
            "sections/discussion-body.tex": (
                "Opening line.\n"
                "Mean turbulence intensity reached 3.1 \\% downstream.\n"
            ),
        }
        result = check_numeric_consistency(_thread(tmp_path, files))
        assert [(f.code, f.path, f.line) for f in result.findings] == [
            (QUOTED_VARIANT, "sections/discussion-body.tex", 2)
        ]

    def test_commented_out_include_is_not_compared(self, tmp_path: Path) -> None:
        files = {
            "main.tex": (
                PREAMBLE + "\\input{sections/intro}\n% \\input{sections/discussion}\n" + END
            ),
            "sections/intro.tex": INTRO,
            "sections/discussion.tex": DISCUSSION,
        }
        result = check_numeric_consistency(_thread(tmp_path, files))
        assert result.findings == []
        assert result.numbers_extracted == 1
        assert result.to_json()["files"] == ["main.tex", "sections/intro.tex"]

    def test_include_path_digits_are_not_numbers(self, tmp_path: Path) -> None:
        files = {
            "main.tex": PREAMBLE + "\\input{sections/03-results}\n" + END,
            "sections/03-results.tex": "\\section{Results}\n\nNo figures here.\n",
        }
        assert check_numeric_consistency(_thread(tmp_path, files)).numbers_extracted == 0

    def test_directive_in_the_child_downgrades_its_finding(self, tmp_path: Path) -> None:
        files = dict(
            SPLIT,
            **{
                "sections/discussion.tex": DISCUSSION.replace(
                    "Mean turbulence", DISABLE_NUMERIC + "Mean turbulence"
                )
            },
        )
        version_dir = _thread(tmp_path, files)
        result = check_numeric_consistency(version_dir)
        assert [(f.path, f.line, f.severity) for f in result.findings] == [
            ("sections/discussion.tex", 4, SEVERITY_INFO)
        ]
        assert result.passed()
        assert numeric_consistency.main([str(version_dir)]) == 0

    def test_directive_does_not_reach_into_another_file(self, tmp_path: Path) -> None:
        # The directive is directly above the \input, so in reading order
        # it sits directly above the child's first line. It covers the
        # master's own next line, not the child's.
        files = {
            "main.tex": (
                PREAMBLE
                + "\\input{sections/intro}\n\n"
                + "\\section{Discussion}\n\n"
                + DISABLE_NUMERIC
                + "\\input{sections/discussion-body}\n"
                + END
            ),
            "sections/intro.tex": INTRO,
            "sections/discussion-body.tex": (
                "Mean turbulence intensity reached 3.1 \\% downstream.\n"
            ),
        }
        result = check_numeric_consistency(_thread(tmp_path, files))
        assert [(f.path, f.line, f.severity) for f in result.findings] == [
            ("sections/discussion-body.tex", 1, SEVERITY_WARNING)
        ]

    def test_single_file_tex_output_is_unchanged(self, tmp_path: Path) -> None:
        version_dir = _thread(tmp_path, INLINE)
        result = check_numeric_consistency(version_dir)
        assert result.to_json() == {
            "check": "numeric_consistency",
            "version_dir": "turb.1",
            "body_path": "main.tex",
            "numbers_extracted": 2,
            "claims_checked": 0,
            "findings": [
                {
                    "code": "quoted_variant",
                    "severity": "warning",
                    "line": 9,
                    "claim": "3.1",
                    "claimed": 3.1,
                    "computed": 3.14,
                    "message": (
                        "'3.1' % (line 9) quotes the same quantity as '3.14' % "
                        "(line 5, a different section) at a different rounding "
                        "or range; shared context: downstream, intensity, mean, "
                        "reached, turbulence."
                    ),
                    "suppressed": False,
                }
            ],
            "pass": False,
        }
        numeric_consistency.write_review_dir(version_dir, result)
        assert [f.evidence_span for f in _review(version_dir, "numeric").findings] == [
            "main.tex:L9"
        ]

    def test_markdown_body_does_not_follow_includes(self, tmp_path: Path) -> None:
        files = {
            "turb.md": (
                "# Intro\n\nMean turbulence intensity reached 3.14 % downstream.\n\n"
                "\\input{sections/discussion}\n"
            ),
            "sections/discussion.tex": DISCUSSION,
        }
        result = check_numeric_consistency(_thread(tmp_path, files))
        assert result.body_path == "turb.md"
        assert result.findings == []
        assert result.numbers_extracted == 1
        assert "files" not in result.to_json()
