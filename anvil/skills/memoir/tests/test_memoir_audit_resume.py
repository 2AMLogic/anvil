"""Exercise the memoir-audit command's sibling selection on the worked chapter."""

import re
import shutil
from pathlib import Path
from textwrap import dedent

import pytest

from anvil.lib import sidecar

SKILL = Path(__file__).resolve().parents[1]
EXAMPLE = SKILL / "examples" / "grani-memoir-mini"
CHAPTER = Path("00-introduction/00-introduction.1")
MANIFEST = "verdict.md,findings.md,comments.md,_summary.md,_meta.json,_progress.json"


@pytest.mark.parametrize(
    ("corpus", "published", "expected"),
    [
        ("resolved", (), ("audit", "corpus-audit")),
        ("resolved", ("audit",), ("corpus-audit",)),
        ("resolved", ("corpus-audit",), ("audit",)),
        ("resolved", ("audit", "corpus-audit"), ()),
        ("undeclared", (), ("audit",)),
        ("undeclared", ("audit",), ()),
        ("missing", (), ("audit",)),
        ("partially-resolved", ("audit",), ("corpus-audit",)),
    ],
)
def test_resume_audit(tmp_path, corpus, published, expected):
    # Start with the chapter and BRIEF. Add just the published siblings.
    project = tmp_path / "memoir"
    shutil.copytree(
        EXAMPLE, project, ignore=shutil.ignore_patterns("*.audit", "*.corpus-audit")
    )
    if corpus == "undeclared":
        brief = project / "BRIEF.md"
        declaration = "corpus:\n  - transcripts/\n  - letters/\n"
        assert declaration in brief.read_text()
        brief.write_text(brief.read_text().replace(declaration, ""))
    if corpus in ("missing", "partially-resolved"):
        (project / "letters").rename(project / "letters-unavailable")
    if corpus == "missing":
        (project / "transcripts").rename(project / "transcripts-unavailable")

    version = project / CHAPTER
    original = EXAMPLE / CHAPTER.parent
    for kind in published:
        final = version.with_name(f"{version.name}.{kind}")
        shutil.copytree(original / final.name, final)

    def published_bytes():
        return {
            path: path.read_bytes()
            for kind in published
            for path in version.with_name(f"{version.name}.{kind}").iterdir()
        }

    preserved = published_bytes()
    # Simulate interruption before publication, alongside any completed sibling.
    for kind in expected:
        staging = sidecar.stage_enter(version.with_name(f"{version.name}.{kind}"))
        (staging / "partial").touch()

    command = (SKILL / "commands/memoir-audit.md").read_text()
    plan = re.search(r"```python\n(.*?)```", command, re.DOTALL)
    assert plan, "memoir-audit needs its read-only sibling selection step"
    inputs = {"project_dir": project, "version_dir": version}
    exec(dedent(plan[1]).strip(), inputs)  # noqa: S102 - exercise the shipped command
    pending = inputs["pending"]
    assert pending == [version.with_name(f"{version.name}.{kind}") for kind in expected]

    for final in pending:
        staging = sidecar.staging_path_for(final)
        assert sidecar.main(["cleanup", str(final)]) == 0
        assert sidecar.main(["stage", str(final)]) == 0
        for name in MANIFEST.split(","):
            shutil.copyfile(original / final.name / name, staging / name)
        assert sidecar.main(["commit", str(final), "--required", MANIFEST]) == 0
        assert sorted(p.name for p in final.iterdir()) == sorted(MANIFEST.split(","))

    assert published_bytes() == preserved
    assert version.with_name(f"{version.name}.audit").is_dir()
    has_corpus = corpus in ("resolved", "partially-resolved")
    assert version.with_name(f"{version.name}.corpus-audit").is_dir() == has_corpus
