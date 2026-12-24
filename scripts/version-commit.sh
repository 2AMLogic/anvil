#!/usr/bin/env bash
# Print the first-parent commit that introduced the version at a branch tip.
# An optional explicit target must itself have introduced a version on that line.
set -euo pipefail

die() { echo "version-commit: $*" >&2; exit 2; }
tip="${1:?expected a branch tip}"
target="${2:-}"
ref="$tip"
if [[ -n "$target" ]]; then
  [[ "$target" =~ ^[0-9a-f]{40}$ ]] || die "target is not a full 40-hex commit id"
  if ! git log --first-parent --format=%H "$tip" -- VERSION | grep -Fx "$target" >/dev/null; then
    die "$target is not on the first-parent VERSION history of $tip"
  fi
  ref="$target"
fi

# A mode change or a trailing newline can change the Git path without
# introducing a version. Walk past those commits when resolving a default.
while :; do
  sha="$(git log --first-parent -1 --format=%H "$ref" -- VERSION)"
  [[ -n "$sha" ]] || die "no version commit at $ref"
  version="$(git show "${sha}:VERSION" | tr -d '[:space:]')"
  [[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || die "VERSION at $sha is not X.Y.Z"
  previous="$(git show "${sha}^1:VERSION" 2>/dev/null | tr -d '[:space:]')" || previous=""
  [[ "$previous" == "$version" ]] || break
  ref="${sha}^1"
done

[[ -z "$target" || "$target" == "$sha" ]] || die "$target did not introduce v$version"
printf '%s\n' "$sha"
