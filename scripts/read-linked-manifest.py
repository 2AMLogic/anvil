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


def established_root(path: Path, recorded: str) -> str:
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
    # Every rewrite of a verbatim root still decodes from the original, so
    # other disagreements are left to the exact-target checks.
    originals = [r for r in roots if r != recorded and decodes_to(r, recorded)]
    if originals:
        if recorded not in roots and len(originals) == 1:
            return originals[0]
    elif observed or all(
        # With no payload links, no registration may point anywhere else.
        os.readlink(link).startswith(f"{recorded}/anvil/")
        for skills in (".claude/skills", ".agents/skills")
        for link in (path.parent.parent / skills).glob("anvil-*")
        if link.is_symlink()
    ):
        return recorded
    raise ValueError("cannot establish link_root from the manifest and the fixed payload links")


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
        data["link_root"] = established_root(path, root)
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
