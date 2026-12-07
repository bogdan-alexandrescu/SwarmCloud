"""The worker's publish outcomes: four owner decisions of 2026-10-08 (archived issue 872).

  1. archived issue 872. A step whose job is to open a pull request and whose push FAILS
     ends FAILED, its error naming the cause and the patch's uri so the work
     can be recovered with `swarm_apply`. Measured on task_6a0c9afdbaea449eb53d:
     "push failed with exit 1", state SUCCEEDED, the workflow green. A step that
     publishes nothing by design (a review, a `collect` step) is unaffected.
     An `integrate` contributor is no longer exempt: its branch is its
     deliverable (G1, part of archived issue 1225; test_publish_deliverable_branch.py).
  2. Proposal J. No change AND `verification.md` is the `no_change` result,
     whatever `allow_empty_diff` says, with the verification as the reason.
     No change and no verification fails as before.
  3. Proposal A. Every claude-code (and codex) prompt with a repository ends
     with one fixed paragraph: the worker publishes; commit, and write the
     title and body files. For claude-code it ends the system prompt
     (`--append-system-prompt-file`, standing paragraphs, 2026-11-23); codex keeps
     it at the end of its prompt. 31 answers on 2026-10-08 said no pull request
     existed because the agent lacked GitHub credentials.
  4. Proposal B. An issue step is asked for `pr-title.txt` too, given ONE
     follow-up turn for it, and only then titled from its issue -- prefixed
     `[title missing] `. 17 of 32 pull requests were silently titled with the
     issue's title.

MUTATIONS: drop the `_publish_failed` call from `_record_finalised` -- the
push-failed test sees SUCCEEDED. Drop the `publish_failed` field from
`_publish_git`'s GitError handler -- the end-to-end push test fails. Drop the
`_verified_no_change` branch -- the verification tests see FAILED. Drop the
paragraph -- the prompt tests fail. Put `_title_owed` back in
`_declared_outputs` -- the issue-step request test fails. Drop the prefix --
the fallback test fails. Drop the title-only break in the repair loop -- the
one-turn test sees three runs.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from agent_worker import lifecycle
from agent_worker.errors import ExitCode
from agent_worker.gitops import GitError
from agent_worker.lifecycle import PATCH_NAME, PR_TITLE_FILE
from agent_worker.runners import claude_code, cliagent
from swarm_common.states import EventType, TaskState

from worker_seeds import seed_attempt
from test_claude_repair_turns import DONE, SESSION, _ctx, _git, _install, _runs
from test_cli_prompt_names_time_limit import is_limit_line
from test_strategy_end_to_end import (  # noqa: F401 -- fixtures
    _the_fence_holds,
    agent_edits_without_committing,
    forge,
    local_urls,
    origin,
    run_attempt,
)

#: Spelled out rather than read from `lifecycle`, so each test fails on its
#: own without the change instead of the module failing to collect.
PUBLISH_FAILED_FIELD = "publish_failed"
VERIFICATION_FILE = "verification.md"
NO_CHANGE_REASON_KEY = "no_change_reason"

#: What `_harvest_git` reports for a clone the agent left exactly as it found it.
EMPTY_DIFF = {
    "base": "a" * 40, "head": "a" * 40, "patch": None, "patch_bytes": 0,
    "patch_omitted": False, "commit_count": 0, "dirty_count": 0,
    "published": False, "publish_reason": "the agent changed nothing in the repository",
}

PUSH_ERROR = (
    "push failed with exit 1: error: failed to push some refs to "
    "'https://github.com/example/repo'"
)


def _seed(db: Any, *, dispatch: dict[str, Any], expected: list[str] | None = None,
          artifact_name: str = "notes.md", artifact_text: str = "notes\n") -> None:
    seed_attempt(
        db,
        task_input={
            "prompt": "do the work", "steps": 1, "sleep_seconds": 0.01,
            "artifact_name": artifact_name, "artifact_text": artifact_text,
        },
    )
    metadata: dict[str, Any] = {"dispatch": dict(dispatch)}
    if expected is not None:
        metadata["expected_outputs"] = expected
    db.doc("tasks/task_1")["metadata"] = metadata


def _harvest(worker: Any, git: dict[str, Any], *, write_patch: bool = False) -> None:
    """Stand in for the harvest and its publish; the real one is end to end below."""

    def harvest(**_kwargs: Any) -> dict[str, Any]:
        if write_patch:
            (worker.ws.artifacts / PATCH_NAME).write_text("diff --git a/x b/x\n")
        return dict(git)

    worker._harvest_git = harvest  # type: ignore[method-assign]


def _retried(db: Any) -> list[dict[str, Any]]:
    return [e for e in db.events("task_1") if e["type"] == EventType.RETRYING.value]


# ---------------------------------------------------------------------------
# 1. archived issue 872: a pull-request step whose push failed is not SUCCEEDED
# ---------------------------------------------------------------------------

PUSH_FAILED = {
    "base": "a" * 40, "head": "b" * 40, "commit_count": 0, "dirty_count": 18,
    "patch": PATCH_NAME, "patch_bytes": 20, "patch_omitted": False,
    "published": False, "auto_committed": True, "publish_reason": PUSH_ERROR,
    PUBLISH_FAILED_FIELD: True,
}


def test_a_direct_pr_step_whose_push_failed_ends_failed_naming_the_patch(db, worker_factory):
    _seed(db, dispatch={"strategy": "direct-pr"})
    worker, _, _ = worker_factory()
    _harvest(worker, PUSH_FAILED, write_patch=True)

    assert worker.run() == ExitCode.FAILED

    task = db.doc("tasks/task_1")
    assert task["state"] == TaskState.FAILED.value, task.get("last_error")
    error = task["last_error"]
    assert error.startswith("publish_failed: "), error
    assert PUSH_ERROR in error
    (patch,) = [a for a in task["result_summary"]["artifacts"] if a["name"] == PATCH_NAME]
    assert patch["uri"] in error, error
    assert "swarm_apply" in error
    assert task["end_cause"] == "outputs_missing"
    # Not retried: the same branch meets the same refusal.
    assert _retried(db) == []


def test_without_an_uploaded_patch_the_error_says_where_the_work_is(db, worker_factory):
    _seed(db, dispatch={"strategy": "integrate", "role": "integrator", "integrates": []})
    worker, _, _ = worker_factory()
    _harvest(worker, {**PUSH_FAILED, "patch": None, "patch_omitted": True,
                      "patch_note": "the diff was over the cap"})

    assert worker.run() == ExitCode.FAILED
    error = db.doc("tasks/task_1")["last_error"]
    assert f"No {PATCH_NAME} was uploaded" in error, error
    assert "final checkpoint" in error


@pytest.mark.parametrize(
    "dispatch",
    [
        # Not an `integrate` contributor since G1 (archived issue 1225): its branch is its
        # deliverable, and test_publish_deliverable_branch.py fails it.
        {"strategy": "collect"},
    ],
    ids=["collect-review"],
)
def test_a_step_that_delivers_no_branch_is_unaffected_by_a_failed_push(
    db, worker_factory, dispatch
):
    _seed(db, dispatch=dispatch)
    worker, _, _ = worker_factory()
    _harvest(worker, PUSH_FAILED, write_patch=True)

    assert worker.run() == ExitCode.OK
    assert db.doc("tasks/task_1")["state"] == TaskState.SUCCEEDED.value


pytest_git = pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")


@pytest_git
def test_a_push_git_refuses_is_recorded_as_publish_failed(
    worker_factory, monkeypatch, origin, local_urls, forge
):
    """The field the finish reads is set by the real `_publish_git`."""

    def refuse(**_kwargs: Any) -> str:
        raise GitError(PUSH_ERROR)

    monkeypatch.setattr(lifecycle, "push_branch", refuse)
    _, _, out = run_attempt(
        worker_factory, monkeypatch, origin,
        task_id="t-push-refused",
        dispatch={"strategy": "direct-pr"},
        edit=agent_edits_without_committing,
    )
    assert out["published"] is False
    assert out[PUBLISH_FAILED_FIELD] is True
    assert PUSH_ERROR in out["publish_reason"]
    assert forge.pulls == []


# ---------------------------------------------------------------------------
# 2. Proposal J: no change plus verification.md is a result
# ---------------------------------------------------------------------------

VERIFIED = "Already on main: commit abc1234 adds the guard; tests/unit/test_x.py covers it.\n"


def test_a_direct_pr_step_that_verified_there_is_nothing_to_change_succeeds(db, worker_factory):
    _seed(db, dispatch={"strategy": "direct-pr"},
          artifact_name=VERIFICATION_FILE, artifact_text=VERIFIED)
    worker, _, _ = worker_factory()
    _harvest(worker, EMPTY_DIFF)

    assert worker.run() == ExitCode.OK

    task = db.doc("tasks/task_1")
    assert task["state"] == TaskState.SUCCEEDED.value, task.get("last_error")
    summary = task["result_summary"]
    assert summary["no_change"] is True
    assert summary[NO_CHANGE_REASON_KEY] == VERIFIED.strip()
    assert VERIFICATION_FILE in [a["name"] for a in summary["artifacts"]]


def test_a_step_without_the_flag_that_wrote_a_verification_does_not_fail_empty_diff(
    db, worker_factory
):
    _seed(db, dispatch={"strategy": "collect", "carrier": "checkpoints"},
          expected=[PATCH_NAME, VERIFICATION_FILE],
          artifact_name=VERIFICATION_FILE, artifact_text=VERIFIED)
    worker, _, _ = worker_factory()
    _harvest(worker, EMPTY_DIFF)

    assert worker.run() == ExitCode.OK
    task = db.doc("tasks/task_1")
    assert task["state"] == TaskState.SUCCEEDED.value, task.get("last_error")
    assert task["result_summary"]["no_change"] is True
    assert "expected_outputs_missing" not in task["result_summary"]


def test_no_change_without_a_verification_still_fails(db, worker_factory):
    _seed(db, dispatch={"strategy": "direct-pr"})
    worker, _, _ = worker_factory()
    _harvest(worker, EMPTY_DIFF)

    assert worker.run() == ExitCode.FAILED
    task = db.doc("tasks/task_1")
    assert task["last_error"].startswith("published_nothing: "), task["last_error"]
    assert "no_change" not in task["result_summary"]


def test_a_blank_verification_is_no_verification(db, worker_factory):
    _seed(db, dispatch={"strategy": "direct-pr"},
          artifact_name=VERIFICATION_FILE, artifact_text="  \n")
    worker, _, _ = worker_factory()
    _harvest(worker, EMPTY_DIFF)

    assert worker.run() == ExitCode.FAILED


def test_a_verification_beside_a_change_is_not_no_change(db, worker_factory):
    _seed(db, dispatch={"strategy": "collect"},
          artifact_name=VERIFICATION_FILE, artifact_text=VERIFIED)
    worker, _, _ = worker_factory()
    _harvest(worker, {**EMPTY_DIFF, "head": "b" * 40, "commit_count": 1,
                      "patch": PATCH_NAME, "patch_bytes": 20}, write_patch=True)

    assert worker.run() == ExitCode.OK
    assert "no_change" not in db.doc("tasks/task_1")["result_summary"]


# ---------------------------------------------------------------------------
# 3. Proposal A: the platform paragraph
# ---------------------------------------------------------------------------


def test_a_prompt_with_a_repository_ends_with_the_publish_paragraph(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path, {"prompt": "fix it"}, repo=True)
    _install(tmp_path, monkeypatch, ctx, [{"answer": DONE}])
    claude_code.body(ctx)
    run = _runs(ctx)[0]
    prompt, system = run["prompt"], run["system"]
    # claude-code: the paragraph ends the system prompt (standing paragraphs,
    # 2026-11-23), once, and the user prompt no longer restates it; the user
    # prompt ends with the step's time-limit line.
    assert system.rstrip().endswith(cliagent.PUBLISH_PARAGRAPH), system[-600:]
    assert (system + prompt).count(cliagent.PUBLISH_PARAGRAPH) == 1
    assert cliagent.PUBLISH_PARAGRAPH not in prompt
    assert is_limit_line(prompt.rstrip().rpartition("\n\n")[2]), prompt[-600:]
    for phrase in ("You do not push or open a pull request",
                   "$SWARM_ARTIFACTS_DIR/pr-title.txt", "$SWARM_ARTIFACTS_DIR/pr-body.md",
                   "Commit your work."):
        assert phrase in cliagent.PUBLISH_PARAGRAPH


def test_a_prompt_with_a_repository_says_how_to_end_with_no_change(tmp_path, monkeypatch):
    """archived issue 2140: build-170 found its issue already built, wrote pr-body.md and no
    verification.md, and failed `published_nothing`, cancelling its dependant.
    The worker reads "no change plus verification.md" as SUCCEEDED no_change
    (Proposal J); the prompt has to say so, under the name the worker reads."""
    ctx = _ctx(tmp_path, {"prompt": "fix it"}, repo=True)
    _install(tmp_path, monkeypatch, ctx, [{"answer": DONE}])
    claude_code.body(ctx)
    # The paragraph rides claude-code's system prompt (2026-11-23).
    system = _runs(ctx)[0]["system"]
    named = f"$SWARM_ARTIFACTS_DIR/{lifecycle.VERIFICATION_FILE}"
    assert named == "$SWARM_ARTIFACTS_DIR/verification.md"
    assert named in system, system[-800:]
    assert named in cliagent.PUBLISH_PARAGRAPH
    assert "commit nothing" in cliagent.PUBLISH_PARAGRAPH
    assert "no change" in cliagent.PUBLISH_PARAGRAPH


def test_a_prompt_with_a_repository_says_to_stay_on_the_cloned_line(tmp_path, monkeypatch):
    # archived issue 2277: an agent that ran `git checkout -B fix-516 FETCH_HEAD` and committed
    # there lost every commit to the moved-head harvest, which discards a HEAD
    # that does not descend from the step's start. The prompt must say so.
    ctx = _ctx(tmp_path, {"prompt": "fix it"}, repo=True)
    _install(tmp_path, monkeypatch, ctx, [{"answer": DONE}])
    claude_code.body(ctx)
    # The paragraph rides claude-code's system prompt (2026-11-23).
    prompt = _runs(ctx)[0]["system"].lower()
    for phrase in ("keep your commits on the branch you were cloned onto",
                   "merge it in", "git merge fetch_head",
                   "never git checkout -b", "git switch", "git reset",
                   "do not descend from the commit you started on", "discarded"):
        assert phrase in prompt, phrase
    markers = (*cliagent._RATE_LIMIT_MARKERS, *cliagent._CREDENTIAL_MARKERS)
    assert [m for m in markers if m in prompt] == []


def test_the_publish_paragraph_is_one_paragraph_with_no_line_an_agent_reads_as_a_write():
    # Both sentences (archived issue 2140, archived issue 2277) join the one paragraph: it stays one line,
    # and no line of the prompt starts "Write" (test_standalone_outputs).
    paragraph = cliagent.PUBLISH_PARAGRAPH
    assert "\n" not in paragraph
    assert not paragraph.lower().startswith("write")
    lowered = paragraph.lower()
    markers = (*cliagent._RATE_LIMIT_MARKERS, *cliagent._CREDENTIAL_MARKERS)
    assert [m for m in markers if m in lowered] == []


def test_a_prompt_without_a_repository_has_no_publish_paragraph(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path, {"prompt": "summarise the notes"}, repo=False)
    _install(tmp_path, monkeypatch, ctx, [{"answer": DONE}])
    claude_code.body(ctx)
    run = _runs(ctx)[0]
    assert cliagent.PUBLISH_PARAGRAPH not in run["prompt"] + run["system"]


def test_the_publish_paragraph_carries_no_marker_a_cli_echo_would_trip():
    text = cliagent.PUBLISH_PARAGRAPH.lower()
    markers = (*cliagent._RATE_LIMIT_MARKERS, *cliagent._CREDENTIAL_MARKERS)
    assert [m for m in markers if m in text] == []


# ---------------------------------------------------------------------------
# 4. Proposal B: an issue step is asked for its title, then marked
# ---------------------------------------------------------------------------

REPO = "https://github.com/example/repo"
ISSUE_TASK = {
    "task_id": "task_1",
    "repository_url": REPO,
    "input": {"prompt": "fix it", "issue": 5},
    "metadata": {"dispatch": {"strategy": "direct-pr"}},
}


def test_an_issue_step_is_asked_for_its_title(worker_factory):
    worker, _, _ = worker_factory(repository_url=REPO)
    worker._task = dict(ISSUE_TASK)
    assert PR_TITLE_FILE in worker._declared_outputs(worker._task)


def test_an_issue_steps_missing_title_is_excused_and_the_fallback_is_marked(worker_factory):
    worker, _, _ = worker_factory(repository_url=REPO)
    worker._task = dict(ISSUE_TASK)
    worker._issue_title = "The widget accepts a negative size"
    worker._declared_outputs(worker._task)

    assert worker._report_missing_outputs({"artifacts": []}, fails_the_attempt=True) == []
    assert worker._generated_pull_request_title() == (
        "[title missing] The widget accepts a negative size (part of #5)"
    )
    # Both the marked fallback and an older unmarked one are the worker's own.
    assert worker._is_default_title("[title missing] The widget accepts a negative size (part of #5)")
    assert worker._is_default_title("The widget accepts a negative size (part of #5)")


def test_a_step_without_an_issue_still_fails_for_a_missing_title(worker_factory):
    worker, _, _ = worker_factory(repository_url=REPO)
    task = {**ISSUE_TASK, "input": {"prompt": "fix it"}}
    worker._task = task
    worker._declared_outputs(task)
    assert worker._generated_pull_request_title() is None
    assert worker._report_missing_outputs({"artifacts": []}, fails_the_attempt=True) == [
        PR_TITLE_FILE
    ]


def test_a_title_a_dependant_declared_is_never_excused(worker_factory):
    worker, _, _ = worker_factory(repository_url=REPO)
    task = {**ISSUE_TASK, "metadata": {**ISSUE_TASK["metadata"],
                                       "expected_outputs": [PR_TITLE_FILE]}}
    worker._task = task
    worker._declared_outputs(task)
    assert worker._report_missing_outputs({"artifacts": []}, fails_the_attempt=True) == [
        PR_TITLE_FILE
    ]


def test_a_missing_title_gets_exactly_one_follow_up_turn(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path, {"prompt": "fix it", "expected_outputs": [PR_TITLE_FILE]}, repo=True)
    _install(tmp_path, monkeypatch, ctx, [{"answer": DONE}])
    monkeypatch.delenv(cliagent.STEP_PUBLISHES_ENV, raising=False)
    out = claude_code.body(ctx)
    runs = _runs(ctx)
    assert [run["resume"] for run in runs] == [None, SESSION], runs
    assert str(Path(ctx.artifacts_dir).resolve() / PR_TITLE_FILE) in runs[1]["prompt"]
    # It committed nothing either (archived issue 3265): the same one turn asks for both.
    assert str(Path(ctx.artifacts_dir).resolve() / VERIFICATION_FILE) in runs[1]["prompt"]
    assert out["repair_turns"] == 1
    assert out["repair_unresolved"]["missing_outputs"] == [PR_TITLE_FILE]


# ---------------------------------------------------------------------------
# 5. archived issue 3265: a publishing step that committed nothing is told how to end
# ---------------------------------------------------------------------------
#
# wf_3bfea5e9's render step was asked for frames only: it wrote 8 frames,
# pr-title.txt and handoff.md ("no commits (none asked)"), no verification.md,
# took repair_turns 0 and failed `published_nothing`. The worker reads "no
# change plus a non-blank verification.md" as SUCCEEDED no_change
# (`_verified_no_change`); the runner now gives such a step ONE repair turn
# saying so, while the session can still write it.

TITLE_ONLY = {"answer": DONE, "write": {"$ARTIFACTS/" + PR_TITLE_FILE: "Render the frames\n"}}


def _no_change_ctx(tmp_path, monkeypatch, runs, *, publishes=None, repo=True):
    ctx = _ctx(tmp_path, {"prompt": "render the frames",
                          "expected_outputs": [PR_TITLE_FILE]}, repo=repo)
    _install(tmp_path, monkeypatch, ctx, runs)
    if publishes is None:
        monkeypatch.delenv(cliagent.STEP_PUBLISHES_ENV, raising=False)
    else:
        monkeypatch.setenv(cliagent.STEP_PUBLISHES_ENV, publishes)
    return ctx


def test_a_publishing_step_that_committed_nothing_without_a_verification_gets_one_repair_turn(
    tmp_path, monkeypatch,
):
    ctx = _no_change_ctx(tmp_path, monkeypatch, [TITLE_ONLY])
    out = claude_code.body(ctx)
    runs = _runs(ctx)
    assert [run["resume"] for run in runs] == [None, SESSION], runs
    assert out["repair_turns"] == 1
    prompt = runs[1]["prompt"]
    assert str(Path(ctx.artifacts_dir).resolve() / VERIFICATION_FILE) in prompt, prompt
    assert "opens a pull request" in prompt
    assert "committed nothing" in prompt
    assert "asks for no change to the repository" in prompt
    lowered = prompt.lower()
    markers = (*cliagent._RATE_LIMIT_MARKERS, *cliagent._CREDENTIAL_MARKERS)
    assert [m for m in markers if m in lowered] == []
    assert out["repairs"][0]["no_change_asked"] is True


@pytest.mark.parametrize("publishes, turns", [("1", 1), ("0", 0)])
def test_a_step_that_publishes_nothing_gets_no_no_change_turn(
    tmp_path, monkeypatch, publishes, turns,
):
    ctx = _no_change_ctx(tmp_path, monkeypatch, [TITLE_ONLY], publishes=publishes)
    out = claude_code.body(ctx)
    assert len(_runs(ctx)) == 1 + turns
    assert out["repair_turns"] == turns
    if turns == 0:
        assert out["repair_unresolved"] is None


def test_a_step_without_a_checkout_gets_no_no_change_turn(tmp_path, monkeypatch):
    ctx = _no_change_ctx(tmp_path, monkeypatch, [TITLE_ONLY], repo=False)
    out = claude_code.body(ctx)
    assert len(_runs(ctx)) == 1
    assert out["repair_turns"] == 0


@pytest.mark.parametrize("write, commit, turns", [
    # A verification the worker reads: nothing to ask.
    ({"$ARTIFACTS/" + VERIFICATION_FILE: "Rendered 8 frames; nothing to commit.\n"}, None, 0),
    # A blank one is no verification (`_verified_no_change`'s rule).
    ({"$ARTIFACTS/" + VERIFICATION_FILE: "  \n\n"}, None, 1),
    # A commit moved HEAD: the step published something.
    ({"src/frames.py": "FRAMES = 8\n"}, "render the frames", 0),
    # An uncommitted change: the worker's harvest commits it.
    ({"src/frames.py": "FRAMES = 8\n"}, None, 0),
])
def test_a_written_verification_or_a_commit_needs_no_no_change_turn(
    tmp_path, monkeypatch, write, commit, turns,
):
    step = {**TITLE_ONLY, "write": {**TITLE_ONLY["write"], **write}}
    if commit:
        step["commit"] = commit
    ctx = _no_change_ctx(tmp_path, monkeypatch, [step])
    out = claude_code.body(ctx)
    assert len(_runs(ctx)) == 1 + turns
    assert out["repair_turns"] == turns


def test_the_no_change_turn_is_asked_once_and_beside_a_missing_title_in_one_turn(
    tmp_path, monkeypatch,
):
    # Nothing written on either turn: the title and the no-change ask share
    # the one turn, neither is asked again, and the worker's check decides.
    ctx = _no_change_ctx(tmp_path, monkeypatch, [{"answer": DONE}])
    out = claude_code.body(ctx)
    runs = _runs(ctx)
    assert [run["resume"] for run in runs] == [None, SESSION], runs
    assert out["repair_turns"] == 1
    directory = Path(ctx.artifacts_dir).resolve()
    assert str(directory / PR_TITLE_FILE) in runs[1]["prompt"]
    assert str(directory / VERIFICATION_FILE) in runs[1]["prompt"]
    assert out["repair_unresolved"]["missing_outputs"] == [PR_TITLE_FILE]
    assert out["repair_unresolved"]["no_change"] is True
    assert out["repairs"][0]["no_change_asked"] is True
    assert out["repairs"][0]["no_change_fixed"] is False

    # The same fake that commits nothing on its first turn and writes the
    # verification on its repair turn ends resolved.
    fixed = tmp_path / "fixed"
    fixed.mkdir()
    ctx = _no_change_ctx(fixed, monkeypatch, [
        TITLE_ONLY,
        {"answer": DONE, "write": {"$ARTIFACTS/" + VERIFICATION_FILE: "Frames only.\n"}},
    ])
    out = claude_code.body(ctx)
    assert out["repair_turns"] == 1
    assert out["repairs"][0]["no_change_fixed"] is True
    assert out["repair_unresolved"] is None


# Issue #17 (triage 6): an agent that only fast-forwarded its clone along the
# default branch -- clone base a1ca1443 pulled onto main's 75a09a1b, no commit
# of its own, a clean tree -- took repair_turns 0 and failed
# `published_nothing`: the harvest excludes main's commits
# (`lifecycle._workflow_negatives`), but `committed_nothing` read any moved
# HEAD as published work.


def _give_an_origin_ahead(checkout: Path, tmp_path: Path) -> str:
    """Give `checkout` an origin whose main is one commit ahead of its HEAD;
    fetched, so refs/remotes/origin/main names it while HEAD stays. Returns
    that commit."""
    upstream = tmp_path / "upstream"
    subprocess.run(["git", "clone", "-q", str(checkout), str(upstream)], check=True)
    _git(upstream, "config", "user.email", "upstream@example.invalid")
    _git(upstream, "config", "user.name", "upstream")
    (upstream / "src" / "newer.py").write_text("NEWER = 1\n")
    _git(upstream, "add", "-A")
    _git(upstream, "commit", "-q", "-m", "newer main")
    _git(checkout, "remote", "add", "origin", str(upstream))
    _git(checkout, "fetch", "-q", "origin")
    return _git(checkout, "rev-parse", "refs/remotes/origin/main").strip()


FAST_FORWARD = ["merge", "--ff-only", "-q", "origin/main"]


def _fast_forward_ctx(tmp_path, monkeypatch, step):
    monkeypatch.delenv("SWARM_PREPUBLISH_BASE", raising=False)
    ctx = _no_change_ctx(tmp_path, monkeypatch, [step])
    _give_an_origin_ahead(ctx.repo_dir, tmp_path)
    return ctx


def test_a_step_that_only_fast_forwarded_along_origin_main_gets_the_no_change_turn(
    tmp_path, monkeypatch,
):
    ctx = _fast_forward_ctx(tmp_path, monkeypatch, {**TITLE_ONLY, "git": [FAST_FORWARD]})
    start = _git(ctx.repo_dir, "rev-parse", "HEAD").strip()
    out = claude_code.body(ctx)
    # The fake did move HEAD, onto origin's main and nothing of its own.
    assert _git(ctx.repo_dir, "rev-parse", "HEAD").strip() != start
    assert out["repair_turns"] == 1
    assert out["repairs"][0]["no_change_asked"] is True


def test_a_fast_forward_plus_an_own_commit_gets_no_no_change_turn(tmp_path, monkeypatch):
    step = {**TITLE_ONLY, "write": {**TITLE_ONLY["write"], "src/frames.py": "FRAMES = 8\n"},
            "git": [FAST_FORWARD], "commit": "render the frames"}
    ctx = _fast_forward_ctx(tmp_path, monkeypatch, step)
    out = claude_code.body(ctx)
    assert len(_runs(ctx)) == 1
    assert out["repair_turns"] == 0


def test_a_head_moved_onto_a_commit_origin_lacks_gets_no_no_change_turn(tmp_path, monkeypatch):
    step = {**TITLE_ONLY, "write": {**TITLE_ONLY["write"], "src/frames.py": "FRAMES = 8\n"},
            "git": [["checkout", "-q", "-b", "x"]], "commit": "render the frames"}
    ctx = _fast_forward_ctx(tmp_path, monkeypatch, step)
    out = claude_code.body(ctx)
    assert len(_runs(ctx)) == 1
    assert out["repair_turns"] == 0


def _git_env(tmp_path: Path) -> dict[str, str]:
    """A small env for direct calls: an assertion that fails prints it."""
    return {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(tmp_path)}


def _repo_with_origin_ahead(tmp_path, monkeypatch):
    monkeypatch.delenv("SWARM_PREPUBLISH_BASE", raising=False)
    ctx = _ctx(tmp_path, {"prompt": "p"}, repo=True)
    repo = ctx.repo_dir
    start = _git(repo, "rev-parse", "HEAD").strip()
    newer = _give_an_origin_ahead(repo, tmp_path)
    return repo, start, newer


def test_committed_nothing_reads_the_checkout_as_the_harvest_does(tmp_path, monkeypatch):
    repo, start, newer = _repo_with_origin_ahead(tmp_path, monkeypatch)
    env = _git_env(tmp_path)
    # HEAD where it started, the tree clean.
    assert cliagent.committed_nothing(repo, env, start) is True
    # No start is never nothing.
    assert cliagent.committed_nothing(repo, env, None) is False
    # A dirty tree: the harvest commits it.
    (repo / "src" / "dirty.py").write_text("X = 1\n")
    assert cliagent.committed_nothing(repo, env, start) is False
    (repo / "src" / "dirty.py").unlink()
    # Fast-forwarded onto origin's main, clean: nothing of its own.
    _git(repo, "merge", "--ff-only", "-q", "origin/main")
    assert _git(repo, "rev-parse", "HEAD").strip() == newer
    assert cliagent.committed_nothing(repo, env, start) is True
    # The same fast-forward with an uncommitted change.
    (repo / "src" / "app.py").write_text("def main():\n    return 2\n")
    assert cliagent.committed_nothing(repo, env, start) is False
    _git(repo, "checkout", "-q", "--", "src/app.py")
    # A commit origin lacks on top of the fast-forward.
    (repo / "src" / "own.py").write_text("OWN = 1\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "own")
    assert cliagent.committed_nothing(repo, env, start) is False
    # HEAD on a line that does not descend from the start.
    _git(repo, "checkout", "-q", "--orphan", "elsewhere")
    _git(repo, "commit", "-q", "-m", "elsewhere")
    assert cliagent.committed_nothing(repo, env, start) is False
    # A start git cannot resolve is a git error, not nothing.
    assert cliagent.committed_nothing(repo, env, "f" * 40) is False


def test_committed_nothing_without_an_origin_ref_is_false_once_head_moved(tmp_path, monkeypatch):
    monkeypatch.delenv("SWARM_PREPUBLISH_BASE", raising=False)
    ctx = _ctx(tmp_path, {"prompt": "p"}, repo=True)
    repo = ctx.repo_dir
    start = _git(repo, "rev-parse", "HEAD").strip()
    _git(repo, "commit", "-q", "--allow-empty", "-m", "own")
    assert cliagent.committed_nothing(repo, _git_env(tmp_path), start) is False


def test_committed_nothing_reads_the_named_prepublish_base_first(tmp_path, monkeypatch):
    repo, start, newer = _repo_with_origin_ahead(tmp_path, monkeypatch)
    # origin/release holds the newer commit; origin/main is held back.
    _git(repo, "update-ref", "refs/remotes/origin/release", newer)
    _git(repo, "update-ref", "refs/remotes/origin/main", start)
    _git(repo, "merge", "--ff-only", "-q", newer)
    env = _git_env(tmp_path)
    assert cliagent.committed_nothing(repo, env, start) is False
    env["SWARM_PREPUBLISH_BASE"] = "release"
    assert cliagent.committed_nothing(repo, env, start) is True


def test_the_publish_paragraph_offers_verification_when_the_brief_asks_for_no_change():
    # archived issue 3265: the archived issue 2140 sentence ("If the work is already done") did not cover
    # a brief that asks for no repository change, and wf_3bfea5e9 failed.
    paragraph = cliagent.PUBLISH_PARAGRAPH
    assert ("If the work is already done, or your brief asks for no change to the "
            "repository") in paragraph
    for phrase in ("commit nothing", "$SWARM_ARTIFACTS_DIR/verification.md", "no change"):
        assert phrase in paragraph
