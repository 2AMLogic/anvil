"""Read-ceiling guard: every markdown file installed from ``anvil/`` fits one
Antigravity CLI ``read_file`` call (#1658).

``read_file`` returns at most 46,080 bytes / 800 lines, so a larger
``SKILL.md``, ``commands/*.md`` or ``rubric.md`` is cut off before its closing
steps. #1591 split the twelve documents that were over; this keeps the tree
under the bound.

Worked-example artifacts and test fixtures are not procedures an agent reads
whole, so ``examples/`` and ``tests/`` directories are outside the bound.
"""

from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

MAX_BYTES = 46_080
MAX_LINES = 800

EXCLUDED_DIRS = {"examples", "tests"}

REMEDY = (
    "Move the detail into a references/ file beside it "
    "(anvil/skills/<skill>/references/<topic>.md, or anvil/lib/references/ for "
    "the lib) and link it from the parent, the split #1591 used."
)


def _scan(repo_root: Path) -> list[tuple[str, int, int]]:
    """Return ``(repo-relative path, bytes, lines)`` for every markdown file
    under ``anvil/`` outside ``examples/`` and ``tests/`` directories."""
    anvil = repo_root / "anvil"
    found: list[tuple[str, int, int]] = []
    for path in sorted(anvil.rglob("*.md")):
        if not EXCLUDED_DIRS.isdisjoint(path.relative_to(anvil).parts[:-1]):
            continue
        data = path.read_bytes()
        found.append(
            (
                path.relative_to(repo_root).as_posix(),
                len(data),
                len(data.decode("utf-8").splitlines()),
            )
        )
    return found


def _over_ceiling(scanned: list[tuple[str, int, int]]) -> list[str]:
    """Return one line per scanned file over either bound, naming the file,
    its size and the bound it exceeded."""
    lines: list[str] = []
    for rel, n_bytes, n_lines in scanned:
        breaches = [
            f"{count:,} {unit} (max {limit:,})"
            for count, limit, unit in (
                (n_bytes, MAX_BYTES, "bytes"),
                (n_lines, MAX_LINES, "lines"),
            )
            if count > limit
        ]
        if breaches:
            lines.append(f"{rel}: {', '.join(breaches)}")
    return lines


def test_every_installed_markdown_file_fits_one_read() -> None:
    scanned = _scan(REPO_ROOT)
    assert scanned, f"no markdown files found under {REPO_ROOT / 'anvil'}"
    offenders = _over_ceiling(scanned)
    assert not offenders, "\n".join(
        [
            (
                f"{len(offenders)} file(s) under anvil/ exceed Antigravity's "
                f"read_file ceiling of {MAX_BYTES:,} bytes / {MAX_LINES} lines "
                "and are cut off when an agent reads them whole:"
            ),
            *(f"  {line}" for line in offenders),
            REMEDY,
        ]
    )


def test_scan_measures_in_scope_files_and_flags_each_bound(
    tmp_path: Path,
) -> None:
    def write(rel: str, text: str) -> None:
        path = tmp_path / "anvil" / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    at_limit = "x" * (MAX_BYTES - 1) + "\n"
    over_bytes = "x" * MAX_BYTES + "\n"
    huge = "x" * (2 * MAX_BYTES) + "\n"
    write("skills/x/commands/at-limit.md", at_limit)
    write("skills/x/commands/over-bytes.md", over_bytes)
    write("skills/x/commands/over-lines.md", "x\n" * (MAX_LINES + 1))
    write("skills/x/examples/huge.md", huge)
    write("skills/x/tests/huge.md", huge)
    write("skills/x/references/note.md", "see the parent\n")

    scanned = _scan(tmp_path)
    assert sorted(rel for rel, _, _ in scanned) == [
        "anvil/skills/x/commands/at-limit.md",
        "anvil/skills/x/commands/over-bytes.md",
        "anvil/skills/x/commands/over-lines.md",
        "anvil/skills/x/references/note.md",
    ]
    assert _over_ceiling(scanned) == [
        "anvil/skills/x/commands/over-bytes.md: 46,081 bytes (max 46,080)",
        "anvil/skills/x/commands/over-lines.md: 801 lines (max 800)",
    ]
