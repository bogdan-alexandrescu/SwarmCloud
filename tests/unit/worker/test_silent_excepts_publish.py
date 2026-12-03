"""The worker's merge, control and checkpoint handlers that used to swallow silently (issue 54).

Issue 54 reviews every broad handler that neither logs, re-raises nor uses
what it caught. The ones here are the worker's publish-side sites whose
review changed behaviour:

  * FIX. After a CI-fix round's task ended, the merge step read the round's
    document twice more -- once for a workflow refusal, once for "found
    nothing to change" -- and each read swallowed a failure into "no". A
    transient read failure there refused the step `checks_failed` for good,
    where the round's own outcome would have parked it (a re-run due, or an
    operator's workflow patch). Issue 52 fixed the same misreading in
    `_round_running`; the round is now read once, and an unreadable read
    waits, as that one does.
  * LOG. The cancel's end cause and a checkpoint pointer's manifest stay
    swallowed -- the cancel and the restore must finish -- but the failure is
    now on the attempt's log, by exception type only.

No credentials, no network.
"""

from __future__ import annotations

import json
from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import pytest

from agent_worker import merge
from agent_worker.checkpoint import MANIFEST_NAME, CheckpointManager
from agent_worker.control import ControlPlane
from swarm_common.models import EndCause

from merge_world import OPENER, PINNED, TASK, TENANT, MergeWorld

FIX_TASK = "task_fix1"


def _ended_round(world: MergeWorld, result_summary: dict[str, Any]) -> None:
    """Round 1 ended at PINNED, red, with `result_summary` on its task."""
    world.runs[0].update(conclusion="failure")
    world.runs[0]["id"] = 7
    world.docs[TASK]["metadata"] = {
        "merge_fix_rounds": 2,
        merge.MERGE_FIX_METADATA_KEY: {
            "rounds": [{"round": 1, "head": PINNED, "task_id": FIX_TASK}],
        },
    }
    world.docs[FIX_TASK] = {
        "tenant_id": TENANT, "workflow_id": "wf_fix", "state": "SUCCEEDED",
        "metadata": {"dispatch": {"strategy": "direct-pr", "continues": OPENER}},
        "result_summary": result_summary,
    }


NO_CHANGE = {"no_change": True, "git": {}}
WORKFLOW_REFUSED = {"git": {
    "workflow_refused": {"code": merge.WORKFLOW_SCOPE_MISSING},
    "workflow_patch": {"uri": "gs://bucket/tenants/t/patch"},
    "workflow_paths": [".github/workflows/ci.yml"],
}}


@pytest.mark.parametrize(("summary", "settled"), [
    pytest.param(NO_CHANGE, merge.CI_RERUN_DUE, id="no-change-round"),
    pytest.param(WORKFLOW_REFUSED, merge.WORKFLOW_PATCH_PENDING, id="workflow-refused-round"),
])
def test_an_ended_round_whose_re_read_fails_waits_and_never_refuses(
        tmp_path, monkeypatch, summary, settled):
    world = MergeWorld(tmp_path)
    _ended_round(world, summary)

    # Readable, the round's outcome parks the step.
    outcome = merge.run_merge(world.context())
    assert outcome.summary["wait"]["code"] == settled, outcome.summary

    # The round's task is read fine while the step decides it has ended, and
    # every read after that fails: a 5xx, a network blip.
    world = MergeWorld(tmp_path)
    _ended_round(world, summary)
    ended = {"read": False}
    running = merge._round_running

    def round_running(ctx, task_id):
        answer = running(ctx, task_id)
        ended["read"] = True
        return answer

    monkeypatch.setattr(merge, "_round_running", round_running)
    ctx = world.context()
    fetch = ctx.fetch_upstream

    def flaky(task_id: str) -> dict[str, Any]:
        if task_id == FIX_TASK and ended["read"]:
            raise ConnectionError("upstream read timed out")
        return fetch(task_id)

    outcome = merge.run_merge(replace(ctx, fetch_upstream=flaky))

    assert "refusal" not in outcome.summary, outcome.summary
    wait = outcome.summary["wait"]
    assert wait["code"] == merge.CI_FIX_RUNNING, wait
    assert "could not be read: ConnectionError" in wait["message"]
    assert "ConnectionError" in world.log.text


class _Log:
    def __init__(self) -> None:
        self.lines: list[tuple[str, str, dict[str, Any]]] = []

    def warning(self, message: str, **fields: Any) -> None:
        self.lines.append(("warning", message, fields))

    def error(self, message: str, **fields: Any) -> None:
        self.lines.append(("error", message, fields))


def test_an_unreadable_cancel_cause_is_logged_and_the_cancel_still_finishes():
    log = _Log()

    def fetch_task() -> dict[str, Any]:
        raise TimeoutError("deadline exceeded reading the task")

    plane = SimpleNamespace(fetch_task=fetch_task, _log=log)

    assert ControlPlane.cancel_cause(plane) is EndCause.CANCEL_REQUESTED
    assert [(level, fields) for level, _, fields in log.lines] == [
        ("warning", {"error_type": "TimeoutError"})
    ]
    assert "deadline exceeded" not in json.dumps([m for _, m, _ in log.lines])


def test_a_readable_cancel_cause_logs_nothing():
    log = _Log()
    plane = SimpleNamespace(fetch_task=lambda: {"metadata": {}}, _log=log)

    assert ControlPlane.cancel_cause(plane) is EndCause.CANCEL_REQUESTED
    assert log.lines == []


def test_an_unreadable_checkpoint_manifest_resolves_to_nothing_and_is_logged(store):
    log = _Log()
    manager = CheckpointManager(store=store, tenant_id=TENANT, task_id="task_1",
                                attempt_id="att_1", generation=1, logger=log)
    prefix = f"{manager.own_prefix}ckpt_broken"
    store.upload_bytes(f"{prefix}/{MANIFEST_NAME}", b"not json")

    assert manager.find_by_uri(f"gs://{store.bucket}/{prefix}") is None
    assert [(level, fields.get("error")) for level, _, fields in log.lines] == [
        ("warning", "JSONDecodeError")
    ]


def test_an_unreadable_branch_task_is_named_in_the_head_moved_refusal(tmp_path):
    """The branch task that records this pull request's fix heads (`PR_FIX_HEADS_FIELD`)
    cannot be read: the head is still `head_moved`, and the summary now says
    the read failed, as it does for an unreadable round task (archived issue 2373)."""
    world = MergeWorld(tmp_path)
    root = "task_root0000000000000000"
    world.docs[OPENER]["metadata"]["dispatch"]["continues"] = root
    world.pr["head"]["ref"] = f"swarm/{root}"
    world.pr["head"]["sha"] = "3" * 40
    world.serve_checks("3" * 40)
    ctx = world.context()
    fetch = ctx.fetch_upstream

    def fetch_failing_root(task_id: str) -> dict[str, Any]:
        if task_id == root:
            raise ConnectionError(f"upstream task {task_id} read timed out")
        return fetch(task_id)

    outcome = merge.run_merge(replace(ctx, fetch_upstream=fetch_failing_root))

    assert outcome.summary["refusal"]["code"] == "head_moved", outcome.summary
    assert outcome.summary[merge.FIX_RECORDS_UNREAD_KEY] == [
        f"branch task {root} (upstream task {root} read timed out)"]
