"""Unit tests for ``anvil.lib.harness.format_skill_cmd`` (issue #1589)."""

from __future__ import annotations

import pytest

from anvil.lib.harness import KNOWN_SKILLS, format_skill_cmd


def test_known_skills_covers_all_shipped_skills() -> None:
    assert len(KNOWN_SKILLS) == 24
    assert "ip-uspto" in KNOWN_SKILLS
    assert "ip-uspto-provisional" in KNOWN_SKILLS
    assert "project-migrate" in KNOWN_SKILLS
    assert "memo" in KNOWN_SKILLS


@pytest.mark.parametrize("env", [{}, {"ANTIGRAVITY_AGENT": ""}, {"ANTIGRAVITY_AGENT": "0"}])
def test_format_skill_cmd_claude_default_when_antigravity_unset(env: dict[str, str]) -> None:
    assert format_skill_cmd("memo", env=env) == "/anvil:memo"
    assert format_skill_cmd("memo", phase="draft", env=env) == "/anvil:memo-draft"
    assert (
        format_skill_cmd("memo", phase="review", args="q3-strategy", env=env)
        == "/anvil:memo-review q3-strategy"
    )
    assert format_skill_cmd("memo-draft", env=env) == "/anvil:memo-draft"
    assert format_skill_cmd("project-migrate", env=env) == "/anvil:project-migrate"
    assert (
        format_skill_cmd("project-migrate", args="--enroll foo.md", env=env)
        == "/anvil:project-migrate --enroll foo.md"
    )
    assert (
        format_skill_cmd("ip-uspto-provisional", phase="draft", env=env)
        == "/anvil:ip-uspto-provisional-draft"
    )
    assert (
        format_skill_cmd("ip-uspto-provisional-draft", env=env)
        == "/anvil:ip-uspto-provisional-draft"
    )
    assert format_skill_cmd("<skill>", phase="draft", env=env) == "/anvil:<skill>-draft"


def test_format_skill_cmd_antigravity_when_env_set() -> None:
    env = {"ANTIGRAVITY_AGENT": "1"}
    assert format_skill_cmd("memo", env=env) == "/anvil-memo"
    assert format_skill_cmd("memo", phase="draft", env=env) == "/anvil-memo draft"
    assert (
        format_skill_cmd("memo", phase="review", args="q3-strategy", env=env)
        == "/anvil-memo review q3-strategy"
    )
    assert format_skill_cmd("memo-draft", env=env) == "/anvil-memo draft"
    assert format_skill_cmd("project-migrate", env=env) == "/anvil-project-migrate"
    assert (
        format_skill_cmd("project-migrate", args="--enroll foo.md", env=env)
        == "/anvil-project-migrate --enroll foo.md"
    )
    # Longest-prefix match: ip-uspto-provisional must not be split at ip-uspto.
    assert (
        format_skill_cmd("ip-uspto-provisional", phase="draft", env=env)
        == "/anvil-ip-uspto-provisional draft"
    )
    assert (
        format_skill_cmd("ip-uspto-provisional-draft", env=env)
        == "/anvil-ip-uspto-provisional draft"
    )
    assert format_skill_cmd("ip-uspto-101", env=env) == "/anvil-ip-uspto 101"
    assert format_skill_cmd("<skill>", phase="draft", env=env) == "/anvil-<skill> draft"


def test_format_skill_cmd_reads_os_environ_when_env_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ANTIGRAVITY_AGENT", raising=False)
    assert format_skill_cmd("memo", phase="draft") == "/anvil:memo-draft"

    monkeypatch.setenv("ANTIGRAVITY_AGENT", "1")
    assert format_skill_cmd("memo", phase="draft") == "/anvil-memo draft"
