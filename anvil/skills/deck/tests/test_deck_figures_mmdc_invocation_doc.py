"""Doc-pin tests for the canonical ``mmdc`` invocation in ``deck-figures``
and ``slides-figures`` (issue #545, issue #1769).

The two figurer commands document an identical ``mmdc`` shell-out for
rendering Mermaid diagrams to PNG. Issue #545 surfaced that the
documented flag set (``--width 1600 --height 900``) is **insufficient**
on its own — those are mmdc's *viewport* dimensions, not the output
canvas; mmdc crops the PNG to the diagram's intrinsic bbox, so a sparse
``flowchart LR`` produces a wide-thin strip regardless of viewport.

The load-bearing fix is ``--scale 2`` (which doubles SVG pixel density
before PNG conversion, taking a 784×102 thin strip to 1568×204 — legible
at the deck theme's ``max-height`` cap).

Issue #1769 then showed the viewport flags are version-specific: Mermaid
CLI 12 removed ``--width`` / ``--height`` and rejects them with ``error:
unknown option '--width'``. Each command therefore documents one labelled
command per verified CLI major. This module pins:

1. Both ``deck-figures.md`` and ``slides-figures.md`` document the
   canonical mmdc invocation with ``--scale 2`` present.
2. The version-independent flag set (``--input`` / ``--output`` /
   ``--scale 2`` / ``--backgroundColor white`` /
   ``-c anvil/lib/figures/mermaid-theme.json``) appears in both the
   11.x and the 12.x command.
3. The 11.x command carries the viewport flags (``--width 1600`` /
   ``--height 900``); the 12.x command carries neither them nor ``--size``
   (a fixed output size, which the figure-legibility gate does not
   assume), and each command names the CLI major it applies to.
4. Both commands carry the issue-#545 orientation guidance: prefer
   ``flowchart TB`` over ``flowchart LR`` for cyclic / dense diagrams.
5. The shared Python wrapper ``render_mermaid_to_png`` is documented as
   the preferred call path, the one that picks the sizing flags.
6. No shipped ``mmdc`` example passes ``--width`` / ``--height`` without
   naming the 11.x CLI it applies to (figurer commands and both
   ``marp-renderer.md`` assets).

Substring-presence only, no subprocess, no real ``mmdc``. Follows the
precedent of ``test_deck_outline_command_doc.py``.

Deck-distinct filename per the #58 packaging convention.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from anvil.lib.render import MMDC_VERIFIED_VERSIONS
from anvil.lib.testing import read_text as _read

_HERE = Path(__file__).resolve().parent
_REPO_ROOT = _HERE.parents[3]

DECK_FIGURES = _REPO_ROOT / "anvil" / "skills" / "deck" / "commands" / "deck-figures.md"
SLIDES_FIGURES = (
    _REPO_ROOT / "anvil" / "skills" / "slides" / "commands" / "slides-figures.md"
)
DECK_RENDERER = _REPO_ROOT / "anvil" / "skills" / "deck" / "assets" / "marp-renderer.md"
SLIDES_RENDERER = (
    _REPO_ROOT / "anvil" / "skills" / "slides" / "assets" / "marp-renderer.md"
)

FIGURER_DOCS = (DECK_FIGURES, SLIDES_FIGURES)
ALL_MMDC_DOCS = (DECK_FIGURES, SLIDES_FIGURES, DECK_RENDERER, SLIDES_RENDERER)


# The flags every version of the documented invocation carries. Each
# substring must appear in the mmdc invocation blocks of BOTH commands so
# the deck and slides skills stay in lockstep.
SHARED_MMDC_FLAGS = (
    "--input figures/src/<name>.mmd",
    "--output figures/<name>.png",
    "--scale 2",
    "--backgroundColor white",
    "-c anvil/lib/figures/mermaid-theme.json",
)

# The viewport flags only Mermaid CLI 11.x accepts.
LEGACY_11_X_MMDC_FLAGS = ("--width 1600", "--height 900")


def _mmdc_blocks(body: str) -> list[tuple[int, str]]:
    """``(position, content)`` of every fenced ``bash`` block whose command
    is an ``mmdc`` invocation."""
    return [
        (match.start(1), match.group(1))
        for match in re.finditer(r"```bash\n(.*?)```", body, flags=re.S)
        if re.search(r"^\s*mmdc\s", match.group(1), flags=re.M)
    ]


def _command(block: str) -> str:
    """The block without its comment lines, so prose cannot match a flag."""
    return "\n".join(
        line for line in block.splitlines() if not line.lstrip().startswith("#")
    )


def test_deck_figures_file_exists() -> None:
    assert DECK_FIGURES.exists(), f"deck-figures.md missing at {DECK_FIGURES}"


def test_slides_figures_file_exists() -> None:
    assert SLIDES_FIGURES.exists(), f"slides-figures.md missing at {SLIDES_FIGURES}"


@pytest.mark.parametrize("doc", FIGURER_DOCS, ids=["deck", "slides"])
def test_figurer_docs_pin_the_flag_set_per_cli_major(doc: Path) -> None:
    """One labelled command per verified CLI major, in order (issue #1769)."""
    blocks = _mmdc_blocks(_read(doc))
    assert len(blocks) == 2, (
        f"{doc.name} should document exactly two mmdc commands (11.x and "
        f"12.x); found {len(blocks)}"
    )
    block_11, block_12 = (_command(block) for _, block in blocks)

    for flag in SHARED_MMDC_FLAGS:
        for label, block in (("11.x", block_11), ("12.x", block_12)):
            assert flag in block, (
                f"{doc.name} {label} mmdc command is missing canonical flag "
                f"{flag!r}. The fix for issue #545 adds --scale 2 to the "
                "documented invocation; the rest of the flag set must be "
                "preserved (the fix adds flags, it does not remove them)."
            )

    assert "11.x" in blocks[0][1] and "12.x" in blocks[1][1], (
        f"{doc.name}: each mmdc command must name the Mermaid CLI major it "
        "applies to (issue #1769)"
    )
    for flag in LEGACY_11_X_MMDC_FLAGS:
        assert flag in block_11, (
            f"{doc.name} 11.x mmdc command is missing viewport flag {flag!r}"
        )
        assert flag not in block_12, (
            f"{doc.name} 12.x mmdc command passes {flag!r}: Mermaid CLI 12 "
            "rejects it with `error: unknown option` (issue #1769)"
        )
    # A fixed output size is not the documented default on any major.
    assert "--size" not in block_11 and "--size" not in block_12
    for version in MMDC_VERIFIED_VERSIONS:
        assert version in _read(doc), (
            f"{doc.name} should name verified Mermaid CLI release {version}"
        )


@pytest.mark.parametrize("doc", ALL_MMDC_DOCS, ids=["deck", "slides", "deck-asset", "slides-asset"])
def test_no_unlabelled_legacy_viewport_command(doc: Path) -> None:
    """Every ``mmdc`` example that passes ``--width`` / ``--height`` names
    the 11.x CLI it applies to, so it is never copied onto a 12.x install."""
    assert doc.exists(), f"missing {doc}"
    blocks = _mmdc_blocks(_read(doc))
    assert blocks, f"{doc.name} documents no mmdc command"
    for _, block in blocks:
        if re.search(r"--(?:width|height)\b", _command(block)):
            assert "11.x" in block, (
                f"{doc.name} ships an mmdc command with --width/--height "
                "that does not say it is for Mermaid CLI 11.x; CLI 12 "
                "rejects those flags (issue #1769)"
            )


@pytest.mark.parametrize("doc", FIGURER_DOCS, ids=["deck", "slides"])
def test_figurer_docs_explain_the_cli_version_difference(doc: Path) -> None:
    body = _read(doc)
    assert "#1769" in body, f"{doc.name} should reference issue #1769"
    assert "mmdc --version" in body, (
        f"{doc.name} should tell a shell-driven figurer to check "
        "`mmdc --version` before choosing a command"
    )
    assert "--size" in body, (
        f"{doc.name} should explain what --size does on CLI 12"
    )


def test_deck_figures_documents_scale_rationale() -> None:
    """The doc must explain WHY ``--scale 2`` is required (it is not just
    a stylistic preference — it is the legibility fix for the viewport /
    canvas mismatch in mmdc)."""
    body = _read(DECK_FIGURES)
    # Anchor on issue number + the core diagnostic phrase.
    assert "#545" in body, "deck-figures.md should reference issue #545"
    assert "viewport" in body.lower(), (
        "deck-figures.md should explain --scale by noting that --width/--height "
        "set the *viewport*, not the output canvas (the issue-#545 root cause)."
    )


def test_slides_figures_documents_scale_rationale() -> None:
    body = _read(SLIDES_FIGURES)
    assert "#545" in body, "slides-figures.md should reference issue #545"
    assert "viewport" in body.lower(), (
        "slides-figures.md should explain --scale by noting that --width/--height "
        "set the *viewport*, not the output canvas (the issue-#545 root cause)."
    )


def test_deck_figures_documents_orientation_guidance() -> None:
    """The doc must carry the TB-over-LR orientation guidance for cyclic
    / dense flowcharts (the authoring fix that ``--scale 2`` alone does
    not provide)."""
    body = _read(DECK_FIGURES)
    assert "flowchart TB" in body and "flowchart LR" in body, (
        "deck-figures.md should document the TB-over-LR orientation "
        "guidance for cyclic / dense flowcharts (issue #545)."
    )


def test_slides_figures_documents_orientation_guidance() -> None:
    body = _read(SLIDES_FIGURES)
    assert "flowchart TB" in body and "flowchart LR" in body, (
        "slides-figures.md should document the TB-over-LR orientation "
        "guidance for cyclic / dense flowcharts (issue #545)."
    )


@pytest.mark.parametrize("doc", FIGURER_DOCS, ids=["deck", "slides"])
def test_figurer_docs_present_python_wrapper_as_preferred_path(doc: Path) -> None:
    """The wrapper is the call path that picks the sizing flags for the
    installed CLI, so the docs present it first (issue #545 lib promotion,
    issue #1769)."""
    body = _read(doc)
    assert "render_mermaid_to_png" in body, (
        f"{doc.name} should reference the shared Python wrapper "
        "anvil.lib.render.render_mermaid_to_png (issue #545 lib promotion)."
    )
    blocks = _mmdc_blocks(body)
    assert blocks, f"{doc.name} documents no mmdc command"
    assert 0 <= body.find("render_mermaid_to_png") < blocks[0][0], (
        f"{doc.name} should introduce render_mermaid_to_png before the "
        "shell commands"
    )
