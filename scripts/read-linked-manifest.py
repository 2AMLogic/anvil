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


def raw_link_root(text: str) -> str:
    """Get the spelling inside the last top-level link_root string in valid JSON."""
    decoder = json.JSONDecoder()
    fields = text.lstrip()[1:].lstrip()
    root = ""
    while not fields.startswith("}"):
        key, end = decoder.raw_decode(fields)
        value_text = fields[end:].lstrip()[1:].lstrip()
        value, end = decoder.raw_decode(value_text)
        if key == "link_root" and isinstance(value, str):
            root = value_text[1 : end - 1]
        fields = value_text[end:].lstrip()
        if fields.startswith(","):
            fields = fields[1:].lstrip()
    return root


def root_from_payload_links(path: Path, channel: str, candidates: set[str]) -> str:
    # The fixed payload links give evidence independent of the registrations
    # we might remove. readlink also works for pruned hosts.
    observed = False
    if not path.parent.is_symlink():
        for name in ("anvil", "skills", "roles", "scripts", ".venv"):
            link = path.parent / name
            if link.is_symlink():
                target = os.readlink(link)
                observed = True
                candidates = {
                    root for root in candidates if target == f"{root}/anvil/{channel}/{name}"
                }
    if not observed or len(candidates) != 1:
        raise ValueError("cannot establish link_root from the manifest and the fixed payload links")
    return candidates.pop()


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
        candidates = {legacy["root"]}
    else:
        if not isinstance(data, dict):
            raise TypeError("expected a JSON object")
        decoded_root = data.get("link_root")
        channel = data.get("channel")
        if data.get("mode") != "linked" or not isinstance(decoded_root, str):
            return data
        if not isinstance(channel, str) or not channel or "\\" not in text:
            return data
        # A legacy writer's literal backslash can form a valid JSON escape.
        # Compare spellings even if the document has since been reformatted.
        raw_root = raw_link_root(text)
        if raw_root == decoded_root or not raw_root.startswith("/"):
            return data
        candidates = {raw_root, decoded_root}
    data["link_root"] = root_from_payload_links(path, data["channel"], candidates)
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
