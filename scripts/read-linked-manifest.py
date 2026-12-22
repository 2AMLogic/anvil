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


def read_manifest(path: Path) -> dict:
    text = path.read_bytes().decode("utf-8")
    legacy = LEGACY_MANIFEST.fullmatch(text)
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        if not legacy:
            raise
        data = {"mode": "linked", "channel": legacy["channel"]}
    if not isinstance(data, dict):
        raise TypeError("expected a JSON object")
    if not legacy or data.get("link_root") == legacy["root"]:
        return data

    # A literal backslash in the old path can be a valid JSON escape. Decide
    # between the two spellings using fixed payload links, independently of
    # the registrations we might remove. readlink also works for pruned hosts.
    candidates = {legacy["root"]}
    if isinstance(data.get("link_root"), str):
        candidates.add(data["link_root"])
    observed = False
    if not path.parent.is_symlink():
        for name in ("anvil", "skills", "roles", "scripts", ".venv"):
            link = path.parent / name
            if link.is_symlink():
                target = os.readlink(link)
                observed = True
                candidates = {
                    root
                    for root in candidates
                    if target == f"{root}/anvil/{legacy['channel']}/{name}"
                }
    if not observed or len(candidates) != 1:
        raise ValueError("cannot establish link_root from the manifest and the fixed payload links")
    if candidates.pop() == legacy["root"]:
        # Quote only the original writer's raw interpolation. Decode the rest
        # normally, including layout_version and min_version.
        start, end = legacy.span("root")
        return json.loads(text[: start - 1] + json.dumps(legacy["root"]) + text[end + 1 :])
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
