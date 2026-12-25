"""Tests for ``anvil.lib.critics``.

Covers:

- Discovery of sibling critic dirs (canonical + legacy + mixed).
- Load precedence: canonical > legacy, with deprecation warnings.
- Canonical co-write (prose + ``_review.json`` written together by a
  schema-aware command) loading silently, vs genuinely-stale prose
  (content disagreement, or no ``scorecard_kind`` declaration) still
  warning — issue #1327.
- Loading errors when no recognizable payload exists, and the corrupt
  ``_review.json`` shapes (truncated JSON, valid-JSON non-object) that
  must reach validation instead of tripping the co-write staleness probe
  — issue #1335.
- Aggregation: mean-of-non-null, OR of critical, fix union dedup,
  evidence-span first-wins.
- Aggregation rejection: inconsistent max, mismatched version_dir, empty
  reviews list.
- ``compute_verdict`` boundary cases: at threshold, just below, just
  above, with critical flag (top-level and per-dim).
- Legacy adapter for the memo prose triple, including the stated advance
  threshold a ``verdict.md`` carries (issue #1630) and the review's own
  ``_meta.json`` stamp behind it (issue #1726).
- Legacy adapter for the ip-uspto hybrid.
- Threshold selection in ``aggregate``: scoring reviews before unscored
  ones, caller order within each (issue #1726).
"""

from __future__ import annotations

import json
import shutil
import warnings
from pathlib import Path

import pytest
from pydantic import ValidationError

from anvil.lib.critics import (
    CANONICAL_REVIEW_FILENAME,
    CriticDiscoveryError,
    aggregate,
    compute_verdict,
    discover_critics,
    load_review,
    parse_memo_scoring_table,
    parse_memo_verdict_decision,
    parse_memo_verdict_threshold,
    parse_memo_verdict_total,
)
from anvil.lib.review_schema import (
    CriticalFlag,
    Finding,
    Kind,
    Review,
    Score,
    Verdict,
)
from anvil.lib.sidecar import staged_sidecar


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_review(
    *,
    version_dir: str = "thread.1",
    critic_id: str = "review",
    scores: list[Score] | None = None,
    findings: list[Finding] | None = None,
    critical_flags: list[CriticalFlag] | None = None,
    threshold: int | None = None,
    kind: Kind = Kind.JUDGMENT,
) -> Review:
    if scores is None:
        scores = [Score(dimension="d", score=3, max=5)]
    return Review(
        version_dir=version_dir,
        critic_id=critic_id,
        scores=scores,
        findings=findings or [],
        critical_flags=critical_flags or [],
        threshold=threshold,
        kind=kind,
    )


def _write_canonical(critic_dir: Path, review: Review) -> None:
    critic_dir.mkdir(parents=True, exist_ok=True)
    (critic_dir / CANONICAL_REVIEW_FILENAME).write_text(
        review.model_dump_json(indent=2)
    )


# ---------------------------------------------------------------------------
# Discovery
# ---------------------------------------------------------------------------


def test_discover_finds_sibling_canonical(tmp_path):
    (tmp_path / "thread.1").mkdir()
    review_dir = tmp_path / "thread.1.review"
    _write_canonical(review_dir, _make_review())

    siblings = discover_critics(tmp_path / "thread.1")
    assert siblings == [review_dir]


def test_discover_finds_multiple_siblings_sorted(tmp_path):
    (tmp_path / "thread.1").mkdir()
    for tag in ["review", "narrative", "market"]:
        _write_canonical(tmp_path / f"thread.1.{tag}", _make_review())

    siblings = discover_critics(tmp_path / "thread.1")
    names = [s.name for s in siblings]
    assert names == sorted(names)
    assert names == ["thread.1.market", "thread.1.narrative", "thread.1.review"]


def test_discover_skips_dirs_without_review(tmp_path):
    (tmp_path / "thread.1").mkdir()
    (tmp_path / "thread.1.empty").mkdir()
    _write_canonical(tmp_path / "thread.1.review", _make_review())

    siblings = discover_critics(tmp_path / "thread.1")
    assert siblings == [tmp_path / "thread.1.review"]


def test_discover_skips_subversion_dirs(tmp_path):
    (tmp_path / "thread.1").mkdir()
    # thread.1.1 is a "sub-version" (looks like a sibling with tag "1");
    # by convention only single-segment tags count, and our naming scheme
    # uses thread.{N} for versions and thread.{N}.<tag> for siblings —
    # so thread.1.2 (a number) is fine as a tag, but a sub-version dir
    # with two trailing segments must be skipped.
    (tmp_path / "thread.1.2.review").mkdir()
    (tmp_path / "thread.1.2.review" / CANONICAL_REVIEW_FILENAME).write_text("{}")

    _write_canonical(tmp_path / "thread.1.review", _make_review())
    siblings = discover_critics(tmp_path / "thread.1")
    # Only thread.1.review counts; thread.1.2.review has two dots after
    # the base name and is skipped.
    assert siblings == [tmp_path / "thread.1.review"]


def test_discover_finds_legacy_memo_triple(tmp_path):
    (tmp_path / "thread.1").mkdir()
    review_dir = tmp_path / "thread.1.review"
    review_dir.mkdir()
    (review_dir / "verdict.md").write_text("Total: 30/40\nDecision: advance: false\n")
    (review_dir / "scoring.md").write_text("| # | Dimension | Weight | Score | Justification |\n")
    (review_dir / "comments.md").write_text("")

    siblings = discover_critics(tmp_path / "thread.1")
    assert siblings == [review_dir]


def test_discover_finds_legacy_ip_uspto_triple(tmp_path):
    (tmp_path / "thread.1").mkdir()
    review_dir = tmp_path / "thread.1.review"
    review_dir.mkdir()
    (review_dir / "_summary.md").write_text("```json\n{\"dimensions\": {}}\n```\n")
    (review_dir / "findings.md").write_text("")
    (review_dir / "_meta.json").write_text(
        json.dumps({"critic": "ip-uspto-review", "schema_version": "1"})
    )
    siblings = discover_critics(tmp_path / "thread.1")
    assert siblings == [review_dir]


def test_discover_empty_when_no_siblings(tmp_path):
    (tmp_path / "thread.1").mkdir()
    assert discover_critics(tmp_path / "thread.1") == []


def test_discover_empty_when_parent_missing(tmp_path):
    # version_dir's parent doesn't exist on disk
    fake = tmp_path / "missing" / "thread.1"
    assert discover_critics(fake) == []


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------


def test_load_canonical(tmp_path):
    review_dir = tmp_path / "thread.1.review"
    _write_canonical(review_dir, _make_review(critic_id="memo-review"))
    review = load_review(review_dir)
    assert review.critic_id == "memo-review"
    assert review.scores[0].dimension == "d"


def test_load_canonical_with_stale_legacy_files_warns(tmp_path):
    """Undeclared co-presence stays a warning (issue #1327).

    Prose alongside ``_review.json`` with NO ``_meta.json`` at all is the
    genuinely-legacy shape: nothing declares the prose as part of a
    canonical co-write, so it is still reported as stale.
    """
    review_dir = tmp_path / "thread.1.review"
    _write_canonical(review_dir, _make_review())
    (review_dir / "verdict.md").write_text("stale")
    (review_dir / "scoring.md").write_text("stale")
    (review_dir / "comments.md").write_text("stale")

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        review = load_review(review_dir)
    assert review.critic_id == "review"
    assert any(
        "stale" in str(w.message) for w in caught if w.category is DeprecationWarning
    )


# ---------------------------------------------------------------------------
# Loading — canonical co-write vs genuinely-stale prose (issue #1327)
# ---------------------------------------------------------------------------


PAPER_CO_WRITE_SCORING_MD = """# Scoring

| # | Dimension | Weight | Score | Justification |
|---|---|---|---|---|
| 1 | rigor_of_method | 6 | 5 | "the estimator is unbiased" — §3.1. |
| 2 | evidence_sufficiency | 6 | 5 | "n = 1,200 builds" — §4. |
| 3 | clarity_of_contribution | 5 | 4 | "history as a scheduling signal" — §1. |
| 4 | related_work_positioning | 5 | 4 | "unlike Chen et al." — §2. |
| 5 | reproducibility | 5 | 5 | "the harness is published" — §6. |
| 6 | figure_table_quality | 4 | 4 | "Figure 3" — §4.2. |
| 7 | prose_structural_quality | 4 | 3 | "the section opens twice" — §5. |
| 8 | citation_hygiene | 5 | 5 | no instance of an unsupported cite found. |
| 9 | rhetorical_economy | 4 | 3 | "it is important to note" — §5. |
"""


def _paper_co_write_scores() -> list[Score]:
    """The nine-dimension scorecard the prose table above declares."""
    rows = [
        ("rigor_of_method", 5, 6),
        ("evidence_sufficiency", 5, 6),
        ("clarity_of_contribution", 4, 5),
        ("related_work_positioning", 4, 5),
        ("reproducibility", 5, 5),
        ("figure_table_quality", 4, 4),
        ("prose_structural_quality", 3, 4),
        ("citation_hygiene", 5, 5),
        ("rhetorical_economy", 3, 4),
    ]
    return [Score(dimension=d, score=s, max=m) for d, s, m in rows]


PAPER_CO_WRITE_META = {
    "critic": "review",
    "role": "paper-review.md",
    "started": "2026-09-30T01:00:00Z",
    "finished": "2026-09-30T01:22:00Z",
    "model": "<model-id>",
    "schema_version": 1,
    "scorecard_kind": "human-verdict",
    "rubric_id": "anvil-pub-v2",
    "rubric_total": 44,
    "advance_threshold": 35,
}


def _write_paper_review_dir(
    tmp_path: Path,
    *,
    prose_total: int | str | None = 38,
    prose_advance: bool | None = True,
    canonical_total: int = 38,
    canonical_verdict: Verdict | None = Verdict.ADVANCE,
    meta: dict | None = None,
) -> Path:
    """Write a dir shaped exactly like ``paper-review``'s own output.

    The full required-files manifest from
    ``anvil/skills/paper/commands/paper-review.md`` step 3, committed
    through ``staged_sidecar`` so the fixture exercises the same atomic
    write path the real command uses.
    """
    final_dir = tmp_path / "thread.1.review"
    required = [
        "verdict.md",
        "scoring.md",
        "comments.md",
        "findings.md",
        CANONICAL_REVIEW_FILENAME,
        "_summary.md",
        "_meta.json",
        "_progress.json",
    ]
    review = Review(
        version_dir="thread.1",
        critic_id="paper-review",
        rubric="anvil-pub-v2",
        scores=_paper_co_write_scores(),
        total=canonical_total,
        threshold=35,
        verdict=canonical_verdict,
    )
    verdict_lines = ["# Verdict — thread.1 (paper-review)", ""]
    if prose_total is not None:
        verdict_lines.append(f"**Total**: {prose_total} / 44")
    if prose_advance is not None:
        decision = "true" if prose_advance else "false"
        verdict_lines.append(f"**Decision**: `advance: {decision}`")
    verdict_lines += ["", "## Critical flags", "", "None.", ""]

    with staged_sidecar(final_dir=final_dir, required_files=required) as staging:
        (staging / "verdict.md").write_text("\n".join(verdict_lines))
        (staging / "scoring.md").write_text(PAPER_CO_WRITE_SCORING_MD)
        (staging / "comments.md").write_text("# Comments\n\nNone.\n")
        (staging / "findings.md").write_text("# Findings\n\nNone.\n")
        (staging / CANONICAL_REVIEW_FILENAME).write_text(
            review.model_dump_json(indent=2)
        )
        (staging / "_summary.md").write_text(
            "# Review summary — thread.1\n\n## Rubric\n\n```json\n"
            '{ "id": "anvil-pub-v2", "total": 44, "advance_threshold": 35 }\n'
            "```\n"
        )
        if meta is not None:
            (staging / "_meta.json").write_text(json.dumps(meta, indent=2))
        else:
            # The manifest still requires the file; an empty-object
            # _meta.json is the pre-discriminator legacy shape.
            (staging / "_meta.json").write_text("{}\n")
        (staging / "_progress.json").write_text(
            json.dumps({"phases": {"review": {"state": "complete"}}})
        )
    return final_dir


def _deprecations(caught) -> list[str]:
    return [
        str(w.message) for w in caught if w.category is DeprecationWarning
    ]


def test_load_paper_style_co_write_does_not_warn(tmp_path):
    """AC: a real paper-review dir loads with zero DeprecationWarning (#1327)."""
    review_dir = _write_paper_review_dir(tmp_path, meta=PAPER_CO_WRITE_META)

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        review = load_review(review_dir)

    assert _deprecations(caught) == []
    assert review.critic_id == "paper-review"
    assert review.total == 38


def test_load_paper_style_co_write_raises_nothing_under_error_filter(tmp_path):
    """The manual reproduction from the issue: warnings-as-errors is silent."""
    review_dir = _write_paper_review_dir(tmp_path, meta=PAPER_CO_WRITE_META)

    with warnings.catch_warnings():
        warnings.simplefilter("error", DeprecationWarning)
        review = load_review(review_dir)  # must not raise
    assert review.verdict is Verdict.ADVANCE


def test_load_co_write_with_free_form_prose_does_not_warn(tmp_path):
    """Declared co-write with no machine-comparable prose fields stays silent.

    The vendored paper worked examples phrase the total as ``Total
    **33/44**`` with no colon, which the memo verdict parser does not
    read. A declared ``scorecard_kind`` is what makes the co-presence
    intentional, so an unparseable verdict.md is not evidence of
    staleness.
    """
    review_dir = _write_paper_review_dir(
        tmp_path,
        prose_total=None,
        prose_advance=None,
        meta=PAPER_CO_WRITE_META,
    )

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        load_review(review_dir)

    assert _deprecations(caught) == []


def test_load_co_write_with_disagreeing_total_warns(tmp_path):
    """Edge case: hand-edited prose that contradicts the JSON still warns."""
    review_dir = _write_paper_review_dir(
        tmp_path,
        prose_total=28,
        canonical_total=38,
        meta=PAPER_CO_WRITE_META,
    )

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        load_review(review_dir)

    messages = _deprecations(caught)
    assert messages, "a prose/JSON total disagreement must warn"
    assert "28" in messages[0] and "38" in messages[0]
    assert "stale" in messages[0]


def test_load_co_write_with_disagreeing_advance_warns(tmp_path):
    """A prose advance decision contradicting the canonical verdict warns."""
    review_dir = _write_paper_review_dir(
        tmp_path,
        prose_advance=False,
        canonical_verdict=Verdict.ADVANCE,
        meta=PAPER_CO_WRITE_META,
    )

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        load_review(review_dir)

    messages = _deprecations(caught)
    assert messages, "a prose/JSON advance disagreement must warn"
    assert "advance" in messages[0]
    assert "stale" in messages[0]


def test_load_co_write_without_scorecard_kind_warns(tmp_path):
    """Consistent prose but no discriminator: still reported as stale."""
    review_dir = _write_paper_review_dir(tmp_path, meta=None)

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        load_review(review_dir)

    messages = _deprecations(caught)
    assert messages, "co-presence with no scorecard_kind must warn"
    assert "scorecard_kind" in messages[0]


def test_load_co_write_with_unparseable_meta_warns(tmp_path):
    """A corrupt _meta.json is not a declaration — treat as undeclared."""
    review_dir = _write_paper_review_dir(tmp_path, meta=None)
    (review_dir / "_meta.json").write_text("{not json")

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        load_review(review_dir)

    assert _deprecations(caught), "unreadable _meta.json must not silence"


def test_load_legacy_prose_only_still_warns_with_scorecard_kind(tmp_path):
    """Edge case: prose WITHOUT _review.json keeps warning (memo-style skills).

    ``scorecard_kind`` only suppresses the co-write warning; it must not
    silence the legacy-adapter path, which is the signal that a critic
    has not been migrated to write ``_review.json`` at all.
    """
    review_dir = tmp_path / "thread.1.review"
    review_dir.mkdir()
    (review_dir / "verdict.md").write_text(
        "# Verdict\n\n**Total**: 38 / 44\n**Decision**: `advance: true`\n"
    )
    (review_dir / "scoring.md").write_text(PAPER_CO_WRITE_SCORING_MD)
    (review_dir / "comments.md").write_text("# Comments\n\nNone.\n")
    (review_dir / "_meta.json").write_text(json.dumps(PAPER_CO_WRITE_META))

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        review = load_review(review_dir)

    messages = _deprecations(caught)
    assert messages, "the legacy memo triple must still warn"
    assert "legacy memo prose triple" in messages[0]
    assert review.total == 38


def test_load_missing_raises(tmp_path):
    review_dir = tmp_path / "thread.1.review"
    review_dir.mkdir()
    with pytest.raises(CriticDiscoveryError):
        load_review(review_dir)


# ---------------------------------------------------------------------------
# Corrupt _review.json payloads (issue #1335)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("payload", ["[]", '"x"', "null", "3", "[1, 2]"])
def test_load_non_object_payload_raises_validation_error_not_attribute_error(
    tmp_path, payload
):
    """Issue #1335 AC3: the co-write staleness probe must not raise itself.

    ``_warn_on_stale_co_present_prose`` reads the *raw* parsed payload
    before ``Review.model_validate`` runs. A syntactically-valid
    non-object payload co-present with a legacy prose triple used to trip
    ``AttributeError: 'list' object has no attribute 'get'`` there,
    replacing the ``ValidationError`` the payload is about to earn anyway.
    """
    review_dir = tmp_path / "thread.1.review"
    review_dir.mkdir()
    (review_dir / CANONICAL_REVIEW_FILENAME).write_text(payload)
    for name in ("verdict.md", "scoring.md", "comments.md"):
        (review_dir / name).write_text("**Total**: 38 / 44\n")

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        with pytest.raises(ValidationError):
            load_review(review_dir)


def test_load_non_object_payload_emits_no_staleness_warning(tmp_path):
    """Issue #1335 AC3: no staleness verdict against an unparseable payload.

    The probe has no comparable field to read, so it must stay silent
    rather than guess — the payload's own ``ValidationError`` is the
    signal the caller acts on.
    """
    review_dir = tmp_path / "thread.1.review"
    review_dir.mkdir()
    (review_dir / CANONICAL_REVIEW_FILENAME).write_text("[]")
    for name in ("verdict.md", "scoring.md", "comments.md"):
        (review_dir / name).write_text("**Total**: 38 / 44\n")

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        with pytest.raises(ValidationError):
            load_review(review_dir)

    assert _deprecations(caught) == []


def test_load_truncated_review_json_raises_json_decode_error(tmp_path):
    """Issue #1335: ``load_review`` raises for a corrupt payload by design.

    The documented caller convention (see ``load_review``'s docstring):
    verdict-bearing consumers let this propagate, display consumers catch
    it, and ``scorecard_check.check_review_dir`` converts it to a
    ``parse_error`` finding. What ``load_review`` must NOT do is guess.
    """
    review_dir = tmp_path / "thread.1.review"
    review_dir.mkdir()
    (review_dir / CANONICAL_REVIEW_FILENAME).write_text('{"critic_id": "x", "tot')

    with pytest.raises(json.JSONDecodeError):
        load_review(review_dir)


# ---------------------------------------------------------------------------
# Legacy adapter — memo prose triple
# ---------------------------------------------------------------------------


MEMO_VERDICT_MD = """# Verdict

**Total**: 28 / 40
**Decision**: advance: false

## Critical flags

- **factual_error**: TAM figure cited as $12B but source says $1.4B.
- Risks section omits a known dealbreaker around regulatory exposure.

## Top revision priorities

1. Fix the TAM citation.
2. Add the regulatory risk.
"""

MEMO_SCORING_MD = """# Scoring

| # | Dimension | Weight | Score | Justification |
|---|---|---|---|---|
| 1 | recommendation_clarity | 5 | 4 | Clear recommendation; conditional split across paragraphs. |
| 2 | thesis_coherence | 6 | 5 | Falsifiable thesis. |
| 3 | evidence_quality | 6 | 3 | Two unsourced numbers. |
| 4 | risk_honesty | 6 | 4 | Missing regulatory risk. |
| 5 | market_framing | 4 | 3 | TAM disputed. |
| 6 | financial_reasoning | 5 | 4 | No downside sensitivity. |
| 7 | scope_discipline | 4 | 4 | In scope. |
| 8 | prose_structure | 4 | 3 | Undefined term. |
"""

MEMO_COMMENTS_MD = """# Comments

## evidence_quality

- **major**: TAM figure is unsourced.
- **nit**: Citation style inconsistent in section 3.

## risk_honesty

- **blocker**: Missing regulatory risk on HHS guidance reversal.
"""


def _write_memo_legacy(critic_dir: Path) -> None:
    critic_dir.mkdir(parents=True, exist_ok=True)
    (critic_dir / "verdict.md").write_text(MEMO_VERDICT_MD)
    (critic_dir / "scoring.md").write_text(MEMO_SCORING_MD)
    (critic_dir / "comments.md").write_text(MEMO_COMMENTS_MD)


def test_legacy_memo_adapter(tmp_path):
    review_dir = tmp_path / "acme-seed.3.review"
    _write_memo_legacy(review_dir)

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        review = load_review(review_dir)
    deprecations = [
        w for w in caught if issubclass(w.category, DeprecationWarning)
    ]
    assert deprecations, "expected DeprecationWarning from memo adapter"

    assert review.schema_version == "1"
    assert review.kind == Kind.JUDGMENT
    assert review.total == 28
    assert review.threshold == 40
    assert review.verdict == Verdict.BLOCK  # critical flags present
    assert len(review.scores) == 8
    dims = [s.dimension for s in review.scores]
    assert "evidence_quality" in dims
    # Critical flags from the verdict.md bullets
    flag_types = [cf.type for cf in review.critical_flags]
    assert "factual_error" in flag_types
    # Findings from comments.md
    severities = [f.severity for f in review.findings]
    assert "blocker" in severities
    assert "major" in severities


def test_legacy_memo_adapter_canonical_rule_overrides_advance_hint(tmp_path):
    """The adapter prefers the canonical decision rule over the prose hint.

    When both total and threshold can be parsed, the verdict is derived
    from ``total >= threshold`` regardless of the verdict.md's
    ``advance:`` line. This is intentional: the prose hint is a
    pre-canonical-schema notion of the verdict and the canonical rule
    is the source of truth.
    """
    review_dir = tmp_path / "acme.1.review"
    review_dir.mkdir()
    (review_dir / "verdict.md").write_text(
        "**Total**: 35 / 40\n**Decision**: advance: true\n"
    )
    (review_dir / "scoring.md").write_text(
        "| # | Dimension | Weight | Score | Justification |\n"
        "| 1 | dim1 | 5 | 5 | Good. |\n"
    )
    (review_dir / "comments.md").write_text("")

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        review = load_review(review_dir)
    # 35 < 40 → REVISE despite the "advance: true" hint.
    assert review.verdict == Verdict.REVISE
    assert review.total == 35
    assert review.threshold == 40


def test_legacy_memo_adapter_advance_hint_used_when_total_missing(tmp_path):
    review_dir = tmp_path / "acme.1.review"
    review_dir.mkdir()
    # No Total line; only the decision prose.
    (review_dir / "verdict.md").write_text("**Decision**: advance: true\n")
    (review_dir / "scoring.md").write_text(
        "| # | Dimension | Weight | Score | Justification |\n"
        "| 1 | dim1 | 5 | 5 | Good. |\n"
    )
    (review_dir / "comments.md").write_text("")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        review = load_review(review_dir)
    assert review.verdict == Verdict.ADVANCE
    assert review.total is None
    assert review.threshold is None


def _load_memo_legacy_verdict(
    review_dir: Path, verdict_md: str, meta: object = None
) -> Review:
    """Write a memo prose triple carrying ``verdict_md`` and load it.

    ``meta`` is the sibling's ``_meta.json``: ``None`` writes no file, a
    string is written verbatim, anything else as JSON.
    """
    review_dir.mkdir()
    (review_dir / "verdict.md").write_text(verdict_md)
    (review_dir / "scoring.md").write_text(
        "| # | Dimension | Weight | Score | Justification |\n"
        "| 1 | dim1 | 5 | 5 | Good. |\n"
    )
    (review_dir / "comments.md").write_text("")
    if meta is not None:
        (review_dir / "_meta.json").write_text(
            meta if isinstance(meta, str) else json.dumps(meta)
        )
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        return load_review(review_dir)


# A verdict that states its own cutoff is compared against that cutoff,
# not against the point pool (issue #1630). The exact parenthetical each
# shipped example uses, covering both word orders.
_STATED_CUTOFF_PHRASES = [
    ("(threshold ≥39, customer-facing tier)", 39),
    ("(rubric `anvil-essay-v1`, advance threshold ≥35)", 35),
]


@pytest.mark.parametrize(
    "phrase, stated", _STATED_CUTOFF_PHRASES, ids=["datasheet", "essay"]
)
def test_legacy_memo_adapter_uses_stated_advance_threshold(
    tmp_path, phrase, stated
):
    review = _load_memo_legacy_verdict(
        tmp_path / "acme.1.review",
        f"**Total: 40 / 44** {phrase}\n**Decision**: advance: true\n",
    )
    assert review.threshold == stated
    assert review.verdict == Verdict.ADVANCE


def test_legacy_memo_adapter_stated_threshold_score_below_cutoff(tmp_path):
    review = _load_memo_legacy_verdict(
        tmp_path / "acme.1.review",
        "**Total**: 38 / 44 (threshold ≥39)\n**Decision**: advance: false\n",
    )
    assert review.threshold == 39
    assert review.verdict == Verdict.REVISE


def test_legacy_memo_adapter_stated_threshold_feeds_canonical_rule(tmp_path):
    """The stated cutoff drives the canonical comparison, hint or no hint."""
    review = _load_memo_legacy_verdict(
        tmp_path / "acme.1.review",
        "**Total**: 36 / 44 (advance threshold ≥35)\n**Decision**: advance: false\n",
    )
    # 36 >= 35 → ADVANCE despite the "advance: false" hint.
    assert review.threshold == 35
    assert review.verdict == Verdict.ADVANCE


def test_legacy_memo_adapter_critical_flag_beats_stated_threshold(tmp_path):
    review = _load_memo_legacy_verdict(
        tmp_path / "acme.1.review",
        "**Total**: 40 / 44 (threshold ≥39)\n**Decision**: advance: true\n\n"
        "## Critical flags\n\n"
        "- **factual_error**: TAM figure contradicts the cited source.\n",
    )
    assert review.threshold == 39
    assert review.verdict == Verdict.BLOCK


def test_legacy_memo_adapter_no_go_beats_stated_threshold(tmp_path):
    review = _load_memo_legacy_verdict(
        tmp_path / "acme.1.review",
        "**Verdict**: NO-GO\n**Total**: 40 / 44 (threshold ≥39)\n"
        "**Decision**: advance: true\n",
    )
    assert review.verdict == Verdict.NO_GO


@pytest.mark.parametrize(
    "verdict_md",
    [
        # Two different cutoffs stated: which one applies is not decidable.
        (
            "**Total**: 40 / 44 (threshold ≥39, customer-facing tier; the "
            "general-work threshold ≥35 does not apply)\n"
            "**Decision**: advance: true\n"
        ),
        # A cutoff above the point pool can never be met, so it is not the
        # cutoff the reviewer's own decision was made against.
        "**Total**: 40 / 44 (threshold ≥80)\n**Decision**: advance: true\n",
    ],
    ids=["two-cutoffs", "above-pool"],
)
def test_legacy_memo_adapter_unclear_cutoff_falls_back_to_pool(
    tmp_path, verdict_md
):
    review = _load_memo_legacy_verdict(tmp_path / "acme.1.review", verdict_md)
    assert review.threshold == 44
    assert review.verdict == Verdict.REVISE


# The review's own ``_meta.json`` ``advance_threshold`` stands between a
# cutoff its verdict states and the point pool (issue #1726).
@pytest.mark.parametrize(
    "total, stamp, verdict",
    [(38, 35, Verdict.REVISE), (40, 42, Verdict.ADVANCE)],
    ids=["stamp-lower", "stamp-higher"],
)
def test_legacy_memo_adapter_stated_cutoff_outranks_own_stamp(
    tmp_path, total, stamp, verdict
):
    review = _load_memo_legacy_verdict(
        tmp_path / "acme.1.review",
        f"**Total**: {total} / 44 (threshold ≥39)\n",
        meta={"advance_threshold": stamp},
    )
    assert review.threshold == 39
    assert review.verdict == verdict


def test_legacy_memo_adapter_uses_own_stamp_when_no_cutoff_is_stated(tmp_path):
    review = _load_memo_legacy_verdict(
        tmp_path / "acme.1.review",
        "**Total: 41/44. Advance: true.**\n",
        meta={"rubric_total": 44, "advance_threshold": 39},
    )
    assert review.threshold == 39
    assert review.verdict == Verdict.ADVANCE


@pytest.mark.parametrize(
    "verdict_md",
    [
        (
            "**Total**: 40 / 44 (threshold ≥39, customer-facing tier; the "
            "general-work threshold ≥35 does not apply)\n"
        ),
        "**Total**: 40 / 44 (threshold ≥80)\n",
        "**Total**: 40 / 44 (threshold ≥5 for each dimension)\n",
    ],
    ids=["two-cutoffs", "above-pool", "per-dimension-bar"],
)
def test_legacy_memo_adapter_unclear_cutoff_falls_back_to_own_stamp(
    tmp_path, verdict_md
):
    review = _load_memo_legacy_verdict(
        tmp_path / "acme.1.review", verdict_md, meta={"advance_threshold": 39}
    )
    assert review.threshold == 39
    assert review.verdict == Verdict.ADVANCE


def test_legacy_memo_adapter_own_stamp_needs_no_declared_pool(tmp_path):
    review = _load_memo_legacy_verdict(
        tmp_path / "acme.1.review",
        "**Decision**: advance: true\n",
        meta={"advance_threshold": 39},
    )
    assert review.total is None
    assert review.threshold == 39
    assert review.verdict == Verdict.ADVANCE


@pytest.mark.parametrize(
    "meta",
    [
        None,
        {"critic": "review", "rubric_total": 44},
        {"advance_threshold": None},
        {"advance_threshold": 80},
        {"advance_threshold": 5},
        {"advance_threshold": 0},
        {"advance_threshold": "39"},
        {"advance_threshold": 39.5},
        {"advance_threshold": True},
        [39],
        "{not json",
    ],
    ids=[
        "no-meta-file", "no-stamp", "null", "above-pool", "heaviest-weight",
        "zero", "string", "fraction", "bool", "non-object", "unreadable",
    ],
)
def test_legacy_memo_adapter_unusable_own_stamp_falls_back_to_pool(
    tmp_path, meta
):
    review = _load_memo_legacy_verdict(
        tmp_path / "acme.1.review",
        "**Total**: 40 / 44\n**Decision**: advance: true\n",
        meta=meta,
    )
    assert review.threshold == 44
    assert review.verdict == Verdict.REVISE


_REPO_ROOT = Path(__file__).resolve().parents[2]

_DATASHEET_EXAMPLE = (
    "anvil/skills/datasheet/examples/ax101-family/ax101-objdet/"
    "ax101-objdet.1.review"
)
_ESSAY_EXAMPLE = (
    "anvil/skills/essay/examples/the-version-dir-is-the-unit/"
    "the-version-dir-is-the-unit/the-version-dir-is-the-unit.1.review"
)

# Shipped examples with no ``_review.json`` whose verdict.md states its
# cutoff and whose reviewer advanced them (issue #1630), pinned to the
# cutoff each states.
_SHIPPED_STATED_CUTOFF_EXAMPLES = [
    (_DATASHEET_EXAMPLE, 39),
    (_ESSAY_EXAMPLE, 35),
]


@pytest.mark.parametrize(
    "relative, stated",
    _SHIPPED_STATED_CUTOFF_EXAMPLES,
    ids=["datasheet", "essay"],
)
def test_shipped_examples_advance_on_their_stated_threshold(relative, stated):
    review_dir = _REPO_ROOT / relative
    assert (review_dir / "verdict.md").is_file(), review_dir
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        review = load_review(review_dir)
    assert review.threshold == stated
    assert review.verdict == Verdict.ADVANCE
    agg = aggregate([review])
    assert agg.threshold == stated
    assert agg.verdict == Verdict.ADVANCE


@pytest.mark.parametrize(
    "verdict_md, cutoff, verdict",
    [
        ("**Total: 40 / 44**\nQuorum threshold ≥4 of 9.", 44, Verdict.REVISE),
        (
            "**Total: 40 / 44**. Quorum required to advance (threshold ≥4 of 9).",
            44,
            Verdict.REVISE,
        ),
        (
            "**Total: 40 / 44** (threshold ≥39), quorum required (threshold ≥4 of 9).",
            39,
            Verdict.ADVANCE,
        ),
        (
            "**Total: 40 / 44** (threshold ≥39) (threshold ≥35)",
            44,
            Verdict.REVISE,
        ),
        (
            "**Total: 40 / 44**\nDimension 5 score: 4/5 (threshold ≥4).",
            44,
            Verdict.REVISE,
        ),
        (
            "**Total: 40 / 44**\nAdvance threshold: ≥35 for general work or ≥39 for customer-facing work.",
            44,
            Verdict.REVISE,
        ),
        (
            "**Total: 40 / 44** (threshold ≥35 for general work or ≥39 for customer-facing work).",
            44,
            Verdict.REVISE,
        ),
        ("**Total: 40 / 44** (threshold ≥35 or 39).", 44, Verdict.REVISE),
        (
            "**Total: 40 / 44**\nAdvance threshold: ≥35 (general), ≥39 (customer-facing).",
            44,
            Verdict.REVISE,
        ),
        (
            "**Total: 40 / 44**\nAdvance threshold: 35 (general), 39 (customer-facing).",
            44,
            Verdict.REVISE,
        ),
        ("**Total: 40 / 44** (threshold ≥35, 39).", 44, Verdict.REVISE),
        (
            "**Total: 40 / 44**\nAdvance threshold: 35 for general work and 39 for customer-facing work.",
            44,
            Verdict.REVISE,
        ),
        ("**Total: 40 / 44**\nAdvance threshold: 35 vs. 39.", 44, Verdict.REVISE),
        (
            "**Total: 40 / 44**\nAdvance threshold: 39, 4 reviewers required.",
            39,
            Verdict.ADVANCE,
        ),
        (
            "**Total: 40 / 44**\nAdvance threshold: 39; 4 (quorum of reviewers).",
            39,
            Verdict.ADVANCE,
        ),
        (
            "**Total: 40 / 44**. Advance threshold: ≥39. A quorum of 4 or 5 reviewers is required.",
            39,
            Verdict.ADVANCE,
        ),
        (
            "**Total: 40 / 44** (threshold ≥39, with a quorum of 4 or 5 reviewers).",
            39,
            Verdict.ADVANCE,
        ),
        (
            "**Total: 40 / 44** (advance threshold ≥39), with a quorum of 4 or 5 reviewers.",
            39,
            Verdict.ADVANCE,
        ),
        (
            "**Total: 40 / 44**. Advance threshold: ≥39 (a quorum of 4 or 5 reviewers also applies).",
            39,
            Verdict.ADVANCE,
        ),
        ("**Total: 40 / 44**\n(≥ 39/44 advance threshold)", 39, Verdict.ADVANCE),
        (
            "Total: 40 / 44 < advance threshold\nDecision: advance: false",
            44,
            Verdict.REVISE,
        ),
        (
            "**Total: 40 / 44**\n40 >= advance threshold.",
            44,
            Verdict.REVISE,
        ),
        ("Total: 40 / 44 advance threshold", 44, Verdict.REVISE),
        ("**Total: 40 / 44** (< 41 advance threshold)", 41, Verdict.REVISE),
        (
            "**Total: 40 / 44**\nThe advance threshold is **≥39/44** (customer-facing tier).",
            39,
            Verdict.ADVANCE,
        ),
        (
            "**Total: 40 / 44**. The advance threshold is 39 points.",
            39,
            Verdict.ADVANCE,
        ),
        ("**Total: 40 / 44**\nAdvance threshold: ≥39", 39, Verdict.ADVANCE),
        ("**Total: 40 / 44**\nAdvance threshold: >=39", 39, Verdict.ADVANCE),
        ("**Total: 40 / 44**\n**Advance threshold**: 39", 39, Verdict.ADVANCE),
        ("**Total: 40 / 44** **Advance threshold**: 39", 39, Verdict.ADVANCE),
        (
            "**Total: 40 / 44** (customer-facing tier)\nAdvance threshold: 39.",
            39,
            Verdict.ADVANCE,
        ),
        ("**Total: 40 / 44**\nAdvance threshold: 35 (or 39 for customer-facing work).", 44, Verdict.REVISE),
        ("**Total: 40 / 44**\nAdvance threshold: 35 (or ≥39 for customer-facing work).", 44, Verdict.REVISE),
        ("**Total: 40 / 44**\n(≥35 or ≥39 advance threshold)", 44, Verdict.REVISE),
        ("**Total: 40 / 44**\n(35 or 39 advance threshold)", 44, Verdict.REVISE),
        ("**Total: 40 / 44**\n(≥35, ≥39 advance threshold)", 44, Verdict.REVISE),
        ("**Total: 40 / 44**, ≥39 advance threshold", 39, Verdict.ADVANCE),
        ("**Total: 40 / 44**\nThe advance threshold is 39.", 39, Verdict.ADVANCE),
        ("**Total: 40 / 44**\nThe advance threshold is 39 for customer-facing work.", 39, Verdict.ADVANCE),
        ("**Total: 40 / 44**\nThe advance threshold is 35 or 39.", 44, Verdict.REVISE),
    ],
    ids=[
        "quorum", "same-line-quorum", "score-and-quorum", "conflicting-annotations",
        "dimension-score", "tiers-or", "bare-tiers-or", "bare-tiers-with-one-operator", "tiers-comma",
        "plain-tiers-comma", "bare-plain-tiers-comma", "plain-tiers-and", "plain-tiers-vs",
        "comma-reviewer-count", "reviewer-count-next-field",
        "quorum-in-next-sentence", "quorum-in-annotation", "quorum-after-annotation",
        "quorum-in-qualifier",
        "number-first-fraction", "score-left-of-comparison", "scalar-left-of-comparison",
        "score-field-adjacent-label", "number-first-below-cutoff", "is-fraction", "is-points",
        "colon-unicode", "colon-ascii", "adjacent-lines", "same-line-fields", "sentence-period",
        "paren-or", "paren-or-marked", "number-first-tiers", "number-first-bare-tiers", "number-first-comma-tiers", "number-first-after-score", "is-sentence", "is-qualified", "is-tiers",
    ],
)
def test_legacy_threshold_fields_feed_aggregate(tmp_path, verdict_md, cutoff, verdict):
    _assert_legacy_threshold_aggregate(tmp_path, verdict_md, cutoff, verdict)


def _assert_legacy_threshold_aggregate(
    tmp_path,
    verdict_md,
    cutoff,
    verdict,
    example=_DATASHEET_EXAMPLE,
    total=40,
    scoring_md=None,
    stamp=None,
):
    review_dir = tmp_path / "ax101.1.review"
    shutil.copytree(_REPO_ROOT / example, review_dir)
    (review_dir / "verdict.md").write_text(verdict_md)
    if scoring_md is not None:
        (review_dir / "scoring.md").write_text(scoring_md)
    # Both shipped fixtures carry an ``advance_threshold`` stamp, which the
    # adapter reads when the prose states no usable cutoff (issue #1726).
    # Drop it unless a case asks for one, so the prose is all that is read.
    meta_path = review_dir / "_meta.json"
    meta = json.loads(meta_path.read_text())
    del meta["advance_threshold"]
    if stamp is not None:
        meta["advance_threshold"] = stamp
    meta_path.write_text(json.dumps(meta))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        review = load_review(review_dir)
    result = aggregate([review])
    assert (review.total, review.threshold, review.verdict) == (total, cutoff, verdict)
    assert (result.total, result.threshold, result.verdict) == (total, cutoff, verdict)


@pytest.mark.parametrize(
    "field",
    [
        "Advance threshold: 3 of 9 reviewers.",
        "Decision: advance: false (threshold ≥3 of 5 reviewers).",
        "Advance threshold: 35 percent.",
        "Advance threshold: 35 (general) / 39 (customer-facing).",
        "Advance threshold: 35 for general; 39 for customer-facing.",
        "Advance threshold: 35–39 points depending on tier.",
        # Unit validation applies to every separator and to fractions.
        "Advance threshold ≥3 reviewers.",
        "Advance threshold is ≥35 percent.",
        "Advance threshold: 3/9 reviewers.",
        "Advance threshold: **35** percent.",
        "Decision: advance: false (threshold >=35 percent).",
        "Advance threshold: 35-39 points.",
        "Advance threshold is 35 to 39 points.",
        "Advance threshold: 35 (general); ≥39 (customer-facing).",
        "(35–39 advance threshold)",
        "(35; 39 advance threshold)",
        "(35—39 advance threshold)",
        "Advance threshold: 35–39 percent.",
        "Advance threshold: 35–39.5 points.",
        "Advance threshold: 3 (reviewers).",
        "Advance threshold: 35 (percent).",
        "(3 of 9 advance threshold)",
    ],
)
def test_legacy_threshold_non_point_or_ambiguous_fields_fall_back(tmp_path, field):
    _assert_legacy_threshold_aggregate(
        tmp_path, f"**Total: 40 / 44**\n{field}", 44, Verdict.REVISE
    )


@pytest.mark.parametrize(
    "field",
    [
        "Advance threshold: 39/44.",
        "Decision: advance: true (threshold ≥39/44).",
        "Advance threshold is 39 points; 4 (quorum of reviewers).",
        "Advance threshold: **39** points, 4 reviewers required.",
        "4 reviewers; ≥39 advance threshold.",
        "Advance threshold: 39, 4 (reviewers needed).",
        "Advance threshold: 39/44 points.",
    ],
)
def test_legacy_threshold_point_fields_with_other_numbers(tmp_path, field):
    _assert_legacy_threshold_aggregate(
        tmp_path, f"**Total: 40 / 44**\n{field}", 39, Verdict.ADVANCE
    )


# A bar a single dimension must clear, written beside a failing total. The
# parser reads each as a stated cutoff of 4, which every total meets
# (issue #1715).
_PER_DIMENSION_BAR_ANNOTATIONS = [
    "**Total: 20 / 44**, threshold ≥4 for each of the nine dimensions.",
    "**Total: 20 / 44** (threshold ≥4 for each dimension)",
    "**Total: 20 / 44** (threshold ≥4)",
    "**Total: 20 / 44**, threshold ≥4, no dimension below it",
    "**Total: 20 / 44**, threshold ≥4 and no critical flag",
]

# The datasheet example's weights, scored to the 20 above so the adapter
# and ``aggregate`` see the same total.
_TWENTY_OF_FORTY_FOUR_SCORING_MD = (
    "| # | Dimension | Weight | Score | Justification |\n"
    "|---|---|---|---|---|\n"
    "| 1 | Spec accuracy | 6 | 2 | Weak. |\n"
    "| 2 | Internal consistency | 6 | 2 | Weak. |\n"
    "| 3 | Completeness | 5 | 2 | Weak. |\n"
    "| 4 | Measured-vs-projected | 5 | 2 | Weak. |\n"
    "| 5 | Family coherence | 5 | 2 | Weak. |\n"
    "| 6 | Usability | 5 | 3 | Weak. |\n"
    "| 7 | Layout | 4 | 3 | Weak. |\n"
    "| 8 | Provenance | 4 | 2 | Weak. |\n"
    "| 9 | Rhetorical economy | 4 | 2 | Weak. |\n"
)


@pytest.mark.parametrize(
    "verdict_md",
    _PER_DIMENSION_BAR_ANNOTATIONS,
    ids=["for-each-of-nine", "for-each-dimension", "bare", "none-below", "no-flag"],
)
def test_legacy_per_dimension_bar_falls_back_to_pool(tmp_path, verdict_md):
    _assert_legacy_threshold_aggregate(
        tmp_path,
        verdict_md,
        44,
        Verdict.REVISE,
        total=20,
        scoring_md=_TWENTY_OF_FORTY_FOUR_SCORING_MD,
    )


# The floor is the heaviest dimension weight of the review's own scoring.md;
# each total is the one that scoring.md's dimension scores sum to.
@pytest.mark.parametrize(
    "example, total, heaviest",
    [(_DATASHEET_EXAMPLE, 40, 6), (_ESSAY_EXAMPLE, 39, 7)],
    ids=["datasheet", "essay"],
)
def test_legacy_stated_cutoff_at_heaviest_weight_falls_back(
    tmp_path, example, total, heaviest
):
    _assert_legacy_threshold_aggregate(
        tmp_path,
        f"**Total: {total} / 44** (threshold ≥{heaviest})",
        44,
        Verdict.REVISE,
        example=example,
        total=total,
    )


def test_legacy_stated_cutoff_above_heaviest_weight_is_kept(tmp_path):
    _assert_legacy_threshold_aggregate(
        tmp_path, "**Total: 40 / 44** (threshold ≥7)", 7, Verdict.ADVANCE
    )


# The same fixture with its stamp in place (issue #1726): prose that
# states no usable cutoff is held to the stamp, not to the point pool.
@pytest.mark.parametrize(
    "field",
    [
        "Quorum threshold ≥4 of 9.",
        "Advance threshold: 35 (general) / 39 (customer-facing).",
        "Advance threshold: 35–39 points depending on tier.",
        "(threshold ≥80)",
    ],
    ids=["no-cutoff", "two-tiers", "range", "above-pool"],
)
def test_legacy_unstated_cutoff_uses_the_reviews_own_stamp(tmp_path, field):
    _assert_legacy_threshold_aggregate(
        tmp_path, f"**Total: 40 / 44**\n{field}", 39, Verdict.ADVANCE, stamp=39
    )


def test_legacy_per_dimension_bar_falls_back_to_the_reviews_own_stamp(tmp_path):
    _assert_legacy_threshold_aggregate(
        tmp_path,
        _PER_DIMENSION_BAR_ANNOTATIONS[0],
        39,
        Verdict.REVISE,
        total=20,
        scoring_md=_TWENTY_OF_FORTY_FOUR_SCORING_MD,
        stamp=39,
    )


@pytest.mark.parametrize(
    "stated, stamp, verdict",
    [(41, 39, Verdict.REVISE), (39, 43, Verdict.ADVANCE)],
    ids=["stamp-lower", "stamp-higher"],
)
def test_legacy_stated_cutoff_outranks_the_reviews_own_stamp(
    tmp_path, stated, stamp, verdict
):
    _assert_legacy_threshold_aggregate(
        tmp_path,
        f"**Total: 40 / 44**\nAdvance threshold: ≥{stated}",
        stated,
        verdict,
        stamp=stamp,
    )


@pytest.mark.parametrize("stamp", [45, 6], ids=["above-pool", "heaviest-weight"])
def test_legacy_unusable_own_stamp_falls_back_to_pool(tmp_path, stamp):
    _assert_legacy_threshold_aggregate(
        tmp_path, "**Total: 40 / 44**", 44, Verdict.REVISE, stamp=stamp
    )


_MEMOIR_EXAMPLE = (
    "anvil/skills/memoir/examples/grani-memoir-mini/00-introduction/"
    "00-introduction.1.review"
)


def test_shipped_memoir_review_advances_on_its_own_stamp():
    """Its verdict states no cutoff, so the 39 it stamped is the gate."""
    review_dir = _REPO_ROOT / _MEMOIR_EXAMPLE
    assert parse_memo_verdict_threshold((review_dir / "verdict.md").read_text()) is None
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        review = load_review(review_dir)
    agg = aggregate([review])
    assert (review.total, review.threshold, review.verdict) == (41, 39, Verdict.ADVANCE)
    assert (agg.total, agg.threshold, agg.verdict) == (41, 39, Verdict.ADVANCE)


def test_legacy_memo_adapter_null_scores(tmp_path):
    review_dir = tmp_path / "acme.1.review"
    review_dir.mkdir()
    (review_dir / "verdict.md").write_text(
        "**Total**: 0 / 40\n**Decision**: advance: false\n"
    )
    (review_dir / "scoring.md").write_text(
        "| # | Dimension | Weight | Score | Justification |\n"
        "| 1 | dim1 | 5 | null | Not owned. |\n"
        "| 2 | dim2 | 5 | n/a | Not owned. |\n"
        "| 3 | dim3 | 5 | - | Not owned. |\n"
    )
    (review_dir / "comments.md").write_text("")

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        review = load_review(review_dir)
    assert all(s.score is None for s in review.scores)


# ---------------------------------------------------------------------------
# Legacy adapter — "not raised" critical-flag bullets (issue #1650)
# ---------------------------------------------------------------------------

_NOT_RAISED_SCORING_MD = (
    "| # | Dimension | Weight | Score | Justification |\n"
    "|---|---|---|---|---|\n"
    "| 1 | evidence_quality | 5 | 5 | Good. |\n"
)

_PAPER_REVIEW_DIRS = (
    "bold-synthesis-labeled/build-latency-history-problem/"
    "build-latency-history-problem.1.review",
    "underclaiming-buried-lede/build-cache-miss-study/"
    "build-cache-miss-study.1.review",
)


def _load_legacy_verdict(tmp_path: Path, verdict_md: str) -> Review:
    review_dir = tmp_path / "acme.1.review"
    review_dir.mkdir()
    (review_dir / "verdict.md").write_text(verdict_md)
    (review_dir / "scoring.md").write_text(_NOT_RAISED_SCORING_MD)
    (review_dir / "comments.md").write_text("")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        return load_review(review_dir)


def _numeric_verdict(total: int | None, threshold: int | None) -> Verdict:
    assert total is not None and threshold is not None
    return Verdict.ADVANCE if total >= threshold else Verdict.REVISE


@pytest.mark.parametrize(
    "bullet",
    [
        "- **Citation error**: not raised. Every `\\cite{}` resolves to a "
        "complete entry.",
        "- **Close prior work ignored**: not raised",
        "- **Self-contradiction (flag 1)**: not raised. Gate clean; the peg "
        "invariant is stated once.",
        "- **Numerical inconsistency**: **Not raised** — Table 1 and §4 agree.",
        "- not raised. Nothing under this heading.",
    ],
)
def test_legacy_adapter_not_raised_bullet_is_not_a_flag(tmp_path, bullet):
    review = _load_legacy_verdict(
        tmp_path,
        "**Total**: 40 / 40\n\n## Critical flags\n\nNone.\n\n" + bullet + "\n",
    )

    assert review.critical_flags == []
    assert review.verdict == Verdict.ADVANCE


def test_legacy_adapter_keeps_raised_flags_beside_not_raised_bullets(tmp_path):
    review = _load_legacy_verdict(
        tmp_path,
        "**Total**: 40 / 40\n\n## Critical flags\n\n"
        "- **Citation error**: not raised. Every `\\cite{}` resolves.\n"
        "- **Citation error**: raised. §3 cites Lo et al. (2019), whose "
        "retraction was not raised in the text.\n"
        "- **Missing experiment (not raised by the first reviewer)**: raised "
        "here. The §5 claim has none.\n"
        "- Risks section omits a known dealbreaker around regulatory exposure.\n",
    )

    flags = review.critical_flags
    assert len(flags) == 3
    assert flags[0].type == "citation_error"
    assert flags[0].justification.startswith("raised.")
    assert "raised here." in flags[1].justification
    assert flags[2].type == "unspecified"
    assert flags[2].justification.startswith("Risks section")
    assert review.verdict == Verdict.BLOCK


def test_legacy_adapter_no_go_stands_over_not_raised_bullets(tmp_path):
    review = _load_legacy_verdict(
        tmp_path,
        "# NO-GO — terminal\n\n**Verdict**: NO-GO\n\n## Critical flags\n\n"
        "- **Citation error**: not raised.\n",
    )

    assert review.critical_flags == []
    assert review.verdict == Verdict.NO_GO


@pytest.mark.parametrize("review_dir", _PAPER_REVIEW_DIRS)
def test_shipped_paper_reviews_load_without_critical_flags(review_dir):
    """Each example states a disposition per flag type, so none is a flag.

    The verdict then follows the numeric total/threshold rule whichever
    cutoff the prose parser reads (#1630 moves that independently).
    """
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        review = load_review(
            Path(__file__).resolve().parents[2]
            / "anvil/skills/paper/examples"
            / review_dir
        )
    agg = aggregate([review])

    assert review.critical_flags == []
    assert agg.critical_flags == []
    assert agg.verdict is _numeric_verdict(agg.total, agg.threshold)


# ---------------------------------------------------------------------------
# Legacy adapter — ip-uspto hybrid
# ---------------------------------------------------------------------------


IP_USPTO_SUMMARY_MD = """# Reviewer summary

```json
{
  "critic": "ip-uspto-review",
  "critical_flag": true,
  "dimensions": {
    "1_claim_breadth": null,
    "2_s112": null,
    "6_spec_completeness": {"score": 4, "weight": 5, "justification": "Solid coverage."},
    "7_drawing_correspondence": {"score": 3, "weight": 5, "justification": "Two orphan numerals."},
    "8_formal_compliance": {"score": 5, "weight": 5, "justification": "Clean."}
  },
  "critical_flag_notes": [
    {"type": "spec_claim_mismatch", "justification": "Specification omits the key inventive feature.", "slide_ref": "spec.tex:L120"}
  ]
}
```
"""

IP_USPTO_FINDINGS_MD = """# Findings

1. **[blocker]** Specification omits FEATURE-A described in claim 5. Suggested fix: Add a paragraph to DETAILED DESCRIPTION covering FEATURE-A.
2. **[major]** Orphan reference numeral 47 in drawing fig-3. Fix: add to spec or remove from drawing.
3. **[minor]** Inconsistent heading capitalization. Fix: normalize.
4. **[nit]** Trailing whitespace on line 200.
"""

IP_USPTO_META_JSON = {
    "critic": "ip-uspto-review",
    "schema_version": "1",
    "model": "claude-opus-4-7",
    "role": "reviewer",
}


def _write_ip_uspto_legacy(critic_dir: Path) -> None:
    critic_dir.mkdir(parents=True, exist_ok=True)
    (critic_dir / "_summary.md").write_text(IP_USPTO_SUMMARY_MD)
    (critic_dir / "findings.md").write_text(IP_USPTO_FINDINGS_MD)
    (critic_dir / "_meta.json").write_text(json.dumps(IP_USPTO_META_JSON))


def test_legacy_ip_uspto_adapter(tmp_path):
    review_dir = tmp_path / "acme-widget.2.review"
    _write_ip_uspto_legacy(review_dir)

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        review = load_review(review_dir)
    deprecations = [
        w for w in caught if issubclass(w.category, DeprecationWarning)
    ]
    assert deprecations, "expected DeprecationWarning from ip-uspto adapter"

    assert review.schema_version == "1"
    assert review.critic_id == "ip-uspto-review"
    assert review.model == "claude-opus-4-7"
    # Dimensions: 5 entries; 2 are null-owned, 3 are scored.
    assert len(review.scores) == 5
    null_dims = [s.dimension for s in review.scores if s.score is None]
    assert "1_claim_breadth" in null_dims
    assert "2_s112" in null_dims
    # Critical flag present.
    assert len(review.critical_flags) == 1
    assert review.critical_flags[0].type == "spec_claim_mismatch"
    # Findings.
    severities = [f.severity for f in review.findings]
    assert "blocker" in severities
    assert "major" in severities
    assert "minor" in severities
    assert "nit" in severities


# ---------------------------------------------------------------------------
# Aggregation
# ---------------------------------------------------------------------------


def _three_critic_reviews() -> list[Review]:
    """Three critics with overlapping ownership.

    Dim layout (8 dims, /40):
      d1 owned by general (4/5) and narrative (5/5) → mean 4.5 → 4 (banker's)
      d2 owned by general (3/6) only → 3
      d3 owned by market (4/4) with critical → 4, critical
      d4 owned by general (5/6) only → 5
      d5 owned by general (4/6) only → 4
      d6 owned by market (3/5) only → 3
      d7 owned by general (3/4) only → 3
      d8 owned by general (3/4) only → 3
      Total: 4+3+4+5+4+3+3+3 = 29
    """
    general = Review(
        version_dir="thread.1",
        critic_id="general",
        rubric="anvil-demo-v1",
        threshold=28,
        scores=[
            Score(dimension="d1", score=4, max=5, fix="tighten recommendation"),
            Score(dimension="d2", score=3, max=6, fix="link claims",
                  evidence_span="thread.1/doc.md:L10-L20"),
            Score(dimension="d3", score=None, max=4,
                  justification="n/a — see market"),
            Score(dimension="d4", score=5, max=6),
            Score(dimension="d5", score=4, max=6),
            Score(dimension="d6", score=None, max=5),
            Score(dimension="d7", score=3, max=4),
            Score(dimension="d8", score=3, max=4, fix="define jargon"),
        ],
        findings=[
            Finding(severity="major", dimension="d2",
                    rationale="thesis chain breaks",
                    suggested_fix="link claims"),
            Finding(severity="minor", dimension="d8",
                    rationale="undefined term",
                    suggested_fix="define jargon"),
        ],
    )
    narrative = Review(
        version_dir="thread.1",
        critic_id="narrative",
        scores=[
            Score(dimension="d1", score=5, max=5),
            Score(dimension="d2", score=None, max=6),
            Score(dimension="d3", score=None, max=4),
            Score(dimension="d4", score=None, max=6),
            Score(dimension="d5", score=None, max=6),
            Score(dimension="d6", score=None, max=5),
            Score(dimension="d7", score=None, max=4),
            Score(dimension="d8", score=None, max=4),
        ],
        findings=[],
    )
    market = Review(
        version_dir="thread.1",
        critic_id="market",
        scores=[
            Score(dimension="d1", score=None, max=5),
            Score(dimension="d2", score=None, max=6),
            Score(dimension="d3", score=4, max=4, critical=True,
                  fix="cite TAM source",
                  evidence_span="thread.1/doc.md:L80-L90"),
            Score(dimension="d4", score=None, max=6),
            Score(dimension="d5", score=None, max=6),
            Score(dimension="d6", score=3, max=5),
            Score(dimension="d7", score=None, max=4),
            Score(dimension="d8", score=None, max=4),
        ],
        critical_flags=[
            CriticalFlag(type="factual_error",
                         justification="TAM figure cited does not match source."),
        ],
    )
    return [general, narrative, market]


def test_aggregate_score_means():
    agg = aggregate(_three_critic_reviews())
    # d1 mean = (4+5)/2 = 4.5
    assert agg.score_means["d1"] == 4.5
    # d3 only has one non-null score (4)
    assert agg.score_means["d3"] == 4.0
    # d6 only has one non-null score (3)
    assert agg.score_means["d6"] == 3.0


def test_aggregate_rounded_scores():
    agg = aggregate(_three_critic_reviews())
    by_dim = {s.dimension: s for s in agg.scores}
    # 4.5 rounds to 4 with banker's rounding (Python round).
    assert by_dim["d1"].score == 4
    assert by_dim["d2"].score == 3
    assert by_dim["d3"].score == 4
    assert by_dim["d4"].score == 5
    assert by_dim["d5"].score == 4
    assert by_dim["d6"].score == 3
    assert by_dim["d7"].score == 3
    assert by_dim["d8"].score == 3


def test_aggregate_total_matches_rounded_sum():
    agg = aggregate(_three_critic_reviews())
    assert agg.total == sum(s.score for s in agg.scores if s.score is not None)


def test_aggregate_critical_flag_propagation():
    agg = aggregate(_three_critic_reviews())
    # The market critic's d3 has critical=True → aggregated d3 must
    # also be critical.
    d3 = next(s for s in agg.scores if s.dimension == "d3")
    assert d3.critical is True
    # Top-level critical flag propagated through dedup.
    assert any(cf.type == "factual_error" for cf in agg.critical_flags)


def test_aggregate_verdict_blocks_on_critical():
    agg = aggregate(_three_critic_reviews())
    assert agg.verdict == Verdict.BLOCK


def test_aggregate_verdict_advances_without_critical():
    reviews = _three_critic_reviews()
    # Strip the critical flag and per-dim critical to test the
    # score-only path.
    reviews[2].critical_flags = []
    for s in reviews[2].scores:
        s.critical = False
    agg = aggregate(reviews)
    # Total 29, threshold 28 → ADVANCE.
    assert agg.total >= agg.threshold
    assert agg.verdict == Verdict.ADVANCE


def test_aggregate_fix_union_dedup():
    # Two critics emit identical fixes for the same dim; aggregated fix
    # should appear once.
    a = _make_review(
        critic_id="a",
        scores=[Score(dimension="d", score=3, max=5, fix="same fix"),
                Score(dimension="e", score=None, max=5)],
    )
    b = _make_review(
        critic_id="b",
        scores=[Score(dimension="d", score=4, max=5, fix="same fix"),
                Score(dimension="e", score=2, max=5, fix="other fix")],
    )
    agg = aggregate([a, b])
    by_dim = {s.dimension: s for s in agg.scores}
    assert by_dim["d"].fix == "same fix"
    assert by_dim["e"].fix == "other fix"


def test_aggregate_fix_union_joins_distinct():
    a = _make_review(
        critic_id="a",
        scores=[Score(dimension="d", score=3, max=5, fix="fix A")],
    )
    b = _make_review(
        critic_id="b",
        scores=[Score(dimension="d", score=4, max=5, fix="fix B")],
    )
    agg = aggregate([a, b])
    assert agg.scores[0].fix == "fix A; fix B"


def test_aggregate_evidence_span_first_wins():
    a = _make_review(
        critic_id="a",
        scores=[Score(dimension="d", score=3, max=5,
                       evidence_span="thread.1/doc.md:L10-L20")],
    )
    b = _make_review(
        critic_id="b",
        scores=[Score(dimension="d", score=4, max=5,
                       evidence_span="thread.1/doc.md:L100-L120")],
    )
    agg = aggregate([a, b])
    assert agg.scores[0].evidence_span == "thread.1/doc.md:L10-L20"


def test_aggregate_findings_dedup():
    f = Finding(severity="major", dimension="d", rationale="x",
                suggested_fix="y")
    a = _make_review(critic_id="a", findings=[f])
    b = _make_review(critic_id="b", findings=[f])
    agg = aggregate([a, b])
    assert len(agg.findings) == 1


def test_aggregate_empty_raises():
    with pytest.raises(ValueError, match="at least one Review"):
        aggregate([])


def test_aggregate_mismatched_version_dir_raises():
    a = _make_review(version_dir="thread.1", critic_id="a")
    b = _make_review(version_dir="thread.2", critic_id="b")
    with pytest.raises(ValueError, match="version_dir"):
        aggregate([a, b])


def test_aggregate_inconsistent_max_raises():
    a = _make_review(
        critic_id="a",
        scores=[Score(dimension="d", score=3, max=5)],
    )
    b = _make_review(
        critic_id="b",
        scores=[Score(dimension="d", score=4, max=6)],
    )
    with pytest.raises(ValueError, match="inconsistent max"):
        aggregate([a, b])


def test_aggregate_picks_first_threshold():
    a = _make_review(critic_id="a", threshold=None)
    b = _make_review(critic_id="b", threshold=32)
    c = _make_review(critic_id="c", threshold=40)
    agg = aggregate([a, b, c])
    assert agg.threshold == 32


def test_aggregate_default_threshold_when_none():
    a = _make_review(
        critic_id="a",
        scores=[Score(dimension="d", score=3, max=5)],
        threshold=None,
    )
    agg = aggregate([a])
    # Defaults to sum of max — score 3, max 5, so threshold=5, total=3
    # → REVISE.
    assert agg.threshold == 5
    assert agg.verdict == Verdict.REVISE


# A sibling that owns no rubric dimension does not set the bar for one that
# does, wherever it sits in the list (issue #1726).
def _make_unscored_review(
    *, critic_id: str = "audit", threshold: int | None = None
) -> Review:
    return Review(
        version_dir="thread.1",
        critic_id=critic_id,
        scores=[],
        unscored=True,
        threshold=threshold,
    )


@pytest.mark.parametrize(
    "score, audit_threshold, verdict",
    [(3, 2, Verdict.REVISE), (4, 5, Verdict.ADVANCE)],
    ids=["audit-lower", "audit-higher"],
)
@pytest.mark.parametrize(
    "audit_first", [True, False], ids=["audit-first", "review-first"]
)
def test_aggregate_scoring_threshold_outranks_unscored(
    score, audit_threshold, verdict, audit_first
):
    review = _make_review(
        scores=[Score(dimension="d", score=score, max=5)], threshold=4
    )
    audit = _make_unscored_review(threshold=audit_threshold)

    agg = aggregate([audit, review] if audit_first else [review, audit])

    assert agg.threshold == 4
    assert agg.verdict == verdict


@pytest.mark.parametrize(
    "audit_first", [True, False], ids=["audit-first", "review-first"]
)
def test_aggregate_unscored_threshold_fills_in_for_scoring_reviews_without_one(
    audit_first,
):
    review = _make_review(threshold=None)
    audit = _make_unscored_review(threshold=3)

    agg = aggregate([audit, review] if audit_first else [review, audit])

    assert agg.threshold == 3
    assert agg.verdict == Verdict.ADVANCE


def test_aggregate_all_null_thresholds_fall_back_to_dimension_maxima():
    agg = aggregate([_make_unscored_review(), _make_review(threshold=None)])

    assert agg.threshold == 5
    assert agg.verdict == Verdict.REVISE


def test_aggregate_keeps_caller_order_within_scoring_and_unscored_groups():
    audit = _make_unscored_review(critic_id="audit", threshold=2)
    corpus_audit = _make_unscored_review(critic_id="corpus-audit", threshold=3)
    silent = _make_review(critic_id="a", threshold=None)
    b = _make_review(critic_id="b", threshold=4)
    c = _make_review(critic_id="c", threshold=5)

    assert aggregate([audit, corpus_audit, silent, b, c]).threshold == 4
    assert aggregate([corpus_audit, c, audit, b]).threshold == 5
    assert aggregate([audit, silent, corpus_audit]).threshold == 2
    assert aggregate([silent, corpus_audit, audit]).threshold == 3


def test_aggregate_all_null_dim_contributes_zero():
    a = _make_review(
        critic_id="a",
        scores=[
            Score(dimension="d1", score=3, max=5),
            Score(dimension="d2", score=None, max=5),
        ],
        threshold=4,
    )
    agg = aggregate([a])
    by_dim = {s.dimension: s for s in agg.scores}
    assert by_dim["d2"].score is None
    assert agg.total == 3


# ---------------------------------------------------------------------------
# Verdict — boundary cases
# ---------------------------------------------------------------------------


def _single_critic_aggregated(total: int, threshold: int, critical: bool):
    """Helper to build an aggregated review with the requested totals."""
    score = Score(dimension="d", score=total, max=max(total, 1),
                   critical=critical)
    review = Review(
        version_dir="thread.1",
        critic_id="x",
        scores=[score],
        threshold=threshold,
    )
    return aggregate([review])


def test_verdict_at_threshold_advances():
    agg = _single_critic_aggregated(total=32, threshold=32, critical=False)
    assert compute_verdict(agg) == Verdict.ADVANCE


def test_verdict_just_below_threshold_revises():
    agg = _single_critic_aggregated(total=31, threshold=32, critical=False)
    assert compute_verdict(agg) == Verdict.REVISE


def test_verdict_above_threshold_advances():
    agg = _single_critic_aggregated(total=35, threshold=32, critical=False)
    assert compute_verdict(agg) == Verdict.ADVANCE


def test_verdict_critical_short_circuits_at_threshold():
    agg = _single_critic_aggregated(total=32, threshold=32, critical=True)
    assert compute_verdict(agg) == Verdict.BLOCK


def test_verdict_critical_short_circuits_above_threshold():
    agg = _single_critic_aggregated(total=40, threshold=32, critical=True)
    assert compute_verdict(agg) == Verdict.BLOCK


def test_verdict_threshold_override():
    agg = _single_critic_aggregated(total=32, threshold=32, critical=False)
    # Override to a higher threshold.
    assert compute_verdict(agg, threshold=33) == Verdict.REVISE


def test_verdict_top_level_critical_flag_blocks():
    review = Review(
        version_dir="thread.1",
        critic_id="x",
        scores=[Score(dimension="d", score=40, max=40)],
        critical_flags=[
            CriticalFlag(type="factual_error", justification="oops"),
        ],
        threshold=32,
    )
    agg = aggregate([review])
    assert compute_verdict(agg) == Verdict.BLOCK


# ---------------------------------------------------------------------------
# End-to-end discovery + load + aggregate
# ---------------------------------------------------------------------------


def test_end_to_end_three_critic_run(tmp_path):
    """Worked example: write three sibling critic dirs, discover, load,
    aggregate, and verify the verdict."""
    (tmp_path / "thread.1").mkdir()
    for review in _three_critic_reviews():
        tag = review.critic_id
        _write_canonical(tmp_path / f"thread.1.{tag}", review)

    siblings = discover_critics(tmp_path / "thread.1")
    assert len(siblings) == 3
    reviews = [load_review(s) for s in siblings]
    agg = aggregate(reviews)
    # Same expectation as the in-memory aggregate test.
    assert agg.verdict == Verdict.BLOCK
    assert agg.total == sum(s.score for s in agg.scores if s.score is not None)


# ---------------------------------------------------------------------------
# Emphasis-tolerant scoring-table parsing (issue #912)
# ---------------------------------------------------------------------------

_SCORING_HEADER = (
    "| # | Dimension | Weight | Score | Justification |\n"
    "|---|---|---|---|---|\n"
)


def test_parse_memo_scoring_table_bare_digits():
    """The pre-#912 baseline: bare-digit Weight/Score cells parse fine."""
    text = _SCORING_HEADER + "| 1 | Recommendation clarity | 5 | 5 | ok |\n"
    scores = parse_memo_scoring_table(text)
    assert len(scores) == 1
    assert scores[0].dimension == "Recommendation clarity"
    assert scores[0].score == 5
    assert scores[0].max == 5


def test_parse_memo_scoring_table_bolded_score_not_dropped():
    """A fully-bolded Score cell must not silently vanish (issue #912)."""
    text = _SCORING_HEADER + "| 1 | Recommendation clarity | 5 | **5** | ok |\n"
    scores = parse_memo_scoring_table(text)
    assert len(scores) == 1
    assert scores[0].score == 5
    assert scores[0].max == 5


def test_parse_memo_scoring_table_bolded_weight_not_dropped():
    """A bolded Weight cell must not silently vanish either."""
    text = _SCORING_HEADER + "| 1 | Recommendation clarity | **5** | 4 | ok |\n"
    scores = parse_memo_scoring_table(text)
    assert len(scores) == 1
    assert scores[0].score == 4
    assert scores[0].max == 5


def test_parse_memo_scoring_table_single_and_double_asterisk_and_underscore():
    """``*5*``, ``**5**``, and ``__5__`` all normalize to the bare value."""
    text = (
        _SCORING_HEADER
        + "| 1 | dim1 | 5 | *5* | ok |\n"
        + "| 2 | dim2 | 5 | **4** | ok |\n"
        + "| 3 | dim3 | 5 | __3__ | ok |\n"
    )
    scores = parse_memo_scoring_table(text)
    assert [s.score for s in scores] == [5, 4, 3]


def test_parse_memo_scoring_table_bolded_null_variants():
    """Bolded ``null``/``N/A``/``-`` score cells still map to ``None``."""
    text = (
        _SCORING_HEADER
        + "| 1 | dim1 | 5 | **null** | not owned |\n"
        + "| 2 | dim2 | 5 | *N/A* | not owned |\n"
        + "| 3 | dim3 | 5 | __-__ | not owned |\n"
    )
    scores = parse_memo_scoring_table(text)
    assert all(s.score is None for s in scores)
    assert len(scores) == 3


def test_parse_memo_scoring_table_mixed_bare_and_bolded_rows():
    """A table with some bare rows and some bolded rows parses every row."""
    text = (
        _SCORING_HEADER
        + "| 1 | dim1 | 5 | 5 | ok |\n"
        + "| 2 | dim2 | 5 | **3** | ok |\n"
        + "| 3 | dim3 | **5** | **4** | ok |\n"
    )
    scores = parse_memo_scoring_table(text)
    assert [s.score for s in scores] == [5, 3, 4]
    assert [s.max for s in scores] == [5, 5, 5]


def test_parse_memo_scoring_table_header_row_still_rejected():
    """The header row itself (Weight/Score as words) never parses as data."""
    scores = parse_memo_scoring_table(_SCORING_HEADER)
    assert scores == []


def test_parse_memo_verdict_total_bolded_value():
    """``**Total**: **44**/44`` (value-bolded) parses the same as bare."""
    assert parse_memo_verdict_total("**Total**: **44**/44") == (44, 44)
    assert parse_memo_verdict_total("Total: 41/44") == (41, 44)


def test_parse_memo_verdict_decision_bolded_value():
    """``Decision: `advance: **true**` `` (value-bolded) parses correctly."""
    assert parse_memo_verdict_decision("Decision: `advance: **true**`") is True
    assert parse_memo_verdict_decision("Decision: advance: false") is False


def test_parse_memo_verdict_threshold_label_first():
    """A cutoff stated label-first: ``threshold ≥39``, ``advance threshold: 35``."""
    assert parse_memo_verdict_threshold(
        "**Total: 40 / 44** (threshold ≥39, customer-facing tier)"
    ) == 39
    assert parse_memo_verdict_threshold(
        "**Total: 39 / 44** (rubric `anvil-essay-v1`, advance threshold ≥35)"
    ) == 35
    assert parse_memo_verdict_threshold("Total **44/44** (threshold >= 35)") == 35
    assert parse_memo_verdict_threshold("**Advance threshold**: 39") == 39


def test_parse_memo_verdict_threshold_number_first():
    """A cutoff stated number-first; the operator describes the total."""
    assert parse_memo_verdict_threshold(
        "Total **43/44** (≥ 35 advance threshold)"
    ) == 35
    assert parse_memo_verdict_threshold(
        "Total **33/44** (< 35 advance threshold)"
    ) == 35
    assert parse_memo_verdict_threshold(
        "**Total **44/44** (≥ 39 audit-grade threshold)"
    ) == 39


@pytest.mark.parametrize(
    "text",
    [
        # No cutoff stated (the threshold-less legacy shapes).
        "**Total**: 35 / 40\n**Decision**: advance: true\n",
        "**Total**: 41/44. Advance: true.**",
        # "threshold" as an identifier, a heading or ordinary prose.
        "`bridge_threshold_floor=t_scp`",
        "quorum intersection + Byzantine threshold — at `:92–94`",
        "total is above threshold and there are zero unresolved",
        'is the SCP safety threshold" — §Threshold authorization',
        "The **threshold-floor invariant** `t \\geq t_{",
        # A threshold that is not the advance cutoff.
        "Quorum threshold: 4 of 9",
        "Quorum required to advance (threshold ≥4 of 9).",
        "placeholder scan passed (threshold: 0)",
        # Only whole points count as a cutoff.
        "advance threshold ≥80%",
        "advance threshold: 39.5.",
        "advance threshold is 39.5 points",
        "advance threshold is 3 of 9",
        "advance threshold is 39%",
        "39.5 advance threshold",
    ],
)
def test_parse_memo_verdict_threshold_ignores_unlabeled_numbers(text):
    assert parse_memo_verdict_threshold(text) is None


def test_parse_memo_verdict_threshold_requires_a_single_cutoff():
    # Stated twice with the same value: unambiguous.
    assert parse_memo_verdict_threshold("advance threshold ≥35 (threshold ≥ 35)") == 35
    assert parse_memo_verdict_threshold("advance threshold ≥35 (threshold ≥ 39)") is None
    # Two different cutoffs: which one applies is not decidable.
    assert (
        parse_memo_verdict_threshold(
            "(threshold ≥39, customer-facing tier) — the general-work "
            "threshold ≥35 does not apply here"
        )
        is None
    )
