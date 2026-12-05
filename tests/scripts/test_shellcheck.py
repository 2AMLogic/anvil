"""Shellcheck guard: every shipped shell script is clean at ``-S warning`` (issue #1577).

Nothing ran ShellCheck on this repository — not a test, not a workflow — so
its warnings accumulated unnoticed: an unguarded ``rm -rf "$dst/lib"`` in the
installer and a variable assigned but never read since the day it landed. A
lint nobody runs regresses silently, so this pins the bar where the existing
``pytest`` workflow already runs: ``shellcheck`` is preinstalled on the
GitHub-hosted Ubuntu runner, which makes the suite the enforcement with no
workflow change.

Only ``warning`` and above is enforced. The ``info`` and ``style`` findings
(SC2016, SC2004, SC2329) are out of scope, and ShellCheck does not flag the
``… | grep -q`` under ``pipefail`` shape fixed in the same issue at all — those
two SIGPIPE races are pinned by the regression tests in
``test_check_surface_version_bump.py`` and ``test_check_changelog_entry.py``.

Where ``shellcheck`` is not installed the lint tests skip with a reason rather
than fail, so a minimal dev environment does not go red over a missing linter.
Distinct file basename per the #58 cross-skill collision convention.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SHELL_SCRIPTS = sorted((REPO_ROOT / "scripts").glob("*.sh")) + [
    REPO_ROOT / "install.sh"
]

requires_shellcheck = pytest.mark.skipif(
    shutil.which("shellcheck") is None,
    reason="shellcheck is not on PATH (apt install shellcheck / brew install shellcheck); "
    "the CI runner ships it",
)


def _rel(script: Path) -> str:
    return script.relative_to(REPO_ROOT).as_posix()


def test_script_list_covers_the_shipped_shell_scripts() -> None:
    """The list is derived, not hand-maintained — but it must not be empty.

    A glob that silently matches nothing would turn every parametrized case
    into an empty parameter set, i.e. a green run that linted no file.
    """
    covered = {_rel(script) for script in SHELL_SCRIPTS}
    assert {
        "install.sh",
        "scripts/check-changelog-entry.sh",
        "scripts/check-surface-version-bump.sh",
        "scripts/install-anvil.sh",
    } <= covered, covered


@requires_shellcheck
@pytest.mark.parametrize("script", SHELL_SCRIPTS, ids=_rel)
def test_script_is_clean_at_warning_severity(script: Path) -> None:
    result = subprocess.run(
        ["shellcheck", "-S", "warning", str(script)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, (
        f"shellcheck -S warning {_rel(script)} failed "
        f"(exit {result.returncode}):\n{result.stdout}{result.stderr}"
    )
