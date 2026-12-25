# Changelog fragments

A PR records its release-note entry here, as its own file. It does not edit
`CHANGELOG.md`: every PR used to insert at the same line there, so any two open
PRs conflicted (#1708).

## Adding an entry

Create one file per entry:

```
changelog.d/<issue-number>-<a-few-words>.<category>.md
```

`<category>` is one of `added`, `changed`, `deprecated`, `removed`, `fixed`,
`security`. It decides which `[Unreleased]` heading the entry goes under.

The content is the entry as it should read in the release notes, in the style
of the existing `CHANGELOG.md` entries:

```markdown
- **`anvil:deslop` gives same-named inputs separate scratch threads (#1674).** Two files called `README.md` in different directories shared one thread, so the second run revised the first file's draft. …
```

The leading `- ` is optional. Do not add a heading: the file name carries it.

## What happens to it

After the PR merges, `.github/workflows/post-merge-release.yml` runs
`scripts/post-merge-release.sh` on `main`. It moves every pending fragment to
the top of its heading under `## [Unreleased]` in `CHANGELOG.md` and deletes the
file, in the same commit, so each entry lands exactly once.

Check a branch before pushing:

```bash
python3 scripts/changelog-fragments.py check --base origin/main
```

The full contract is in `CLAUDE.md` § "Changelog discipline".
