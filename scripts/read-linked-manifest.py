"""Read a linked install's manifest, including roots written verbatim by older installers."""

import json
import os
import re
import sys
from pathlib import Path

# The old heredoc interpolated only the root as unconstrained text. Confine
# recovery to that writer's format; other documents must be valid JSON.
LEGACY_MANIFEST = re.compile(
    r'\{\n  "mode": "linked",\n  "link_root": "(?P<root>/.*)",\n'
    r'  "channel": "(?P<channel>[A-Za-z0-9][A-Za-z0-9._-]*)",\n'
    r'  "layout_version": [0-9]+,\n  "min_version": "[0-9]+\.[0-9]+\.[0-9]+"\n\}\n?',
    re.DOTALL,
)


def decodes_to(spelling: str, value: str) -> bool:
    """Would an older installer's verbatim ``spelling`` read back as ``value``?"""
    try:
        return json.loads(f'"{spelling}"') == value
    except ValueError:
        return False


def established_root(path: Path, recorded: str, channel: str) -> str:
    """Check the recorded root against the links the installer wrote.

    Rewriting an older manifest can turn a literal backslash into an ordinary
    character, leaving nothing in the text to show it. readlink keeps the
    original spelling, and also works for pruned hosts.
    """
    observed = False
    roots = set()
    if not path.parent.is_symlink():
        for name in ("anvil", "skills", "roles", "scripts", ".venv"):
            link = path.parent / name
            if link.is_symlink():
                observed = True
                # Any channel: an interrupted re-link may have moved the links.
                match = re.fullmatch(
                    rf"(.*)/anvil/[A-Za-z0-9][A-Za-z0-9._-]*/{re.escape(name)}",
                    os.readlink(link),
                    re.DOTALL,
                )
                if match:
                    roots.add(match[1])
    candidates = {r for r in roots if r == recorded or decodes_to(r, recorded)}
    if len(candidates) > 1:
        raise ValueError("fixed payload links disagree about link_root")
    root = next(iter(candidates), recorded)

    # A partial cross-root switch can leave every fixed link pointing at
    # the destination. A registration can reveal a competing spelling of
    # the prior root, but cannot by itself establish ownership for removal.
    for parent, sub in ((".claude", "claude-skills"), (".agents", "codex-skills")):
        directory = path.parent.parent / parent / "skills"
        if directory.parent.is_symlink() or directory.is_symlink() or not directory.is_dir():
            continue
        for link in directory.iterdir():
            if not link.name.startswith("anvil-") or not link.is_symlink():
                continue
            target = os.readlink(link)
            if not observed and not target.startswith(f"{recorded}/anvil/"):
                raise ValueError("cannot establish link_root without fixed payload links")
            suffix = f"/anvil/{channel}/{sub}/{link.name}"
            if channel and target.endswith(suffix):
                other = target[: -len(suffix)]
                if other != root and (other == recorded or decodes_to(other, recorded)):
                    raise ValueError(f"cannot establish link_root: conflicting registration {link}")
    return root


def read_manifest(path: Path) -> dict:
    text = path.read_bytes().decode("utf-8")
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        legacy = LEGACY_MANIFEST.fullmatch(text)
        if not legacy:
            raise
        # Quote only the original writer's raw interpolation. Decode the rest
        # normally, including layout_version and min_version.
        start, end = legacy.span("root")
        data = json.loads(text[: start - 1] + json.dumps(legacy["root"]) + text[end + 1 :])
    if not isinstance(data, dict):
        raise TypeError("expected a JSON object")
    root = data.get("link_root")
    if data.get("mode") == "linked" and isinstance(root, str) and root:
        data["link_root"] = established_root(path, root, data.get("channel", ""))
    return data


if __name__ == "__main__":
    try:
        value = read_manifest(Path(sys.argv[1])).get(sys.argv[2])
    except (OSError, TypeError, ValueError) as exc:
        sys.exit(f"cannot read manifest at {sys.argv[1]}: {exc}")
    if not isinstance(value, str) or "\0" in value:
        value = ""
    # Keep command substitution from stripping trailing newlines.
    sys.stdout.write(value + ".")
