"""Unit tests for the reader-flow recurrence measure (issue #1419) and its
multi-read union (issue #1441)."""

from __future__ import annotations

from anvil.skills.paper.lib.readerflow_recurrence import recurrence, union_findings


def f(span, severity="minor", dim="7"):
    return {"severity": severity, "dimension": dim, "evidence_span": span}


def test_exact_match():
    r = recurrence([f("cites design A (Section 5) before Section 5")],
                   [f("cites design A (Section 5) before Section 5")])
    assert r == {"prior_total": 1, "recurring": 1, "share": 1.0}


def test_near_match_whitespace_and_case():
    r = recurrence([f("the intro says five words")],
                   [f("The intro  says\nFive words.")])
    assert r["recurring"] == 1


def test_no_match():
    r = recurrence([f("abstract 2.70/4.11")], [f("Fig 3 placement far from text")])
    assert r == {"prior_total": 1, "recurring": 0, "share": 0.0}


def test_containment_requires_same_dimension():
    prior = [f("Table 6", dim="7")]
    cur_same = [f("Table 6 lists six rows but intro says five", dim="7")]
    cur_other = [f("Table 6 lists six rows but intro says five", dim="3")]
    assert recurrence(prior, cur_same)["recurring"] == 1
    assert recurrence(prior, cur_other)["recurring"] == 0


def test_nit_excluded_from_prior_total():
    r = recurrence([f("a b c", "nit"), f("x y z", "major")], [f("x y z")])
    assert r == {"prior_total": 1, "recurring": 1, "share": 1.0}


def test_empty_or_all_nit_prior_returns_none():
    assert recurrence([], [f("a")]) is None
    assert recurrence([f("a", "nit")], [f("a")]) is None


def test_one_to_one_matching():
    prior = [f("same span here"), f("same span here")]
    r = recurrence(prior, [f("same span here")])
    assert r["prior_total"] == 2 and r["recurring"] == 1 and r["share"] == 0.5


def test_span_reordering_in_lists():
    prior = [f("alpha beta gamma"), f("delta epsilon zeta")]
    cur = [f("delta epsilon zeta"), f("unrelated"), f("alpha beta gamma")]
    assert recurrence(prior, cur)["recurring"] == 2


def test_missing_span_never_matches():
    assert recurrence([f(None)], [f(None)])["recurring"] == 0


def test_accepts_finding_models():
    from anvil.lib.review_schema import Finding

    mk = lambda s: Finding(severity="minor", dimension="7", evidence_span=s,
                           rationale="r", suggested_fix="x")
    assert recurrence([mk("abc def")], [mk("abc def")])["share"] == 1.0


def spans(union):
    return [x["evidence_span"] for x in union]


def test_union_disjoint_reads_appends_in_order():
    reads = [[f("alpha one"), f("alpha two")], [f("beta one"), f("beta two")]]
    assert spans(union_findings(reads)) == ["alpha one", "alpha two", "beta one", "beta two"]


def test_union_fully_overlapping_reads_keep_the_first_read():
    reads = [[f("alpha one"), f("alpha two")], [f("Alpha  One."), f("alpha two")]]
    union = union_findings(reads)
    assert spans(union) == ["alpha one", "alpha two"]
    assert union[0] is reads[0][0]


def test_union_consumes_a_member_once_per_read():
    reads = [[f("same span here")], [f("same span here"), f("same span here")]]
    assert len(union_findings(reads)) == 2


def test_union_consumption_resets_for_the_next_read():
    reads = [[f("same span here")], [f("same span here")], [f("same span here")]]
    assert len(union_findings(reads)) == 1


def test_union_matches_members_added_by_an_earlier_read():
    reads = [[f("alpha one")], [f("beta one")], [f("beta one"), f("gamma one")]]
    assert spans(union_findings(reads)) == ["alpha one", "beta one", "gamma one"]


def test_union_matches_only_against_the_union_at_the_start_of_the_read():
    reads = [[f("alpha one")], [f("beta one"), f("beta one")]]
    assert len(union_findings(reads)) == 3


def test_union_matches_the_first_unused_member():
    reads = [[f("alpha beta gamma"), f("alpha beta delta")],
             [f("alpha beta"), f("alpha beta gamma")]]
    assert spans(union_findings(reads)) == [
        "alpha beta gamma", "alpha beta delta", "alpha beta gamma"]


def test_union_excludes_nits_on_both_sides():
    reads = [[f("alpha one", "nit"), f("alpha two", "major")],
             [f("alpha two", "nit"), f("beta one", "nit"), f("beta two", "minor")]]
    union = union_findings(reads)
    assert [(x["evidence_span"], x["severity"]) for x in union] == [
        ("alpha two", "major"), ("beta two", "minor")]


def test_union_empty_inputs():
    assert union_findings([]) == []
    assert union_findings([[]]) == []
    assert union_findings([[], []]) == []
    assert union_findings([[f("a", "nit")], []]) == []


def test_union_is_deterministic_for_a_read_order():
    a, b, c = [f("alpha one")], [f("beta one"), f("alpha one")], [f("gamma one")]
    assert union_findings([list(a), list(b), list(c)]) == union_findings([a, b, c])
    assert spans(union_findings([a, b, c])) == ["alpha one", "beta one", "gamma one"]
    assert spans(union_findings([c, b, a])) == ["gamma one", "beta one", "alpha one"]


def test_union_feeds_recurrence():
    u1 = union_findings([[f("alpha one"), f("alpha two")], [f("alpha two"), f("alpha three")]])
    u2 = union_findings([[f("alpha one"), f("alpha four")]])
    assert recurrence(u1, u2) == {"prior_total": 3, "recurring": 1, "share": 0.333}
    assert recurrence(union_findings([[]]), u2) is None


def test_union_accepts_finding_models():
    from anvil.lib.review_schema import Finding

    mk = lambda s: Finding(severity="minor", dimension="7", evidence_span=s,
                           rationale="r", suggested_fix="x")
    union = union_findings([[mk("abc def")], [mk("abc def"), mk("ghi jkl")]])
    assert len(union) == 2
