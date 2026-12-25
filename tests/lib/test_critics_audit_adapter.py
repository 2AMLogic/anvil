"""Tests for the audit-sibling branch of the ip-uspto legacy adapter (#1677).

The audit commands (``memoir-audit``, ``spec-audit``, ``primer-audit``)
write prose plus ``_meta.json`` and record their result as an
``audit_clean`` field; none of them scores a rubric dimension. Their
siblings carry the ip-uspto legacy triple (``_summary.md`` +
``findings.md`` + ``_meta.json``), so ``load_review`` routed them to the
ip-uspto adapter, which found no scorecard, emitted an empty ``scores``
list and failed validation — every example audit in the repo was
unparsable, and an audit's result never reached the aggregate.

Covers:

- Every example sibling under ``anvil/skills/*/examples/`` that records
  ``audit_clean`` loads as an unscored review with no critical flag.
- ``audit_clean: false`` loads with one blocking critical flag that
  points at the sibling's ``verdict.md``, and the aggregate over that
  audit and its review has the review's dimension rows and no others.
- The three prose spellings of the ``verdict.md`` line, and the
  ``_summary.md``-block-before-``verdict.md`` read order.
- A scorecard, when present, still wins over ``audit_clean``; a sibling
  with neither is still rejected exactly as before.
- ``python -m anvil.lib.critics`` no longer reports the audit sibling as
  unparsable.
- A scoring review's cutoff gates the composite whichever sibling loads
  first and whether the audit's stamp is lower or higher (#1726), with
  the aggregate CLI's result pinned for the shipped spec, primer and
  memoir examples.
"""

from __future__ import annotations

import json
import shutil
import sys
import textwrap
from pathlib import Path

import pytest
from pydantic import ValidationError

from anvil.lib.convergence import blocking_critical_flags
from anvil.lib.critics import aggregate, compute_verdict, load_review, main
from anvil.lib.review_schema import Review, Verdict

REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLES_ROOT = REPO_ROOT / "anvil" / "skills"

SPEC_EXAMPLE_DIR = (
    EXAMPLES_ROOT / "spec" / "examples" / "botho-bridge-spec" / "botho-bridge-spec"
)
MEMOIR_EXAMPLE_DIR = (
    EXAMPLES_ROOT / "memoir" / "examples" / "grani-memoir-mini" / "00-introduction"
)
PRIMER_EXAMPLE_DIR = (
    EXAMPLES_ROOT / "primer" / "examples" / "botho" / "botho-from-the-basics"
)

# The four example audit siblings that record ``audit_clean`` today. The
# parametrized test collects dynamically so a new example is covered the
# moment it lands; this set only guards against the collection going
# vacuous.
KNOWN_AUDIT_SIBLINGS = {
    "00-introduction.1.audit",
    "00-introduction.1.corpus-audit",
    "botho-bridge-spec.2.audit",
    "botho-from-the-basics.3.audit",
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _records_audit_clean(critic_dir: Path) -> bool:
    for name in ("_summary.md", "verdict.md"):
        path = critic_dir / name
        if path.exists() and "audit_clean" in path.read_text(encoding="utf-8"):
            return True
    return False


def _example_audit_siblings() -> list[Path]:
    found: list[Path] = []
    for pattern in ("*/examples/**/*.audit", "*/examples/**/*.corpus-audit"):
        for critic_dir in sorted(EXAMPLES_ROOT.glob(pattern)):
            if _records_audit_clean(critic_dir):
                found.append(critic_dir)
    return found


def _write_audit_dir(
    critic_dir: Path,
    *,
    summary_blocks: list[dict] | None = None,
    verdict: str | None = None,
    findings: str = "# Findings\n",
    meta: dict | None = None,
) -> Path:
    critic_dir.mkdir(parents=True, exist_ok=True)
    parts = ["# Audit summary\n"]
    for block in summary_blocks or []:
        parts.append("```json\n" + json.dumps(block, indent=2) + "\n```\n")
    (critic_dir / "_summary.md").write_text("\n".join(parts), encoding="utf-8")
    if verdict is not None:
        (critic_dir / "verdict.md").write_text(verdict, encoding="utf-8")
    (critic_dir / "findings.md").write_text(findings, encoding="utf-8")
    (critic_dir / "_meta.json").write_text(
        json.dumps(
            meta
            if meta is not None
            else {
                "critic": "audit",
                "role": "spec-audit.md",
                "model": "claude-opus-4-8",
                "schema_version": 1,
                "scorecard_kind": "human-verdict",
                "rubric_id": "anvil-spec-v1",
                "rubric_total": 44,
                "advance_threshold": 39,
            }
        ),
        encoding="utf-8",
    )
    return critic_dir


def _load_quietly(critic_dir: Path) -> Review:
    with pytest.warns(DeprecationWarning):
        return load_review(critic_dir)


# ---------------------------------------------------------------------------
# Every example audit sibling that records audit_clean
# ---------------------------------------------------------------------------


def test_example_collection_covers_the_known_audit_siblings():
    names = {d.name for d in _example_audit_siblings()}
    assert KNOWN_AUDIT_SIBLINGS <= names, names


@pytest.mark.parametrize(
    "critic_dir", _example_audit_siblings(), ids=lambda d: d.name
)
def test_example_audit_sibling_loads_unscored_and_clean(critic_dir):
    review = _load_quietly(critic_dir)

    assert review.unscored is True
    assert review.scores == []
    assert review.critical_flags == []
    assert review.critic_id == json.loads(
        (critic_dir / "_meta.json").read_text(encoding="utf-8")
    )["critic"]
    assert review.version_dir == critic_dir.name.rsplit(".", 1)[0]


def test_spec_example_audit_echoes_its_threshold_and_invents_no_score():
    critic_dir = SPEC_EXAMPLE_DIR / "botho-bridge-spec.2.audit"
    review = _load_quietly(critic_dir)

    assert review.scores == []
    assert review.total is None
    assert review.verdict is None
    assert review.threshold == 39


def test_primer_example_audit_carries_its_findings():
    critic_dir = (
        EXAMPLES_ROOT
        / "primer"
        / "examples"
        / "botho"
        / "botho-from-the-basics"
        / "botho-from-the-basics.3.audit"
    )
    review = _load_quietly(critic_dir)

    assert review.findings, "findings.md rows should still be parsed as today"
    assert review.threshold == 35


def _restamp(critic_dir: Path, advance_threshold: int | None) -> None:
    """Rewrite a copied sibling's ``advance_threshold``; ``None`` removes it."""
    meta_path = critic_dir / "_meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    del meta["advance_threshold"]
    if advance_threshold is not None:
        meta["advance_threshold"] = advance_threshold
    meta_path.write_text(json.dumps(meta), encoding="utf-8")


# The memoir review states no cutoff in its verdict. Its own stamp is its
# gate; with the stamp removed too, the point pool is (issue #1726).
@pytest.mark.parametrize(
    "review_stamped, cutoff, review_verdict",
    [(True, 39, Verdict.ADVANCE), (False, 44, Verdict.REVISE)],
    ids=["review-stamped", "review-unstamped"],
)
@pytest.mark.parametrize(
    "clean, expected",
    [(True, Verdict.REVISE), (False, Verdict.BLOCK)],
    ids=["clean", "flagged"],
)
def test_audit_without_threshold_awaits_a_scoring_review(
    tmp_path, capsys, clean, expected, review_stamped, cutoff, review_verdict
):
    version_dir = tmp_path / "00-introduction.1"
    version_dir.mkdir()
    audit_dir = shutil.copytree(
        MEMOIR_EXAMPLE_DIR / "00-introduction.1.audit",
        tmp_path / "00-introduction.1.audit",
    )
    _restamp(audit_dir, None)
    if not clean:
        for filename, field in (
            ("_summary.md", '"audit_clean":'),
            ("verdict.md", "audit_clean:"),
        ):
            path = audit_dir / filename
            text = path.read_text(encoding="utf-8")
            assert f"{field} true" in text
            path.write_text(
                text.replace(f"{field} true", f"{field} false"), encoding="utf-8"
            )

    audit = _load_quietly(audit_dir)
    assert audit.unscored
    assert audit.threshold is None
    agg = aggregate([audit])
    assert agg.scores == []
    assert agg.verdict is expected
    assert compute_verdict(agg, threshold=0) is expected
    assert (
        compute_verdict(agg, history=[0], iteration=1, max_iterations=4)
        is expected
    )
    with pytest.warns(DeprecationWarning):
        assert main([str(version_dir)]) == 0
    captured = capsys.readouterr()
    assert "skipping unparsable critic dir" not in captured.err
    assert "critics found: audit" in captured.out
    assert f"verdict (aggregate()): {expected.value}" in captured.out
    assert "partial: no critic provided a scorecard" in captured.out

    review_dir = shutil.copytree(
        MEMOIR_EXAMPLE_DIR / "00-introduction.1.review",
        tmp_path / "00-introduction.1.review",
    )
    if not review_stamped:
        _restamp(review_dir, None)
    review = _load_quietly(review_dir)
    scored = aggregate([review])
    with_audit = aggregate([audit, review])
    assert with_audit.scores == scored.scores
    assert with_audit.total == scored.total == 41
    assert with_audit.threshold == scored.threshold == cutoff
    assert scored.verdict is review_verdict
    expected_with_review = scored.verdict if clean else Verdict.BLOCK
    assert with_audit.verdict is expected_with_review
    with pytest.warns(DeprecationWarning):
        assert main([str(version_dir)]) == 0
    captured = capsys.readouterr()
    assert "critics found: audit, review" in captured.out
    assert f"advance threshold: {cutoff}" in captured.out
    assert f"verdict (aggregate()): {expected_with_review.value}" in captured.out


# ---------------------------------------------------------------------------
# Which sibling's threshold gates the composite (issue #1726)
# ---------------------------------------------------------------------------


def _score_spec_review_first_dimension(tmp_path: Path, score: int) -> None:
    scoring_path = tmp_path / "botho-bridge-spec.2.review" / "scoring.md"
    scoring = scoring_path.read_text(encoding="utf-8")
    row = "| 1 | Normative correctness | 7 | 7 |"
    assert row in scoring, "example no longer scores dimension 1 at 7/7"
    scoring_path.write_text(
        scoring.replace(row, f"| 1 | Normative correctness | 7 | {score} |"),
        encoding="utf-8",
    )


@pytest.mark.parametrize(
    "first_dimension, audit_stamp, verdict",
    [(1, 35, Verdict.REVISE), (3, 42, Verdict.ADVANCE)],
    ids=["audit-stamp-lower", "audit-stamp-higher"],
)
def test_scoring_review_cutoff_gates_the_composite_in_either_order(
    tmp_path, capsys, first_dimension, audit_stamp, verdict
):
    version_dir = _copy_spec_example(tmp_path, audit_clean=True)
    _score_spec_review_first_dimension(tmp_path, first_dimension)
    _restamp(tmp_path / "botho-bridge-spec.2.audit", audit_stamp)

    audit = _load_quietly(tmp_path / "botho-bridge-spec.2.audit")
    review = _load_quietly(tmp_path / "botho-bridge-spec.2.review")
    total = 37 + first_dimension

    assert audit.threshold == audit_stamp
    assert review.threshold == 39
    for reviews in ([review], [audit, review], [review, audit]):
        agg = aggregate(reviews)
        assert (agg.total, agg.threshold, agg.verdict) == (total, 39, verdict)

    with pytest.warns(DeprecationWarning):
        assert main([str(version_dir)]) == 0
    captured = capsys.readouterr()
    assert "critics found: audit, review" in captured.out
    assert f"the rubric.md rule): {total} / 44" in captured.out
    assert "advance threshold: 39" in captured.out
    assert f"verdict (aggregate()): {verdict.value}" in captured.out


@pytest.mark.parametrize(
    "clean, expected",
    [(True, Verdict.REVISE), (False, Verdict.BLOCK)],
    ids=["clean", "flagged"],
)
def test_stamped_audit_alone_does_not_advance(tmp_path, clean, expected):
    _copy_spec_example(tmp_path, audit_clean=clean)

    agg = aggregate([_load_quietly(tmp_path / "botho-bridge-spec.2.audit")])

    assert agg.scores == []
    assert agg.threshold == 39
    assert agg.verdict is expected


@pytest.mark.parametrize(
    "thread_dir, version, score, cutoff",
    [
        (SPEC_EXAMPLE_DIR, "botho-bridge-spec.2", "44 / 44", 39),
        (PRIMER_EXAMPLE_DIR, "botho-from-the-basics.3", "44 / 44", 35),
        (MEMOIR_EXAMPLE_DIR, "00-introduction.1", "41 / 41", 39),
    ],
    ids=["spec", "primer", "memoir"],
)
def test_shipped_example_gate_is_the_same_with_and_without_its_audits(
    capsys, thread_dir, version, score, cutoff
):
    with pytest.warns(DeprecationWarning):
        assert main([str(thread_dir / version)]) == 0
    captured = capsys.readouterr()
    assert f"the rubric.md rule): {score}" in captured.out
    assert f"advance threshold: {cutoff}" in captured.out
    assert "verdict (aggregate()): ADVANCE" in captured.out

    alone = aggregate([_load_quietly(thread_dir / f"{version}.review")])
    assert (alone.threshold, alone.verdict) == (cutoff, Verdict.ADVANCE)


# ---------------------------------------------------------------------------
# audit_clean: false
# ---------------------------------------------------------------------------


def _copy_spec_example(tmp_path: Path, *, audit_clean: bool) -> Path:
    version_dir = tmp_path / "botho-bridge-spec.2"
    version_dir.mkdir()
    audit_dir = shutil.copytree(
        SPEC_EXAMPLE_DIR / "botho-bridge-spec.2.audit",
        tmp_path / "botho-bridge-spec.2.audit",
    )
    shutil.copytree(
        SPEC_EXAMPLE_DIR / "botho-bridge-spec.2.review",
        tmp_path / "botho-bridge-spec.2.review",
    )

    token_true = json.dumps(True)
    token_false = json.dumps(False)
    summary_path = audit_dir / "_summary.md"
    summary = summary_path.read_text(encoding="utf-8")
    head, sep, tail = summary.partition('"audit_clean": true')
    assert sep, "example no longer records audit_clean in its _summary.md block"
    summary_path.write_text(
        head
        + '"audit_clean": '
        + (token_true if audit_clean else token_false)
        + tail,
        encoding="utf-8",
    )

    verdict_path = audit_dir / "verdict.md"
    verdict = verdict_path.read_text(encoding="utf-8")
    head, sep, tail = verdict.partition("**audit_clean: TRUE**")
    assert sep, "example no longer records audit_clean in its verdict.md"
    verdict_path.write_text(
        head
        + ("**audit_clean: TRUE**" if audit_clean else "**audit_clean: FALSE**")
        + tail,
        encoding="utf-8",
    )
    return version_dir


def test_pristine_copy_of_spec_audit_is_clean(tmp_path):
    _copy_spec_example(tmp_path, audit_clean=True)

    audit = _load_quietly(tmp_path / "botho-bridge-spec.2.audit")
    review = _load_quietly(tmp_path / "botho-bridge-spec.2.review")
    agg = aggregate([audit, review])

    assert audit.unscored is True
    assert audit.critical_flags == []
    assert [cf.type for cf in blocking_critical_flags(agg.critical_flags)] == [
        cf.type for cf in blocking_critical_flags(review.critical_flags)
    ]


def test_audit_clean_false_loads_with_a_blocking_critical_flag(tmp_path):
    _copy_spec_example(tmp_path, audit_clean=False)

    audit = _load_quietly(tmp_path / "botho-bridge-spec.2.audit")
    review = _load_quietly(tmp_path / "botho-bridge-spec.2.review")
    agg = aggregate([audit, review])

    assert audit.unscored is True
    assert audit.scores == []
    assert len(audit.critical_flags) == 1
    flag = audit.critical_flags[0]
    assert flag.type == "audit_not_clean"
    assert flag.evidence_span == "botho-bridge-spec.2.audit/verdict.md"
    assert "botho-bridge-spec.2.audit/verdict.md" in flag.justification

    assert agg.verdict == Verdict.BLOCK
    assert flag.type in {cf.type for cf in blocking_critical_flags(agg.critical_flags)}
    assert [s.dimension for s in agg.scores] == [
        s.dimension for s in review.scores
    ]
    assert len(agg.scores) == 9
    assert agg.total == aggregate([review]).total
    assert agg.critic_ids == ["audit", "review"]


_EVIDENCE_TABLE = """\
| # | Source | Claims checked | Verified | Finding |
|---|---|---|---|---|
| 1 | Letters | 5 | 4 | One attribution unresolved |
"""
_SCORE_TABLE = """\
| # | Dimension | Weight | Score | Justification |
|---|---|---|---|---|
| 1 | Attribution | 7 | 6 | One citation is missing |
"""


def test_audit_evidence_table_preserves_block_at_full_review_score(tmp_path):
    audit_dir = shutil.copytree(
        MEMOIR_EXAMPLE_DIR / "00-introduction.1.audit", tmp_path / "00-introduction.1.audit"
    )
    summary = audit_dir / "_summary.md"
    summary.write_text(
        summary.read_text().replace('"audit_clean": true', '"audit_clean": false')
        + "\n" + _EVIDENCE_TABLE
    )
    (audit_dir / "verdict.md").write_text("**audit_clean: false.**\n")

    audit = _load_quietly(audit_dir)
    review = _load_quietly(MEMOIR_EXAMPLE_DIR / "00-introduction.1.review")
    agg = aggregate([audit, review])

    assert audit.unscored and audit.scores == []
    assert [flag.type for flag in audit.critical_flags] == ["audit_not_clean"]
    assert agg.verdict == Verdict.BLOCK
    assert agg.scores == aggregate([review]).scores
    assert (agg.total, sum(row.max for row in agg.scores)) == (41, 41)


def test_summary_scores_only_the_rubric_table(tmp_path):
    critic_dir = _write_audit_dir(
        tmp_path / "thread.1.audit", summary_blocks=[{"audit_clean": False}]
    )
    with (critic_dir / "_summary.md").open("a") as summary:
        summary.write("\n" + _EVIDENCE_TABLE + _SCORE_TABLE + _EVIDENCE_TABLE)

    review = _load_quietly(critic_dir)

    assert not review.unscored
    assert [(s.dimension, s.score, s.max) for s in review.scores] == [("Attribution", 6, 7)]
    assert review.critical_flags == []


def test_fenced_scorecard_example_does_not_override_audit(tmp_path):
    critic_dir = _write_audit_dir(
        tmp_path / "thread.1.audit", summary_blocks=[{"audit_clean": False}]
    )
    with (critic_dir / "_summary.md").open("a") as summary:
        summary.write(f"\n```markdown\n{_SCORE_TABLE}```\n")

    audit = _load_quietly(critic_dir)

    assert audit.unscored
    assert [flag.type for flag in audit.critical_flags] == ["audit_not_clean"]


@pytest.mark.parametrize("outer", ["~~~~", "````"])
def test_cli_literal_json_example_preserves_failed_corpus_audit(tmp_path, capsys, outer):
    chapter = shutil.copytree(MEMOIR_EXAMPLE_DIR, tmp_path / "chapter", symlinks=True)
    audit_dir = chapter / "00-introduction.1.corpus-audit"
    (audit_dir / "verdict.md").write_text("**audit_clean: false.**\n")
    with (audit_dir / "_summary.md").open("a") as summary:
        summary.write(f'\n{outer}markdown\n```json\n{{"audit_clean": true}}\n```\n{outer}\n')

    assert main([str(chapter / "00-introduction.1")]) == 0
    captured = capsys.readouterr()
    assert "skipping unparsable critic dir" not in captured.err
    assert "verdict (aggregate()): BLOCK" in captured.out
    assert "41 / 41" in captured.out
    audit = _load_quietly(audit_dir)
    assert [flag.type for flag in audit.critical_flags] == ["audit_not_clean"]


@pytest.mark.parametrize(
    ("declaration", "expected_verdict"),
    [
        pytest.param(
            "1.  Corpus audit\n\n    **audit_clean: false.**",
            Verdict.BLOCK, id="list-paragraph",
        ),
        pytest.param(
            "1.  ## Previous audit\n\n    **audit_clean: true.**\n\n**audit_clean: false.**",
            Verdict.BLOCK, id="after-list-history",
        ),
        pytest.param(
            "**audit_clean: true.**\n\n> The previous audit reported\n**audit_clean: false.**",
            Verdict.ADVANCE, id="lazy-blockquote",
        ),
        pytest.param(
            "**audit_clean: true.**\n\n<!-- Previous audit\n**audit_clean: false.**\n-->",
            Verdict.ADVANCE, id="html-comment",
        ),
        pytest.param(
            "**audit_clean: true.**\n\nPrevious audit <!--\n**audit_clean: false.**\n-->",
            Verdict.ADVANCE, id="inline-html-comment",
        ),
        pytest.param(
            "**audit_clean:\nfalse.**",
            Verdict.BLOCK, id="soft-wrapped-field",
        ),
        pytest.param(
            "**audit_clean: false.**\n**Critical flags: 1.**",
            Verdict.BLOCK, id="adjacent-fields",
        ),
        pytest.param(
            "**audit_clean: false.**\n\n**Critical flags: 1.**",
            Verdict.BLOCK, id="separate-fields",
        ),
        pytest.param(
            "Critical flags: 1.\n**audit_clean:\nfalse.**",
            Verdict.BLOCK, id="adjacent-soft-wrapped-field",
        ),
        pytest.param(
            "**audit_clean: true.**\n\nThe previous audit recorded\n`audit_clean: false`.",
            Verdict.ADVANCE, id="soft-wrapped-prose",
        ),
        pytest.param(
            "**audit_clean: true.**\nPrevious audit:\n`audit_clean: false`.",
            Verdict.ADVANCE, id="soft-wrapped-labeled-prose",
        ),
        pytest.param(
            "Corpus audit results:  \n**audit_clean: false.**",
            Verdict.BLOCK, id="hard-break-before-field",
        ),
    ],
)
def test_cli_corpus_verdict_uses_markdown_context(tmp_path, capsys, declaration, expected_verdict):
    chapter = shutil.copytree(MEMOIR_EXAMPLE_DIR, tmp_path / "chapter", symlinks=True)
    audit_dir = chapter / "00-introduction.1.corpus-audit"
    verdict = audit_dir / "verdict.md"
    original = verdict.read_text()
    assert "**audit_clean: true.**" in original
    verdict.write_text(original.replace("**audit_clean: true.**", declaration))

    assert main([str(chapter / "00-introduction.1")]) == 0
    captured = capsys.readouterr()
    assert "skipping unparsable critic dir" not in captured.err
    assert f"verdict (aggregate()): {expected_verdict.name}" in captured.out
    assert "41 / 41" in captured.out
    flags = _load_quietly(audit_dir).critical_flags
    assert [flag.type for flag in flags] == (
        ["audit_not_clean"] if expected_verdict == Verdict.BLOCK else []
    )


def test_cli_list_nested_provisional_scorecard(tmp_path, capsys):
    example = EXAMPLES_ROOT / "ip-uspto-provisional" / "examples" / "acme-widget-prov"
    version_dir = tmp_path / "acme-widget-prov.1"
    version_dir.mkdir()
    critic = shutil.copytree(
        example / "acme-widget-prov.1.s112", tmp_path / "acme-widget-prov.1.s112"
    )
    original_scores = _load_quietly(critic).scores
    summary = critic / "_summary.md"
    before, table_start, rest = summary.read_text().partition("| # |")
    assert table_start
    table, after = rest.split("\n\n", 1)
    nested = textwrap.indent(table_start + table, "    ")
    summary.write_text(f"{before}1.  Rubric scores\n\n{nested}\n\n{after}")

    assert main([str(version_dir)]) == 0
    captured = capsys.readouterr()
    assert "critics found: s112" in captured.out
    assert "22 / 45" in captured.out
    assert "skipping unparsable critic dir" not in captured.err
    assert len(original_scores) == 9
    assert _load_quietly(critic).scores == original_scores


def test_missing_markdown_parser_reports_recovery_and_stops_aggregation(monkeypatch, capsys):
    monkeypatch.setitem(sys.modules, "markdown_it", None)
    example = EXAMPLES_ROOT / "ip-uspto-provisional" / "examples" / "acme-widget-prov"
    scored = example / "acme-widget-prov.1.s112"
    with pytest.raises(ModuleNotFoundError, match=r"uv sync --project \.anvil"):
        _load_quietly(scored)

    assert main([str(SPEC_EXAMPLE_DIR / "botho-bridge-spec.2")]) == 2
    captured = capsys.readouterr()
    assert "markdown-it-py" in captured.err
    assert "uv sync --project .anvil" in captured.err
    assert not captured.out


def test_cli_no_longer_skips_the_example_audit_sibling(capsys):
    rc = main([str(SPEC_EXAMPLE_DIR / "botho-bridge-spec.2")])
    captured = capsys.readouterr()

    assert rc == 0
    assert "skipping unparsable critic dir" not in captured.err
    assert "critics found: audit, review" in captured.out


@pytest.mark.parametrize(
    "headings",
    [
        ("## Previous audit", "## Current verdict"),
        ("## Previous audit", "Current verdict\n---------------"),
        ("Previous audit\n==============", "Current verdict\n==============="),
        ("Previous audit\n--------------", "## Current verdict"),
        ("## Previous audit", "Current\nverdict\n---------------"),
    ],
    ids=["atx", "setext-level-two", "setext-level-one", "mixed", "wrapped-setext"],
)
@pytest.mark.parametrize("clean", [False, True], ids=["flagged", "clean"])
def test_cli_current_verdict_after_history(tmp_path, capsys, headings, clean):
    chapter = tmp_path / MEMOIR_EXAMPLE_DIR.name
    shutil.copytree(MEMOIR_EXAMPLE_DIR, chapter, symlinks=True)
    audit_dir = chapter / "00-introduction.1.corpus-audit"
    previous, current = headings
    (audit_dir / "verdict.md").write_text(
        f"{previous}\n\n**audit_clean: {json.dumps(not clean)}.**\n\n"
        f"{current}\n\n**audit_clean: {json.dumps(clean)}.**\n",
        encoding="utf-8",
    )

    assert main([str(chapter / "00-introduction.1")]) == 0
    captured = capsys.readouterr()
    assert "skipping unparsable critic dir" not in captured.err
    assert "critics found: audit, corpus-audit, review" in captured.out
    assert "41 / 41" in captured.out
    assert f"verdict (aggregate()): {'ADVANCE' if clean else 'BLOCK'}" in captured.out


# ---------------------------------------------------------------------------
# Prose spellings and read order
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "verdict",
    [
        "# Verdict\n\n**audit_clean: true.**\n",
        "# Verdict\n\n**audit_clean: TRUE**\n",
        "# Verdict\n\n`audit_clean: true`\n",
        "- *audit_clean*: `true`\n",
    ],
)
def test_verdict_line_spellings_read_clean(tmp_path, verdict):
    critic_dir = _write_audit_dir(
        tmp_path / "thread.1.audit",
        summary_blocks=[{"total_claims": 5, "verified": 5}],
        verdict=verdict,
    )

    review = _load_quietly(critic_dir)

    assert review.unscored is True
    assert review.critical_flags == []


@pytest.mark.parametrize(
    "verdict",
    [
        "# Verdict\n\n**audit_clean: false.**\n",
        "# Verdict\n\n**audit_clean: FALSE**\n",
        "# Verdict\n\n`audit_clean: false`\n",
    ],
)
def test_verdict_line_spellings_read_flagged(tmp_path, verdict):
    critic_dir = _write_audit_dir(
        tmp_path / "thread.1.audit",
        summary_blocks=[{"total_claims": 5, "verified": 3}],
        verdict=verdict,
    )

    review = _load_quietly(critic_dir)

    assert review.unscored is True
    assert [cf.type for cf in review.critical_flags] == ["audit_not_clean"]


@pytest.mark.parametrize(
    "verdict",
    [
        # A mid-sentence mention of an earlier result is not a declaration.
        "The previous audit recorded `audit_clean: true`.\n\n"
        "**audit_clean: false.**\n",
        # A soft wrap inside a sentence does not start a declaration.
        "The previous audit recorded\n`audit_clean: true`.\n\n"
        "**audit_clean: false.**\n",
    ],
)
def test_earlier_mention_does_not_override_the_verdict_line(tmp_path, verdict):
    critic_dir = _write_audit_dir(
        tmp_path / "thread.1.audit",
        summary_blocks=[{"total_claims": 5, "verified": 3}],
        verdict=verdict,
    )

    review = _load_quietly(critic_dir)

    assert [cf.type for cf in review.critical_flags] == ["audit_not_clean"]


@pytest.mark.parametrize(
    "excerpt",
    [
        "> **audit_clean: false.**\n",
        "```text\n> **audit_clean: false.**\n```\n",
        "```text\naudit_clean: false\n```\n",
        "~~~~\n~~~\naudit_clean: false\n~~~~\n",
        "- Before:\n\n    ```\n    audit_clean: false\n    ```\n",
        "    audit_clean: false\n",
    ],
)
def test_historical_excerpt_does_not_block_a_clean_verdict(tmp_path, excerpt):
    critic_dir = _write_audit_dir(
        tmp_path / "thread.1.audit",
        summary_blocks=[{"total_claims": 5, "verified": 5}],
        verdict="**audit_clean: true.**\n\n## Notes\n\n"
        "The previous round reported:\n\n" + excerpt,
    )

    review = _load_quietly(critic_dir)

    assert review.critical_flags == []


@pytest.mark.parametrize(
    "notes",
    [
        "The previous round reported\n`audit_clean: false` before the correction.\n",
        "Prior results:\n\n- ```text\n  audit_clean: false\n  ```\n",
    ],
    ids=["wrapped-prose", "list-fence"],
)
@pytest.mark.parametrize("heading", ["", "## Notes\n\n"], ids=["same-section", "notes"])
def test_historical_result_in_prose_or_list_fence_is_ignored(tmp_path, notes, heading):
    critic_dir = _write_audit_dir(
        tmp_path / "thread.1.corpus-audit",
        verdict=f"# Corpus-audit verdict\n\n**audit_clean: true.**\n\n{heading}{notes}",
    )

    assert _load_quietly(critic_dir).critical_flags == []


def test_later_sections_do_not_override_the_current_verdict(tmp_path):
    critic_dir = _write_audit_dir(
        tmp_path / "thread.1.corpus-audit",
        verdict="# Corpus-audit\n\n## Verdict\n\n**audit_clean: true.**\n\n"
        "## Notes\n\n**audit_clean: false.**\n",
    )

    assert _load_quietly(critic_dir).critical_flags == []


@pytest.mark.parametrize("previous", ["true", "false"])
@pytest.mark.parametrize(
    "headings",
    [
        "## Current verdict\nPending verification.\n\n## Previous audit",
        "# Previous audit\n\n## Current verdict",
        "## Notes\n\n### Audit history\n\n#### Verdict",
        "Previous audit\n==============\n\n## Current verdict",
        "Current verdict\n---------------\nPending verification.\n\n"
        "Previous audit\n--------------",
        "## Previous audit\n\n---",
        "## Previous audit\n\n> Current verdict\n---------------",
        "## Previous audit\n\n```markdown\nCurrent verdict\n---------------\n```",
    ],
    ids=[
        "pending-with-history", "historical-document", "history-inside-notes",
        "setext-historical-document", "setext-pending-with-history",
        "standalone-rule", "quoted-heading", "fenced-heading",
    ],
)
def test_history_alone_is_a_missing_audit_verdict(tmp_path, headings, previous):
    critic_dir = _write_audit_dir(
        tmp_path / "thread.1.audit",
        verdict=f"{headings}\n\n**audit_clean: {previous}.**\n",
    )

    with pytest.raises(ValidationError, match="scores must enumerate"):
        _load_quietly(critic_dir)


def test_notes_can_supply_a_verdict_outside_history(tmp_path):
    critic_dir = _write_audit_dir(
        tmp_path / "thread.1.audit",
        verdict="## Notes\n\n### Prior audit\n\n**audit_clean: true.**\n\n"
        "### Verification\n\n**audit_clean: false.**\n",
    )

    assert [cf.type for cf in _load_quietly(critic_dir).critical_flags] == [
        "audit_not_clean"
    ]


@pytest.mark.parametrize("heading", ["## Verdict", "### **Current verdict**"])
def test_explicit_verdict_heading_outranks_history_in_the_preamble(tmp_path, heading):
    critic_dir = _write_audit_dir(
        tmp_path / "thread.1.corpus-audit",
        verdict="The previous audit recorded\n`audit_clean: true`.\n\n"
        f"{heading}\n\n**audit_clean: false.**\n",
    )

    review = _load_quietly(critic_dir)

    assert [cf.type for cf in review.critical_flags] == ["audit_not_clean"]
    assert aggregate([review]).verdict == Verdict.BLOCK


@pytest.mark.parametrize(
    "layout",
    [
        "# Corpus-audit verdict\n\n**audit_clean: {current}.**\n\n"
        "## Previous audit\n\n### Verdict\n\n**audit_clean: {previous}.**\n",
        "# Verdict\n\nThe previous audit recorded\n`audit_clean: {previous}`.\n\n"
        "## Current verdict\n\n**audit_clean: {current}.**\n",
        "# Corpus-audit verdict\n\n## Previous audit\n\n### Current verdict\n\n"
        "**audit_clean: {previous}.**\n\n## Verdict\n\n**audit_clean: {current}.**\n",
        "# Corpus-audit verdict\n\n## Verdict\n\n**audit_clean: {current}.**\n\n"
        "### Notes\n\n#### Current verdict\n\n**audit_clean: {previous}.**\n",
        "# Corpus-audit verdict\n\n## Previous audit\n\n**audit_clean: {previous}.**\n\n"
        "## Current verdict\n\n### Fabrication-class flags\n\n**audit_clean: {current}.**\n",
        "# Corpus-audit verdict\n\n## Previous audit\n\n**audit_clean: {previous}.**\n\n"
        "## Verdict\n\n### Fabrication-class flags\n\n**audit_clean: {current}.**\n",
        "# Corpus-audit verdict\n\n## Current verdict\n\n### Notes\n\n"
        "#### Previous audit\n\n**audit_clean: {previous}.**\n\n"
        "### Findings\n\n#### Fabrication-class flags\n\n**audit_clean: {current}.**\n",
        "# Corpus-audit verdict\n\n## Verdict\n\n**audit_clean: {previous}.**\n\n"
        "## Current verdict\n\n### Fabrication-class flags\n\n**audit_clean: {current}.**\n",
        "# Corpus-audit verdict\n\n## Current verdict\n\n### Findings\n\nNo flags listed.\n\n"
        "## Background\n\n**audit_clean: {previous}.**\n\n"
        "## Verdict\n\n### Fabrication-class flags\n\n**audit_clean: {current}.**\n",
        "# Corpus-audit verdict\n\n## Previous audit\n\n**audit_clean: {previous}.**\n\n"
        "## Results\n\n### Current verdict\n\n**audit_clean: {current}.**\n",
        "# Corpus-audit verdict\n\n## Verdict\n\n**audit_clean: {previous}.**\n\n"
        "## Results\n\n### Findings\n\n#### Current verdict\n\n**audit_clean: {current}.**\n",
        "# Corpus-audit verdict\n\n## Results\n\n### Previous audit\n\n"
        "#### Current verdict\n\n**audit_clean: {previous}.**\n\n"
        "### Verdict\n\n**audit_clean: {current}.**\n",
    ],
    ids=[
        "nested-history", "title-preamble", "earlier-history", "nested-notes",
        "current-verdict-subsection", "verdict-subsection", "notes-before-findings",
        "inherited-current-over-verdict", "end-of-current-verdict",
        "current-under-results", "deep-current-over-verdict", "history-within-results",
    ],
)
@pytest.mark.parametrize("clean", [False, True], ids=["flagged", "clean"])
def test_current_audit_verdict_respects_heading_hierarchy(tmp_path, layout, clean):
    audit_dir = shutil.copytree(
        MEMOIR_EXAMPLE_DIR / "00-introduction.1.corpus-audit",
        tmp_path / "00-introduction.1.corpus-audit",
    )
    review_dir = shutil.copytree(
        MEMOIR_EXAMPLE_DIR / "00-introduction.1.review",
        tmp_path / "00-introduction.1.review",
    )
    (audit_dir / "verdict.md").write_text(
        layout.format(current=json.dumps(clean), previous=json.dumps(not clean)),
        encoding="utf-8",
    )

    audit = _load_quietly(audit_dir)
    review = _load_quietly(review_dir)
    agg = aggregate([audit, review])

    assert [cf.type for cf in audit.critical_flags] == (
        [] if clean else ["audit_not_clean"]
    )
    assert agg.verdict == (Verdict.ADVANCE if clean else Verdict.BLOCK)
    assert agg.scores == aggregate([review]).scores
    assert agg.total == aggregate([review]).total


@pytest.mark.parametrize(
    "before",
    [
        "```text\naudit_clean: true\n```\n\n",
        # A fence that never closes hides nothing.
        "```text\n\n",
    ],
)
def test_fences_do_not_hide_the_current_verdict(tmp_path, before):
    critic_dir = _write_audit_dir(
        tmp_path / "thread.1.audit",
        summary_blocks=[{"total_claims": 5, "verified": 3}],
        verdict=before + "**audit_clean: false.**\n",
    )

    review = _load_quietly(critic_dir)

    assert [cf.type for cf in review.critical_flags] == ["audit_not_clean"]


def test_summary_block_is_read_before_the_verdict_line(tmp_path):
    critic_dir = _write_audit_dir(
        tmp_path / "thread.1.audit",
        summary_blocks=[
            {"critic": "audit", "audit_clean": True, "factual_findings": 2},
            {"spec_ref": {"ran": True, "contradiction_flags": 0}},
        ],
        verdict="# Verdict\n\n**audit_clean: FALSE**\n",
    )

    review = _load_quietly(critic_dir)

    assert review.critical_flags == []


@pytest.mark.parametrize("first_block", [{"provenance_summary": {"total_claims": 5}}, {}])
def test_audit_clean_in_a_later_summary_block_is_found(tmp_path, first_block):
    critic_dir = _write_audit_dir(
        tmp_path / "thread.1.audit",
        summary_blocks=[
            first_block,
            {"critic": "corpus-audit", "audit_clean": False},
        ],
    )

    review = _load_quietly(critic_dir)

    assert [cf.type for cf in review.critical_flags] == ["audit_not_clean"]


def test_flag_points_at_summary_when_the_sibling_wrote_no_verdict(tmp_path):
    critic_dir = _write_audit_dir(
        tmp_path / "thread.1.audit",
        summary_blocks=[{"critic": "audit", "audit_clean": False}],
    )

    review = _load_quietly(critic_dir)

    assert review.critical_flags[0].evidence_span == "thread.1.audit/_summary.md"
    assert "thread.1.audit/_summary.md" in review.critical_flags[0].justification


def test_non_bool_audit_clean_in_summary_falls_through_to_verdict(tmp_path):
    critic_dir = _write_audit_dir(
        tmp_path / "thread.1.audit",
        summary_blocks=[{"audit_clean": "true"}],
        verdict="# Verdict\n\n**audit_clean: false**\n",
    )

    review = _load_quietly(critic_dir)

    assert [cf.type for cf in review.critical_flags] == ["audit_not_clean"]


# ---------------------------------------------------------------------------
# What must not change
# ---------------------------------------------------------------------------


def test_scorecard_still_wins_over_audit_clean(tmp_path):
    critic_dir = _write_audit_dir(
        tmp_path / "thread.1.review",
        summary_blocks=[
            {
                "dimensions": {
                    "1_normative_correctness": {"score": 7, "weight": 7},
                },
                "audit_clean": False,
            }
        ],
        meta={
            "critic": "review",
            "advance_threshold": 39,
        },
    )

    review = _load_quietly(critic_dir)

    assert review.unscored is False
    assert [s.dimension for s in review.scores] == ["1_normative_correctness"]
    assert review.critical_flags == []


def test_sibling_with_no_scorecard_and_no_audit_clean_is_still_rejected(tmp_path):
    critic_dir = _write_audit_dir(
        tmp_path / "thread.1.audit",
        summary_blocks=[{"dimensions": 9, "claims_checked": 3}],
        verdict="# Verdict\n\n**Critical flags: none.**\n",
    )

    with pytest.warns(DeprecationWarning), pytest.raises(ValidationError):
        load_review(critic_dir)


def test_findings_are_parsed_from_findings_md(tmp_path):
    critic_dir = _write_audit_dir(
        tmp_path / "thread.1.audit",
        summary_blocks=[{"critic": "audit", "audit_clean": True}],
        findings=(
            "# Findings\n\n"
            "1. major: M-1 scalar code_ref glob is a tooling limitation.\n"
            "2. minor: N-1 size tension behind the ~5 KB figure.\n"
            "No findings row here.\n"
        ),
    )

    review = _load_quietly(critic_dir)

    assert [f.severity for f in review.findings] == ["major", "minor"]
