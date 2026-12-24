#!/usr/bin/env python3
"""changelog-fragments.py - per-PR changelog fragments (issue #1708).

Why this exists: every changelog-worthy PR used to insert its entry at the
same anchor in CHANGELOG.md (the top of `### Fixed` / `### Added` under
`[Unreleased]`), so any two open PRs conflicted there, every time. Together
with the single monotonic VERSION that made installed-surface PRs mutually
exclusive: PR #1685 lost five Doctor -> Judge cycles to sibling merges with no
code finding after the first.

A PR now writes its entry as its own file and never edits CHANGELOG.md:

    changelog.d/<slug>.<category>.md

  <category>  added | changed | deprecated | removed | fixed | security
              (the Keep-a-Changelog headings, lower-cased)
  <slug>      letters, digits, `.`, `_`, `-`; by convention
              <issue-number>-<a-few-words>, which is what keeps two PRs from
              choosing the same name
  content     the entry as it should read in the release notes. A leading
              `- ` is optional; without one the text becomes a single bullet.

Two differently named files cannot conflict. scripts/post-merge-release.sh
runs `collate` on main after the merge.

Usage:
  changelog-fragments.py check --base <ref> [--head <ref>] [--root <dir>]
      PR-time gate (CI: .github/workflows/version-bump-gate.yml). Looks only at
      the PR's own diff, from merge-base(base, head) to head: CHANGELOG.md must
      be untouched, pending fragments must be preserved, and new fragments
      must be well-formed regular files. Whether a PR *owes* an entry is a different
      question, answered by scripts/check-changelog-entry.sh. With or without
      the direct-edit marker below, CHANGELOG.md must stay a regular file.
  changelog-fragments.py collate [--dry-run] [--root <dir>]
      Insert every pending fragment at the top of its `### <Category>` heading
      under `## [Unreleased]` in CHANGELOG.md (creating either heading when it
      is missing) and delete the fragment file. Entry and deletion happen in
      one run, so an entry lands exactly once and a second run is a no-op.
  changelog-fragments.py list [--root <dir>]
      Print the pending fragments, one path per line, in collation order.

A malformed name that is already under changelog.d/ is reported on stderr and
left in place by `collate` and `list`: one stray file must not block every
other pending entry. A symlink at the directory or at a fragment name stops
collation before any entry is read or removed. So does a CHANGELOG.md that
exists and is not a regular file: the writer commits that path, and entries
written through a link would land in a file its commit does not carry.

Direct-edit marker: an editorial change that has to touch CHANGELOG.md itself
(a typo in a released section) declares it with the literal string
    <!-- anvil:changelog-edit -->
in the PR body (the PR_BODY environment variable) or in a commit message
between --base and --head.

Exit codes:
  0 - check: clean. collate / list: done (including nothing pending).
  1 - rejected changelog change or invalid fragment input.
  2 - could not evaluate (bad usage, an unresolvable ref, not a git repo).
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

FRAGMENT_DIR = "changelog.d"
CHANGELOG = "CHANGELOG.md"
README = "README.md"
EDIT_MARKER = "<!-- anvil:changelog-edit -->"
# Git tree modes of a regular file (plain, executable).
REGULAR_MODES = (b"100644", b"100755")

# Keep-a-Changelog order; the position is the rank a new heading is placed by.
CATEGORIES = (
    ("added", "Added"),
    ("changed", "Changed"),
    ("deprecated", "Deprecated"),
    ("removed", "Removed"),
    ("fixed", "Fixed"),
    ("security", "Security"),
)
TITLES = dict(CATEGORIES)
RANK = {title: rank for rank, (_, title) in enumerate(CATEGORIES)}
CATEGORY_LIST = " | ".join(key for key, _ in CATEGORIES)

NAME_RE = re.compile(
    r"^[A-Za-z0-9][A-Za-z0-9._-]*\.(?P<category>"
    + "|".join(key for key, _ in CATEGORIES)
    + r")\.md$"
)
UNRELEASED_RE = re.compile(r"^## \[Unreleased\]\s*$", re.IGNORECASE)
HEADING_RE = re.compile(r"^#{1,3} ")

PROG = "changelog-fragments"


def _warn(message: str) -> None:
    print(f"{PROG}: warning: {message}", file=sys.stderr)


def _git(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", str(root), *args], capture_output=True, text=True, check=False
    )


def _default_root() -> Path:
    top = _git(Path.cwd(), "rev-parse", "--show-toplevel")
    if top.returncode == 0 and top.stdout.strip():
        return Path(top.stdout.strip())
    return Path.cwd()


def category_of(name: str) -> str | None:
    """The category key a fragment file name declares, or None if malformed."""
    match = NAME_RE.fullmatch(name)
    return match.group("category") if match else None


def pending(root: Path) -> tuple[list[str], list[str]]:
    """(well-formed, malformed) file names directly under changelog.d/."""
    directory = root / FRAGMENT_DIR
    if directory.is_symlink():
        raise ValueError(f"{FRAGMENT_DIR} must be a directory, not a symlink")
    if not directory.is_dir():
        return [], []
    valid: list[str] = []
    invalid: list[str] = []
    for path in sorted(directory.iterdir()):
        name = path.name
        if name == README or name.startswith("."):
            continue
        category = category_of(name)
        if category and path.is_symlink():
            raise ValueError(f"{FRAGMENT_DIR}/{name} must be a regular file, not a symlink")
        if category and path.is_file():
            valid.append(name)
        else:
            invalid.append(name)
    return valid, invalid


def _report_invalid(invalid: list[str]) -> None:
    for name in invalid:
        _warn(
            f"{FRAGMENT_DIR}/{name} is not a fragment "
            f"(expected <slug>.<category>.md with <category> one of: {CATEGORY_LIST}); "
            "left in place, not collated"
        )


def normalize_entry(text: str) -> str:
    """A fragment's text as the bullet block that goes into CHANGELOG.md."""
    lines = [line.rstrip() for line in text.replace("\r\n", "\n").split("\n")]
    while lines and not lines[0]:
        lines.pop(0)
    while lines and not lines[-1]:
        lines.pop()
    if not lines:
        return ""
    if not re.match(r"^[-*] ", lines[0]):
        lines = ["- " + lines[0]] + [f"  {line}" if line else "" for line in lines[1:]]
    return "\n".join(lines)


def _ensure_unreleased(lines: list[str]) -> int:
    """Index of the `## [Unreleased]` heading, creating the section if absent."""
    for index, line in enumerate(lines):
        if UNRELEASED_RE.match(line):
            return index
    # The release flow promotes `## [Unreleased]` to `## [X.Y.Z] — DATE` and
    # leaves no fresh heading behind. Put a new one above the newest release.
    first_release = next(
        (i for i, line in enumerate(lines) if line.startswith("## ")), len(lines)
    )
    block: list[str] = []
    if first_release > 0 and lines[first_release - 1].strip():
        block.append("")
    block += ["## [Unreleased]", ""]
    lines[first_release:first_release] = block
    return first_release + len(block) - 2


def _section_end(lines: list[str], start: int) -> int:
    for index in range(start + 1, len(lines)):
        if lines[index].startswith("## "):
            return index
    return len(lines)


def _ensure_heading(lines: list[str], start: int, title: str) -> int:
    """Index of the first `### <title>` in the Unreleased section, creating it."""
    end = _section_end(lines, start)
    wanted = f"### {title}"
    for index in range(start + 1, end):
        if lines[index].rstrip() == wanted:
            return index
    # Absent: place it before the first existing heading that sorts after it,
    # else at the end of the section.
    target = end
    for index in range(start + 1, end):
        current = lines[index].rstrip()
        if current.startswith("### ") and RANK.get(current[4:], -1) > RANK[title]:
            target = index
            break
    block: list[str] = []
    if lines[target - 1].strip():
        block.append("")
    block += [wanted, ""]
    lines[target:target] = block
    return target + len(block) - 2


def _destination(root: Path) -> Path:
    """CHANGELOG.md under ``root``: a regular file, or not there yet.

    The post-merge writer commits this path. Written through a link, the
    entries would land in another file while the commit removed their
    fragments, so anything but a regular file is refused before a fragment is
    read.
    """
    changelog = root / CHANGELOG
    if changelog.is_symlink():
        raise ValueError(f"{CHANGELOG} must be a regular file, not a symlink")
    if changelog.exists() and not changelog.is_file():
        raise ValueError(f"{CHANGELOG} must be a regular file")
    return changelog


def collate(root: Path, dry_run: bool) -> int:
    changelog = _destination(root)
    valid, invalid = pending(root)
    _report_invalid(invalid)

    by_category: dict[str, list[tuple[str, str]]] = {key: [] for key, _ in CATEGORIES}
    for name in valid:
        entry = normalize_entry((root / FRAGMENT_DIR / name).read_text(encoding="utf-8"))
        if not entry:
            _warn(f"{FRAGMENT_DIR}/{name} is empty; left in place, not collated")
            continue
        by_category[category_of(name) or ""].append((name, entry))

    if not any(by_category.values()):
        print(f"{PROG}: no pending fragments.")
        return 0

    verb = "would collate" if dry_run else "collated"
    if dry_run:
        for key, title in CATEGORIES:
            for name, _ in by_category[key]:
                print(f"{verb} {FRAGMENT_DIR}/{name} -> ### {title}")
        return 0

    text = changelog.read_text(encoding="utf-8") if changelog.is_file() else "# Changelog\n"
    lines = text.splitlines()
    unreleased = _ensure_unreleased(lines)

    for key, title in CATEGORIES:
        items = by_category[key]
        if not items:
            continue
        heading = _ensure_heading(lines, unreleased, title)
        at = heading + 1
        if at < len(lines) and not lines[at].strip():
            at += 1
        else:
            lines.insert(at, "")
            at += 1
        block: list[str] = []
        for _, entry in items:
            block += entry.split("\n") + [""]
        lines[at:at] = block

    while lines and not lines[-1].strip():
        lines.pop()
    changelog.write_text("\n".join(lines) + "\n", encoding="utf-8")

    for key, title in CATEGORIES:
        for name, _ in by_category[key]:
            (root / FRAGMENT_DIR / name).unlink()
            print(f"{verb} {FRAGMENT_DIR}/{name} -> ### {title}")
    return 0


def list_pending(root: Path) -> int:
    valid, invalid = pending(root)
    _report_invalid(invalid)
    for name in valid:
        print(f"{FRAGMENT_DIR}/{name}")
    return 0


def _resolve(root: Path, ref: str, flag: str) -> str | None:
    result = _git(root, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
    if result.returncode != 0:
        print(f"{PROG}: {flag} ref '{ref}' not found (not fetched?).", file=sys.stderr)
        return None
    return result.stdout.strip()


def check(root: Path, base: str, head: str) -> int:
    if _git(root, "rev-parse", "--git-dir").returncode != 0:
        print(f"{PROG}: {root} is not inside a git repository.", file=sys.stderr)
        return 2
    base_sha = _resolve(root, base, "--base")
    head_sha = _resolve(root, head, "--head")
    if base_sha is None or head_sha is None:
        return 2

    # Judge the PR's own changes: what landed on the base branch after the PR
    # branched (the writer collating a sibling's entry, say) is not its diff.
    merge_base = _git(root, "merge-base", base_sha, head_sha)
    diff_base = merge_base.stdout.strip() if merge_base.returncode == 0 else base_sha

    diff = subprocess.run(
        ["git", "diff", "--raw", "-z", "--no-renames", diff_base, head_sha,
         "--", CHANGELOG, FRAGMENT_DIR], cwd=root, capture_output=True,
    )
    if diff.returncode != 0:
        print(f"{PROG}: could not diff {diff_base}..{head_sha}: {os.fsdecode(diff.stderr).strip()}", file=sys.stderr)
        return 2

    log = _git(root, "log", "--format=%B", f"{base_sha}..{head_sha}")
    edit_declared = EDIT_MARKER in os.environ.get("PR_BODY", "") or EDIT_MARKER in log.stdout

    changelog_changed = False
    changelog_becomes = ""  # what the PR turns CHANGELOG.md into, if not a regular file
    problems: list[str] = []
    accepted: list[str] = []
    prefix = f"{FRAGMENT_DIR}/"
    # Without rename detection, every raw record is metadata NUL path NUL.
    fields = iter(diff.stdout.split(b"\0")[:-1])
    for metadata in fields:
        old_mode, mode, _, _, status = metadata.removeprefix(b":").split()
        path = os.fsdecode(next(fields))
        if path == CHANGELOG or path.startswith(f"{CHANGELOG}/"):
            changelog_changed = True
            if status == b"D":
                pass  # Removed, or about to reappear below as a directory.
            elif path != CHANGELOG:
                changelog_becomes = "a directory"
            elif mode not in REGULAR_MODES:
                changelog_becomes = "a symlink" if mode == b"120000" else f"a mode {os.fsdecode(mode)} entry"
            continue
        if path == FRAGMENT_DIR and status != b"D":
            problems.append(f"{path} must be a directory.")
            continue
        if not path.startswith(prefix):
            continue
        name = path[len(prefix):]
        if name == README or name.startswith("."):
            continue
        category = category_of(name)
        if category and old_mode in REGULAR_MODES:
            problems.append(f"{path}: leave pending entries in place and add a new fragment.")
            continue
        if status == b"D":
            continue  # Removing a malformed stray file is allowed.
        if not category:
            problems.append(
                f"{path}: not a fragment name. Use {prefix}<slug>.<category>.md, "
                f"directly in {prefix}, with <category> one of: {CATEGORY_LIST}."
            )
            continue
        if mode not in REGULAR_MODES:
            problems.append(f"{path}: a fragment must be a regular file.")
            continue
        content = _git(root, "show", f"{head_sha}:{path}").stdout
        if not content.strip():
            problems.append(f"{path}: empty. Write the release-note entry in it.")
        elif any(HEADING_RE.match(line) for line in content.splitlines()):
            problems.append(
                f"{path}: carries a markdown heading. Write the entry only; the file "
                "name already says which heading it goes under."
            )
        else:
            accepted.append(path)

    direct_edit = changelog_changed and not edit_declared
    if not direct_edit and not changelog_becomes and not problems:
        if accepted:
            print(f"{PROG}: OK — {len(accepted)} changelog fragment(s) in this diff:")
            for path in accepted:
                print(f"  {path}")
        elif changelog_changed:
            print(f"{PROG}: OK — {CHANGELOG} edit declared with the changelog-edit marker.")
        else:
            print(f"{PROG}: OK — no changelog changes in this diff.")
        return 0

    out = sys.stderr
    if direct_edit:
        print(f"{PROG}: FAIL — this PR edits {CHANGELOG} directly.", file=out)
        print("", file=out)
        print(f"Every PR used to insert at the same line of {CHANGELOG}, so any two open", file=out)
        print("PRs conflicted there (#1708). Put the entry in its own file instead; the", file=out)
        print(f"post-merge writer collates it into {CHANGELOG} on main:", file=out)
        print("", file=out)
        print(f"  1. Move the entry text into {prefix}<issue>-<slug>.<category>.md", file=out)
        print(f"     (<category>: {CATEGORY_LIST}).", file=out)
        print("  2. Restore the shared file to where this branch started:", file=out)
        print(f"         git checkout {diff_base[:12]} -- {CHANGELOG}", file=out)
        print("  3. Commit both.", file=out)
        print("", file=out)
        print(f"An editorial correction that has to touch {CHANGELOG} itself (a typo in a", file=out)
        print("released section) declares it with this marker in the PR body or in a", file=out)
        print("commit message:", file=out)
        print(f"    {EDIT_MARKER}", file=out)
    if changelog_becomes:
        if direct_edit:
            print("", file=out)
        print(f"{PROG}: FAIL — this PR turns {CHANGELOG} into {changelog_becomes}.", file=out)
        print("", file=out)
        print(f"{CHANGELOG} must be a regular file. The post-merge writer rewrites it in place", file=out)
        print("and commits that path. Written through a link, the entries would land in a", file=out)
        print("file the commit does not carry, while the commit removed their fragments.", file=out)
        print("The changelog-edit marker does not lift this.", file=out)
    if problems:
        if direct_edit or changelog_becomes:
            print("", file=out)
        print(f"{PROG}: FAIL — malformed changelog fragment(s):", file=out)
        for problem in problems:
            print(f"  {problem}", file=out)
    return 1


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog=f"{PROG}.py",
        description="Per-PR changelog fragments (issue #1708).",
        epilog=__doc__.split("Usage:", 1)[1],
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_check = sub.add_parser("check", help="PR-time gate over the PR's own diff")
    p_check.add_argument("--base", required=True, help="base-branch ref")
    p_check.add_argument("--head", default="HEAD", help="ref to diff to (default: HEAD)")

    p_collate = sub.add_parser("collate", help="move pending fragments into CHANGELOG.md")
    p_collate.add_argument("--dry-run", action="store_true", help="print the plan, write nothing")

    p_list = sub.add_parser("list", help="print the pending fragments")

    for p in (p_check, p_collate, p_list):
        p.add_argument("--root", help="repository root (default: the enclosing git repo, else the cwd)")

    # argparse exits 2 on a usage error, which is this tool's "could not evaluate".
    args = parser.parse_args(argv)
    root = Path(args.root).resolve() if args.root else _default_root()

    if args.command == "check":
        return check(root, args.base, args.head)
    try:
        if args.command == "collate":
            return collate(root, args.dry_run)
        return list_pending(root)
    except ValueError as error:
        print(f"{PROG}: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
