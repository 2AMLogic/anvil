"""Tests for `anvil/skills/diff/lib/cli.py` (issue #925).

Mirrors the ``project-share``/``cli.py`` precedent (issue #755): a
directly runnable argparse entry point that loads its sibling `lib/`
package via ``anvil.lib.skill_lib_loader`` at call time (not at module
import time -- module-level imports stay stdlib-only, verified in a
subprocess with a stripped ``sys.path``).

Covered:

- CLI module present + module-level imports are stdlib-only.
- ``files`` mode happy path with ``--no-serve``: exit 0, HTML printed,
  nothing written (no ``--out``).
- ``files`` mode with ``--out``: the HTML lands at the given path.
- ``versions`` mode happy path against two real version dirs (with a
  ``.review`` sidecar on the newer one) — exit 0, overlay content present.
- ``versions`` mode review-note placement (issue #1651): a note is inline
  only when its evidence span names the displayed body and that line has a
  row; a span in an included file, or past the body's end, is a
  document-level note on the same side, shown exactly once with its span.
- ``deslop`` mode happy path against a real ``emit/`` dir.
- Missing-file / missing-version error paths: exit 1, diagnostic on
  stderr, nothing written.

Test filename is distinct per the #58 packaging convention.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

_HERE = Path(__file__).resolve().parent
_LIB_DIR = _HERE.parent / "lib"
_CLI_PY = _LIB_DIR / "cli.py"


_PANE_NOTE_RE = re.compile(
    r'<li class="note-[^"]+"><strong>\[review:[^\]]+\]</strong>(.*?)</li>',
    re.DOTALL,
)


def _load_cli():
    name = "diff_cli"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, _CLI_PY)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


cli = _load_cli()


class TestCliModuleShape(unittest.TestCase):
    def test_cli_file_present(self) -> None:
        self.assertTrue(_CLI_PY.is_file(), f"missing CLI module: {_CLI_PY}")

    def test_module_import_is_stdlib_only(self) -> None:
        with TemporaryDirectory() as td:
            code = (
                "import sys; "
                "sys.path = [p for p in sys.path if p not in ('', '.')]; "
                "import importlib.util as u; "
                f"s = u.spec_from_file_location('cli_probe', {str(_CLI_PY)!r}); "
                "m = u.module_from_spec(s); s.loader.exec_module(m); "
                "print('ok')"
            )
            env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
            result = subprocess.run(
                [sys.executable, "-c", code],
                capture_output=True,
                text=True,
                cwd=td,
                env=env,
            )
        self.assertEqual(
            result.returncode, 0, f"standalone import failed:\n{result.stderr}"
        )
        self.assertIn("ok", result.stdout)


class TestCliFilesMode(unittest.TestCase):
    def test_no_serve_prints_html_and_writes_nothing(self) -> None:
        with TemporaryDirectory() as td:
            left = Path(td) / "before.md"
            right = Path(td) / "after.md"
            left.write_text("The cat sat.\n", encoding="utf-8")
            right.write_text("The cat sat quietly.\n", encoding="utf-8")

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli.main(
                    ["files", str(left), str(right), "--no-serve", "--lint", "none"]
                )
            self.assertEqual(rc, 0)
            out = buf.getvalue()
            self.assertIn("<!DOCTYPE html>", out)
            self.assertIn("quietly", out)
            # No stray output files.
            self.assertEqual(sorted(p.name for p in Path(td).iterdir()), ["after.md", "before.md"])

    def test_out_flag_writes_html_file(self) -> None:
        with TemporaryDirectory() as td:
            left = Path(td) / "before.md"
            right = Path(td) / "after.md"
            left.write_text("a\n", encoding="utf-8")
            right.write_text("b\n", encoding="utf-8")
            out_path = Path(td) / "view.html"

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli.main(
                    [
                        "files",
                        str(left),
                        str(right),
                        "--no-serve",
                        "--out",
                        str(out_path),
                        "--lint",
                        "none",
                    ]
                )
            self.assertEqual(rc, 0)
            self.assertTrue(out_path.is_file())
            self.assertIn("<!DOCTYPE html>", out_path.read_text(encoding="utf-8"))

    def test_missing_file_exits_nonzero(self) -> None:
        with TemporaryDirectory() as td:
            left = Path(td) / "before.md"
            left.write_text("a\n", encoding="utf-8")
            buf_out, buf_err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(buf_out), contextlib.redirect_stderr(
                buf_err
            ):
                rc = cli.main(
                    ["files", str(left), str(Path(td) / "missing.md"), "--no-serve"]
                )
            self.assertEqual(rc, 1)
            self.assertIn("not found", buf_err.getvalue())


class TestCliVersionsMode(unittest.TestCase):
    def test_versions_mode_with_review_overlay(self) -> None:
        with TemporaryDirectory() as td:
            thread_dir = Path(td)
            v1 = thread_dir / "acme.1"
            v1.mkdir()
            (v1 / "acme.md").write_text("Opening line.\nSecond line.\n", encoding="utf-8")

            v2 = thread_dir / "acme.2"
            v2.mkdir()
            (v2 / "acme.md").write_text(
                "Opening line revised.\nSecond line.\n", encoding="utf-8"
            )
            review_dir = thread_dir / "acme.2.review"
            review_dir.mkdir()
            (review_dir / "_review.json").write_text(
                json.dumps(
                    {
                        "schema_version": "1",
                        "kind": "judgment",
                        "version_dir": "acme.2",
                        "critic_id": "diff-test",
                        "scores": [
                            {
                                "dimension": "9_rhetorical_economy",
                                "score": 6,
                                "max": 7,
                                "evidence_span": "acme.md:L1",
                                "justification": "Tightened.",
                            }
                        ],
                        "findings": [],
                    }
                ),
                encoding="utf-8",
            )

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli.main(
                    ["versions", str(thread_dir), "acme", "--no-serve", "--lint", "none"]
                )
            self.assertEqual(rc, 0)
            out = buf.getvalue()
            self.assertIn("Tightened", out)
            self.assertIn("revised", out)

    def test_versions_mode_diffs_deck_source_not_larger_speaker_notes(self) -> None:
        with TemporaryDirectory() as td:
            thread_dir = Path(td)
            notes = "ZZSPEAKERNOTE token that dwarfs the slide source.\n" * 40
            for n, heading in ((1, "North"), (2, "South")):
                version_dir = thread_dir / f"pitch.{n}"
                version_dir.mkdir()
                (version_dir / "deck.md").write_text(
                    f"---\nmarp: true\n---\n\n# {heading}\n", encoding="utf-8"
                )
                (version_dir / "speaker-notes.md").write_text(notes, encoding="utf-8")

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli.main(
                    [
                        "versions",
                        str(thread_dir),
                        "pitch",
                        "--no-serve",
                        "--lint",
                        "none",
                    ]
                )
            self.assertEqual(rc, 0)
            out = buf.getvalue()
            self.assertIn("North", out)
            self.assertIn("South", out)
            self.assertNotIn("ZZSPEAKERNOTE", out)

    def test_versions_mode_diffs_deck_source_not_larger_changelog(self) -> None:
        with TemporaryDirectory() as td:
            thread_dir = Path(td)
            changelog = "ZZCHANGELOG token that dwarfs the slide source.\n" * 40
            for n, heading in ((1, "North"), (2, "South")):
                version_dir = thread_dir / f"talk.{n}"
                version_dir.mkdir()
                (version_dir / "deck.md").write_text(
                    f"---\nmarp: true\n---\n\n# {heading}\n", encoding="utf-8"
                )
                (version_dir / "changelog.md").write_text(changelog, encoding="utf-8")
                notes_dir = version_dir / "notes"
                notes_dir.mkdir()
                (notes_dir / "slide-1.md").write_text(
                    "Long notes.\n" * 40, encoding="utf-8"
                )

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli.main(
                    [
                        "versions",
                        str(thread_dir),
                        "talk",
                        "--no-serve",
                        "--lint",
                        "none",
                    ]
                )
            self.assertEqual(rc, 0)
            out = buf.getvalue()
            self.assertIn("North", out)
            self.assertIn("South", out)
            self.assertNotIn("ZZCHANGELOG", out)

    def test_versions_mode_missing_thread_exits_nonzero(self) -> None:
        with TemporaryDirectory() as td:
            buf_out, buf_err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(buf_out), contextlib.redirect_stderr(
                buf_err
            ):
                rc = cli.main(["versions", td, "acme", "--no-serve"])
            self.assertEqual(rc, 1)
            self.assertTrue(buf_err.getvalue())


# Review placements from issue #1651, as ``marker -> evidence_span``. The
# body is ``paper.tex`` (three lines); it includes ``sections/method.tex``
# (six lines).
_SPANS = {
    "BODY-L3": "paper.tex:L3",
    "LEADING-SPACE": " paper.tex:L1",
    "INCLUDED-L2": "sections/method.tex:L2",
    "INCLUDED-L6": "sections/method.tex:L6",
    "BODY-PAST-EOF": "paper.tex:L40-L42",
    "THREAD-ONLY": "alias.tex:L2",
    "SLIDE": "deck.pdf:slide=7",
    "PAGE": "paper.pdf:page=2",
}


def _write_paper_version(version_dir: Path, closing: str) -> None:
    (version_dir / "sections").mkdir(parents=True)
    (version_dir / "paper.tex").write_text(
        "\\section{Method}\n\\input{sections/method}\n" + closing + "\n",
        encoding="utf-8",
    )
    (version_dir / "sections" / "method.tex").write_text(
        "".join(f"Method sentence {n}.\n" for n in range(1, 7)),
        encoding="utf-8",
    )


def _write_placement_review(critic_dir: Path, spans: dict) -> None:
    """One scored dimension and one finding per ``marker -> span``."""

    critic_dir.mkdir()
    payload = {
        "schema_version": "1",
        "kind": "judgment",
        "version_dir": critic_dir.name.rsplit(".", 1)[0],
        "critic_id": "diff-test",
        "scores": [
            {
                "dimension": f"dim_{n}",
                "score": 4,
                "max": 7,
                "evidence_span": span,
                "justification": f"SCORE-{marker}",
            }
            for n, (marker, span) in enumerate(spans.items(), start=1)
        ],
        "findings": [
            {
                "severity": "minor",
                "evidence_span": span,
                "rationale": f"FINDING-{marker}",
                "suggested_fix": "Fix it.",
            }
            for marker, span in spans.items()
        ],
    }
    (critic_dir / "_review.json").write_text(
        json.dumps(payload), encoding="utf-8"
    )


def _page_regions(page: str) -> dict:
    """Cut a rendered page into the four places a note can be shown."""

    rail, sep, panes = page.partition('<main class="panes">')
    assert sep, "page has no panes"
    left, sep, right = panes.partition('<section class="pane pane-right">')
    assert sep, "page has no right pane"
    before, _, after = rail.partition("Document-level notes (after)")
    return {
        "rail_before": before,
        "rail_after": after,
        "pane_left": left,
        "pane_right": right,
    }


def _row(pane: str, line: int) -> str:
    match = re.search(
        rf'<div class="line[^"]*" data-line="{line}">(.*?)</div>', pane, re.S
    )
    assert match, f"pane has no row for line {line}"
    return match.group(1)


class TestCliVersionsReviewNotePlacement(unittest.TestCase):
    """Issue #1651: place a review note by the file its span names."""

    def _render(self, td: str, *, review_on: str) -> str:
        thread_dir = Path(td)
        _write_paper_version(thread_dir / "paper.1", "The closing claim holds.")
        _write_paper_version(
            thread_dir / "paper.2", "The closing claim holds broadly."
        )
        # Neither a colliding thread-relative path nor a thread-only
        # alias makes the review's version-relative path name the body.
        body = thread_dir / review_on / "paper.tex"
        (body.parent / " paper.tex").write_text("Separate file.\n", encoding="utf-8")
        (thread_dir / "sections").mkdir()
        (thread_dir / "sections" / "method.tex").symlink_to(body)
        (thread_dir / "alias.tex").symlink_to(body)
        _write_placement_review(thread_dir / f"{review_on}.review", _SPANS)

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = cli.main(
                [
                    "versions",
                    str(thread_dir),
                    "paper",
                    "--from",
                    "1",
                    "--to",
                    "2",
                    "--lint",
                    "none",
                    "--no-serve",
                ]
            )
        self.assertEqual(rc, 0)
        return buf.getvalue()

    def test_numbered_span_is_inline_for_explicit_and_latest_destination(self) -> None:
        from anvil.lib.latest_resolution import update_latest_symlinks

        with TemporaryDirectory() as td:
            thread = Path(td)
            _write_paper_version(thread / "paper.1", "First closing.")
            _write_paper_version(thread / "paper.2", "Revised closing.")
            _write_placement_review(
                thread / "paper.2.review", {"NUMBERED": "paper.2/paper.tex:L2-L3"}
            )
            update_latest_symlinks(thread, "paper")
            self.assertTrue((thread / "paper.latest").samefile(thread / "paper.2"))
            args = ["versions", td, "paper", "--from", "1", "--lint", "none", "--no-serve"]
            for destination in (["--to", "2"], []):
                with self.subTest(destination=destination):
                    buf = io.StringIO()
                    with contextlib.redirect_stdout(buf):
                        rc = cli.main([*args, *destination])
                    self.assertEqual(rc, 0)
                    page = buf.getvalue()
                    row = _row(_page_regions(page)["pane_right"], 2)
                    for note in ("SCORE-NUMBERED", "FINDING-NUMBERED"):
                        self.assertEqual(page.count(note), 1)
                        self.assertIn(note, row)

    def test_every_note_is_shown_once_and_only_the_body_anchor_is_inline(
        self,
    ) -> None:
        with TemporaryDirectory() as td:
            page = self._render(td, review_on="paper.2")
        regions = _page_regions(page)

        # Scored dimensions and findings follow the same rule.
        for kind in ("SCORE", "FINDING"):
            for marker in _SPANS:
                note = f"{kind}-{marker}"
                with self.subTest(note=note):
                    self.assertEqual(page.count(note), 1, "visible exactly once")
                    if marker == "BODY-L3":
                        self.assertIn(note, _row(regions["pane_right"], 3))
                    else:
                        self.assertIn(note, regions["rail_after"])

        # Nothing sits beside the include directive, or anywhere on the
        # side that was not reviewed.
        self.assertNotIn('class="notes"', _row(regions["pane_right"], 2))
        self.assertNotIn('class="notes"', regions["pane_left"])
        self.assertNotIn("Document-level notes (before)", page)

        # A note that is not inline keeps its original evidence span --
        # once for the scored dimension, once for the finding.
        for marker, span in _SPANS.items():
            if marker != "BODY-L3":
                with self.subTest(span=span):
                    self.assertEqual(regions["rail_after"].count(span), 2)

    def test_notes_stay_on_the_side_of_the_reviewed_version(self) -> None:
        with TemporaryDirectory() as td:
            page = self._render(td, review_on="paper.1")
        regions = _page_regions(page)

        for kind in ("SCORE", "FINDING"):
            for marker in _SPANS:
                note = f"{kind}-{marker}"
                with self.subTest(note=note):
                    self.assertEqual(page.count(note), 1, "visible exactly once")
                    if marker == "BODY-L3":
                        self.assertIn(note, _row(regions["pane_left"], 3))
                    else:
                        self.assertIn(note, regions["rail_before"])

        self.assertNotIn('class="notes"', regions["pane_right"])
        self.assertNotIn("Document-level notes (after)", page)


def _write_review(critic_dir: Path, version_dir: str) -> None:
    critic_dir.mkdir(parents=True, exist_ok=True)
    (critic_dir / "_review.json").write_text(
        json.dumps(
            {
                "schema_version": "1",
                "kind": "judgment",
                "version_dir": version_dir,
                "critic_id": "diff-test",
                "scores": [
                    {
                        "dimension": "9_rhetorical_economy",
                        "score": 6,
                        "max": 7,
                        "evidence_span": "acme.md:L1",
                        "justification": f"Reviewed {version_dir}.",
                    }
                ],
                "findings": [],
            }
        ),
        encoding="utf-8",
    )


def _make_thread(thread_dir: Path, revisions: int, reviewed: tuple) -> None:
    for n in range(1, revisions + 1):
        version_dir = thread_dir / f"acme.{n}"
        version_dir.mkdir()
        (version_dir / "acme.md").write_text(
            f"Revision {n} opening line.\nSecond line.\n", encoding="utf-8"
        )
        if n in reviewed:
            _write_review(thread_dir / f"acme.{n}.review", f"acme.{n}")


def _render_versions(thread_dir: Path, *extra: str) -> str:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = cli.main(
            ["versions", str(thread_dir), "acme", "--no-serve", "--lint", "none", *extra]
        )
    assert rc == 0
    return buf.getvalue()


def _note(version_dir: str) -> str:
    return f" 9_rhetorical_economy: 6/7 -- Reviewed {version_dir}."


def _pane_notes(html: str) -> dict:
    """Map each pane (``left``/``right``) to the review notes rendered in it."""

    regions = _page_regions(html)
    return {
        side: _PANE_NOTE_RE.findall(regions[f"pane_{side}"])
        for side in ("left", "right")
    }


class TestCliVersionsModeReviewSelection(unittest.TestCase):
    """A pane shows the review of the revision it displays, however that
    revision was selected (#1645)."""

    def test_review_alias_behind_body_symlink_is_not_shown(self) -> None:
        with TemporaryDirectory() as td:
            thread_dir = Path(td)
            _make_thread(thread_dir, revisions=3, reviewed=(1, 2))
            os.symlink("acme.3", thread_dir / "acme.latest")
            os.symlink("acme.2.review", thread_dir / "acme.latest.review")

            default = _pane_notes(_render_versions(thread_dir))
            explicit = _pane_notes(_render_versions(thread_dir, "--to", "3"))

            self.assertEqual(default, {"left": [_note("acme.2")], "right": []})
            self.assertEqual(default, explicit)

    def test_pinned_body_symlink_shows_its_own_review(self) -> None:
        with TemporaryDirectory() as td:
            thread_dir = Path(td)
            _make_thread(thread_dir, revisions=3, reviewed=(2,))
            os.symlink("acme.2", thread_dir / "acme.latest")

            default = _pane_notes(_render_versions(thread_dir))
            explicit = _pane_notes(_render_versions(thread_dir, "--to", "2"))

            self.assertEqual(default, {"left": [], "right": [_note("acme.2")]})
            self.assertEqual(default, explicit)

    def test_advancing_body_symlink_keeps_body_and_review_on_same_revision(self) -> None:
        from unittest import mock

        from anvil.lib.latest_resolution import update_latest_symlinks

        with TemporaryDirectory() as td:
            thread_dir = Path(td)
            _make_thread(thread_dir, revisions=2, reviewed=(2,))
            update_latest_symlinks(thread_dir, "acme")
            new_version = thread_dir / "acme.3"
            read_text = cli._read_text

            def publish_before_read(path: Path) -> str:
                if not new_version.exists():
                    new_version.mkdir()
                    (new_version / "acme.md").write_text(
                        "Revision 3 opening line.\nSecond line.\n", encoding="utf-8"
                    )
                    update_latest_symlinks(thread_dir, "acme")
                return read_text(path)

            with mock.patch.object(cli, "_read_text", side_effect=publish_before_read):
                html = _render_versions(thread_dir)

            self.assertEqual((thread_dir / "acme.latest").resolve(), new_version.resolve())
            self.assertEqual(_pane_notes(html), {"left": [], "right": [_note("acme.2")]})
            right_row = _row(_page_regions(html)["pane_right"], 1)
            right_text = re.sub(r"<[^>]+>", "", right_row)
            self.assertIn("Revision 2 opening line.", right_text)
            self.assertNotIn("Revision 3 opening line.", right_text)

    def test_real_latest_directory_keeps_discovery_beside_it(self) -> None:
        with TemporaryDirectory() as td:
            thread_dir = Path(td)
            _make_thread(thread_dir, revisions=2, reviewed=())
            latest = thread_dir / "acme.latest"
            latest.mkdir()
            (latest / "acme.md").write_text("Pinned opening line.\n", encoding="utf-8")
            _write_review(thread_dir / "acme.latest.review", "acme.latest")

            notes = _pane_notes(_render_versions(thread_dir))

            self.assertEqual(notes, {"left": [], "right": [_note("acme.latest")]})


class TestCliDeslopMode(unittest.TestCase):
    def test_deslop_mode_happy_path(self) -> None:
        with TemporaryDirectory() as td:
            origin = Path(td) / "site-copy.md"
            origin.write_text("We delve into the details.\n", encoding="utf-8")

            thread_dir = Path(td) / "scratch"
            emit_dir = thread_dir / "emit"
            emit_dir.mkdir(parents=True)
            (emit_dir / "cleaned.txt").write_text(
                "We explain the details.\n", encoding="utf-8"
            )
            (emit_dir / "rationale.md").write_text(
                "# Deslop rationale\n\n- Replaced 'delve' with a plain verb.\n",
                encoding="utf-8",
            )

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli.main(
                    [
                        "deslop",
                        str(thread_dir),
                        "--origin",
                        str(origin),
                        "--no-serve",
                        "--lint",
                        "none",
                    ]
                )
            self.assertEqual(rc, 0)
            out = buf.getvalue()
            self.assertIn("explain", out)
            self.assertIn("Replaced", out)


class TestCliAgentNonBlockingGuard(unittest.TestCase):
    def test_antigravity_agent_defaults_to_non_blocking_temp_file(self) -> None:
        from unittest import mock

        with TemporaryDirectory() as td:
            left = Path(td) / "before.md"
            right = Path(td) / "after.md"
            left.write_text("Old sentence.\n", encoding="utf-8")
            right.write_text("New sentence.\n", encoding="utf-8")

            buf = io.StringIO()
            buf.isatty = lambda: True
            with mock.patch.dict(os.environ, {"ANTIGRAVITY_AGENT": "1"}, clear=False):
                with mock.patch("http.server.HTTPServer.serve_forever") as mock_serve:
                    with contextlib.redirect_stdout(buf):
                        rc = cli.main(
                            ["files", str(left), str(right), "--lint", "none"]
                        )
            self.assertEqual(rc, 0)
            mock_serve.assert_not_called()
            out = buf.getvalue().strip()
            self.assertTrue(out.startswith("wrote "), f"expected wrote <path>, got {out!r}")
            written_path = Path(out.removeprefix("wrote ").strip())
            try:
                self.assertTrue(written_path.is_file())
                self.assertEqual(written_path.stat().st_mode & 0o077, 0)
                self.assertIn("<!DOCTYPE html>", written_path.read_text(encoding="utf-8"))
            finally:
                written_path.unlink(missing_ok=True)

    def test_antigravity_agent_with_explicit_out_writes_out_and_exits(self) -> None:
        from unittest import mock

        with TemporaryDirectory() as td:
            left = Path(td) / "before.md"
            right = Path(td) / "after.md"
            out_path = Path(td) / "diff.html"
            left.write_text("Old.\n", encoding="utf-8")
            right.write_text("New.\n", encoding="utf-8")

            buf = io.StringIO()
            with mock.patch.dict(os.environ, {"ANTIGRAVITY_AGENT": "1"}, clear=False):
                with mock.patch("http.server.HTTPServer.serve_forever") as mock_serve:
                    with contextlib.redirect_stdout(buf):
                        rc = cli.main(
                            [
                                "files",
                                str(left),
                                str(right),
                                "--out",
                                str(out_path),
                                "--lint",
                                "none",
                            ]
                        )
            self.assertEqual(rc, 0)
            mock_serve.assert_not_called()
            self.assertTrue(out_path.is_file())
            self.assertIn(str(out_path), buf.getvalue())

    def test_serve_flag_overrides_antigravity_agent_guard(self) -> None:
        from unittest import mock

        with TemporaryDirectory() as td:
            left = Path(td) / "before.md"
            right = Path(td) / "after.md"
            left.write_text("Old.\n", encoding="utf-8")
            right.write_text("New.\n", encoding="utf-8")

            buf = io.StringIO()
            with mock.patch.dict(os.environ, {"ANTIGRAVITY_AGENT": "1"}, clear=False):
                with mock.patch(
                    "http.server.HTTPServer.serve_forever",
                    side_effect=KeyboardInterrupt,
                ) as mock_serve:
                    with contextlib.redirect_stdout(buf):
                        rc = cli.main(
                            ["files", str(left), str(right), "--serve", "--lint", "none"]
                        )
            self.assertEqual(rc, 0)
            mock_serve.assert_called_once()

    def test_unset_antigravity_agent_with_redirected_stdout_writes_file(self) -> None:
        from unittest import mock

        with TemporaryDirectory() as td:
            doc = Path(td) / "source.md"
            doc.write_text("Private draft.", encoding="utf-8")
            with (
                mock.patch.dict(os.environ, {"ANTIGRAVITY_AGENT": ""}),
                mock.patch("http.server.HTTPServer.serve_forever", side_effect=AssertionError),
                contextlib.redirect_stdout(io.StringIO()) as buf,
            ):
                self.assertEqual(cli.main(["files", str(doc), str(doc), "--lint", "none"]), 0)
            path = Path(buf.getvalue().strip().removeprefix("wrote "))
            try:
                self.assertIn("Private draft.", path.read_text(encoding="utf-8"))
            finally:
                path.unlink(missing_ok=True)

    def test_unset_antigravity_agent_serves_by_default_on_tty(self) -> None:
        from unittest import mock

        with TemporaryDirectory() as td:
            left = Path(td) / "before.md"
            right = Path(td) / "after.md"
            left.write_text("Old.\n", encoding="utf-8")
            right.write_text("New.\n", encoding="utf-8")

            env_without_agy = {
                k: v for k, v in os.environ.items() if k != "ANTIGRAVITY_AGENT"
            }
            buf = io.StringIO()
            buf.isatty = lambda: True
            with mock.patch.dict(os.environ, env_without_agy, clear=True):
                with mock.patch(
                    "http.server.HTTPServer.serve_forever",
                    side_effect=KeyboardInterrupt,
                ) as mock_serve:
                    with contextlib.redirect_stdout(buf):
                        rc = cli.main(
                            ["files", str(left), str(right), "--lint", "none"]
                        )
            self.assertEqual(rc, 0)
            mock_serve.assert_called_once()

    def test_diff_docs_mention_non_blocking_and_is_daemon(self) -> None:
        skill_md = (_HERE.parent / "SKILL.md").read_text(encoding="utf-8")
        cmd_md = (_HERE.parent / "commands" / "diff.md").read_text(encoding="utf-8")
        for doc in (skill_md, cmd_md):
            self.assertIn("--no-serve", doc)
            self.assertIn("--serve", doc)
            self.assertIn("IsDaemon: true", doc)
            self.assertIn("ANTIGRAVITY_AGENT", doc)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
