"""Regression armor for the ``anvil.lib.marp_lint`` promotion (issue #318).

One narrow guard:

1. **Import smoke**: ``from anvil.lib.marp_lint import …`` exposes the full
   public surface — every name in the module's ``__all__``. Mirrors
   ``tests/lib/test_lib_imports.py``'s pattern. Catches a future regression
   where the module gets accidentally removed, re-located, or has a public
   name dropped.

The skill-side re-export modules the promotion left behind were removed
(issue #1620), so ``anvil.lib.marp_lint`` is the lint's only import path and
there is no second route left to pin an identity guard to.

The deck-side and slides-side fixture-driven test cases are NOT duplicated
here — they're already covered exhaustively under
``anvil/skills/{deck,slides}/tests/``, which import this same module.
"""

from __future__ import annotations


def test_anvil_lib_marp_lint_imports() -> None:
    """``from anvil.lib.marp_lint import …`` succeeds for the full surface."""
    from anvil.lib import marp_lint
    from anvil.lib.marp_lint import (  # noqa: F401
        Finding,
        Geometry,
        LintResult,
        PORTED_RULES,
        ThemeCapacityContract,
        UPSTREAM_SHA,
        geometry_from_theme_contract,
        geometry_from_theme_css,
        lint_deck,
        lint_source,
    )

    # Public surface sanity: the constants advertise the expected rule set.
    assert "slide-content-overflow" in PORTED_RULES
    assert "figure-italic-supporting-line-too-long" in PORTED_RULES
    assert "inline-display-style-dropped" in PORTED_RULES
    assert isinstance(UPSTREAM_SHA, str) and len(UPSTREAM_SHA) >= 7

    # Issue #622 — the CSS-flex-awareness cost factor is a public Geometry
    # field with the documented default.
    assert hasattr(Geometry(), "flex_container_cost_factor")
    assert Geometry().flex_container_cost_factor == 0.5

    # ``__all__`` is the public surface: it advertises exactly the names
    # imported above (the #1151 theme-capacity trio included), and every
    # advertised name resolves on the module, so a consumer's
    # ``from anvil.lib.marp_lint import *`` cannot fail on a dangling entry.
    assert sorted(marp_lint.__all__) == [
        "Finding",
        "Geometry",
        "LintResult",
        "PORTED_RULES",
        "ThemeCapacityContract",
        "UPSTREAM_SHA",
        "geometry_from_theme_contract",
        "geometry_from_theme_css",
        "lint_deck",
        "lint_source",
    ]
    assert [name for name in marp_lint.__all__ if not hasattr(marp_lint, name)] == []
