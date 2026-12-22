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

It also owns the **output guard** (issue #1628). The CLI's one write is
the operator-chosen ``--out`` HTML export, and an ``--out`` that named an
input used to be written anyway -- the compared draft became
``<!DOCTYPE html>`` and the run exited 0. Knowing which paths are inputs
is this module's job, so the guard lives here: ``version_dir_inputs`` /
``deslop_inputs`` name the protected paths for a mode and
``check_output_path`` refuses a destination that is one of them, or lies
inside one, before anything is written.

Read-only, non-mutating: every function here only stats/lists/reads
directory entries. Nothing is written, ever.
"""

from __future__ import annotations

import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, List, Optional, Tuple

from anvil.lib.latest_resolution import resolve_latest

__all__ = [
    "VersionPairError",
    "OutputConflictError",
    "OutputInspectionError",
    "ProtectedInput",
    "resolve_body_file",
    "enumerate_versions",
    "resolve_version_pair",
    "resolve_version_dir",
    "resolve_deslop_pair",
    "version_dir_inputs",
    "deslop_inputs",
    "check_output_path",
]


class VersionPairError(ValueError):
    """Raised when a requested version-dir pair cannot be resolved.

    Always carries an operator-actionable message (which path is
    missing, or what flag to pass) -- this is a "clean error", not a
    crash; the CLI turns it into a one-line stderr message + exit 1.
    """


class OutputConflictError(ValueError):
    """Raised when an ``--out`` destination is, or lies inside, an input.

    Carries a message naming both the destination and the input it
    collides with. Like :class:`VersionPairError` it is a "clean error":
    the CLI prints it on stderr and exits 1 with nothing written.
    """


class OutputInspectionError(ValueError):
    """Raised when the export guard cannot inspect a protected path."""


@dataclass(frozen=True)
class ProtectedInput:
    """One path an ``--out`` export must not land on (issue #1628).

    ``role`` is the operator-facing description printed beside the path
    in the refusal message ("left input file", "selected version
    directory", ...).
    ``tree=False`` protects exactly ``path``; ``tree=True`` protects
    ``path`` and everything at or under it, so a *new* file inside an
    immutable version dir or critic sibling is refused too.
    ``case_probe`` is an existing sibling used to check filename case
    lookup when the protected file has yet to be created.
    """

    path: Path
    role: str
    tree: bool = False
    case_probe: Optional[Path] = None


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
    when not given explicitly. Falls back to the single largest ``.md``/
    ``.tex`` file directly inside the version dir when neither canonical
    name exists (a skill using a non-standard body filename). Returns
    ``None`` when nothing plausible is found -- the caller surfaces a
    clean "could not find a body file" error rather than guessing wrong.
    """

    version_dir = Path(version_dir)
    if slug is None:
        slug = _slug_from_version_dir(version_dir)

    for suffix in (".md", ".tex"):
        candidate = version_dir / f"{slug}{suffix}"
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
    versions = enumerate_versions(thread_dir, slug)

    if to_n is not None:
        to_path = thread_dir / f"{slug}.{to_n}"
        if not to_path.is_dir():
            raise VersionPairError(f"version directory not found: {to_path}")
        to_resolved_n: Optional[int] = to_n
    else:
        latest = resolve_latest(thread_dir, slug)
        if latest is None:
            raise VersionPairError(
                f"no version directories found for slug {slug!r} under "
                f"{thread_dir} (expected {slug}.1, {slug}.2, ...)"
            )
        to_path = latest
        resolved_target = latest.resolve() if latest.is_symlink() else latest
        match = _VERSION_DIR_RE.match(resolved_target.name)
        if match:
            to_resolved_n = int(match.group("n"))
        elif versions:
            to_resolved_n = versions[-1]
        else:
            to_resolved_n = None

    if from_n is not None:
        from_path = thread_dir / f"{slug}.{from_n}"
        if not from_path.is_dir():
            raise VersionPairError(f"version directory not found: {from_path}")
    else:
        earlier = [
            v for v in versions if to_resolved_n is not None and v < to_resolved_n
        ]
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


def _deslop_cleaned(thread_dir: Path) -> Path:
    return Path(thread_dir) / "emit" / "cleaned.txt"


def _deslop_rationale(thread_dir: Path) -> Path:
    return Path(thread_dir) / "emit" / "rationale.md"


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

    cleaned = _deslop_cleaned(thread_dir)
    if not cleaned.is_file():
        raise VersionPairError(
            f"{cleaned} does not exist -- run the deslop `emit` step first"
        )
    if not origin.is_file():
        raise VersionPairError(f"origin file not found: {origin}")

    rationale = _deslop_rationale(thread_dir)
    return origin, cleaned, (rationale if rationale.is_file() else None)


# ---------------------------------------------------------------------------
# Output guard (issue #1628)
# ---------------------------------------------------------------------------


def _sibling_dirs(version_dir: Path) -> List[Path]:
    """Every existing ``<version_dir>.<tag>/`` directory next to it.

    Same shape rule as ``anvil.lib.critics.discover_critics`` (one tag
    segment, so ``acme.2.1`` and ``acme.20`` are not siblings of
    ``acme.2``) but WITHOUT its "holds a recognizable review" filter:
    ``anvil/lib/snippets/version_layout.md`` makes every
    ``<thread>.{N}.<tag>/`` sibling immutable once written -- critic,
    pre-draft and terminal alike -- so a payload-less or malformed one is
    protected as well. An inspection error leaves the export unsafe.
    """

    prefix = f"{version_dir.name}."
    found: List[Path] = []
    parent = version_dir.parent
    try:
        children = sorted(parent.iterdir())
    except OSError as exc:
        raise OutputInspectionError(
            f"cannot list directory {parent}: {exc.strerror or exc}"
        ) from exc
    for child in children:
        if not child.name.startswith(prefix):
            continue
        tag = child.name[len(prefix):]
        if not tag or "." in tag:
            continue
        try:
            if stat.S_ISDIR(child.stat().st_mode):
                found.append(child)
        except (FileNotFoundError, NotADirectoryError):
            continue
        except OSError as exc:
            raise OutputInspectionError(
                f"cannot inspect {child}: {exc.strerror or exc}"
            ) from exc
    return found


def version_dir_inputs(
    version_dir: Path, *, resolved_dir: Optional[Path] = None
) -> List[ProtectedInput]:
    """The protected trees for one selected version dir.

    The version dir itself and each of its ``<version_dir>.<tag>/``
    siblings. When ``version_dir`` is a ``.latest`` pin (a symlink --
    ``resolve_version_pair`` returns the pin, not its target) the
    directory it resolves to and *that* directory's siblings are listed
    too: ``acme.latest`` -> ``acme.2`` makes ``acme.2.review`` an input
    even when no ``acme.latest.review`` link exists. Pass the directory
    already resolved for the body and review as ``resolved_dir`` so those
    inputs stay protected even if the pin advances during the run.

    Siblings are protected whether or not this run reads them (i.e. also
    under ``--no-review-overlay``): the flag chooses what is rendered, not
    which directories the framework treats as immutable.
    """

    version_dir = Path(version_dir)
    inputs: List[ProtectedInput] = []
    candidates = [version_dir]
    resolved = (
        Path(resolved_dir) if resolved_dir is not None
        else Path(os.path.realpath(version_dir))
    )
    if resolved.absolute() != version_dir.absolute():
        candidates.append(resolved)
    for candidate in candidates:
        inputs.append(
            ProtectedInput(candidate, "selected version directory", tree=True)
        )
        for sibling in _sibling_dirs(candidate):
            inputs.append(
                ProtectedInput(
                    sibling, f"sibling directory of {candidate.name}", tree=True
                )
            )
    return inputs


def deslop_inputs(thread_dir: Path, origin: Path) -> List[ProtectedInput]:
    """The protected files for a deslop run: origin, cleaned, rationale.

    ``emit/rationale.md`` is listed whether or not it exists. It is the
    slot this viewer reads rationale from, so HTML exported there would be
    parsed as rationale bullets by the next run (and overwritten by the
    next deslop ``emit``). The rest of the scratch thread is not an input:
    an export beside ``emit/`` stays available. The two ``emit/`` paths
    come from the same helpers ``resolve_deslop_pair`` reads through, so
    what is protected cannot drift from what is read.
    """

    cleaned = _deslop_cleaned(thread_dir)
    return [
        ProtectedInput(Path(origin), "deslop origin file"),
        ProtectedInput(cleaned, "deslop cleaned file"),
        ProtectedInput(
            _deslop_rationale(thread_dir), "deslop rationale file", case_probe=cleaned
        ),
    ]


def _stat_if_present(path: Path) -> Optional[os.stat_result]:
    try:
        return path.stat()
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise OutputInspectionError(
            f"cannot inspect {path}: {exc.strerror or exc}"
        ) from exc


def _same_path(a: Path, b: Path, *, case_probe: Optional[Path] = None) -> bool:
    """Compare file identities, falling back to names for missing paths."""

    # Inspect both paths so a missing export cannot mask an unreadable input.
    a_stat = _stat_if_present(a)
    b_stat = _stat_if_present(b)
    if a_stat is not None and b_stat is not None:
        return os.path.samestat(a_stat, b_stat)

    a_real = os.path.realpath(a)
    b_real = os.path.realpath(b)
    if a_real == b_real:
        return True
    if case_probe is None or a_stat is not None or b_stat is not None:
        return False

    a_parent, a_name = os.path.split(a_real)
    b_parent, b_name = os.path.split(b_real)
    return (
        a_name.casefold() == b_name.casefold()
        and _same_path(Path(a_parent), Path(b_parent))
        and _same_path(Path(b_parent), case_probe.parent)
        and _directory_folds_case(case_probe)
    )


def _directory_folds_case(probe: Path) -> bool:
    """Check how an existing filename is looked up in its own directory."""

    alternate = probe.with_name(probe.name.swapcase())
    if not _same_path(probe, alternate):
        return False

    # Two entries on a case-sensitive filesystem can share an inode.
    try:
        names = {entry.name for entry in probe.parent.iterdir()}
    except OSError as exc:
        raise OutputInspectionError(
            f"cannot list directory {probe.parent}: {exc.strerror or exc}"
        ) from exc
    return not {probe.name, alternate.name}.issubset(names)


def _supplied_ancestors(path: Path) -> Iterable[Path]:
    """Yield path prefixes, skipping directories backed out of by ``..``."""
    parents_to_skip = 0
    for parent in path.absolute().parents:
        if not parents_to_skip:
            yield parent
        # Keep the prefixes as supplied so stat resolves each symlink
        # before interpreting any following `..`.
        if parent.name == "..":
            parents_to_skip += 1
        elif parents_to_skip:
            parents_to_skip -= 1


def check_output_path(out: Path, protected: Iterable[ProtectedInput]) -> None:
    """Refuse an ``--out`` destination that would write to an input.

    Raises :class:`OutputConflictError` when ``out`` names a protected
    path or aliases a file in a protected tree.
    Identity is decided on the filesystem, not on the typed string: a
    relative path, a ``..`` detour, a symlink (dangling or not) and a hard
    link to an input are all the input. Check ancestors of both the
    resolved destination (so ``..`` is applied after symlinks) and the
    supplied path after accounting for its ``..`` components. A linked
    subdirectory can lead outside a protected tree, so resolution alone
    would hide its protected ancestor. Files in those trees also need
    an identity check for aliases outside the tree.

    A destination outside every protected path returns ``None``; nothing
    is created, opened or written here either way.
    """

    out = Path(out)
    resolved = Path(os.path.realpath(out))
    ancestors = dict.fromkeys((*resolved.parents, *_supplied_ancestors(out)))
    for item in protected:
        path, role = item.path, item.role
        if _same_path(resolved, path, case_probe=item.case_probe):
            relation = "it is"
        elif not item.tree:
            continue
        elif any(_same_path(ancestor, path) for ancestor in ancestors):
            relation = "it is inside"
        else:
            alias = _matching_tree_file(resolved, path)
            if alias is None:
                continue
            path, role = alias, f"file inside {path}"
            relation = "it is"
        raise OutputConflictError(
            f"refusing to write --out {out}: {relation} {path} "
            f"({role}), an input of this diff. anvil:diff never "
            "writes to an input path -- pass a different --out location."
        )


def _matching_tree_file(out: Path, tree: Path) -> Optional[Path]:
    """Find the protected file that shares the export destination."""

    def on_error(exc: OSError) -> None:
        raise OutputInspectionError(
            f"cannot list directory {exc.filename or tree}: {exc.strerror or exc}"
        ) from exc

    # Walk the actual tree without recursing into linked directories.
    # The identity check follows links on the file entries themselves.
    for directory, _, filenames in os.walk(tree, onerror=on_error):
        for filename in filenames:
            path = Path(directory) / filename
            if _same_path(out, path):
                return path
    return None
