"""Tests for ``anvil.lib.render``.

The renderer is a thin wrapper around subprocess shell-outs. Tests focus on:

- Public API surface: the four functions exist with the documented signatures
  and docstrings.
- Error paths: missing input files, missing binaries, non-zero subprocess
  exits.
- The matplotlib figure walker (the only renderer with no subprocess
  dependency) is tested end-to-end against a fixture directory.

We do NOT run the actual Marp/pdftoppm/pandoc subprocesses in the unit
suite — that would require Node, poppler, and pandoc on every test
machine. Integration-grade rendering tests are out of scope here (the
fixture decks under ``anvil/skills/deck/tests/fixtures/vision/`` exercise
the render path opportunistically when binaries are available, matching
the existing ``test_marp_smoke.py`` discipline).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import List
from unittest.mock import MagicMock, patch

import pytest

from anvil.lib import render
from anvil.lib.render import (
    DEFAULT_MARP_CONFIG,
    MMDC_FAILURE_ARGUMENT,
    MMDC_FAILURE_CHROMIUM_LAUNCH,
    MMDC_FAILURE_OTHER,
    MMDC_VERIFIED_VERSIONS,
    RenderError,
    check_weasyprint_available,
    classify_mmdc_failure,
    mmdc_sizing_args,
    render_marp_to_pdf,
    render_matplotlib_figures,
    render_mermaid_to_png,
    render_pandoc_to_pdf,
    render_pdf_to_pngs,
)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def test_module_exports_four_renderers():
    """AC1: the four documented renderer functions are exported."""
    assert callable(render.render_marp_to_pdf)
    assert callable(render.render_pdf_to_pngs)
    assert callable(render.render_pandoc_to_pdf)
    assert callable(render.render_matplotlib_figures)


def test_default_marp_config_path_matches_pin():
    """AC1: the default Marp config path resolves beside the render module
    (#32, #634). It must be ``__file__``-relative — NOT cwd-relative — so it
    resolves to a real file whether the process runs from the anvil source
    checkout or a consumer repo root where the module lives at
    ``.anvil/anvil/lib/render.py``.
    """
    import anvil.lib.render as render_mod

    module_dir = Path(render_mod.__file__).parent
    assert DEFAULT_MARP_CONFIG == module_dir / "marp" / "config.yml"
    # Consumer-install AC: the default must point at a file that actually
    # exists (here the source checkout stands in for the installed tree).
    assert DEFAULT_MARP_CONFIG.exists(), (
        f"default Marp config {DEFAULT_MARP_CONFIG} does not exist; a "
        "cwd-relative default would break every consumer render call"
    )


def test_each_renderer_has_a_docstring():
    """AC1: each public function has a docstring (per the AC wording)."""
    for fn in (
        render_marp_to_pdf,
        render_pdf_to_pngs,
        render_pandoc_to_pdf,
        render_matplotlib_figures,
    ):
        assert fn.__doc__ is not None and fn.__doc__.strip() != ""


def test_module_docstring_documents_pdftoppm():
    """The module docstring names pdftoppm, the one PDF-to-PNG backend."""
    assert render.__doc__ is not None
    doc = render.__doc__.lower()
    assert "pdftoppm" in doc


# ---------------------------------------------------------------------------
# render_marp_to_pdf — error paths
# ---------------------------------------------------------------------------


def test_marp_missing_source_raises_file_not_found(tmp_path):
    missing = tmp_path / "does-not-exist.md"
    with pytest.raises(FileNotFoundError):
        render_marp_to_pdf(missing, tmp_path / "out.pdf")


def test_marp_missing_binary_raises_render_error(tmp_path, monkeypatch):
    deck_md = tmp_path / "deck.md"
    deck_md.write_text("# Hello\n")
    monkeypatch.setattr(shutil, "which", lambda name: None)
    with pytest.raises(RenderError, match="marp CLI not found"):
        render_marp_to_pdf(deck_md, tmp_path / "out.pdf")


def test_marp_subprocess_nonzero_raises_render_error(tmp_path, monkeypatch):
    deck_md = tmp_path / "deck.md"
    deck_md.write_text("# Hello\n")
    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/marp")

    fake_completed = subprocess.CompletedProcess(
        args=["marp"], returncode=2, stdout="", stderr="boom"
    )
    monkeypatch.setattr(
        "anvil.lib.render.subprocess.run", lambda *a, **kw: fake_completed
    )
    with pytest.raises(RenderError, match="marp failed.*boom"):
        render_marp_to_pdf(deck_md, tmp_path / "out.pdf")


def test_marp_invokes_config_file_flag(tmp_path, monkeypatch):
    """AC1: render_marp_to_pdf uses --config-file <anvil/lib/marp/config.yml>."""
    deck_md = tmp_path / "deck.md"
    deck_md.write_text("# Hello\n")
    out_pdf = tmp_path / "out.pdf"

    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/marp")

    captured: dict = {}

    def fake_run(cmd, **kw):
        captured["cmd"] = cmd
        captured["kw"] = kw
        return subprocess.CompletedProcess(
            args=cmd, returncode=0, stdout="", stderr=""
        )

    monkeypatch.setattr("anvil.lib.render.subprocess.run", fake_run)
    result = render_marp_to_pdf(deck_md, out_pdf)
    assert result == out_pdf
    assert "--config-file" in captured["cmd"]
    idx = captured["cmd"].index("--config-file")
    assert captured["cmd"][idx + 1] == str(DEFAULT_MARP_CONFIG)
    # And: --html and --pdf both present per the deck-design contract.
    assert "--html" in captured["cmd"]
    assert "--pdf" in captured["cmd"]
    assert "--allow-local-files" in captured["cmd"]
    # #620: belt-and-suspenders against marp blocking on stdin in non-TTY
    # contexts — --no-stdin on the argv AND stdin=DEVNULL on the subprocess.
    assert "--no-stdin" in captured["cmd"]
    assert captured["kw"].get("stdin") == subprocess.DEVNULL


def test_marp_honors_explicit_config_override(tmp_path, monkeypatch):
    deck_md = tmp_path / "deck.md"
    deck_md.write_text("# Hello\n")
    custom_config = tmp_path / "custom.yml"
    custom_config.write_text("options: {}\n")

    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/marp")
    captured: dict = {}

    def fake_run(cmd, **kw):
        captured["cmd"] = cmd
        return subprocess.CompletedProcess(
            args=cmd, returncode=0, stdout="", stderr=""
        )

    monkeypatch.setattr("anvil.lib.render.subprocess.run", fake_run)
    render_marp_to_pdf(deck_md, tmp_path / "out.pdf", config=custom_config)
    idx = captured["cmd"].index("--config-file")
    assert captured["cmd"][idx + 1] == str(custom_config)


# ---------------------------------------------------------------------------
# render_pdf_to_pngs — error paths + sort order
# ---------------------------------------------------------------------------


def test_pdf_to_pngs_missing_input_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        render_pdf_to_pngs(tmp_path / "missing.pdf", tmp_path / "out/")


def test_pdf_to_pngs_no_backend_raises_render_error(tmp_path, monkeypatch):
    pdf = tmp_path / "a.pdf"
    pdf.write_bytes(b"%PDF-1.4\n")
    monkeypatch.setattr(shutil, "which", lambda name: None)

    with pytest.raises(RenderError, match="pdftoppm") as excinfo:
        render_pdf_to_pngs(pdf, tmp_path / "out/")

    # The remedy is the poppler system package and nothing else (#1619):
    # a Python wheel cannot stand in for the missing binary.
    message = str(excinfo.value)
    assert "brew install poppler" in message
    assert "apt-get install poppler-utils" in message
    assert "pip install" not in message


def test_pdf_to_pngs_pdftoppm_failure_raises_render_error(
    tmp_path, monkeypatch
):
    pdf = tmp_path / "a.pdf"
    pdf.write_bytes(b"%PDF-1.4\n")
    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/pdftoppm")

    fake_completed = subprocess.CompletedProcess(
        args=["pdftoppm"], returncode=1, stdout="", stderr="syntax error"
    )
    monkeypatch.setattr(
        "anvil.lib.render.subprocess.run", lambda *a, **kw: fake_completed
    )
    with pytest.raises(RenderError, match="pdftoppm failed.*syntax error"):
        render_pdf_to_pngs(pdf, tmp_path / "out/")


def test_pdf_to_pngs_collects_and_sorts_numerically(tmp_path, monkeypatch):
    """The collector sorts page-1, page-2, ..., page-10 numerically.

    Plain string sort would order page-10.png before page-2.png; the
    helper extracts the integer suffix.
    """
    pdf = tmp_path / "a.pdf"
    pdf.write_bytes(b"%PDF-1.4\n")
    out_dir = tmp_path / "out"
    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/pdftoppm")

    def fake_run(cmd, **kw):
        # Simulate pdftoppm writing pages out of natural-string-sort order.
        for i in [1, 2, 3, 10, 11]:
            (out_dir / f"page-{i}.png").write_bytes(b"\x89PNG")
        return subprocess.CompletedProcess(
            args=cmd, returncode=0, stdout="", stderr=""
        )

    out_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr("anvil.lib.render.subprocess.run", fake_run)
    result = render_pdf_to_pngs(pdf, out_dir)
    names = [p.name for p in result]
    assert names == [
        "page-1.png",
        "page-2.png",
        "page-3.png",
        "page-10.png",
        "page-11.png",
    ]


# ---------------------------------------------------------------------------
# render_pandoc_to_pdf — error paths
# ---------------------------------------------------------------------------


def test_pandoc_missing_source_raises_file_not_found(tmp_path):
    with pytest.raises(FileNotFoundError):
        render_pandoc_to_pdf(tmp_path / "missing.md", tmp_path / "out.pdf")


def test_pandoc_missing_binary_raises_render_error(tmp_path, monkeypatch):
    src = tmp_path / "src.md"
    src.write_text("# hi\n")
    monkeypatch.setattr(shutil, "which", lambda name: None)
    with pytest.raises(RenderError, match="pandoc not found"):
        render_pandoc_to_pdf(src, tmp_path / "out.pdf")


def test_pandoc_passes_defaults_when_provided(tmp_path, monkeypatch):
    src = tmp_path / "src.md"
    src.write_text("# hi\n")
    defaults = tmp_path / "defaults.yaml"
    defaults.write_text("from: markdown\n")

    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/pandoc")
    captured: dict = {}

    def fake_run(cmd, **kw):
        captured["cmd"] = cmd
        return subprocess.CompletedProcess(
            args=cmd, returncode=0, stdout="", stderr=""
        )

    monkeypatch.setattr("anvil.lib.render.subprocess.run", fake_run)
    render_pandoc_to_pdf(src, tmp_path / "out.pdf", defaults=defaults)
    assert "--defaults" in captured["cmd"]
    idx = captured["cmd"].index("--defaults")
    assert captured["cmd"][idx + 1] == str(defaults)


# ---------------------------------------------------------------------------
# render_matplotlib_figures — pure walker
# ---------------------------------------------------------------------------


def test_matplotlib_walker_returns_sorted_pngs(tmp_path):
    figures = tmp_path / "figures"
    figures.mkdir()
    for n in ("c.png", "a.png", "b.png"):
        (figures / n).write_bytes(b"\x89PNG")
    # Add a non-PNG and a hidden file to confirm they are ignored.
    (figures / "skip.svg").write_text("<svg/>")
    (figures / ".hidden.png").write_bytes(b"\x89PNG")

    result = render_matplotlib_figures(figures)
    names = [p.name for p in result]
    # All visible PNGs in sorted order; we don't exclude dot-files by
    # the spec but glob('*.png') gives a deterministic order.
    assert "a.png" in names
    assert "b.png" in names
    assert "c.png" in names
    assert "skip.svg" not in names
    # Sorted alphabetically.
    visible = [n for n in names if not n.startswith(".")]
    assert visible == sorted(visible)


def test_matplotlib_walker_missing_dir_returns_empty(tmp_path):
    assert render_matplotlib_figures(tmp_path / "nope") == []


def test_matplotlib_walker_file_path_returns_empty(tmp_path):
    f = tmp_path / "file.png"
    f.write_bytes(b"\x89PNG")
    assert render_matplotlib_figures(f) == []


# ---------------------------------------------------------------------------
# check_weasyprint_available — smoke-test paths (#308)
# ---------------------------------------------------------------------------


def test_check_weasyprint_available_false_when_not_on_path(monkeypatch):
    """Returns False immediately when shutil.which finds no binary."""
    monkeypatch.setattr(shutil, "which", lambda name: None)
    assert check_weasyprint_available() is False


def test_check_weasyprint_available_true_when_version_exits_0(monkeypatch):
    """Returns True when binary is on PATH and --version exits 0."""
    monkeypatch.setattr(
        shutil, "which", lambda name: "/usr/bin/weasyprint" if name == "weasyprint" else None
    )
    mock_result = MagicMock()
    mock_result.returncode = 0
    with patch("subprocess.run", return_value=mock_result) as mock_run:
        assert check_weasyprint_available() is True
        mock_run.assert_called_once_with(
            ["weasyprint", "--version"], capture_output=True, timeout=5
        )


def test_check_weasyprint_available_false_when_version_exits_43(monkeypatch):
    """Returns False when binary is on PATH but exits non-zero (e.g. missing libgobject)."""
    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/weasyprint")
    mock_result = MagicMock()
    mock_result.returncode = 43
    with patch("subprocess.run", return_value=mock_result):
        assert check_weasyprint_available() is False


def test_check_weasyprint_available_false_on_oserror(monkeypatch):
    """Returns False (not raises) when subprocess.run raises OSError."""
    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/weasyprint")
    with patch("subprocess.run", side_effect=OSError("exec failed")):
        assert check_weasyprint_available() is False


def test_check_weasyprint_available_false_on_timeout(monkeypatch):
    """Returns False (not raises) when the smoke-test times out."""
    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/weasyprint")
    with patch(
        "subprocess.run",
        side_effect=subprocess.TimeoutExpired(["weasyprint", "--version"], 5),
    ):
        assert check_weasyprint_available() is False


# ---------------------------------------------------------------------------
# check_xelatex_available
# ---------------------------------------------------------------------------


def test_check_xelatex_available_false(monkeypatch):
    """Returns False when xelatex is not on PATH (shutil.which returns None)."""
    monkeypatch.setattr(shutil, "which", lambda name: None)
    from anvil.lib.render import check_xelatex_available
    assert check_xelatex_available() is False


def test_check_xelatex_available_true(monkeypatch):
    """Returns True when xelatex is on PATH (shutil.which returns a path)."""
    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/xelatex")
    from anvil.lib.render import check_xelatex_available
    assert check_xelatex_available() is True


# ---------------------------------------------------------------------------
# render_mermaid_to_png — wrapper for deck-figures / slides-figures (issue #545)
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _fresh_mmdc_version_cache():
    """The ``mmdc --version`` probe is cached per binary; keep tests isolated."""
    render._mmdc_major_version.cache_clear()
    yield
    render._mmdc_major_version.cache_clear()


def _fake_mmdc_run(
    captured: dict,
    *,
    version: str = "11.17.1",
    returncode: int = 0,
    stdout: str = "",
    stderr: str = "",
):
    """Return a ``subprocess.run`` stand-in for an ``mmdc`` of ``version``.

    It answers the ``--version`` probe and records the render argv (and its
    keyword arguments) in ``captured``.
    """

    def fake_run(cmd, **kw):
        if "--version" in cmd:
            return subprocess.CompletedProcess(
                args=cmd, returncode=0, stdout=f"{version}\n", stderr=""
            )
        captured["cmd"] = list(cmd)
        captured["kw"] = kw
        return subprocess.CompletedProcess(
            args=cmd, returncode=returncode, stdout=stdout, stderr=stderr
        )

    return fake_run


def _write_fake_mmdc(
    tmp_path: Path, monkeypatch, *, version: str, reject: str = ""
) -> Path:
    """Put a real, Chromium-free ``mmdc`` executable on ``PATH``.

    The script models one Mermaid CLI's *argument parsing*: it prints
    ``version`` for ``--version``, rejects the comma-separated long flags in
    ``reject`` with commander's own diagnostic, and otherwise exits 0. Every
    invocation appends its argv to the returned log file.
    """
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    argv_log = tmp_path / "mmdc-argv.log"
    script = bin_dir / "mmdc"
    script.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, sys\n"
        "args = sys.argv[1:]\n"
        "with open(os.environ['FAKE_MMDC_ARGV_LOG'], 'a') as fh:\n"
        "    fh.write(json.dumps(args) + '\\n')\n"
        "if '--version' in args:\n"
        "    print(os.environ['FAKE_MMDC_VERSION'])\n"
        "    sys.exit(0)\n"
        "for flag in filter(None, os.environ['FAKE_MMDC_REJECT'].split(',')):\n"
        "    if flag in args:\n"
        "        sys.stderr.write(f\"error: unknown option '{flag}'\\n\")\n"
        "        sys.exit(1)\n"
        "sys.exit(0)\n",
        encoding="utf-8",
    )
    script.chmod(0o755)
    monkeypatch.setenv("FAKE_MMDC_VERSION", version)
    monkeypatch.setenv("FAKE_MMDC_REJECT", reject)
    monkeypatch.setenv("FAKE_MMDC_ARGV_LOG", str(argv_log))
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    return argv_log


def _logged_argv(argv_log: Path) -> List[List[str]]:
    return [json.loads(line) for line in argv_log.read_text().splitlines()]


def test_render_mermaid_to_png_is_exported() -> None:
    """The wrapper is part of the public API and listed in ``__all__``."""
    from anvil.lib.render import render_mermaid_to_png

    assert callable(render_mermaid_to_png)
    assert "render_mermaid_to_png" in render.__all__
    assert "DEFAULT_MERMAID_THEME" in render.__all__


def test_default_mermaid_theme_path_matches_pin() -> None:
    """The default theme pin resolves beside the render module (#634).

    Like the Marp config default, it must be ``__file__``-relative so it
    resolves to a real file from a consumer repo root (module at
    ``.anvil/anvil/lib/render.py``, theme at
    ``.anvil/anvil/lib/figures/mermaid-theme.json``), not cwd-relative.
    """
    import anvil.lib.render as render_mod
    from anvil.lib.render import DEFAULT_MERMAID_THEME

    module_dir = Path(render_mod.__file__).parent
    assert DEFAULT_MERMAID_THEME == module_dir / "figures" / "mermaid-theme.json"
    assert DEFAULT_MERMAID_THEME.exists(), (
        f"default mermaid theme {DEFAULT_MERMAID_THEME} does not exist; a "
        "cwd-relative default would break every consumer diagram render"
    )


def test_render_mermaid_to_png_missing_source_raises(tmp_path):
    """A missing ``.mmd`` source must raise ``FileNotFoundError`` before
    the binary check."""
    from anvil.lib.render import render_mermaid_to_png

    with pytest.raises(FileNotFoundError):
        render_mermaid_to_png(tmp_path / "missing.mmd", tmp_path / "out.png")


def test_render_mermaid_to_png_missing_binary_raises_render_error(
    tmp_path, monkeypatch
):
    """When ``mmdc`` is absent the wrapper raises ``RenderError`` with the
    canonical remediation string."""
    from anvil.lib.render import (
        MMDC_REMEDIATION,
        render_mermaid_to_png,
    )

    src = tmp_path / "flow.mmd"
    src.write_text("flowchart LR\n  A --> B\n", encoding="utf-8")
    monkeypatch.setattr(shutil, "which", lambda name: None)
    with pytest.raises(RenderError) as excinfo:
        render_mermaid_to_png(src, tmp_path / "out.png")
    # The full install story (npm + Chromium + --no-sandbox) must surface.
    assert "@mermaid-js/mermaid-cli" in str(excinfo.value)
    assert str(excinfo.value) == MMDC_REMEDIATION


def test_render_mermaid_to_png_invokes_canonical_flag_set(tmp_path, monkeypatch):
    """AC: on Mermaid CLI 11.x the subprocess argv includes the canonical
    issue-#545 flag set (``--scale 2`` plus the 1600x900 viewport flags).
    Mock pattern mirrors ``test_deck_mmdc_preflight.py``: stub ``shutil.which``
    + capture the ``subprocess.run`` argv."""
    from anvil.lib.render import DEFAULT_MERMAID_THEME

    src = tmp_path / "flow.mmd"
    src.write_text("flowchart LR\n  A --> B\n", encoding="utf-8")
    out = tmp_path / "flow.png"

    monkeypatch.setattr(shutil, "which", lambda name: "/usr/local/bin/mmdc")

    captured: dict = {}
    monkeypatch.setattr(
        "anvil.lib.render.subprocess.run", _fake_mmdc_run(captured)
    )
    result = render_mermaid_to_png(src, out)
    assert result == out

    cmd = captured["cmd"]
    # The resolved binary (the one the --version probe ran), first.
    assert cmd[0] == "/usr/local/bin/mmdc"
    # Canonical flag set — each flag/value pair must be adjacent.
    for flag, value in (
        ("--input", str(src)),
        ("--output", str(out)),
        ("--width", "1600"),
        ("--height", "900"),
        ("--scale", "2"),
        ("--backgroundColor", "white"),
        ("-c", str(DEFAULT_MERMAID_THEME)),
    ):
        assert flag in cmd, f"argv missing flag {flag!r}; cmd={cmd!r}"
        idx = cmd.index(flag)
        assert cmd[idx + 1] == value, (
            f"flag {flag!r} not followed by expected value {value!r}; "
            f"got {cmd[idx + 1]!r}"
        )


def test_render_mermaid_to_png_12_x_drops_removed_viewport_flags(
    tmp_path, monkeypatch
):
    """AC (issue #1769): Mermaid CLI 12.x rejects ``--width`` / ``--height``
    with ``error: unknown option``. With the defaults the wrapper passes no
    sizing flag at all, and every version-independent override is kept."""
    from anvil.lib.render import DEFAULT_MERMAID_THEME

    src = tmp_path / "flow.mmd"
    src.write_text("flowchart LR\n  A --> B\n", encoding="utf-8")
    out = tmp_path / "flow.png"

    monkeypatch.setattr(shutil, "which", lambda name: "/usr/local/bin/mmdc")
    captured: dict = {}
    monkeypatch.setattr(
        "anvil.lib.render.subprocess.run",
        _fake_mmdc_run(captured, version="12.2.0"),
    )

    assert render_mermaid_to_png(src, out) == out

    cmd = captured["cmd"]
    for removed in ("--width", "--height", "--size"):
        assert removed not in cmd, f"12.x rejects {removed}; cmd={cmd!r}"
    for flag, value in (
        ("--input", str(src)),
        ("--output", str(out)),
        ("--scale", "2"),
        ("--backgroundColor", "white"),
        ("-c", str(DEFAULT_MERMAID_THEME)),
    ):
        idx = cmd.index(flag)
        assert cmd[idx + 1] == value


def test_render_mermaid_to_png_honors_explicit_overrides(tmp_path, monkeypatch):
    """Explicit ``width`` / ``height`` / ``scale`` / ``background_color`` /
    ``config`` kwargs override the defaults (11.x viewport form)."""
    from anvil.lib.render import render_mermaid_to_png

    src = tmp_path / "flow.mmd"
    src.write_text("flowchart TB\n  A --> B\n", encoding="utf-8")
    out = tmp_path / "flow.png"
    custom_theme = tmp_path / "custom-theme.json"
    custom_theme.write_text("{}", encoding="utf-8")

    monkeypatch.setattr(shutil, "which", lambda name: "/usr/local/bin/mmdc")
    captured: dict = {}
    monkeypatch.setattr(
        "anvil.lib.render.subprocess.run", _fake_mmdc_run(captured)
    )
    render_mermaid_to_png(
        src,
        out,
        width=2000,
        height=1200,
        scale=3,
        background_color="transparent",
        config=custom_theme,
    )

    cmd = captured["cmd"]
    for flag, value in (
        ("--width", "2000"),
        ("--height", "1200"),
        ("--scale", "3"),
        ("--backgroundColor", "transparent"),
        ("-c", str(custom_theme)),
    ):
        idx = cmd.index(flag)
        assert cmd[idx + 1] == value


def test_render_mermaid_to_png_12_x_explicit_size_maps_to_size_flag(
    tmp_path, monkeypatch
):
    """On 12.x an explicit sizing request collapses to one ``--size`` equal to
    the larger requested dimension; the other overrides are unchanged."""
    src = tmp_path / "flow.mmd"
    src.write_text("flowchart TB\n  A --> B\n", encoding="utf-8")
    out = tmp_path / "flow.png"

    monkeypatch.setattr(shutil, "which", lambda name: "/usr/local/bin/mmdc")
    captured: dict = {}
    monkeypatch.setattr(
        "anvil.lib.render.subprocess.run",
        _fake_mmdc_run(captured, version="12.2.0"),
    )
    render_mermaid_to_png(
        src, out, width=2400, height=1350, scale=3, background_color="transparent"
    )

    cmd = captured["cmd"]
    assert "--width" not in cmd and "--height" not in cmd
    idx = cmd.index("--size")
    assert cmd[idx + 1] == "2400"
    for flag, value in (
        ("--scale", "3"),
        ("--backgroundColor", "transparent"),
    ):
        assert cmd[cmd.index(flag) + 1] == value


def test_render_mermaid_to_png_unknown_version_keeps_legacy_viewport_flags(
    tmp_path, monkeypatch
):
    """When the ``--version`` probe cannot be parsed the wrapper assumes the
    long-standing 11.x contract rather than inventing a flag set."""
    src = tmp_path / "flow.mmd"
    src.write_text("flowchart LR\n  A --> B\n", encoding="utf-8")

    monkeypatch.setattr(shutil, "which", lambda name: "/usr/local/bin/mmdc")
    captured: dict = {}
    monkeypatch.setattr(
        "anvil.lib.render.subprocess.run",
        _fake_mmdc_run(captured, version="not-a-version"),
    )
    render_mermaid_to_png(src, tmp_path / "flow.png")

    cmd = captured["cmd"]
    assert cmd[cmd.index("--width") + 1] == "1600"
    assert cmd[cmd.index("--height") + 1] == "900"
    assert "--size" not in cmd


def test_render_mermaid_to_png_probe_runs_once_per_binary(tmp_path, monkeypatch):
    """The ``mmdc --version`` probe is cached per resolved binary, so a batch
    of diagram renders pays for one Node start-up, not one per diagram."""
    src = tmp_path / "flow.mmd"
    src.write_text("flowchart LR\n  A --> B\n", encoding="utf-8")

    monkeypatch.setattr(shutil, "which", lambda name: "/usr/local/bin/mmdc")
    calls: List[list] = []

    def fake_run(cmd, **kw):
        calls.append(list(cmd))
        if "--version" in cmd:
            return subprocess.CompletedProcess(
                args=cmd, returncode=0, stdout="12.2.0\n", stderr=""
            )
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

    monkeypatch.setattr("anvil.lib.render.subprocess.run", fake_run)
    for name in ("a.png", "b.png", "c.png"):
        render_mermaid_to_png(src, tmp_path / name)

    assert sum("--version" in cmd for cmd in calls) == 1
    assert len(calls) == 4


@pytest.mark.parametrize(
    "probe",
    [
        lambda cmd, **kw: subprocess.CompletedProcess(
            args=cmd, returncode=1, stdout="", stderr="boom"
        ),
        lambda cmd, **kw: subprocess.CompletedProcess(
            args=cmd, returncode=0, stdout="", stderr=""
        ),
        lambda cmd, **kw: (_ for _ in ()).throw(OSError("exec format error")),
        lambda cmd, **kw: (_ for _ in ()).throw(
            subprocess.TimeoutExpired(cmd, 30)
        ),
    ],
    ids=["nonzero", "unparseable", "oserror", "timeout"],
)
def test_mmdc_major_version_probe_failures_return_none(monkeypatch, probe):
    """A failed or unparseable ``--version`` probe degrades to ``None`` (and
    the caller falls back to the legacy flag set) instead of raising."""
    monkeypatch.setattr("anvil.lib.render.subprocess.run", probe)
    assert render._mmdc_major_version("/usr/local/bin/mmdc") is None


def test_mmdc_major_version_parses_published_output(monkeypatch):
    """``mmdc --version`` prints a bare semver on both verified releases."""
    monkeypatch.setattr(
        "anvil.lib.render.subprocess.run",
        lambda cmd, **kw: subprocess.CompletedProcess(
            args=cmd, returncode=0, stdout="12.2.0\n", stderr=""
        ),
    )
    assert render._mmdc_major_version("/usr/local/bin/mmdc") == 12


@pytest.mark.parametrize(
    "major, width, height, expected",
    [
        (11, None, None, ["--width", "1600", "--height", "900"]),
        (10, None, None, ["--width", "1600", "--height", "900"]),
        (None, None, None, ["--width", "1600", "--height", "900"]),
        (11, 2000, None, ["--width", "2000", "--height", "900"]),
        (12, None, None, []),
        (13, None, None, []),
        (12, 2400, 1350, ["--size", "2400"]),
        (12, 900, 1600, ["--size", "1600"]),
        (12, None, 1200, ["--size", "1200"]),
        (None, 2400, 1350, ["--width", "2400", "--height", "1350"]),
    ],
)
def test_mmdc_sizing_args_per_major(major, width, height, expected):
    """The flag builder is the single source of the per-major sizing flags:
    11.x (and an unknown CLI) get the viewport, 12.x gets ``--size`` only
    when a size was requested."""
    assert mmdc_sizing_args(major, width, height) == expected


def test_mmdc_verified_versions_name_both_flag_sets():
    """One verified release per supported flag set, oldest first."""
    assert MMDC_VERIFIED_VERSIONS == ("11.17.1", "12.2.0")


# --- end to end against Chromium-free fake ``mmdc`` executables ------------


def test_render_mermaid_to_png_against_11_x_cli_argv(tmp_path, monkeypatch):
    """With a real (fake) 11.x-style ``mmdc`` on PATH and no ``subprocess``
    mocking, the render succeeds and the argv carries the viewport flags."""
    src = tmp_path / "flow.mmd"
    src.write_text("flowchart LR\n  A --> B\n", encoding="utf-8")
    argv_log = _write_fake_mmdc(tmp_path, monkeypatch, version="11.17.1")

    out = tmp_path / "flow.png"
    assert render_mermaid_to_png(src, out) == out

    probe, render_argv = _logged_argv(argv_log)
    assert probe == ["--version"]
    assert "--width" in render_argv and render_argv[render_argv.index("--width") + 1] == "1600"
    assert "--height" in render_argv and render_argv[render_argv.index("--height") + 1] == "900"
    assert "--scale" in render_argv and render_argv[render_argv.index("--scale") + 1] == "2"
    assert "--size" not in render_argv


def test_render_mermaid_to_png_against_12_x_cli_argv(tmp_path, monkeypatch):
    """Issue #1769: a 12.x-style ``mmdc`` that rejects ``--width`` and
    ``--height`` exactly like the published 12.2.0 renders successfully,
    because the wrapper sends it no removed flag."""
    src = tmp_path / "flow.mmd"
    src.write_text("flowchart LR\n  A --> B\n", encoding="utf-8")
    argv_log = _write_fake_mmdc(
        tmp_path, monkeypatch, version="12.2.0", reject="--width,--height"
    )

    out = tmp_path / "flow.png"
    assert render_mermaid_to_png(src, out) == out

    probe, render_argv = _logged_argv(argv_log)
    assert probe == ["--version"]
    assert not {"--width", "--height"} & set(render_argv)
    assert "--size" not in render_argv
    assert render_argv[render_argv.index("--scale") + 1] == "2"
    # The background, theme and Puppeteer overrides ride along unchanged.
    assert render_argv[render_argv.index("--backgroundColor") + 1] == "white"
    assert render_argv[render_argv.index("-c") + 1].endswith(
        "figures/mermaid-theme.json"
    )


def test_render_mermaid_to_png_12_x_cli_explicit_size_is_sent(
    tmp_path, monkeypatch
):
    """An explicit sizing request reaches a 12.x CLI as ``--size``."""
    src = tmp_path / "flow.mmd"
    src.write_text("flowchart LR\n  A --> B\n", encoding="utf-8")
    argv_log = _write_fake_mmdc(
        tmp_path, monkeypatch, version="12.2.0", reject="--width,--height"
    )

    render_mermaid_to_png(src, tmp_path / "flow.png", width=800, height=600)

    _, render_argv = _logged_argv(argv_log)
    assert render_argv[render_argv.index("--size") + 1] == "800"


def test_render_mermaid_to_png_argument_error_is_classified_and_raised(
    tmp_path, monkeypatch
):
    """When the CLI rejects a flag the wrapper sends, the render raises
    ``RenderError`` carrying the CLI diagnostic, classified as an argument
    error — never a launch/environment failure."""
    src = tmp_path / "flow.mmd"
    src.write_text("flowchart LR\n  A --> B\n", encoding="utf-8")
    _write_fake_mmdc(tmp_path, monkeypatch, version="12.2.0", reject="--scale")

    with pytest.raises(RenderError) as excinfo:
        render_mermaid_to_png(src, tmp_path / "flow.png")

    message = str(excinfo.value)
    assert "mmdc failed (exit 1)" in message
    assert "error: unknown option '--scale'" in message
    assert classify_mmdc_failure(message) == MMDC_FAILURE_ARGUMENT
    # The verified releases are named so the operator can compare.
    for version in MMDC_VERIFIED_VERSIONS:
        assert version in message
    assert not (tmp_path / "flow.png").exists()


# --- classify_mmdc_failure ---------------------------------------------------


# commander's diagnostics for a rejected command line (captured from the
# published 12.2.0 CLI). None of these start Chromium.
_ARGUMENT_ERROR_STDERNS = [
    "error: unknown option '--width'\n",
    "error: unknown option '--height'\n",
    "error: option '-s, --scale <scale>' argument 'abc' is invalid. Not a positive number.\n",
    "error: option '-s, --scale <scale>' argument missing\n",
    "error: option '-o, --output <output>' argument 'x.exe' is invalid. Output file must be either md, svg, png, or pdf.\n",
    "Generating single mermaid chart\nerror: unknown option '--bogus'\n",
]

# Puppeteer 25.19.0's diagnostics when the browser cannot start, captured
# from the published 11.17.1 and 12.2.0 CLIs on a host without Chromium's
# sandbox: browser not downloaded, system library missing, sandbox unusable.
_CHROMIUM_LAUNCH_STDERNS = [
    "Generating single mermaid chart\n\nError: Could not find chrome-headless-shell "
    "(ver. 158.0.8127.88). This can occur if either\n 1. you did not perform an "
    "installation before running the script (e.g. `npx puppeteer browsers install "
    "chrome-headless-shell`) or\n 2. your cache path is incorrectly configured "
    "(which is: /home/u/.cache/puppeteer).\n",
    "\nError: Could not find Chrome (ver. 121.0.6167.85). This can occur if either\n",
    "\nError: Failed to launch the browser process:  Code: 127\n\nstderr:\n"
    "/home/u/.cache/puppeteer/chrome-headless-shell/linux-158.0.8127.88/"
    "chrome-headless-shell-linux64/chrome-headless-shell: error while loading shared "
    "libraries: libasound.so.2: cannot open shared object file: No such file or "
    "directory\n\nTROUBLESHOOTING: https://pptr.dev/troubleshooting\n",
    "\nError: Failed to launch the browser process:  Code: null\n\nstderr:\n"
    "[1226/000039.291215:FATAL:content/browser/zygote_host/zygote_host_impl_linux.cc:"
    "144] No usable sandbox! If you are running on Ubuntu 23.10+ or another Linux "
    "distro that has disabled unprivileged user namespaces with AppArmor, see "
    "https://chromium.googlesource.com/chromium/src/+/main/docs/security/apparmor-"
    "userns-restrictions.md. If you want to live dangerously and need an immediate "
    "workaround, you can try using --no-sandbox.\n",
    "Error: Failed to launch the browser process: Running as root without "
    "--no-sandbox is not supported. See https://crbug.com/638180.\n",
]


@pytest.mark.parametrize("stderr", _ARGUMENT_ERROR_STDERNS)
def test_classify_mmdc_failure_argument_error(stderr):
    assert classify_mmdc_failure(stderr) == MMDC_FAILURE_ARGUMENT


@pytest.mark.parametrize("stderr", _CHROMIUM_LAUNCH_STDERNS)
def test_classify_mmdc_failure_chromium_launch(stderr):
    assert classify_mmdc_failure(stderr) == MMDC_FAILURE_CHROMIUM_LAUNCH


@pytest.mark.parametrize(
    "stderr",
    [
        "",
        "\nInput file \"flow.mmd\" doesn't exist\n\n",
        "\nOutput directory \"figures/\" doesn't exist\n\n",
        "Error: Parse error on line 2\n    ... flowchart LR A -->\n",
        "something else went wrong\n",
    ],
)
def test_classify_mmdc_failure_other(stderr):
    """Anything that is neither a rejected command line nor a confirmed
    browser-setup failure is reported as ``other`` so callers fail rather
    than skip on it."""
    assert classify_mmdc_failure(stderr) == MMDC_FAILURE_OTHER


def test_classify_mmdc_failure_argument_error_wins_over_chromium():
    """A rejected flag is the caller's defect even if browser text follows."""
    stderr = "error: unknown option '--width'\nFailed to launch the browser process"
    assert classify_mmdc_failure(stderr) == MMDC_FAILURE_ARGUMENT


def test_mmdc_failure_kinds_are_exported():
    for name in (
        "classify_mmdc_failure",
        "mmdc_sizing_args",
        "MMDC_VERIFIED_VERSIONS",
        "MMDC_FAILURE_ARGUMENT",
        "MMDC_FAILURE_CHROMIUM_LAUNCH",
        "MMDC_FAILURE_OTHER",
    ):
        assert name in render.__all__


def test_render_mermaid_to_png_nonzero_exit_raises_render_error(
    tmp_path, monkeypatch
):
    """Non-zero exit from ``mmdc`` raises ``RenderError`` with the captured
    stderr (mirrors the ``marp`` failure path)."""
    from anvil.lib.render import render_mermaid_to_png

    src = tmp_path / "flow.mmd"
    src.write_text("flowchart LR\n  A --> B\n", encoding="utf-8")

    monkeypatch.setattr(shutil, "which", lambda name: "/usr/local/bin/mmdc")
    monkeypatch.setattr(
        "anvil.lib.render.subprocess.run",
        _fake_mmdc_run(captured={}, stderr="boom: chromium crashed", returncode=1),
    )
    with pytest.raises(RenderError, match="mmdc failed.*boom"):
        render_mermaid_to_png(src, tmp_path / "out.png")


# ---------------------------------------------------------------------------
# check_mmdc_launchable — two-stage PATH + launch-probe (issue #692)
# ---------------------------------------------------------------------------


def test_check_mmdc_launchable_is_exported():
    """The launchability probe + its remediation are part of the public API."""
    from anvil.lib.render import check_mmdc_launchable

    assert callable(check_mmdc_launchable)
    assert "check_mmdc_launchable" in render.__all__
    assert "MMDC_LAUNCH_REMEDIATION" in render.__all__


def test_check_mmdc_available_unchanged_binary_presence_only(monkeypatch):
    """AC (item 4): the existing binary-presence-only contract is preserved.

    ``check_mmdc_available`` must NOT spawn any subprocess — it stays a pure
    ``shutil.which`` test so the 5 existing call sites/tests are unaffected.
    """
    from anvil.lib.render import check_mmdc_available

    monkeypatch.setattr(shutil, "which", lambda name: "/usr/local/bin/mmdc")
    # Any subprocess spawn here would be a contract regression.
    with patch("anvil.lib.render.subprocess.run") as mock_run:
        assert check_mmdc_available() is True
        mock_run.assert_not_called()


def test_check_mmdc_launchable_false_when_not_on_path(monkeypatch):
    """Returns False immediately (no probe spawn) when the binary is absent."""
    from anvil.lib.render import check_mmdc_launchable

    monkeypatch.setattr(shutil, "which", lambda name: None)
    with patch("anvil.lib.render.subprocess.run") as mock_run:
        assert check_mmdc_launchable() is False
        mock_run.assert_not_called()


def test_check_mmdc_launchable_true_on_successful_probe(monkeypatch):
    """Returns True when mmdc is on PATH and the probe render exits 0 + writes PNG.

    Mockable — no real Chromium required at test time (matches the file's
    stated testability discipline).
    """
    from anvil.lib.render import check_mmdc_launchable

    monkeypatch.setattr(shutil, "which", lambda name: "/usr/local/bin/mmdc")

    def fake_run(cmd, *args, **kwargs):
        # cmd is ["mmdc", "--input", <probe.mmd>, "--output", <probe.png>].
        # Simulate mmdc writing the output PNG so probe_png.exists() is True.
        out_idx = cmd.index("--output") + 1
        Path(cmd[out_idx]).write_bytes(b"\x89PNG\r\n")
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout=b"", stderr=b"")

    monkeypatch.setattr("anvil.lib.render.subprocess.run", fake_run)
    assert check_mmdc_launchable() is True


def test_check_mmdc_launchable_false_on_nonzero_exit(monkeypatch):
    """Returns False when mmdc is on PATH but the probe render exits non-zero.

    This is the issue-#692 canary: binary present, Puppeteer/Chromium launch
    fails (pinned Chrome absent from ~/.cache/puppeteer).
    """
    from anvil.lib.render import check_mmdc_launchable

    monkeypatch.setattr(shutil, "which", lambda name: "/usr/local/bin/mmdc")
    fake = subprocess.CompletedProcess(
        args=["mmdc"], returncode=1, stdout=b"", stderr=b"Could not find Chromium"
    )
    monkeypatch.setattr("anvil.lib.render.subprocess.run", lambda *a, **kw: fake)
    assert check_mmdc_launchable() is False


def test_check_mmdc_launchable_false_when_png_not_written(monkeypatch):
    """Returns False when the probe exits 0 but no PNG landed (silent failure)."""
    from anvil.lib.render import check_mmdc_launchable

    monkeypatch.setattr(shutil, "which", lambda name: "/usr/local/bin/mmdc")
    fake = subprocess.CompletedProcess(
        args=["mmdc"], returncode=0, stdout=b"", stderr=b""
    )
    monkeypatch.setattr("anvil.lib.render.subprocess.run", lambda *a, **kw: fake)
    assert check_mmdc_launchable() is False


def test_check_mmdc_launchable_false_on_timeout(monkeypatch):
    """Returns False (not raises) when the probe render times out."""
    from anvil.lib.render import check_mmdc_launchable

    monkeypatch.setattr(shutil, "which", lambda name: "/usr/local/bin/mmdc")
    monkeypatch.setattr(
        "anvil.lib.render.subprocess.run",
        lambda *a, **kw: (_ for _ in ()).throw(
            subprocess.TimeoutExpired(["mmdc"], 30)
        ),
    )
    assert check_mmdc_launchable() is False


def test_check_mmdc_launchable_false_on_oserror(monkeypatch):
    """Returns False (not raises) when the probe spawn raises OSError."""
    from anvil.lib.render import check_mmdc_launchable

    monkeypatch.setattr(shutil, "which", lambda name: "/usr/local/bin/mmdc")
    monkeypatch.setattr(
        "anvil.lib.render.subprocess.run",
        lambda *a, **kw: (_ for _ in ()).throw(OSError("exec format error")),
    )
    assert check_mmdc_launchable() is False


def test_mmdc_launch_remediation_mentions_executable_path_fallback():
    """The remediation string documents the puppeteer executablePath fallback."""
    from anvil.lib.render import MMDC_LAUNCH_REMEDIATION

    assert "executablePath" in MMDC_LAUNCH_REMEDIATION
    assert "puppeteer" in MMDC_LAUNCH_REMEDIATION.lower()


# ---------------------------------------------------------------------------
# Subprocess timeouts & sandbox Puppeteer config (#1590)
# ---------------------------------------------------------------------------


def test_marp_timeout_raises_render_error(tmp_path, monkeypatch):
    deck_md = tmp_path / "deck.md"
    deck_md.write_text("# Hi\n")
    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/marp")
    monkeypatch.setattr(
        "anvil.lib.render.subprocess.run",
        lambda *a, **kw: (_ for _ in ()).throw(
            subprocess.TimeoutExpired(["marp"], 5)
        ),
    )
    with pytest.raises(RenderError, match="timed out"):
        render_marp_to_pdf(deck_md, tmp_path / "out.pdf", timeout=5)


def test_mmdc_timeout_raises_render_error(tmp_path, monkeypatch):
    from anvil.lib.render import render_mermaid_to_png

    src = tmp_path / "flow.mmd"
    src.write_text("flowchart LR\n  A --> B\n")
    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/mmdc")
    monkeypatch.setattr(
        "anvil.lib.render.subprocess.run",
        lambda *a, **kw: (_ for _ in ()).throw(
            subprocess.TimeoutExpired(["mmdc"], 5)
        ),
    )
    with pytest.raises(RenderError, match="timed out"):
        render_mermaid_to_png(src, tmp_path / "out.png", timeout=5)


def test_pdftoppm_timeout_raises_render_error(tmp_path, monkeypatch):
    pdf = tmp_path / "a.pdf"
    pdf.write_bytes(b"%PDF-1.4\n")
    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/pdftoppm")
    monkeypatch.setattr(
        "anvil.lib.render.subprocess.run",
        lambda *a, **kw: (_ for _ in ()).throw(
            subprocess.TimeoutExpired(["pdftoppm"], 5)
        ),
    )
    with pytest.raises(RenderError, match="timed out"):
        render_pdf_to_pngs(pdf, tmp_path / "out", timeout=5)


def test_pandoc_timeout_raises_render_error(tmp_path, monkeypatch):
    src = tmp_path / "doc.md"
    src.write_text("# Hi\n")
    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/pandoc")
    monkeypatch.setattr(
        "anvil.lib.render.subprocess.run",
        lambda *a, **kw: (_ for _ in ()).throw(
            subprocess.TimeoutExpired(["pandoc"], 5)
        ),
    )
    with pytest.raises(RenderError, match="timed out"):
        render_pandoc_to_pdf(src, tmp_path / "out.pdf", timeout=5)


def test_render_respects_anvil_render_timeout_env(tmp_path, monkeypatch):
    src = tmp_path / "doc.md"
    src.write_text("# Hi\n")
    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/pandoc")
    monkeypatch.setenv("ANVIL_RENDER_TIMEOUT_S", "42")
    captured: dict = {}

    def fake_run(cmd, **kw):
        captured["timeout"] = kw.get("timeout")
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

    monkeypatch.setattr("anvil.lib.render.subprocess.run", fake_run)
    render_pandoc_to_pdf(src, tmp_path / "out.pdf")
    assert captured["timeout"] == 42.0


def test_render_mermaid_injects_no_sandbox_puppeteer_config(tmp_path, monkeypatch):
    import json
    from anvil.lib.render import render_mermaid_to_png

    src = tmp_path / "flow.mmd"
    src.write_text("flowchart LR\n  A --> B\n")
    out = tmp_path / "flow.png"
    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/mmdc")
    monkeypatch.setenv("ANVIL_CHROMIUM_NO_SANDBOX", "1")

    captured: dict = {}

    def fake_run(cmd, **kw):
        if "--version" in cmd:
            return subprocess.CompletedProcess(
                args=cmd, returncode=0, stdout="11.17.1\n", stderr=""
            )
        captured["cmd"] = list(cmd)
        idx = cmd.index("-p")
        captured["puppeteer_json"] = json.loads(
            Path(cmd[idx + 1]).read_text(encoding="utf-8")
        )
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

    monkeypatch.setattr("anvil.lib.render.subprocess.run", fake_run)
    render_mermaid_to_png(src, out)
    assert "-p" in captured["cmd"]
    assert captured["puppeteer_json"] == {"args": ["--no-sandbox"]}


def test_render_mermaid_preserves_explicit_puppeteer_config(tmp_path, monkeypatch):
    from anvil.lib.render import render_mermaid_to_png

    src = tmp_path / "flow.mmd"
    src.write_text("flowchart LR\n  A --> B\n")
    custom_p = tmp_path / "puppeteer.json"
    custom_p.write_text('{"executablePath": "/usr/bin/chrome"}', encoding="utf-8")
    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/mmdc")
    monkeypatch.setenv("ANTIGRAVITY_AGENT", "1")

    captured: dict = {}
    monkeypatch.setattr(
        "anvil.lib.render.subprocess.run", _fake_mmdc_run(captured)
    )
    render_mermaid_to_png(src, tmp_path / "flow.png", puppeteer_config=custom_p)
    assert captured["cmd"].count("-p") == 1
    assert captured["cmd"][captured["cmd"].index("-p") + 1] == str(custom_p)
