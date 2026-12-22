r"""Tests for ``anvil/lib/tex_includes.py`` (issue #643).

Covers the acceptance criteria + test plan from the issue:

- ``.tex`` extension defaulting: ``\input{x}`` → ``x.tex``;
  ``\input{x.tex}`` stays ``x.tex`` (no ``.tex.tex`` doubling).
- Nested ``\input`` is walked recursively (a child that itself
  ``\input``s further files).
- LaTeX-comment-masked ``\input`` (after an unescaped ``%``) is NOT
  resolved; an escaped ``\%`` does not start a comment.
- Missing-file target is surfaced in ``ResolvedTex.missing`` without
  crashing.
- Cyclic ``\input`` pair does not infinite-loop.
- ``\include`` (braced) is recognized alongside ``\input``.
- Brace-less ``\input path`` (TeX form) is recognized.
- Fixture-based integration: a three-file tree (``main.tex`` →
  ``intro.tex`` + ``method.tex`` → ``method-details.tex``) resolves the
  concatenated body from all three children.
- Regression: a single-file thread (no ``\input``/``\include``) resolves
  to just ``main.tex`` — the body degrades to the master alone.

``flatten_tex_inputs`` (issue #1634) is covered at the end: each
``\input``/``\include`` is expanded where it stands, so the flattened text
is in reading order and every line maps back to its file and line.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from anvil.lib.tex_includes import (
    ResolvedTex,
    SourceLine,
    flatten_tex_inputs,
    resolve_tex_inputs,
)


def _write(p: Path, text: str) -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


# ---------------------------------------------------------------------------
# .tex extension defaulting
# ---------------------------------------------------------------------------


def test_extension_defaulting_no_suffix(tmp_path):
    r"""``\input{sections/intro}`` resolves to ``sections/intro.tex``."""
    _write(tmp_path / "sections" / "intro.tex", "Intro body.\n")
    master = _write(tmp_path / "main.tex", r"\input{sections/intro}" + "\n")
    result = resolve_tex_inputs(master)
    names = [f.name for f in result.files]
    assert names == ["main.tex", "intro.tex"]
    assert "Intro body." in result.body
    assert not result.has_missing


def test_extension_defaulting_explicit_suffix_not_doubled(tmp_path):
    r"""``\input{sections/intro.tex}`` must NOT become ``intro.tex.tex``."""
    _write(tmp_path / "sections" / "intro.tex", "Intro body.\n")
    master = _write(tmp_path / "main.tex", r"\input{sections/intro.tex}" + "\n")
    result = resolve_tex_inputs(master)
    assert [f.name for f in result.files] == ["main.tex", "intro.tex"]
    assert "Intro body." in result.body
    assert not result.has_missing
    # The pathological doubled path must never appear as a resolved file.
    assert not (tmp_path / "sections" / "intro.tex.tex").exists()


# ---------------------------------------------------------------------------
# Nested \input
# ---------------------------------------------------------------------------


def test_nested_input_walked_recursively(tmp_path):
    r"""A child that itself ``\input``s further files is walked."""
    _write(
        tmp_path / "sections" / "method-details.tex",
        "Hyperparameters: lr=0.01.\n",
    )
    _write(
        tmp_path / "sections" / "method.tex",
        "Method overview.\n" + r"\input{sections/method-details}" + "\n",
    )
    master = _write(tmp_path / "main.tex", r"\input{sections/method}" + "\n")
    result = resolve_tex_inputs(master)
    assert [f.name for f in result.files] == [
        "main.tex",
        "method.tex",
        "method-details.tex",
    ]
    assert "Method overview." in result.body
    assert "Hyperparameters: lr=0.01." in result.body


# ---------------------------------------------------------------------------
# LaTeX-comment masking
# ---------------------------------------------------------------------------


def test_commented_input_not_resolved(tmp_path):
    r"""``% \input{...}`` after an unescaped ``%`` is NOT resolved."""
    _write(tmp_path / "sections" / "intro.tex", "Real intro.\n")
    _write(tmp_path / "sections" / "dead.tex", "Dead section.\n")
    master = _write(
        tmp_path / "main.tex",
        r"\input{sections/intro}" + "\n"
        + r"% \input{sections/dead}" + "\n",
    )
    result = resolve_tex_inputs(master)
    names = [f.name for f in result.files]
    assert "intro.tex" in names
    assert "dead.tex" not in names, "commented-out \\input must not resolve"
    assert "Dead section." not in result.body
    assert not result.has_missing


def test_inline_trailing_comment_masks_input(tmp_path):
    r"""An ``\input`` after a mid-line ``%`` comment is masked."""
    _write(tmp_path / "sections" / "intro.tex", "Real intro.\n")
    _write(tmp_path / "sections" / "dead.tex", "Dead section.\n")
    master = _write(
        tmp_path / "main.tex",
        r"\input{sections/intro} % then \input{sections/dead}" + "\n",
    )
    result = resolve_tex_inputs(master)
    names = [f.name for f in result.files]
    assert names == ["main.tex", "intro.tex"]
    assert "Dead section." not in result.body


def test_escaped_percent_does_not_start_comment(tmp_path):
    r"""``\%`` is a literal percent — a following ``\input`` still resolves."""
    _write(tmp_path / "sections" / "intro.tex", "Real intro.\n")
    master = _write(
        tmp_path / "main.tex",
        r"A 50\% gain. \input{sections/intro}" + "\n",
    )
    result = resolve_tex_inputs(master)
    assert [f.name for f in result.files] == ["main.tex", "intro.tex"]
    assert "Real intro." in result.body


# ---------------------------------------------------------------------------
# Missing-file target
# ---------------------------------------------------------------------------


def test_missing_target_surfaced_not_crashing(tmp_path):
    r"""A dangling ``\input`` is surfaced in ``missing``, never raised."""
    master = _write(tmp_path / "main.tex", r"\input{sections/nope}" + "\n")
    result = resolve_tex_inputs(master)  # must not raise
    assert [f.name for f in result.files] == ["main.tex"]
    assert result.has_missing
    assert len(result.missing) == 1
    target, including = result.missing[0]
    assert target == "sections/nope"
    assert including.endswith("main.tex")


def test_partial_tree_resolves_present_children(tmp_path):
    r"""A present child resolves even when a sibling ``\input`` dangles."""
    _write(tmp_path / "sections" / "intro.tex", "Real intro.\n")
    master = _write(
        tmp_path / "main.tex",
        r"\input{sections/intro}" + "\n" + r"\input{sections/gone}" + "\n",
    )
    result = resolve_tex_inputs(master)
    assert [f.name for f in result.files] == ["main.tex", "intro.tex"]
    assert result.has_missing
    assert result.missing[0][0] == "sections/gone"


# ---------------------------------------------------------------------------
# Cycle guard
# ---------------------------------------------------------------------------


def test_cyclic_input_does_not_infinite_loop(tmp_path):
    r"""Two files ``\input``-ing each other are each walked once."""
    _write(tmp_path / "a.tex", r"A body. \input{b}" + "\n")
    _write(tmp_path / "b.tex", r"B body. \input{a}" + "\n")
    master = _write(tmp_path / "main.tex", r"\input{a}" + "\n")
    result = resolve_tex_inputs(master)  # must terminate
    names = [f.name for f in result.files]
    # Each file appears exactly once despite the cycle.
    assert names == ["main.tex", "a.tex", "b.tex"]
    assert names.count("a.tex") == 1
    assert names.count("b.tex") == 1
    assert "A body." in result.body
    assert "B body." in result.body


def test_repeated_include_deduplicated(tmp_path):
    r"""A file ``\input``-ed twice appears once, at first-seen position."""
    _write(tmp_path / "shared.tex", "Shared macros.\n")
    master = _write(
        tmp_path / "main.tex",
        r"\input{shared}" + "\n" + r"\input{shared}" + "\n",
    )
    result = resolve_tex_inputs(master)
    assert [f.name for f in result.files] == ["main.tex", "shared.tex"]


# ---------------------------------------------------------------------------
# \include and brace-less \input
# ---------------------------------------------------------------------------


def test_includes_keeps_each_symlink_name_without_walking_twice(tmp_path):
    master = _write(
        tmp_path / "main.tex",
        "\\input{sections/a}\n\\input{sections/b}\n\\input{sections/a.tex}\n",
    )
    target = _write(tmp_path / "variants" / "real.tex", "Text.\n").resolve()
    (tmp_path / "sections").mkdir()
    for name in ("a.tex", "b.tex"):
        (tmp_path / "sections" / name).symlink_to("../variants/real.tex")

    result = resolve_tex_inputs(master)

    root = tmp_path.resolve()
    assert result.files == [master.resolve(), target]
    assert result.includes == [
        (root / "main.tex", master.resolve()),
        (root / "sections" / "a.tex", target),
        (root / "sections" / "b.tex", target),
    ]
    assert result.body.count("Text.") == 1


def test_relative_children_keep_their_include_keys_and_share_file_reads(
    tmp_path, monkeypatch
):
    master = _write(
        tmp_path / "main.tex",
        "\\input{sections/a}\n\\input{sections/b}\n",
    )
    target = _write(tmp_path / "variants" / "entry.tex", "\\input{results}\n")
    child = _write(tmp_path / "variants" / "results.tex", "Text.\n")
    (tmp_path / "sections").mkdir()
    for name in ("a.tex", "b.tex"):
        (tmp_path / "sections" / name).symlink_to("../variants/entry.tex")

    reads = []
    read_text = Path.read_text

    def remember_read(path, *args, **kwargs):
        reads.append(path)
        return read_text(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", remember_read)
    result = resolve_tex_inputs(master)

    assert reads == result.files == [master.resolve(), target.resolve(), child.resolve()]
    child_keys = [
        source.key for source in result.include_sources if source.file == child.resolve()
    ]
    assert child_keys == [
        (tmp_path.resolve() / "sections" / "a.tex", Path("results.tex")),
        (tmp_path.resolve() / "sections" / "b.tex", Path("results.tex")),
    ]
    assert result.body.count("Text.") == 1


def test_include_recognized(tmp_path):
    r"""``\include{path}`` is recognized alongside ``\input``."""
    _write(tmp_path / "chapter1.tex", "Chapter one.\n")
    master = _write(tmp_path / "main.tex", r"\include{chapter1}" + "\n")
    result = resolve_tex_inputs(master)
    assert [f.name for f in result.files] == ["main.tex", "chapter1.tex"]
    assert "Chapter one." in result.body


def test_braceless_input_recognized(tmp_path):
    r"""The TeX brace-less ``\input path`` form is recognized."""
    _write(tmp_path / "intro.tex", "Braceless intro.\n")
    master = _write(tmp_path / "main.tex", r"\input intro" + "\n")
    result = resolve_tex_inputs(master)
    assert [f.name for f in result.files] == ["main.tex", "intro.tex"]
    assert "Braceless intro." in result.body


# ---------------------------------------------------------------------------
# Fixture-based integration (test-plan §2)
# ---------------------------------------------------------------------------


def test_full_tree_body_concatenation(tmp_path):
    r"""main.tex \input-ing intro + method, method \input-ing details:
    the resolved body includes content from all three children."""
    _write(tmp_path / "sections" / "intro.tex", "INTRO_MARKER contribution.\n")
    _write(
        tmp_path / "sections" / "method-details.tex",
        "DETAILS_MARKER seed=42.\n",
    )
    _write(
        tmp_path / "sections" / "method.tex",
        "METHOD_MARKER pipeline.\n"
        + r"\input{sections/method-details}" + "\n",
    )
    master = _write(
        tmp_path / "main.tex",
        r"\documentclass{article}\begin{document}" + "\n"
        + r"\input{sections/intro}" + "\n"
        + r"\input{sections/method}" + "\n"
        + r"\end{document}" + "\n",
    )
    result = resolve_tex_inputs(master)
    assert len(result.files) == 4
    for marker in ("INTRO_MARKER", "METHOD_MARKER", "DETAILS_MARKER"):
        assert marker in result.body, f"{marker} missing from resolved body"
    # Document order: master, intro, method, method-details.
    assert [f.name for f in result.files] == [
        "main.tex",
        "intro.tex",
        "method.tex",
        "method-details.tex",
    ]


# ---------------------------------------------------------------------------
# Regression: single-file thread degrades to main.tex alone
# ---------------------------------------------------------------------------


def test_single_file_thread_no_children(tmp_path):
    r"""A thread with no ``\input``/``\include`` resolves to just main.tex."""
    master = _write(
        tmp_path / "main.tex",
        r"\documentclass{article}\begin{document}Body only.\end{document}"
        + "\n",
    )
    result = resolve_tex_inputs(master)
    assert isinstance(result, ResolvedTex)
    assert [f.name for f in result.files] == ["main.tex"]
    assert "Body only." in result.body
    assert not result.has_missing


# ---------------------------------------------------------------------------
# Error handling: missing master
# ---------------------------------------------------------------------------


def test_missing_master_raises(tmp_path):
    r"""A missing MASTER file raises (distinct from a missing child)."""
    with pytest.raises(FileNotFoundError):
        resolve_tex_inputs(tmp_path / "does-not-exist.tex")


def test_decode_errors_policy_applies_to_walk_and_body(tmp_path):
    master = tmp_path / "main.tex"
    master.write_bytes(b"caf\xe9\n\\input{child}\n")
    child = tmp_path / "child.tex"
    child.write_bytes(b"ol\xe9\n")

    with pytest.raises(UnicodeDecodeError):
        resolve_tex_inputs(master)

    result = resolve_tex_inputs(master, errors="replace")
    assert result.files == [master, child]
    assert result.body == "caf\ufffd\n\\input{child}\n\nol\ufffd\n"
    assert not result.has_missing


# ---------------------------------------------------------------------------
# Unreached includes keep their identity (issue #1709)
# ---------------------------------------------------------------------------


def test_unreached_missing_child_keeps_the_job_relative_include_identity(tmp_path):
    master = _write(
        tmp_path / "main.tex", "\\input{sections/intro}\n\\input{sections/gone}\n"
    )
    _write(tmp_path / "sections/intro.tex", "Intro.\n")

    result = resolve_tex_inputs(master)

    assert [f.name for f in result.files] == ["main.tex", "intro.tex"]
    assert len(result.unreached) == len(result.missing) == 1
    (gone,) = result.unreached
    assert gone.name == gone.key[0] == tmp_path.resolve() / "sections" / "gone.tex"
    assert [source.key for source in result.include_sources] == [
        (tmp_path.resolve() / "main.tex",),
        (tmp_path.resolve() / "sections" / "intro.tex",),
    ]


def test_unreached_unreadable_child_keeps_the_identity_it_would_have_when_read(
    tmp_path, monkeypatch
):
    """A child found beside its includer is named and keyed the same whether
    its text could be read, so a comparison can pair it with the other
    version's copy instead of calling it added or removed."""
    master = _write(
        tmp_path / "main.tex",
        "\\input{sections/experiments}\n\\input{sections/locked}\n",
    )
    _write(tmp_path / "sections/experiments.tex", "\\input{results}\n")
    results = _write(tmp_path / "sections/results.tex", "Results.\n")
    _write(tmp_path / "sections/locked.tex", "Locked.\n")
    read_text = Path.read_text
    denied = set()

    def refuse(path, *args, **kwargs):
        if path in denied:
            raise PermissionError(str(path))
        return read_text(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", refuse)
    readable = resolve_tex_inputs(master)
    denied.update({results.resolve(), (tmp_path / "sections" / "locked.tex").resolve()})
    result = resolve_tex_inputs(master)

    assert [f.name for f in result.files] == ["main.tex", "experiments.tex"]
    assert len(result.unreached) == len(result.missing) == 2
    by_key = {source.key: source for source in readable.include_sources}
    for unreached in result.unreached:
        assert unreached.file == by_key[unreached.key].file
        assert unreached.name == by_key[unreached.key].name
    assert [unreached.key[1:] for unreached in result.unreached] == [
        (Path("results.tex"),),
        (),
    ]
    assert [target for target, _including in result.missing] == [
        "results",
        "sections/locked",
    ]


# ---------------------------------------------------------------------------
# Reading-order flattening with a per-line source map (issue #1634)
# ---------------------------------------------------------------------------


def _origins(flat):
    """``(file name, source line, text)`` for every flattened line."""
    out = []
    offset = 0
    for line in flat.text.splitlines(keepends=True):
        origin = flat.origin_at(offset)
        out.append((origin.path.name, origin.lineno, line.rstrip("\n")))
        offset += len(line)
    return out


def test_flatten_single_file_is_identity(tmp_path):
    r"""No ``\input`` to expand: the text is the master's, line for line."""
    text = "\\section{A}\n\nBody one.\nBody two.\n"
    master = _write(tmp_path / "main.tex", text)
    flat = flatten_tex_inputs(master)
    assert flat.text == text
    assert [f.name for f in flat.files] == ["main.tex"]
    assert [(o.path.name, o.lineno) for o in flat.origins] == [
        ("main.tex", n) for n in range(1, 5)
    ]


def test_flatten_places_child_at_the_include_site(tmp_path):
    r"""Master text after an ``\input`` follows the child, as a reader meets it."""
    _write(tmp_path / "sections" / "intro.tex", "Intro one.\nIntro two.\n")
    master = _write(
        tmp_path / "main.tex", "Before.\n\\input{sections/intro}\nAfter.\n"
    )
    flat = flatten_tex_inputs(master)
    assert _origins(flat) == [
        ("main.tex", 1, "Before."),
        ("intro.tex", 1, "Intro one."),
        ("intro.tex", 2, "Intro two."),
        ("main.tex", 3, "After."),
    ]
    # ``ResolvedTex.body`` is whole files end to end, so the master's
    # closing text precedes the child there.
    body = resolve_tex_inputs(master).body
    assert body.index("After.") < body.index("Intro one.")


def test_flatten_nested_include_keeps_reading_order(tmp_path):
    r"""A child's own ``\input`` is expanded inside the child."""
    _write(tmp_path / "sections" / "details.tex", "Details.\n")
    _write(
        tmp_path / "sections" / "method.tex",
        "Method head.\n\\input{sections/details}\nMethod tail.\n",
    )
    master = _write(tmp_path / "main.tex", "\\input{sections/method}\nEnd.\n")
    flat = flatten_tex_inputs(master)
    assert _origins(flat) == [
        ("method.tex", 1, "Method head."),
        ("details.tex", 1, "Details."),
        ("method.tex", 3, "Method tail."),
        ("main.tex", 2, "End."),
    ]
    assert [f.name for f in flat.files] == ["main.tex", "method.tex", "details.tex"]


def test_inline_include_preserves_text_and_each_fragments_origin(tmp_path):
    r"""Text sharing a line with an ``\input`` stays on that source line."""
    _write(tmp_path / "mid.tex", "Middle.\n")
    master = _write(tmp_path / "main.tex", "Lead \\input{mid} trail.\n")
    flat = flatten_tex_inputs(master)
    assert flat.text == "Lead Middle. trail.\n"
    for word, filename in [("Lead", "main.tex"), ("Middle", "mid.tex"), ("trail", "main.tex")]:
        assert flat.origin_at(flat.text.index(word)) == SourceLine(tmp_path / filename, 1)


@pytest.mark.parametrize("ending", ["", "\n"])
def test_inline_child_comment_ends_before_master_resumes(tmp_path, ending):
    _write(tmp_path / "mid.tex", "Middle. % comment" + ending)
    master = _write(tmp_path / "main.tex", r"Lead \input{mid} trail.")
    flat = flatten_tex_inputs(master)
    assert flat.text == "Lead Middle. % comment\n trail."
    assert flat.origin_at(flat.text.index("trail.")) == SourceLine(master, 1)


def test_inline_child_paragraph_break_survives(tmp_path):
    _write(tmp_path / "mid.tex", "Middle.\n\n")
    master = _write(tmp_path / "main.tex", r"Lead \input{mid} trail.")
    assert flatten_tex_inputs(master).text == "Lead Middle.\n\n trail."


def test_flatten_keeps_a_childs_own_blank_lines(tmp_path):
    """A child's paragraph breaks survive; its final newline adds none."""
    _write(tmp_path / "child.tex", "Para one.\n\nPara two.\n\n")
    master = _write(tmp_path / "main.tex", "\\input{child}\nAfter.\n")
    assert flatten_tex_inputs(master).text == "Para one.\n\nPara two.\n\nAfter.\n"


def test_flatten_leaves_commented_include_in_place(tmp_path):
    r"""A commented-out ``\input`` is not expanded."""
    _write(tmp_path / "sections" / "dead.tex", "Dead section.\n")
    text = "Live.\n% \\input{sections/dead}\n"
    master = _write(tmp_path / "main.tex", text)
    flat = flatten_tex_inputs(master)
    assert flat.text == text
    assert [f.name for f in flat.files] == ["main.tex"]
    assert not flat.missing


def test_flatten_leaves_dangling_include_in_place(tmp_path):
    r"""A missing target is reported and its command text is kept."""
    text = "Live.\n\\input{sections/gone}\nMore.\n"
    master = _write(tmp_path / "main.tex", text)
    flat = flatten_tex_inputs(master)
    assert flat.text == text
    assert flat.missing == [("sections/gone", str(master.resolve()))]


def test_flatten_cycle_and_repeat_expand_once(tmp_path):
    """A file reached twice, or through a cycle, is expanded once."""
    _write(tmp_path / "a.tex", "A body.\n\\input{b}\n")
    _write(tmp_path / "b.tex", "B body.\n\\input{a}\n")
    master = _write(tmp_path / "main.tex", "\\input{a}\n\\input{a}\n")
    flat = flatten_tex_inputs(master)  # must terminate
    assert [f.name for f in flat.files] == ["main.tex", "a.tex", "b.tex"]
    assert flat.text.count("A body.") == 1
    assert flat.text.count("B body.") == 1


def test_flatten_agrees_with_resolver_on_files_and_missing(tmp_path):
    """Both walks apply the same include rules to the same tree."""
    _write(tmp_path / "sections" / "intro.tex", "Intro.\n")
    _write(tmp_path / "sections" / "details.tex", "Details.\n")
    _write(
        tmp_path / "sections" / "method.tex",
        "Method.\n\\input{sections/details}\n",
    )
    _write(tmp_path / "bare.tex", "Bare.\n")
    master = _write(
        tmp_path / "main.tex",
        "\\input{sections/intro}\n"
        "\\include{sections/method.tex}\n"
        "% \\input{sections/commented-out}\n"
        "\\input bare\n"
        "\\input{sections/gone}\n",
    )
    resolved = resolve_tex_inputs(master)
    flat = flatten_tex_inputs(master)
    assert [f.name for f in flat.files] == [
        "main.tex",
        "intro.tex",
        "method.tex",
        "details.tex",
        "bare.tex",
    ]
    assert flat.files == resolved.files
    assert flat.missing == resolved.missing


def test_flatten_agrees_with_resolver_on_overlapping_commands(tmp_path):
    r"""A brace-less ``\input`` whose target runs into the next command."""
    _write(tmp_path / "a\\input.tex", "A body.\n")
    _write(tmp_path / "b.tex", "B body.\n")
    master = _write(tmp_path / "main.tex", "\\input a\\input{b}\nEnd.\n")
    resolved = resolve_tex_inputs(master)
    flat = flatten_tex_inputs(master)
    assert [f.name for f in flat.files] == ["main.tex", "a\\input.tex", "b.tex"]
    assert flat.files == resolved.files
    assert _origins(flat) == [
        ("a\\input.tex", 1, "A body."),
        ("b.tex", 1, "B body."),
        ("main.tex", 2, "End."),
    ]


def test_flatten_origin_at_and_selected_lines(tmp_path):
    """Lines are selected by their number in the file they came from."""
    child = _write(tmp_path / "child.tex", "c1\nc2\n")
    master = _write(tmp_path / "main.tex", "m1\n\\input{child}\nm3\n")
    flat = flatten_tex_inputs(master)
    assert flat.text == "m1\nc1\nc2\nm3\n"
    assert flat.origin_at(flat.text.index("c2")) == SourceLine(child.resolve(), 2)
    assert flat.origin_at(flat.text.index("m3")) == SourceLine(master.resolve(), 3)
    assert flat.selected_lines(lambda text: {1}) == {
        SourceLine(master.resolve(), 1), SourceLine(child.resolve(), 1)
    }
    # The selector sees one file's own text per call.
    seen = []
    flat.selected_lines(lambda text: seen.append(text) or ())
    assert sorted(seen) == ["c1\nc2\n", "m1\n\\input{child}\nm3\n"]


def test_flatten_missing_master_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        flatten_tex_inputs(tmp_path / "does-not-exist.tex")


@pytest.mark.parametrize("resolve", [resolve_tex_inputs, flatten_tex_inputs])
def test_symlinked_master_looks_up_includes_where_it_was_selected(tmp_path, resolve):
    _write(tmp_path / "template" / "master.tex", "\\input{body}\n")
    _write(tmp_path / "template" / "body.tex", "Example.\n")
    body = _write(tmp_path / "body.tex", "Real.\n").resolve()
    (tmp_path / "main.tex").symlink_to("template/master.tex")

    result = resolve(tmp_path / "main.tex")

    assert result.files[1] == body
