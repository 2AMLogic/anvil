"""Input-mode resolution for `anvil:diff` (issue #925).

Resolves the three documented input modes to a concrete pair of files to
diff, WITHOUT reading their content (that stays the CLI's job — this
module is filesystem-shape-only, mirroring ``anvil.lib.critics
.discover_critics``'s "discovery does not parse the payload" split):

1. **Version dirs** — ``resolve_version_pair`` resolves ``{thread}.{N}``
   vs ``{thread}.{N+1}`` through ``anvil.lib.latest_resolution
   .resolve_latest`` (so an operator's ``.latest`` pin is honored), then
   ``resolve_version_dir`` follows each selected symlink so
   ``resolve_body_file`` and critic discovery use the same version dir.
2. **A deslop run** — ``resolve_deslop_pair`` diffs an origin file against
   the ``emit/cleaned.txt`` a deslop thread wrote, surfacing
   ``emit/rationale.md`` when present.
3. **Two arbitrary files** — the escape hatch; the CLI just diffs two
   paths directly and never touches this module.

For a TeX thread the "file" of mode 1 is a tree: ``resolve_tex_tree``
walks the entry file's ``\\input``/``\\include`` children through
``anvil.lib.tex_includes`` and ``pair_tex_trees`` lines two versions up
file by file, so a revision made inside an included section is compared
instead of vanishing behind a byte-identical master (issue #1663). That
walk is the one place here that reads file content -- the masters' and
their children's, to find the next include -- and it reads nothing else.

Read-only, non-mutating: nothing is written, ever.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Tuple

from anvil.lib.body_resolution import FIXED_BODY_NAMES
from anvil.lib.latest_resolution import resolve_latest
from anvil.lib.tex_includes import TexInclude, resolve_tex_inputs

__all__ = [
    "VersionPairError",
    "TexSource",
    "TexTree",
    "FilePair",
    "resolve_body_file",
    "enumerate_versions",
    "resolve_version_pair",
    "resolve_version_dir",
    "resolve_deslop_pair",
    "resolve_tex_tree",
    "pair_tex_trees",
]


class VersionPairError(ValueError):
    """Raised when a requested version-dir pair cannot be resolved.

    Always carries an operator-actionable message (which path is
    missing, or what flag to pass) -- this is a "clean error", not a
    crash; the CLI turns it into a one-line stderr message + exit 1.
    """


_VERSION_DIR_RE = re.compile(r"^(?P<slug>.+)\.(?P<n>\d+)$")


def _slug_from_version_dir(version_dir: Path) -> str:
    match = _VERSION_DIR_RE.match(version_dir.name)
    return match.group("slug") if match else version_dir.name


def resolve_body_file(
    version_dir: Path, slug: Optional[str] = None
) -> Optional[Path]:
    """Best-effort resolve the primary body file inside a version dir.

    Tries ``<slug>.md`` then ``<slug>.tex`` (the two body-file
    conventions documented in ``anvil/lib/snippets/version_layout.md``
    and CLAUDE.md), where ``slug`` defaults to the thread slug derived
    from the version dir's own name (``acme-seed.3`` -> ``acme-seed``)
    when not given explicitly. Then tries each per-skill fixed body
    name in ``anvil.lib.body_resolution.FIXED_BODY_NAMES`` order
    (``main.tex``, ``report.md``, ``deck.md``, ... -- the same chain
    ``anvil.lib.evidence_check`` resolves), so a deck revision's larger
    ``speaker-notes.md`` or a slides revision's larger ``changelog.md``
    never outranks the slide source beside it. Falls back to the
    single largest ``.md``/``.tex`` file directly inside the version
    dir when none of those exist (a skill using a non-standard body
    filename). Returns ``None`` when nothing plausible is found -- the
    caller surfaces a clean "could not find a body file" error rather
    than guessing wrong.
    """

    version_dir = Path(version_dir)
    if slug is None:
        slug = _slug_from_version_dir(version_dir)

    for suffix in (".md", ".tex"):
        candidate = version_dir / f"{slug}{suffix}"
        if candidate.is_file():
            return candidate

    for name in FIXED_BODY_NAMES:
        candidate = version_dir / name
        if candidate.is_file():
            return candidate

    if not version_dir.is_dir():
        return None
    try:
        candidates = [
            p
            for p in version_dir.iterdir()
            if p.is_file()
            and p.suffix in (".md", ".tex")
            and not p.name.startswith("_")
        ]
    except OSError:
        return None
    if not candidates:
        return None
    candidates.sort(key=lambda p: p.stat().st_size, reverse=True)
    return candidates[0]


def enumerate_versions(thread_dir: Path, slug: str) -> List[int]:
    """List every ``<slug>.<N>`` integer version present in ``thread_dir``.

    Non-throwing: a missing/unreadable ``thread_dir`` returns ``[]``.
    """

    thread_dir = Path(thread_dir)
    out: List[int] = []
    try:
        if not thread_dir.is_dir():
            return out
        children = list(thread_dir.iterdir())
    except OSError:
        return out

    version_re = re.compile(rf"^{re.escape(slug)}\.(\d+)$")
    for child in children:
        try:
            if not child.is_dir():
                continue
        except OSError:
            continue
        match = version_re.match(child.name)
        if match:
            out.append(int(match.group(1)))
    return sorted(out)


def resolve_version_pair(
    thread_dir: Path,
    slug: str,
    *,
    from_n: Optional[int] = None,
    to_n: Optional[int] = None,
) -> Tuple[Path, Path]:
    """Resolve the ``(old_version_dir, new_version_dir)`` pair to diff.

    ``to_n`` defaults to the ``.latest``-resolved version (via
    :func:`anvil.lib.latest_resolution.resolve_latest`, so an operator
    pin to a non-highest version is honored, matching every other
    ``.latest`` consumer in the framework). ``from_n`` defaults to the
    version immediately preceding the resolved ``to`` version.

    The right-hand directory is resolved first and the left-hand one is
    validated second, so a missing ``to_n`` is reported before a missing
    ``from_n``. Predecessor enumeration under ``thread_dir`` runs only
    when ``from_n`` is omitted: an explicit ``--from`` names its own
    directory and needs no predecessor (issue #1671).

    Raises :class:`VersionPairError` -- never crashes with a bare
    filesystem exception -- when:

    - no version directories exist for ``slug`` under ``thread_dir``;
    - an explicitly-requested ``--from``/``--to`` version does not exist;
    - only one version exists and ``from_n`` was not given explicitly
      (the documented single-version-thread degrade-gracefully case --
      there is nothing to diff it against yet, so this asks the operator
      to be explicit once a second version exists rather than guessing).
    """

    thread_dir = Path(thread_dir)

    if to_n is not None:
        to_path = thread_dir / f"{slug}.{to_n}"
        if not to_path.is_dir():
            raise VersionPairError(f"version directory not found: {to_path}")
    else:
        latest = resolve_latest(thread_dir, slug)
        if latest is None:
            raise VersionPairError(
                f"no version directories found for slug {slug!r} under "
                f"{thread_dir} (expected {slug}.1, {slug}.2, ...)"
            )
        to_path = latest

    if from_n is not None:
        from_path = thread_dir / f"{slug}.{from_n}"
        if not from_path.is_dir():
            raise VersionPairError(f"version directory not found: {from_path}")
        return from_path, to_path

    versions = enumerate_versions(thread_dir, slug)
    to_resolved_n: Optional[int] = to_n
    if to_resolved_n is None:
        resolved_target = to_path.resolve() if to_path.is_symlink() else to_path
        match = _VERSION_DIR_RE.match(resolved_target.name)
        if match:
            to_resolved_n = int(match.group("n"))
        elif versions:
            to_resolved_n = versions[-1]
    earlier = [v for v in versions if to_resolved_n is not None and v < to_resolved_n]
    if not earlier:
        raise VersionPairError(
            f"only one version directory exists for slug {slug!r} "
            f"({to_path}); nothing to diff it against yet. Pass "
            "--from explicitly once a second version exists."
        )
    from_path = thread_dir / f"{slug}.{earlier[-1]}"
    return from_path, to_path


def resolve_version_dir(version_dir: Path) -> Path:
    """Follow a selected version symlink to its directory target (#1645).

    Use the returned directory for both the body and critic discovery.
    Critic siblings are named after the directory, and a version symlink
    can advance between reads. The selected path is returned as-is for
    real directories (including a real ``<slug>.latest`` directory) and
    when the target cannot be resolved or verified as a directory.
    """

    version_dir = Path(version_dir)
    try:
        if not version_dir.is_symlink():
            return version_dir
        target = version_dir.resolve()
        if target.is_dir():
            return target
    except (OSError, RuntimeError):
        return version_dir
    return version_dir


def resolve_deslop_pair(
    thread_dir: Path, origin: Path
) -> Tuple[Path, Path, Optional[Path]]:
    """Resolve ``(origin_file, cleaned_file, rationale_file_or_None)``.

    ``thread_dir`` is a deslop scratch thread directory -- the one
    ``anvil/skills/deslop/lib/orchestrate.py::emit()`` wrote
    ``emit/cleaned.txt`` (+ ``emit/rationale.md``, + ``emit/changes.diff``
    for file-origin inputs) under. ``origin`` is the source file path
    (deslop's ``emit()`` never persists the origin path to disk -- it is
    the operator's own input to the deslop run -- so it must be supplied
    here explicitly rather than inferred).

    Raises :class:`VersionPairError` when ``emit/cleaned.txt`` or
    ``origin`` does not exist.
    """

    thread_dir = Path(thread_dir)
    origin = Path(origin)

    cleaned = thread_dir / "emit" / "cleaned.txt"
    if not cleaned.is_file():
        raise VersionPairError(
            f"{cleaned} does not exist -- run the deslop `emit` step first"
        )
    if not origin.is_file():
        raise VersionPairError(f"origin file not found: {origin}")

    rationale = thread_dir / "emit" / "rationale.md"
    return origin, cleaned, (rationale if rationale.is_file() else None)


# ---------------------------------------------------------------------------
# TeX include trees (issue #1663)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class TexSource:
    """One file of a version's ``\\input``/``\\include`` tree.

    ``path`` is the file's location relative to its version dir, with
    ``/`` separators (``sections/results.tex``). ``file`` is where it is on
    disk. ``include_key`` retains the include relationship so a child whose
    path is ambiguous in either version can be paired by its includer.
    """

    path: str
    file: Path
    include_key: Tuple[str, ...] = ()


@dataclass(frozen=True)
class TexTree:
    """The TeX sources one version brings to a comparison.

    ``sources`` lists the entry file first, then each reached include
    relationship, in document order. Pairing groups relationships that
    refer to the same unambiguous section path. ``unresolved`` carries one
    operator-facing message per ``\\input``/``\\include`` with no file behind
    it: the paper is not fully known on this side, and whatever those
    includes held was not compared. ``unreached`` is those same includes,
    one per message and in the same order, under the path and include key
    their file would be paired by; ``file`` is where the source is
    expected, not one that was read.
    """

    sources: Tuple[TexSource, ...]
    unresolved: Tuple[str, ...]
    unreached: Tuple[TexSource, ...] = ()

    @property
    def entry(self) -> TexSource:
        return self.sources[0]

    @property
    def sections(self) -> Tuple[TexSource, ...]:
        return self.sources[1:]


@dataclass(frozen=True)
class FilePair:
    """Two files to diff against each other, and the name the page gives them.

    A ``None`` ``left`` or ``right`` means the file was not read on that
    side. ``left_unavailable`` / ``right_unavailable`` true say why: the
    version includes it, but its source could not be read, so the other
    side's copy is neither an addition nor a removal. A ``None`` ``path``
    is the single-file page, which names no file.
    """

    path: Optional[str]
    left: Optional[Path]
    right: Optional[Path]
    left_unavailable: bool = False
    right_unavailable: bool = False


def _version_relative(file: Path, version_dir: Path) -> str:
    # ``relative_to`` keeps a ``..`` that follows a symlinked directory;
    # ``relpath`` would collapse it and merge two different include names.
    try:
        return file.relative_to(version_dir).as_posix()
    except ValueError:
        return Path(os.path.relpath(file, version_dir)).as_posix()


def resolve_tex_tree(version_dir: Path, entry: Path) -> TexTree:
    """Resolve the ``\\input``/``\\include`` tree rooted at ``entry``.

    ``entry`` is the body file :func:`resolve_body_file` picked for
    ``version_dir`` (its master). The walk is
    ``anvil.lib.tex_includes.resolve_tex_inputs`` -- the resolver the
    paper review reads through -- with the same tree traversal rules:
    comment-aware, ``.tex``-defaulting, cycle-safe, and
    blind to any ``.tex`` file the master does not reach. Each source is
    named by the path it is included under, relative to ``version_dir``
    (a symlink keeps its own name, not its target's), which is how two
    versions are lined up.

    Invalid UTF-8 bytes are replaced, matching the diff CLI text reader.
    Raises :class:`VersionPairError` if the master cannot be read or the
    resolver raises an I/O error. Missing or unreadable children reported
    by the resolver appear in ``unresolved`` and, with the identity they
    would have been paired under, in ``unreached``.
    """

    version_dir = Path(version_dir).resolve()
    try:
        resolved = resolve_tex_inputs(entry, errors="replace")
    except OSError as exc:
        raise VersionPairError(
            f"could not resolve the TeX sources under {version_dir}: {exc}"
        ) from exc
    if not resolved.files:
        raise VersionPairError(f"could not read the TeX master: {entry}")

    def source(include: TexInclude) -> TexSource:
        return TexSource(
            path=_version_relative(include.name, version_dir),
            file=include.file,
            include_key=(
                _version_relative(include.key[0], version_dir),
                *(part.as_posix() for part in include.key[1:]),
            ),
        )

    # The resolver reports the including file by its real path; show the
    # (first) name the author included it under.
    names = {file: name for name, file in reversed(resolved.includes)}
    unresolved = tuple(
        f"{target} — included from "
        f"{_version_relative(names.get(Path(including), Path(including)), version_dir)} — "
        "unavailable on this side, not compared"
        for target, including in resolved.missing
    )
    return TexTree(
        sources=tuple(source(include) for include in resolved.include_sources),
        unresolved=unresolved,
        unreached=tuple(source(include) for include in resolved.unreached),
    )


def pair_tex_trees(left: TexTree, right: TexTree) -> List[FilePair]:
    """Line two versions' TeX trees up file by file.

    The entry files are paired whatever they are named -- they are the two
    versions' masters -- and every other source is paired by
    version-relative path. When a path names different backing files
    within either version, or the same relationship acquires a different
    path across versions, use the include relationship on both sides.
    A section only one version reaches is still listed,
    against ``None``, so the page can say it was added or removed. A
    section both versions include but one of them cannot read is paired
    like any other, with the side that could not read it marked
    unavailable. One that a version cannot read and the other does not
    include is not listed: the page's list of sources not compared
    already names it.
    The entry comes first, then the left version's sections in document
    order, then any section only the right version reaches.
    """

    pairs = [
        FilePair(
            path=_pair_label(left.entry.path, right.entry.path),
            left=left.entry.file,
            right=right.entry.file,
        )
    ]
    ambiguous = set()
    names_by_key = {}
    for tree in (left, right):
        files_named = {}
        for source in tree.sources:
            files_named.setdefault(source.path, set()).add(source.file)
            if source.include_key:
                names_by_key.setdefault(source.include_key, set()).add(source.path)
        ambiguous.update(path for path, files in files_named.items() if len(files) > 1)
    # The same include can acquire a different projected name when its
    # target changes (for example, a symlink changes the meaning of "..").
    # Pair those relationships by their include keys as well.
    for names in names_by_key.values():
        if len(names) > 1:
            ambiguous.update(names)

    def section_key(source: TexSource) -> Tuple[str, ...]:
        if source.path in ambiguous and source.include_key:
            return source.include_key
        return (source.path,)

    def sections_by_key(
        tree: TexTree,
    ) -> Tuple[dict[Tuple[str, ...], TexSource], dict[Tuple[str, ...], TexSource]]:
        """The tree's sections by pairing key: those it read, then those it
        includes but could not read."""
        entry_key = section_key(tree.entry)
        read: dict[Tuple[str, ...], TexSource] = {}
        unread: dict[Tuple[str, ...], TexSource] = {}
        for source in tree.sections:
            key = section_key(source)
            if key != entry_key:
                read.setdefault(key, source)
        for source in tree.unreached:
            key = section_key(source)
            if key != entry_key:
                unread.setdefault(key, source)
        return read, unread

    left_read, left_unread = sections_by_key(left)
    right_read, right_unread = sections_by_key(right)
    both_unread = (key for key in left_unread if key in right_unread)
    for key in dict.fromkeys((*left_read, *right_read, *both_unread)):
        before = left_read.get(key)
        after = right_read.get(key)
        pairs.append(
            FilePair(
                " > ".join(key),
                before.file if before else None,
                after.file if after else None,
                left_unavailable=before is None and key in left_unread,
                right_unavailable=after is None and key in right_unread,
            )
        )
    return pairs


def _pair_label(left: str, right: str) -> str:
    return left if left == right else f"{left} → {right}"
