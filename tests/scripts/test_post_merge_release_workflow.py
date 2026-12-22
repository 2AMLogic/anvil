"""Tests for the post-merge writer's workflow and its tag handoff (issue #1708).

``scripts/post-merge-release.sh`` is covered on its own in
``test_post_merge_release.py``. This file covers what surrounds it:

- ``.github/workflows/post-merge-release.yml`` runs the writer on ``main``
  after each merge and hands the version commit to ``tag-on-version.yml``;
- ``tag-on-version.yml`` runs the suite on that commit and creates
  ``v<VERSION>`` only if it passes.

The handoff has one hazard that the YAML alone does not show. The writer
pushes with the repository's ``GITHUB_TOKEN``, and GitHub starts no ``push``
workflow for such a push, so ``tag-on-version.yml``'s ``push`` trigger never
sees the version commit. The writer workflow therefore dispatches it. Linked
installs fetch ``v<VERSION>``, so a version commit that is never tagged is a
version no consumer can install.

The behavioral tests run the two workflows' real ``run`` blocks against a
throwaway forge. A small job runner evaluates the ``if`` / ``needs`` /
``outputs`` wiring and substitutes ``${{ ... }}`` the way the Actions runner
would; a stub ``gh`` answers the REST calls from the forge's bare repository
and records dispatches. The reusable ``pytest`` job is the one thing not
executed: each test states whether the suite passed. The runner refuses
expression syntax it does not model, so an edit that needs more than it
supports fails here instead of passing unexamined.

Distinct file basename per the #58 cross-skill collision convention.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import pytest
import yaml

from .test_post_merge_release import (
    FORGE_REPO,
    MARKER,
    STD_PATH,
    SURFACE_A,
    SURFACE_B,
    Forge,
    _git,
    _out,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = REPO_ROOT / ".github" / "workflows"
WRITER = WORKFLOWS / "post-merge-release.yml"
TAGGER = WORKFLOWS / "tag-on-version.yml"
PYTEST = WORKFLOWS / "pytest.yml"
WRITER_SCRIPT = REPO_ROOT / "scripts" / "post-merge-release.sh"

# The scripts the writer workflow runs from its checkout.
RELEASE_SCRIPTS = (
    "post-merge-release.sh",
    "version-commit.sh",
    "check-surface-version-bump.sh",
    "changelog-fragments.py",
)

MAIN = "refs/heads/main"


def _doc(path: Path) -> dict:
    assert path.is_file(), f"missing {path}"
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    # PyYAML (YAML 1.1) parses the bare key `on` as boolean True.
    if True in doc and "on" not in doc:
        doc["on"] = doc.pop(True)
    return doc


def _run_blocks(doc: dict) -> list[str]:
    return [
        step["run"]
        for job in doc["jobs"].values()
        for step in job.get("steps", [])
        if "run" in step
    ]


# --- a small model of the Actions expression language -------------------------

EXPR_RE = re.compile(r"\$\{\{\s*(.+?)\s*\}\}")
TOKEN_RE = re.compile(r"\s*(\|\||&&|==|!=|'(?:[^']|'')*'|[A-Za-z_][\w.-]*)")
# A missing value in these contexts is the empty string, as on the runner.
OPTIONAL_CONTEXTS = ("inputs.", "steps.", "needs.")


def _lookup(name: str, ctx: dict[str, str]) -> str:
    if name in ctx:
        return ctx[name]
    if name.startswith(OPTIONAL_CONTEXTS):
        return ""
    raise AssertionError(f"expression reads a context this test does not model: {name!r}")


def _split(tokens: list[str], operator: str) -> list[list[str]]:
    parts: list[list[str]] = [[]]
    for token in tokens:
        if token == operator:
            parts.append([])
        else:
            parts[-1].append(token)
    return parts


def evaluate(expr: str, ctx: dict[str, str]) -> str | bool:
    """Evaluate the subset of expressions these two workflows use.

    Supported: context lookups, single-quoted strings, ``==``, ``!=``, ``&&``
    and ``||``. Anything else (a function call, parentheses, ``!``) raises.
    """
    tokens: list[str] = []
    pos = 0
    while pos < len(expr):
        if not expr[pos:].strip():
            break
        match = TOKEN_RE.match(expr, pos)
        assert match, f"expression syntax this test does not model: {expr!r}"
        tokens.append(match.group(1))
        pos = match.end()

    def operand(token: str) -> str:
        if token.startswith("'"):
            return token[1:-1].replace("''", "'")
        return _lookup(token, ctx)

    def comparison(seq: list[str]) -> str | bool:
        if len(seq) == 1:
            return operand(seq[0])
        assert len(seq) == 3 and seq[1] in ("==", "!="), (
            f"expression syntax this test does not model: {expr!r}"
        )
        equal = operand(seq[0]) == operand(seq[2])
        return equal if seq[1] == "==" else not equal

    def conjunction(seq: list[str]) -> str | bool:
        value: str | bool = ""
        for part in _split(seq, "&&"):
            value = comparison(part)
            if not value:
                return value
        return value

    value: str | bool = ""
    for part in _split(tokens, "||"):
        value = conjunction(part)
        if value:
            return value
    return value


def substitute(text: object, ctx: dict[str, str]) -> str:
    def repl(match: re.Match[str]) -> str:
        value = evaluate(match.group(1), ctx)
        if isinstance(value, bool):
            return "true" if value else "false"
        return value

    return EXPR_RE.sub(repl, str(text))


def condition(expr: object, ctx: dict[str, str]) -> bool:
    """An ``if:`` value. The runner adds ``success() &&``; callers handle that."""
    text = str(expr).strip()
    wrapped = EXPR_RE.fullmatch(text)
    if wrapped:
        text = wrapped.group(1)
    return bool(evaluate(text, ctx))


# --- a small model of a workflow run -------------------------------------------


@dataclass
class Job:
    conclusion: str  # success | failure | skipped
    outputs: dict[str, str] = field(default_factory=dict)
    log: str = ""
    steps_run: list[str] = field(default_factory=list)


@dataclass
class Run:
    jobs: dict[str, Job]

    @property
    def conclusion(self) -> str:
        return "failure" if any(j.conclusion == "failure" for j in self.jobs.values()) else "success"


def _read_outputs(path: Path) -> dict[str, str]:
    found = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        key, sep, value = line.partition("=")
        if sep:
            found[key] = value
    return found


class Actions:
    """Runs a workflow file's jobs against a :class:`Forge`."""

    def __init__(self, forge: Forge) -> None:
        self.forge = forge
        self.tmp = forge.tmp
        self.scratch = self.tmp / "actions"
        self.scratch.mkdir()
        self.dispatch_log = self.scratch / "dispatches.jsonl"
        self.suite_refs: list[str] = []
        self._counter = 0
        self._install_gh()

    # -- the forge's REST API, as far as the two workflows use it --------------

    def _install_gh(self) -> None:
        model = self.scratch / "gh_model.py"
        model.write_text(GH_MODEL, encoding="utf-8")
        stub = self.scratch / "bin" / "gh"
        stub.parent.mkdir()
        stub.write_text(
            f'#!/usr/bin/env bash\nexec "{sys.executable}" "{model}" "$@"\n',
            encoding="utf-8",
        )
        stub.chmod(0o755)

    def dispatches(self) -> list[dict]:
        if not self.dispatch_log.exists():
            return []
        return [
            json.loads(line)
            for line in self.dispatch_log.read_text(encoding="utf-8").splitlines()
        ]

    # -- running jobs -----------------------------------------------------------

    def _env(self) -> dict[str, str]:
        return {
            "PATH": f"{self.scratch / 'bin'}{os.pathsep}{STD_PATH}",
            "HOME": str(self.tmp),
            "TMPDIR": str(self.tmp),
            "STUB_FORGE": str(self.forge.bare),
            "STUB_REPO": FORGE_REPO,
            "STUB_BODIES": str(self.forge.bodies),
            "STUB_DISPATCH_LOG": str(self.dispatch_log),
        }

    def _run_steps(self, job: dict, ctx: dict[str, str], cwd: Path) -> Job:
        result = Job(conclusion="success")
        for step in job["steps"]:
            name = step.get("name", step.get("uses", "?"))
            if "uses" in step:
                # The fixture's CI clone plays the checkout; nothing else is allowed.
                assert step["uses"].startswith("actions/checkout@"), step["uses"]
                continue
            if "if" in step and not condition(step["if"], ctx):
                continue
            self._counter += 1
            out_file = self.scratch / f"output-{self._counter}"
            out_file.write_text("", encoding="utf-8")
            env = self._env()
            env["GITHUB_OUTPUT"] = str(out_file)
            env["GITHUB_STEP_SUMMARY"] = str(self.scratch / "summary.md")
            for key, value in step.get("env", {}).items():
                env[key] = substitute(value, ctx)
            assert "${{" not in step["run"], "interpolate via env:, not inside run:"
            proc = subprocess.run(
                ["bash", "-c", step["run"]],
                cwd=cwd, env=env, capture_output=True, text=True, timeout=120, check=False,
            )
            result.steps_run.append(name)
            result.log += proc.stdout + proc.stderr
            if "id" in step:
                for key, value in _read_outputs(out_file).items():
                    ctx[f"steps.{step['id']}.outputs.{key}"] = value
            if proc.returncode != 0:
                result.conclusion = "failure"
                break
        return result

    def run(
        self,
        workflow: Path,
        *,
        event: str,
        sha: str,
        ref: str = MAIN,
        inputs: dict[str, str] | None = None,
        cwd: Path | None = None,
        reusable: dict[str, Callable[[dict[str, str]], bool]] | None = None,
    ) -> Run:
        doc = _doc(workflow)
        assert event in doc["on"], f"{workflow.name} does not run on {event}"
        base = {
            "github.ref": ref,
            "github.sha": sha,
            "github.event_name": event,
            "github.repository": FORGE_REPO,
            "github.token": "stub-token",
        }
        for key, value in (inputs or {}).items():
            base[f"inputs.{key}"] = value

        jobs: dict[str, Job] = {}
        for name, job in doc["jobs"].items():
            needs = job.get("needs", [])
            needs = [needs] if isinstance(needs, str) else needs
            ctx = dict(base)
            for needed in needs:
                assert needed in jobs, f"job {name} needs {needed}, which is defined later"
                for key, value in jobs[needed].outputs.items():
                    ctx[f"needs.{needed}.outputs.{key}"] = value
            # A job with no status function in `if` runs only when every job
            # it needs succeeded. Neither workflow uses a status function, and
            # `evaluate` rejects one.
            runnable = all(jobs[n].conclusion == "success" for n in needs)
            if runnable and "if" in job:
                runnable = condition(job["if"], ctx)
            if not runnable:
                jobs[name] = Job(conclusion="skipped")
                continue
            if "uses" in job:
                assert reusable and job["uses"] in reusable, (
                    f"job {name} calls {job['uses']}, which this test does not provide"
                )
                with_ = {k: substitute(v, ctx) for k, v in job.get("with", {}).items()}
                ok = reusable[job["uses"]](with_)
                jobs[name] = Job(conclusion="success" if ok else "failure")
                continue
            result = self._run_steps(job, ctx, cwd or self.scratch)
            for key, value in job.get("outputs", {}).items():
                result.outputs[key] = substitute(value, ctx)
            jobs[name] = result
        return Run(jobs)

    # -- the two workflows ------------------------------------------------------

    def checkout_main(self) -> Path:
        _git(self.forge.runner, "fetch", "-q", "origin", "main")
        _git(self.forge.runner, "checkout", "-q", "-B", "main", "FETCH_HEAD")
        return self.forge.runner

    def post_merge(
        self, *, event: str = "push", ref: str = MAIN, inputs: dict[str, str] | None = None
    ) -> Run:
        """One run of post-merge-release.yml, checked out the way its first step asks."""
        return self.run(
            WRITER, event=event, sha=self.forge.tip(), ref=ref, inputs=inputs,
            cwd=self.checkout_main(),
        )

    def tag(
        self,
        *,
        suite_passes: bool,
        event: str = "workflow_dispatch",
        sha: str | None = None,
        ref: str = MAIN,
        inputs: dict[str, str] | None = None,
    ) -> Run:
        """One run of tag-on-version.yml. ``suite_passes`` is the pytest job's result."""

        def suite(with_: dict[str, str]) -> bool:
            self.suite_refs.append(with_["ref"])
            return suite_passes

        return self.run(
            TAGGER, event=event, sha=sha or self.forge.tip(), ref=ref, inputs=inputs,
            cwd=self.checkout_main(), reusable={"./.github/workflows/pytest.yml": suite},
        )

    def run_dispatched(self, *, suite_passes: bool) -> Run:
        """Start the run GitHub would start for the newest recorded dispatch."""
        dispatch = self.dispatches()[-1]
        assert dispatch["workflow"] == "tag-on-version.yml"
        assert dispatch["ref"] == "main"
        return self.tag(suite_passes=suite_passes, inputs=dispatch["fields"])

    def tag_at(self, tag: str) -> str | None:
        proc = _git(self.forge.bare, "rev-parse", "--verify", "--quiet", f"refs/tags/{tag}^{{commit}}", check=False)
        return proc.stdout.strip() or None


# The forge's REST API as a script: just the calls the workflows and the writer
# make, answered from the bare repository. `--jq` is not evaluated; each answer
# is the value the workflow's filter selects.
GH_MODEL = r'''
import json
import os
import re
import subprocess
import sys

args = sys.argv[1:]
bare = os.environ["STUB_FORGE"]
repo = os.environ["STUB_REPO"]


def git(*a):
    return subprocess.run(["git", "--git-dir", bare, *a], capture_output=True, text=True)


def fail(message):
    sys.stderr.write("gh: " + message + "\n")
    sys.exit(1)


def split(rest):
    positional, fields, i = [], {}, 0
    while i < len(rest):
        if rest[i] in ("-H", "--jq", "--repo", "--ref"):
            if rest[i] in ("--repo", "--ref"):
                fields["__" + rest[i][2:]] = rest[i + 1]
            i += 2
        elif rest[i] == "-f":
            key, _, value = rest[i + 1].partition("=")
            fields[key] = value
            i += 2
        else:
            positional.append(rest[i])
            i += 1
    return positional, fields


if args[:2] == ["workflow", "run"]:
    positional, fields = split(args[2:])
    if fields.pop("__repo", None) != repo:
        fail("workflow run: wrong or missing --repo")
    entry = {"workflow": positional[0], "ref": fields.pop("__ref", None), "fields": fields}
    with open(os.environ["STUB_DISPATCH_LOG"], "a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry) + "\n")
    sys.exit(0)

if args[:1] != ["api"]:
    fail("unmodelled command: " + " ".join(args))
positional, fields = split(args[1:])
prefix = "repos/" + repo + "/"
if len(positional) != 1 or not positional[0].startswith(prefix):
    fail("unmodelled endpoint: " + " ".join(positional))
endpoint = positional[0][len(prefix):]

match = re.fullmatch(r"git/matching-refs/tags/(.+)", endpoint)
if match:
    found = git("rev-parse", "--verify", "--quiet", "refs/tags/" + match.group(1))
    sys.stdout.write(found.stdout)
    sys.exit(0)

match = re.fullmatch(r"commits/([0-9a-f]{40})/pulls", endpoint)
if match:
    path = os.path.join(os.environ["STUB_BODIES"], match.group(1))
    if os.path.exists(path):
        with open(path, encoding="utf-8") as handle:
            sys.stdout.write(handle.read())
    sys.exit(0)

match = re.fullmatch(r"commits/(.+)", endpoint)
if match:
    found = git("rev-parse", "--verify", "--quiet", match.group(1) + "^{commit}")
    if found.returncode != 0:
        fail("HTTP 404")
    sys.stdout.write(found.stdout)
    sys.exit(0)

if endpoint == "git/refs":
    ref, sha = fields.get("ref", ""), fields.get("sha", "")
    if not ref.startswith("refs/tags/") or not re.fullmatch(r"[0-9a-f]{40}", sha):
        fail("HTTP 422: bad ref or sha")
    if git("rev-parse", "--verify", "--quiet", ref).returncode == 0:
        fail("HTTP 422: Reference already exists")
    created = git("update-ref", ref, sha)
    if created.returncode != 0:
        fail("HTTP 422: " + created.stderr.strip())
    print(ref)
    sys.exit(0)

fail("unmodelled endpoint: " + endpoint)
'''


@pytest.fixture()
def forge(tmp_path: Path) -> Forge:
    """A forge whose main already carries the scripts the writer workflow runs."""
    forge = Forge(tmp_path)
    scripts = {
        f"scripts/{name}": (REPO_ROOT / "scripts" / name).read_text(encoding="utf-8")
        for name in RELEASE_SCRIPTS
    }
    forge.branch("release-tooling", scripts, "ci: add the post-merge writer")
    for name in RELEASE_SCRIPTS:
        (forge.src / "scripts" / name).chmod(0o755)
    _git(forge.src, "add", "-A")
    _git(forge.src, "commit", "-q", "--amend", "--no-edit")
    forge.merge("release-tooling")
    return forge


@pytest.fixture()
def actions(forge: Forge) -> Actions:
    return Actions(forge)


def _land_two_surface_prs(forge: Forge) -> None:
    forge.branch("issue-1701", SURFACE_A, "fix: critics")
    forge.branch("issue-1702", SURFACE_B, "feat: memo")
    forge.merge("issue-1701")
    forge.merge("issue-1702")


# --- the writer workflow, statically -------------------------------------------


def test_writer_workflow_runs_on_every_push_to_main() -> None:
    """No path filter: a surface merge does not touch VERSION or changelog.d/."""
    on = _doc(WRITER)["on"]
    assert on["push"] == {"branches": ["main"]}
    assert "workflow_dispatch" in on, "a human must be able to retry the writer"


def test_writer_workflow_never_runs_on_untrusted_events() -> None:
    """The job can push to main, so no PR-controlled event may start it."""
    on = _doc(WRITER)["on"]
    assert set(on) == {"push", "workflow_dispatch"}


def test_writer_job_only_runs_on_main() -> None:
    """workflow_dispatch can start from any branch; only main is written."""
    job = _doc(WRITER)["jobs"]["write"]
    assert job["if"] == "github.ref == 'refs/heads/main'"


def test_write_access_is_granted_to_the_writer_job_only() -> None:
    doc = _doc(WRITER)
    assert doc["permissions"] == {}, "nothing is granted workflow-wide"
    assert list(doc["jobs"]) == ["write"]
    assert doc["jobs"]["write"]["permissions"] == {
        "contents": "write",
        "pull-requests": "read",
        "actions": "write",
    }


def test_writer_runs_one_at_a_time_and_is_never_cancelled() -> None:
    conc = _doc(WRITER)["concurrency"]
    assert conc["cancel-in-progress"] is False
    assert "${{" not in conc["group"], "one group for every run: there is one writer"


def test_a_writer_run_carries_no_request_of_its_own() -> None:
    """Why one shared group is safe: any waiting run can stand in for another.

    GitHub replaces a waiting run with a newer arrival in the same group. A
    run that named a commit to tag would lose that request when replaced.
    """
    assert not _doc(WRITER)["on"]["workflow_dispatch"], "the writer takes no inputs"
    assert "inputs." not in WRITER.read_text(encoding="utf-8")
    assert "--tag-target" not in WRITER_SCRIPT.read_text(encoding="utf-8")


def test_writer_checks_out_the_tip_with_full_history() -> None:
    checkout = _doc(WRITER)["jobs"]["write"]["steps"][0]
    assert checkout["uses"].startswith("actions/checkout@")
    assert checkout["with"]["ref"] == "main"
    assert checkout["with"]["fetch-depth"] == 0, (
        "the writer walks first-parent history back to the last version commit"
    )


def test_writer_uses_the_repository_token_and_a_dispatch() -> None:
    """The handoff must not depend on a stored credential."""
    text = WRITER.read_text(encoding="utf-8")
    assert "secrets." not in text
    steps = _doc(WRITER)["jobs"]["write"]["steps"]
    handoffs = [step for step in steps if "gh workflow run" in step.get("run", "")]
    assert handoffs == steps[-1:], "one handoff, after the writer: the current version commit"
    assert handoffs[0]["if"] == "steps.write.outputs.tag_needed == 'true'"
    assert "gh workflow run tag-on-version.yml" in handoffs[0]["run"]
    assert "--ref main" in handoffs[0]["run"]


def test_no_step_interpolates_an_expression_into_a_shell_script() -> None:
    for path in (WRITER, TAGGER):
        blocks = _run_blocks(_doc(path))
        assert blocks, f"{path.name} has no run steps"
        for block in blocks:
            assert "${{" not in block, f"{path.name}: interpolate via env:, not inside run:"


def test_nothing_on_the_write_path_force_pushes() -> None:
    pushes = []
    for path in (WRITER, TAGGER, WRITER_SCRIPT):
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.lstrip().startswith("#") or not re.search(r"\bgit\b.*\bpush\b", line):
                continue
            pushes.append(line)
            assert not re.search(r"--force|\s-f\b|\s\+", line), f"{path.name}: {line}"
    assert len(pushes) == 1, f"exactly one push, in the writer script: {pushes}"
    assert not re.search(r"-X\s*(PATCH|DELETE)|--method\s*(PATCH|DELETE)", TAGGER.read_text(encoding="utf-8")), (
        "the tag workflow creates refs; it never updates or deletes one"
    )


# --- the expression model itself -----------------------------------------------


def test_expression_model_matches_the_runner_on_the_cases_used() -> None:
    ctx = {"github.ref": MAIN, "github.sha": "a" * 40}
    assert condition("github.ref == 'refs/heads/main'", ctx) is True
    assert condition("needs.resolve.outputs.exists != 'true'", ctx) is True
    assert condition("steps.write.outputs.tag_needed == 'true'", ctx) is False
    assert substitute("g-${{ inputs.sha || github.sha }}", ctx) == "g-" + "a" * 40
    ctx["inputs.sha"] = "b" * 40
    assert substitute("g-${{ inputs.sha || github.sha }}", ctx) == "g-" + "b" * 40


def test_expression_model_refuses_what_it_does_not_model() -> None:
    for expr in ("always()", "!cancelled()", "github.actor == 'x'"):
        with pytest.raises(AssertionError):
            evaluate(expr, {"github.ref": MAIN})


# --- writer -> suite -> tag ------------------------------------------------------


def test_a_merge_is_bumped_tested_and_tagged(forge: Forge, actions: Actions, tmp_path: Path) -> None:
    """The whole path: two merges, one version commit, one tag consumers can fetch."""
    _land_two_surface_prs(forge)

    written = actions.post_merge()
    assert written.jobs["write"].conclusion == "success", written.jobs["write"].log
    version_commit = forge.tip()
    assert forge.versions() == {"0.11.1"}
    assert actions.dispatches() == [
        {"workflow": "tag-on-version.yml", "ref": "main", "fields": {"sha": version_commit}}
    ], "the version commit must be handed to tag-on-version by dispatch"
    assert actions.tag_at("v0.11.1") is None, "nothing is tagged before the suite runs"

    tagged = actions.run_dispatched(suite_passes=True)
    assert {name: job.conclusion for name, job in tagged.jobs.items()} == {
        "resolve": "success", "pytest": "success", "tag": "success",
    }, tagged.jobs["resolve"].log + tagged.jobs["tag"].log
    assert actions.suite_refs == [version_commit], "the suite must test the commit being tagged"
    assert actions.tag_at("v0.11.1") == version_commit

    # What a linked install does: fetch the tag of the declared version.
    consumer = tmp_path / "consumer"
    consumer.mkdir()
    _git(consumer, "init", "-q")
    _git(consumer, "fetch", "-q", "--depth", "1", str(forge.bare), "refs/tags/v0.11.1:refs/tags/v0.11.1")
    assert _out(consumer, "show", "v0.11.1:VERSION") == "0.11.1"
    assert _out(consumer, "rev-parse", "v0.11.1^{commit}") == version_commit


def test_a_failed_suite_creates_no_tag(forge: Forge, actions: Actions) -> None:
    _land_two_surface_prs(forge)
    actions.post_merge()

    failed = actions.run_dispatched(suite_passes=False)
    assert failed.jobs["pytest"].conclusion == "failure"
    assert failed.jobs["tag"].conclusion == "skipped"
    assert failed.conclusion == "failure", "an untagged version must be a red run"
    assert actions.tag_at("v0.11.1") is None


def test_a_retry_tags_the_version_already_written(forge: Forge, actions: Actions) -> None:
    """After a failed suite, a second writer run bumps nothing and finishes the tag."""
    _land_two_surface_prs(forge)
    actions.post_merge()
    version_commit = forge.tip()
    actions.run_dispatched(suite_passes=False)

    retried = actions.post_merge(event="workflow_dispatch")
    assert retried.jobs["write"].conclusion == "success", retried.jobs["write"].log
    assert forge.tip() == version_commit, "a retry must not write a second version commit"
    assert forge.versions() == {"0.11.1"}
    assert [d["fields"]["sha"] for d in actions.dispatches()] == [version_commit, version_commit]

    actions.run_dispatched(suite_passes=True)
    assert actions.tag_at("v0.11.1") == version_commit


def test_once_tagged_another_run_hands_nothing_off(forge: Forge, actions: Actions) -> None:
    _land_two_surface_prs(forge)
    actions.post_merge()
    actions.run_dispatched(suite_passes=True)
    before = len(actions.dispatches())

    again = actions.post_merge(event="workflow_dispatch")
    assert again.jobs["write"].conclusion == "success", again.jobs["write"].log
    assert again.jobs["write"].steps_run == ["Write the version commit"]
    assert len(actions.dispatches()) == before


def test_a_later_merge_that_earns_no_bump_retries_the_pending_tag(
    forge: Forge, actions: Actions
) -> None:
    """A docs-only push while the version is untagged hands the same commit off again."""
    _land_two_surface_prs(forge)
    actions.post_merge()
    version_commit = forge.tip()
    actions.run_dispatched(suite_passes=False)

    # The authors' clone has not seen the version commit yet.
    _git(forge.src, "fetch", "-q", "origin", "main")
    forge.branch("docs-only", {"docs/README.md": "# docs, clearer\n"}, "docs: clarify", base=forge.tip())
    forge.merge("docs-only")
    run = actions.post_merge()
    assert run.jobs["write"].conclusion == "success", run.jobs["write"].log
    assert forge.versions() == {"0.11.1"}, "a docs-only merge earns no bump"
    assert actions.dispatches()[-1]["fields"] == {"sha": version_commit}

    actions.run_dispatched(suite_passes=True)
    assert actions.tag_at("v0.11.1") == version_commit


def test_running_the_tag_workflow_twice_is_a_no_op(forge: Forge, actions: Actions) -> None:
    """The second run finds the tag in place and does not run the suite again."""
    _land_two_surface_prs(forge)
    actions.post_merge()
    version_commit = forge.tip()
    actions.run_dispatched(suite_passes=True)

    again = actions.run_dispatched(suite_passes=True)
    assert again.jobs["resolve"].conclusion == "success"
    assert again.jobs["resolve"].outputs["exists"] == "true"
    assert again.jobs["pytest"].conclusion == "skipped"
    assert again.jobs["tag"].conclusion == "skipped"
    assert again.conclusion == "success"
    assert actions.suite_refs == [version_commit], "the suite must not run for an existing tag"


def test_a_tag_on_another_commit_is_an_error_and_is_not_moved(
    forge: Forge, actions: Actions
) -> None:
    _land_two_surface_prs(forge)
    _git(forge.src, "push", "-q", "origin", f"{forge.base}:refs/tags/v0.11.1")

    written = actions.post_merge()
    assert written.jobs["write"].conclusion == "success", written.jobs["write"].log
    assert "already exists" in written.jobs["write"].log

    run = actions.run_dispatched(suite_passes=True)
    assert run.jobs["resolve"].conclusion == "failure"
    assert "Published tags are never moved" in run.jobs["resolve"].log
    assert run.jobs["pytest"].conclusion == "skipped"
    assert run.jobs["tag"].conclusion == "skipped"
    assert actions.tag_at("v0.11.1") == forge.base, "the existing tag must stay where it was"


def test_an_annotated_tag_on_the_commit_counts_as_tagged(forge: Forge, actions: Actions) -> None:
    """A manual release tags with an annotated tag; it must not read as elsewhere."""
    _land_two_surface_prs(forge)
    actions.post_merge()
    version_commit = forge.tip()
    _git(forge.src, "fetch", "-q", "origin", "main")
    _git(forge.src, "tag", "-a", "-m", "v0.11.1", "v0.11.1", version_commit)
    _git(forge.src, "push", "-q", "origin", "refs/tags/v0.11.1")

    run = actions.run_dispatched(suite_passes=True)
    assert run.jobs["resolve"].conclusion == "success", run.jobs["resolve"].log
    assert run.jobs["resolve"].outputs["exists"] == "true"
    assert run.jobs["tag"].conclusion == "skipped"


def test_two_version_commits_are_tagged_independently(forge: Forge, actions: Actions) -> None:
    """A second version commit lands while the first is still being tested."""
    forge.branch("issue-1701", SURFACE_A, "fix: critics")
    forge.branch("issue-1702", SURFACE_B, "feat: memo")
    forge.merge("issue-1701")
    actions.post_merge()
    first = forge.tip()
    forge.merge("issue-1702")
    actions.post_merge()
    second = forge.tip()
    assert forge.versions() == {"0.11.2"}

    first_dispatch, second_dispatch = actions.dispatches()
    assert first_dispatch["fields"] == {"sha": first}
    assert second_dispatch["fields"] == {"sha": second}
    # The runs finish in the other order.
    actions.tag(suite_passes=True, inputs=second_dispatch["fields"])
    actions.tag(suite_passes=True, inputs=first_dispatch["fields"])
    assert actions.tag_at("v0.11.1") == first
    assert actions.tag_at("v0.11.2") == second


def test_tag_runs_for_different_commits_do_not_share_a_concurrency_group() -> None:
    """A shared group would drop the middle one of three queued runs."""
    group = _doc(TAGGER)["concurrency"]["group"]
    ctx = {"github.sha": "c" * 40}

    def name(sha: str) -> str:
        return substitute(group, {**ctx, "inputs.sha": sha})

    assert name("a" * 40) != name("b" * 40)
    # A push run and the dispatch for the same commit do share one.
    assert substitute(group, {"github.sha": "a" * 40}) == name("a" * 40)
    assert _doc(TAGGER)["concurrency"]["cancel-in-progress"] is False


# --- an older version commit whose tag is still missing --------------------------


class Queue:
    """GitHub's ``concurrency`` queue with ``cancel-in-progress: false``.

    A group runs one run at a time and keeps at most one more waiting. A run
    that arrives while another waits takes its place, and the run it replaced
    is cancelled without ever starting.
    """

    def __init__(self) -> None:
        self.running: dict[str, str] = {}
        self.waiting: dict[str, str] = {}
        self.replaced: list[str] = []

    def arrive(self, group: str, run: str) -> None:
        if group not in self.running:
            self.running[group] = run
            return
        if group in self.waiting:
            self.replaced.append(self.waiting[group])
        self.waiting[group] = run

    def finish(self, group: str) -> str | None:
        """The running run ends; the waiting one, if any, starts and is returned."""
        del self.running[group]
        if group in self.waiting:
            self.running[group] = self.waiting.pop(group)
        return self.running.get(group)


def _group(workflow: Path, *, sha: str, inputs: dict[str, str] | None = None) -> str:
    """The concurrency group a run of ``workflow`` joins."""
    conc = _doc(workflow)["concurrency"]
    assert conc["cancel-in-progress"] is False
    ctx = {"github.sha": sha}
    ctx.update({f"inputs.{key}": value for key, value in (inputs or {}).items()})
    return substitute(conc["group"], ctx)


def _documented_backfill() -> Path:
    """The workflow CLAUDE.md tells a human to dispatch for an older version commit."""
    text = (REPO_ROOT / "CLAUDE.md").read_text(encoding="utf-8")
    found = re.findall(r"^gh workflow run (\S+) --ref main -f sha=<commit>", text, re.MULTILINE)
    assert len(found) == 1, f"expected one documented backfill command, found {found}"
    workflow = WORKFLOWS / found[0]
    assert "sha" in _doc(workflow)["on"]["workflow_dispatch"]["inputs"], (
        f"{found[0]} takes no `sha` input"
    )
    return workflow


def _an_older_version_without_a_tag(forge: Forge, actions: Actions) -> tuple[str, str]:
    """v0.11.1 is written and its suite fails; v0.11.2 then replaces it and is tagged."""
    forge.branch("issue-1701", SURFACE_A, "fix: critics")
    forge.branch("issue-1702", SURFACE_B, "feat: memo")
    forge.merge("issue-1701")
    actions.post_merge()
    older = forge.tip()
    actions.run_dispatched(suite_passes=False)
    forge.merge("issue-1702")
    actions.post_merge()
    current = forge.tip()
    actions.run_dispatched(suite_passes=True)
    assert forge.versions() == {"0.11.2"}
    assert actions.tag_at("v0.11.1") is None and actions.tag_at("v0.11.2") == current
    return older, current


def test_the_queue_model_keeps_one_waiting_run_per_group() -> None:
    queue = Queue()
    for run in ("first", "second", "third"):
        queue.arrive("g", run)
    queue.arrive("other", "elsewhere")
    assert queue.running == {"g": "first", "other": "elsewhere"}
    assert queue.waiting == {"g": "third"} and queue.replaced == ["second"]
    assert queue.finish("g") == "third" and queue.finish("g") is None


def test_an_older_version_commit_can_be_tagged_by_hand(forge: Forge, actions: Actions) -> None:
    """The documented command finishes a version that a newer one has since replaced."""
    older, current = _an_older_version_without_a_tag(forge, actions)
    assert _documented_backfill() == TAGGER
    suites = len(actions.suite_refs)

    # A later writer run does not pick the older commit up by itself.
    again = actions.post_merge(event="workflow_dispatch")
    assert again.jobs["write"].conclusion == "success", again.jobs["write"].log
    assert older not in [d["fields"]["sha"] for d in actions.dispatches()[2:]]

    by_hand = actions.tag(suite_passes=True, inputs={"sha": older})
    assert by_hand.conclusion == "success", by_hand.jobs["resolve"].log
    assert actions.suite_refs[suites:] == [older], "the suite must test the commit being tagged"
    assert actions.tag_at("v0.11.1") == older and actions.tag_at("v0.11.2") == current
    assert forge.tip() == current, "a backfill writes nothing to main"


def test_a_waiting_backfill_is_not_replaced_by_a_later_push(
    forge: Forge, actions: Actions
) -> None:
    """A human asks for an older tag while runs are in flight, then merges keep landing.

    GitHub keeps one waiting run per concurrency group and replaces it with a
    newer arrival. A backfill waiting in the writer's group would be replaced
    by the run for the next push, which names no commit, so the older version
    would never be tested or tagged. The request must wait where only another
    request for the same commit can take its place.
    """
    older, current = _an_older_version_without_a_tag(forge, actions)
    backfill = _documented_backfill()
    request = _group(backfill, sha=current, inputs={"sha": older})
    writer = _group(WRITER, sha=current)
    handoff = _group(TAGGER, sha=current, inputs={"sha": current})
    assert request not in (writer, handoff)

    queue = Queue()
    queue.arrive(writer, "writer: a merge")  # the writer is busy
    queue.arrive(request, "tag: an earlier request for the older commit")  # so is its group
    queue.arrive(request, "backfill")  # the human's request waits
    # Three more merges land. Each starts a writer run, and each writer run
    # hands the current version commit to the tag workflow.
    for number in (2, 3, 4):
        queue.arrive(writer, f"writer: merge {number}")
        queue.arrive(handoff, f"tag: current version, handoff {number}")

    assert queue.waiting[request] == "backfill"
    assert set(queue.replaced) == {
        "writer: merge 2", "writer: merge 3", "tag: current version, handoff 3",
    }, "only runs that another run stands in for may be replaced"
    assert queue.finish(request) == "backfill", "the request starts once its group is free"

    # The run that starts still names its commit.
    suites = len(actions.suite_refs)
    tagged = actions.tag(suite_passes=True, sha=forge.tip(), inputs={"sha": older})
    assert tagged.conclusion == "success", tagged.jobs["resolve"].log
    assert actions.suite_refs[suites:] == [older]
    assert actions.tag_at("v0.11.1") == older


def test_a_second_request_for_the_same_commit_is_the_only_replacement() -> None:
    """What may share the backfill's group: a run with the same target."""
    older, other, tip = "a" * 40, "b" * 40, "c" * 40
    backfill = _documented_backfill()
    assert _group(backfill, sha=tip, inputs={"sha": older}) == _group(
        backfill, sha="d" * 40, inputs={"sha": older}
    ), "the group follows the requested commit, not the tip at dispatch time"
    assert _group(backfill, sha=tip, inputs={"sha": older}) != _group(
        backfill, sha=tip, inputs={"sha": other}
    )


def test_a_version_pushed_by_another_actor_is_tagged_from_the_push(
    forge: Forge, actions: Actions
) -> None:
    """A manual release, or a PR from before #1708, still reaches the push trigger."""
    forge.branch(
        "legacy",
        {
            "anvil/lib/critics.py": "# critics, legacy\n",
            "VERSION": "0.11.1\n",
            "CLAUDE.md": "# Anvil\n\n**Anvil Version**: 0.11.1\n**Status**: fine\n",
            "pyproject.toml": '[project]\nname = "anvil"\nversion = "0.11.1"\n',
            "README.md": "# Anvil\n\n**Status:** v0.11.1 — canary-hardened\n",
        },
        "fix: legacy bump",
        base=forge.tip(),
    )
    merge = forge.merge("legacy")

    pushed = actions.tag(suite_passes=True, event="push", sha=merge)
    assert pushed.jobs["tag"].conclusion == "success", pushed.jobs["resolve"].log
    assert actions.tag_at("v0.11.1") == merge

    # The writer runs for the same push: no second bump, and nothing to hand off.
    written = actions.post_merge()
    assert written.jobs["write"].conclusion == "success", written.jobs["write"].log
    assert forge.tip() == merge and forge.versions() == {"0.11.1"}
    assert actions.dispatches() == []


def test_the_marker_in_a_pr_body_is_read_through_the_workflow(
    forge: Forge, actions: Actions
) -> None:
    """`--repo` is plumbed through, so a body-only marker skips the bump."""
    forge.branch("comment-only", {"anvil/lib/critics.py": "# critics (comment)\n"}, "docs: comment", base=forge.tip())
    forge.merge("comment-only", body=f"A comment.\n\n{MARKER}\n")
    before = forge.tip()

    run = actions.post_merge()
    assert run.jobs["write"].conclusion == "success", run.jobs["write"].log
    assert forge.tip() == before and forge.versions() == {"0.11.0"}
    assert actions.dispatches() == [], "v0.11.0 is already tagged in the fixture"


def test_a_dispatch_from_another_branch_writes_and_tags_nothing(
    forge: Forge, actions: Actions
) -> None:
    _land_two_surface_prs(forge)
    before = forge.tip()

    skipped = actions.post_merge(event="workflow_dispatch", ref="refs/heads/feature")
    assert skipped.jobs["write"].conclusion == "skipped"
    assert forge.tip() == before

    tag = actions.tag(suite_passes=True, ref="refs/heads/feature", inputs={"sha": before})
    assert {job.conclusion for job in tag.jobs.values()} == {"skipped"}
    assert actions.suite_refs == []


def test_the_tag_workflow_rejects_a_commit_that_is_not_on_main(
    forge: Forge, actions: Actions
) -> None:
    side = forge.branch("side", {"VERSION": "9.9.9\n"}, "chore: off-branch version", base=forge.tip())
    _git(forge.src, "push", "-q", "origin", "side:refs/heads/side")

    run = actions.tag(suite_passes=True, inputs={"sha": side})
    assert run.jobs["resolve"].conclusion == "failure"
    assert "first-parent" in run.jobs["resolve"].log
    assert run.jobs["tag"].conclusion == "skipped"
    assert actions.tag_at("v9.9.9") is None


@pytest.mark.parametrize("target", ["docs-merge", "merged-side-version", "same-version-edit"])
def test_backfill_requires_the_commit_that_introduced_version(
    forge: Forge, actions: Actions, target: str
) -> None:
    side = forge.branch("version", {"VERSION": "0.11.1\n"}, "chore: bump")
    introduced = forge.merge("version")
    forge.branch("docs", {"docs/notes.md": "Notes"}, "docs: notes", base=introduced)
    docs = forge.merge("docs")
    forge.branch("newline", {"VERSION": "0.11.1"}, "chore: trim newline", base=docs)
    tip = forge.merge("newline")
    sha = {"docs-merge": docs, "merged-side-version": side, "same-version-edit": tip}[target]
    run = actions.tag(suite_passes=True, inputs={"sha": sha})
    assert run.jobs["resolve"].conclusion == "failure"
    assert run.jobs["tag"].conclusion == "skipped"
    assert actions.suite_refs == [] and actions.tag_at("v0.11.1") is None

    # With no explicit target, a manual dispatch resolves the version at the event.
    run = actions.tag(suite_passes=True)
    assert run.conclusion == "success", run.jobs["resolve"].log
    assert actions.suite_refs == [introduced]
    assert actions.tag_at("v0.11.1") == introduced


def test_the_tag_workflow_rejects_a_malformed_sha(forge: Forge, actions: Actions) -> None:
    run = actions.tag(suite_passes=True, inputs={"sha": "main"})
    assert run.jobs["resolve"].conclusion == "failure"
    assert "not a full 40-hex commit id" in run.jobs["resolve"].log


def test_a_refused_push_fails_the_run_and_hands_nothing_off(
    forge: Forge, actions: Actions
) -> None:
    """Branch protection: the job is red, and no tag run is started for it."""
    _land_two_surface_prs(forge)
    hook = forge.bare / "hooks" / "pre-receive"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text("#!/usr/bin/env bash\necho 'protected branch' >&2\nexit 1\n", encoding="utf-8")
    hook.chmod(0o755)
    before = forge.tip()

    run = actions.post_merge()
    assert run.jobs["write"].conclusion == "failure"
    assert "has not moved" in run.jobs["write"].log
    assert forge.tip() == before
    assert actions.dispatches() == []
