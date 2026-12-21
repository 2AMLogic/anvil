"""Tests for the shared ``anvil-lint-disable`` parser (issue #1614).

``anvil/lib/lint_disable.py`` holds the one definition of the
``<!-- anvil-lint-disable: <rules> -->`` directive regex and the two
line-placement models the deterministic lints use. This module tests the
shared primitive directly. Every converted lint keeps its own behavioral
coverage through its public entry point (``test_rhetoric_lint.py``,
``test_render_gate_memo.py``, ``test_numeric_consistency.py``,
``test_pending_marker.py``, ``test_audience_check.py``,
``test_reader_flow_lint.py``, ``test_parity.py``, the memo skill suites),
which continues to pass against the now-imported functions.

The two models are deliberately NOT merged: for ``directive / blank line
/ claim`` the next-content model suppresses the claim and the next-line
model does not. ``TestModelsDiffer`` pins that.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from anvil.lib.lint_disable import (
    LINT_DISABLE_RE,
    disabled_lines_next_content,
    disabled_lines_next_line,
)

ROOT = Path(__file__).resolve().parents[2]

RULE = "some_rule"
DIRECTIVE = f"<!-- anvil-lint-disable: {RULE} -->"
OTHER = "<!-- anvil-lint-disable: other_rule -->"

# The wider form ``anvil/lib/audience_check.py`` owns: an HTML comment OR a
# LaTeX ``%`` comment running to end of line. Restated here so the
# ``pattern=`` seam is tested without importing a private name.
LATEX_AWARE_RE = re.compile(
    r"(?:<!--|%)\s*anvil-lint-disable:\s*(?P<rules>[a-zA-Z0-9_,\- ]+?)\s*(?:-->|$)",
)


def _src(*lines: str) -> str:
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# The directive regex
# ---------------------------------------------------------------------------


class TestDirectiveRegex:
    def test_captures_a_single_rule(self) -> None:
        m = LINT_DISABLE_RE.search(DIRECTIVE)
        assert m is not None
        assert m.group("rules") == RULE

    def test_captures_a_comma_separated_list(self) -> None:
        m = LINT_DISABLE_RE.search("<!-- anvil-lint-disable: a_rule, b-rule,c3 -->")
        assert m is not None
        assert m.group("rules") == "a_rule, b-rule,c3"

    def test_tolerates_missing_and_extra_whitespace(self) -> None:
        assert LINT_DISABLE_RE.search("<!--anvil-lint-disable:x-->") is not None
        assert LINT_DISABLE_RE.search("<!--   anvil-lint-disable:   x   -->") is not None

    def test_matches_anywhere_on_a_line(self) -> None:
        """Unanchored, unlike ``marp_lint``'s whole-line per-slide directive."""
        m = LINT_DISABLE_RE.search(f"claim text {DIRECTIVE} more text")
        assert m is not None
        assert m.group(0) == DIRECTIVE

    def test_is_case_sensitive(self) -> None:
        assert LINT_DISABLE_RE.search("<!-- ANVIL-LINT-DISABLE: x -->") is None

    def test_rejects_the_latex_comment_form(self) -> None:
        assert LINT_DISABLE_RE.search("% anvil-lint-disable: x") is None

    def test_rejects_other_disable_directives(self) -> None:
        assert (
            LINT_DISABLE_RE.search("<!-- anvil-figure-legibility-disable: x -->")
            is None
        )

    @pytest.mark.parametrize(
        "model", [disabled_lines_next_content, disabled_lines_next_line]
    )
    @pytest.mark.parametrize("listing", [" ", ",", " , ,"])
    def test_an_empty_rule_list_names_no_rule(self, model, listing: str) -> None:
        """The regex admits it; no rule name, including ``""``, matches it."""
        src = _src(f"<!-- anvil-lint-disable:{listing}-->", "claim")
        assert LINT_DISABLE_RE.search(src) is not None
        assert model(src, RULE) == frozenset()
        assert model(src, "") == frozenset()


# ---------------------------------------------------------------------------
# Next-content model: same line, or a standalone directive reaches the next
# non-blank, non-directive line
# ---------------------------------------------------------------------------


class TestNextContentModel:
    def test_directive_after_content_suppresses_only_its_line(self) -> None:
        src = _src(f"claim {DIRECTIVE}", "next claim")
        assert disabled_lines_next_content(src, RULE) == {1}

    def test_directive_before_content_suppresses_only_its_line(self) -> None:
        src = _src(f"{DIRECTIVE} claim", "next claim")
        assert disabled_lines_next_content(src, RULE) == {1}

    def test_standalone_directive_reaches_the_next_line(self) -> None:
        src = _src(DIRECTIVE, "claim", "later claim")
        assert disabled_lines_next_content(src, RULE) == {1, 2}

    def test_surrounding_whitespace_keeps_a_directive_standalone(self) -> None:
        src = _src(f"   {DIRECTIVE}  \t", "claim")
        assert disabled_lines_next_content(src, RULE) == {1, 2}

    def test_standalone_directive_skips_blank_lines(self) -> None:
        src = _src(DIRECTIVE, "", "   ", "claim", "later claim")
        assert disabled_lines_next_content(src, RULE) == {1, 4}

    def test_standalone_directive_skips_other_directive_lines(self) -> None:
        src = _src(DIRECTIVE, OTHER, "claim")
        assert disabled_lines_next_content(src, RULE) == {1, 3}
        assert disabled_lines_next_content(src, "other_rule") == {2, 3}

    def test_a_line_carrying_any_directive_counts_as_a_directive_line(self) -> None:
        """The skip is "contains a directive", not "is only a directive"."""
        src = _src(DIRECTIVE, f"prose {OTHER}", "claim")
        assert disabled_lines_next_content(src, RULE) == {1, 3}

    def test_standalone_directive_at_end_of_source(self) -> None:
        src = _src("claim", DIRECTIVE)
        assert disabled_lines_next_content(src, RULE) == {2}

    def test_two_directives_on_one_line_are_inline_to_each_other(self) -> None:
        src = _src(f"{DIRECTIVE} {OTHER}", "claim")
        assert disabled_lines_next_content(src, RULE) == {1}
        assert disabled_lines_next_content(src, "other_rule") == {1}

    def test_comma_separated_list_names_each_rule(self) -> None:
        src = _src("<!-- anvil-lint-disable: other_rule, some_rule -->", "claim")
        assert disabled_lines_next_content(src, RULE) == {1, 2}
        assert disabled_lines_next_content(src, "other_rule") == {1, 2}

    def test_directive_for_another_rule_suppresses_nothing(self) -> None:
        src = _src(OTHER, "claim")
        assert disabled_lines_next_content(src, RULE) == frozenset()

    def test_rule_names_match_whole_tokens(self) -> None:
        src = _src("<!-- anvil-lint-disable: some_rule_extended -->", "claim")
        assert disabled_lines_next_content(src, RULE) == frozenset()

    def test_any_of_several_rules_activates_a_directive(self) -> None:
        src = _src(f"a {DIRECTIVE}", "b", f"c {OTHER}", "d")
        assert disabled_lines_next_content(src, RULE, "other_rule") == {1, 3}
        assert disabled_lines_next_content(src, "absent", "other_rule") == {3}
        assert disabled_lines_next_content(src, *(RULE, "other_rule")) == {1, 3}

    def test_no_rules_suppresses_nothing(self) -> None:
        assert disabled_lines_next_content(_src(DIRECTIVE, "claim")) == frozenset()

    def test_accepts_presplit_lines(self) -> None:
        assert disabled_lines_next_content([DIRECTIVE, "", "claim"], RULE) == {1, 3}

    def test_custom_pattern_is_used_for_matching_and_for_the_skip(self) -> None:
        src = _src("% anvil-lint-disable: some_rule", "% anvil-lint-disable: x", "claim")
        assert disabled_lines_next_content(src, RULE) == frozenset()
        assert disabled_lines_next_content(src, RULE, pattern=LATEX_AWARE_RE) == {1, 3}

    def test_returns_a_frozenset(self) -> None:
        assert isinstance(disabled_lines_next_content(DIRECTIVE, RULE), frozenset)
        assert isinstance(disabled_lines_next_content("", RULE), frozenset)


# ---------------------------------------------------------------------------
# Next-line model: a directive on line L suppresses lines L and L+1
# ---------------------------------------------------------------------------


class TestNextLineModel:
    def test_standalone_directive_suppresses_its_line_and_the_next(self) -> None:
        src = _src("before", DIRECTIVE, "claim", "later claim")
        assert disabled_lines_next_line(src, RULE) == {2, 3}

    def test_inline_directive_also_reaches_the_next_line(self) -> None:
        src = _src(f"claim {DIRECTIVE}", "next claim", "later claim")
        assert disabled_lines_next_line(src, RULE) == {1, 2}

    def test_does_not_skip_blank_lines(self) -> None:
        src = _src(DIRECTIVE, "", "claim")
        assert disabled_lines_next_line(src, RULE) == {1, 2}

    def test_does_not_skip_other_directive_lines(self) -> None:
        src = _src(DIRECTIVE, OTHER, "claim")
        assert disabled_lines_next_line(src, RULE) == {1, 2}

    def test_directive_on_the_last_line_suppresses_that_line(self) -> None:
        src = _src("claim", "claim", DIRECTIVE)
        assert disabled_lines_next_line(src, RULE) & {1, 2, 3} == {3}

    def test_comma_separated_list_names_each_rule(self) -> None:
        src = _src("<!-- anvil-lint-disable: other_rule , some_rule -->", "claim")
        assert disabled_lines_next_line(src, RULE) == {1, 2}

    def test_directive_for_another_rule_suppresses_nothing(self) -> None:
        assert disabled_lines_next_line(_src(OTHER, "claim"), RULE) == frozenset()

    def test_any_of_several_rules_activates_a_directive(self) -> None:
        src = _src(DIRECTIVE, "b", "c", OTHER, "e")
        assert disabled_lines_next_line(src, RULE, "other_rule") == {1, 2, 4, 5}

    def test_no_rules_suppresses_nothing(self) -> None:
        assert disabled_lines_next_line(_src(DIRECTIVE, "claim")) == frozenset()

    def test_accepts_presplit_lines(self) -> None:
        """``reader_flow_lint`` numbers a flattened multi-file line stream."""
        assert disabled_lines_next_line(["a", DIRECTIVE, "b", "c"], RULE) == {2, 3}

    def test_custom_pattern_honors_the_latex_comment_form(self) -> None:
        src = _src("text % anvil-lint-disable: some_rule", "claim")
        assert disabled_lines_next_line(src, RULE) == frozenset()
        assert disabled_lines_next_line(src, RULE, pattern=LATEX_AWARE_RE) == {1, 2}

    def test_returns_a_frozenset(self) -> None:
        assert isinstance(disabled_lines_next_line(DIRECTIVE, RULE), frozenset)
        assert isinstance(disabled_lines_next_line("", RULE), frozenset)


# ---------------------------------------------------------------------------
# The two models are different contracts
# ---------------------------------------------------------------------------


class TestModelsDiffer:
    def test_directive_blank_claim(self) -> None:
        """Merging the models would change what existing directives suppress."""
        src = _src(DIRECTIVE, "", "claim")
        claim_line = 3
        assert claim_line in disabled_lines_next_content(src, RULE)
        assert claim_line not in disabled_lines_next_line(src, RULE)

    def test_inline_directive_then_claim(self) -> None:
        src = _src(f"first claim {DIRECTIVE}", "second claim")
        second_claim_line = 2
        assert second_claim_line not in disabled_lines_next_content(src, RULE)
        assert second_claim_line in disabled_lines_next_line(src, RULE)

    @pytest.mark.parametrize(
        "model", [disabled_lines_next_content, disabled_lines_next_line]
    )
    def test_both_agree_on_directive_directly_above_a_claim(self, model) -> None:
        assert model(_src(DIRECTIVE, "claim"), RULE) == {1, 2}


# ---------------------------------------------------------------------------
# One definition, not N mirrored copies
# ---------------------------------------------------------------------------


def test_directive_regex_is_defined_in_one_place() -> None:
    """A new lint imports the shared regex instead of copying the literal.

    Before #1614 seven modules each defined this pattern and held the
    "mirrors exactly" invariant by comment. The two other definitions are
    different contracts and stay: ``audience_check`` also accepts the
    LaTeX ``%`` form (and passes its pattern to the shared next-line
    function), and ``marp_lint`` anchors the directive to a whole line and
    collects rules per slide.
    """
    literal = r"anvil-lint-disable:\s*(?P<rules>"
    defining = sorted(
        p.relative_to(ROOT).as_posix()
        for p in (ROOT / "anvil").rglob("*.py")
        if literal in p.read_text(encoding="utf-8")
    )
    assert defining == [
        "anvil/lib/audience_check.py",
        "anvil/lib/lint_disable.py",
        "anvil/lib/marp_lint.py",
    ], (
        "an anvil-lint-disable regex literal was added outside "
        "anvil/lib/lint_disable.py; import LINT_DISABLE_RE (or pass a wider "
        "pattern= to the shared functions) instead of copying it"
    )
