"""Child tasks, the worker's half (docs/design/child-tasks.md §3.1-§3.3).

A real worker runs a small "agent" script in place of the catalogue's runner
(the same substitution test_cpu_sampler.py makes), and talks to a fake of
swarm-api's worker-only routes that VERIFIES every attempt proof with
swarm-api's own code (`swarm_api.childkey`), so a worker that signed the wrong
bytes fails here as it would against the real route.
"""

from __future__ import annotations

import json
import sys
from typing import Any

import pytest

from agent_worker import children as children_mod
from agent_worker import control as control_mod
from agent_worker import lifecycle
from agent_worker.errors import ExitCode
from agent_worker.hardening import FAILED, MemoryProtection
from swarm_api import childkey as api_childkey
from swarm_api import children as api_children
from swarm_api import validation as api_validation
from swarm_common.states import EventType, ParkReason, TaskState

from worker_seeds import TENANT, seed_attempt

NONCE = "a1b2c3d4-test-nonce-not-a-secret"

AGENT = r'''
import json, os, sys, time, pathlib
plan = json.load(open(sys.argv[1]))
spool = os.environ.get("SWARM_CHILDREN")
seen = {"spool": spool, "env": dict(os.environ)}
if spool:
    root = pathlib.Path(spool)
    guide = root / "README.md"
    seen["guide"] = guide.read_text() if guide.exists() else None
    result = root / "results" / "children.json"
    seen["children_json"] = json.loads(result.read_text()) if result.exists() else None
    staged = root / "results"
    seen["staged"] = sorted(str(p.relative_to(staged)) for p in staged.rglob("*") if p.is_file())
    for request in plan.get("requests", []):
        tmp = root / "requests" / (request["request_id"] + ".tmp")
        tmp.write_text(json.dumps(request))
        os.replace(tmp, root / "requests" / (request["request_id"] + ".json"))
    want = [r["request_id"] for r in plan.get("requests", [])]
    deadline = time.time() + float(plan.get("wait", 8))
    while time.time() < deadline and not all((root / "responses" / (w + ".json")).exists() for w in want):
        time.sleep(0.1)
    seen["responses"] = {
        w: json.loads((root / "responses" / (w + ".json")).read_text())
        for w in want if (root / "responses" / (w + ".json")).exists()
    }
    if plan.get("await"):
        (root / "await").write_text("")
with open(plan["record"], "a") as handle:
    handle.write(json.dumps(seen) + "\n")
code = int(plan.get("exit", 0))
pathlib.Path(os.environ["SWARM_RESULT"]).write_text(json.dumps(
    {"status": "succeeded" if code == 0 else "failed", "summary": "", "output": {},
     "error": None if code == 0 else "agent failed", "metrics": {}, "artifacts": []}))
sys.exit(code)
'''


class FakeChildRoutes:
    """swarm-api's three worker routes over the worker test's Firestore."""

    def __init__(self, db) -> None:
        self.db = db
        self.calls: list[dict[str, Any]] = []
        self.public_key: str | None = None
        self.registered_state: str | None = None
        self.fence_submissions = False
        #: Merged into each new child's document: set, the child has ENDED before
        #: its parent reads the response, so before the parent can `await`.
        self.end_new_children: dict[str, Any] | None = None
        self._made = 0

    def _verify(self, method: str, path: str, body: bytes, headers: dict[str, str]) -> None:
        proof = headers.get(children_mod.PROOF_HEADER)
        stamp = headers.get(children_mod.TIMESTAMP_HEADER)
        message = api_childkey.request_message(method, path, body, stamp or "")
        if not (self.public_key and proof and api_childkey.verify_proof(self.public_key, proof, message)):
            raise children_mod.ChildApiError(403, "child_submit_unproven", "", retryable=False)

    def call(self, method, path, *, body=None, headers=None):
        headers = dict(headers or {})
        self.calls.append({"method": method, "path": path, "body": body, "headers": headers})
        if path.endswith("/child-key"):
            payload = json.loads(body)
            self.registered_state = self.db.doc(f"tasks/{payload['task_id']}")["state"]
            self.registration = payload
            self.public_key = payload.get("public_key")
            return 201, {"registered": "key" if self.public_key else "tombstone"}
        if method == "POST":
            self._verify(method, path, body, headers)
            if self.fence_submissions:
                raise children_mod.ChildSubmitFenced(409, "child_submit_fenced", "", retryable=False)
            payload = json.loads(body)
            for doc_path, doc in self.db.documents.items():
                if doc.get("parent_task_id") == "task_1" and (doc.get("metadata") or {}).get(
                    "child_request_id"
                ) == payload["request_id"]:
                    return 200, {"task": {"id": doc["id"]}, "created": False}
            self._made += 1
            child_id = f"task_child{self._made}"
            self.db.seed(
                f"tasks/{child_id}",
                {
                    "id": child_id, "tenant_id": TENANT, "state": "READY",
                    "parent_task_id": "task_1", "parent_attempt_id": payload["attempt_id"],
                    "metadata": {"child_request_id": payload["request_id"]},
                    **(self.end_new_children or {}),
                },
            )
            return 201, {"task": {"id": child_id}, "created": True}
        self._verify(method, path, b"", headers)
        rows = []
        for doc in self.db.documents.values():
            if doc.get("parent_task_id") != "task_1":
                continue
            summary = doc.get("result_summary") or {}
            rows.append(
                {
                    "task_id": doc["id"],
                    "request_id": (doc.get("metadata") or {}).get("child_request_id"),
                    "state": doc["state"],
                    "end_cause": doc.get("end_cause"),
                    "parent_attempt_id": doc.get("parent_attempt_id"),
                    "artifacts": summary.get("artifacts") or [],
                }
            )
        return 200, {"children": rows}


@pytest.fixture
def agent(tmp_path, monkeypatch):
    """Replace the runner with the agent script; returns (write_plan, records)."""
    script = tmp_path / "agent.py"
    script.write_text(AGENT)
    plan_path = tmp_path / "plan.json"
    record = tmp_path / "record.jsonl"
    monkeypatch.setattr(lifecycle, "_runner_argv", lambda cfg: [sys.executable, str(script), str(plan_path)])

    def write_plan(**plan: Any) -> None:
        plan_path.write_text(json.dumps({"record": str(record), **plan}))

    def records() -> list[dict[str, Any]]:
        return [json.loads(line) for line in record.read_text().splitlines()] if record.exists() else []

    write_plan()
    return write_plan, records


@pytest.fixture
def routes(db) -> FakeChildRoutes:
    return FakeChildRoutes(db)


def _worker(worker_factory, routes, **kwargs):
    kwargs.setdefault("child_nonce", NONCE)
    kwargs.setdefault("swarm_api_url", "https://swarm-api.example")
    return worker_factory(child_api=routes, **kwargs)


def _request(request_id: str, **child: Any) -> dict[str, Any]:
    return {"request_id": request_id, "runner_profile": "mock", "input": {"prompt": "help"}, **child}


# --------------------------------------------------------------------------
# Restatements held to swarm-api's
# --------------------------------------------------------------------------


def test_the_workers_restatements_match_swarm_api():
    assert children_mod.REQUEST_ID.pattern == api_children.REQUEST_ID.pattern
    assert children_mod.REQUEST_PURPOSE == api_childkey.REQUEST_PURPOSE
    assert children_mod.PROOF_HEADER == api_children.PROOF_HEADER
    assert children_mod.TIMESTAMP_HEADER == api_children.TIMESTAMP_HEADER
    assert children_mod.WORKER_UNPROTECTED == api_childkey.WORKER_UNPROTECTED
    assert children_mod.CHILD_FIELDS == set(api_children.ChildSpec.model_fields)
    # archived issue 1435 (MODEL-API): a child names its model class by name, on both sides.
    assert "model_class" in children_mod.CHILD_FIELDS
    assert control_mod.CHILD_AWAIT_RESUMES_METADATA_KEY == api_validation.CHILD_AWAIT_RESUMES_METADATA_KEY
    assert control_mod.CHILD_CASCADE_METADATA_KEY == api_validation.CHILD_CASCADE_METADATA_KEY
    for args in [("POST", "/v1/tasks/t/children", b'{"a":1}', "17"), ("GET", "/p?q=1", b"", "9")]:
        assert children_mod.request_message(*args) == api_childkey.request_message(*args)


# --------------------------------------------------------------------------
# §3.2: registration before the agent exists
# --------------------------------------------------------------------------


def test_the_key_is_registered_while_starting_and_the_agent_gets_only_the_spool(
    db, worker_factory, routes, agent, log_stream
):
    write_plan, records = agent
    seed_attempt(db)
    worker, _, _ = _worker(worker_factory, routes)
    rc = worker.run()
    assert rc == ExitCode.OK, (db.doc("tasks/task_1").get("last_error"), db.doc("tasks/task_1").get("result_summary"))
    assert routes.registered_state == TaskState.STARTING.value
    assert routes.registration["nonce"] == NONCE and routes.public_key
    (seen,) = records()
    assert seen["spool"] and seen["spool"].endswith(".swarm-children")
    # Nothing that authorises a submission reaches the agent.
    env_values = "\n".join(seen["env"].values())
    assert NONCE not in env_values
    assert "SWARM_CHILD_NONCE" not in seen["env"] and "SWARM_API_URL" not in seen["env"]
    assert NONCE not in log_stream.getvalue()
    assert "AttemptKey(<heap only>)" == repr(worker.children._key)


def test_an_unprotected_worker_spends_the_nonce_on_a_tombstone(db, worker_factory, routes, agent):
    """§5 F12: the nonce is spent, and the agent gets no spool."""
    write_plan, records = agent
    seed_attempt(db)
    worker, _, _ = _worker(
        worker_factory, routes, memory=MemoryProtection(FAILED, "prctl refused in this test")
    )
    assert worker.run() == ExitCode.OK
    assert routes.registration.get("refused") == "worker_unprotected"
    assert "public_key" not in routes.registration
    assert records()[0]["spool"] is None
    # The note rides on the ONE STARTING event, not on a second one.
    starting = [e for e in db.events("task_1") if e["type"] == EventType.STARTING.value]
    assert len(starting) == 1, starting
    assert starting[0]["detail"]["child_path"] == "child_key_tombstone"
    assert starting[0]["detail"]["reason"] == "worker_unprotected"


def test_a_registered_key_writes_one_starting_event(db, worker_factory, routes, agent):
    seed_attempt(db)
    worker, _, _ = _worker(worker_factory, routes)
    assert worker.run() == ExitCode.OK
    starting = [e for e in db.events("task_1") if e["type"] == EventType.STARTING.value]
    assert len(starting) == 1, starting


def test_without_a_nonce_there_is_no_child_path(db, worker_factory, routes, agent):
    write_plan, records = agent
    seed_attempt(db)
    worker, _, _ = _worker(worker_factory, routes, child_nonce=None)
    assert worker.run() == ExitCode.OK
    assert routes.calls == []
    assert records()[0]["spool"] is None


# --------------------------------------------------------------------------
# §3.1: submitting through the spool
# --------------------------------------------------------------------------


def test_requests_are_answered_with_a_child_id_or_a_refusal(db, worker_factory, routes, agent):
    write_plan, records = agent
    write_plan(
        requests=[
            _request("one"),
            _request("bad", image="evil:latest"),
            {"request_id": "merge", "runner_profile": "merge"},
        ]
    )
    seed_attempt(db)
    # The children still run: the attempt is awaited implicitly (step 8).
    worker, _, _ = _worker(worker_factory, routes)
    assert worker.run() == ExitCode.PARKED
    (seen,) = records()
    assert seen["responses"]["one"] == {"task_id": "task_child1", "request_id": "one"}
    assert seen["responses"]["bad"]["refused"]["code"] == "request_invalid"
    assert seen["responses"]["merge"]["refused"]["code"] == "worker_action_profile"
    posts = [c for c in routes.calls if c["method"] == "POST" and c["path"].endswith("/children")]
    assert len(posts) == 1, "a local refusal costs no round trip"
    sent = json.loads(posts[0]["body"])
    assert sent["attempt_id"] == "att_1" and sent["generation"] == 1
    assert "image" not in json.dumps(sent)


def test_a_fenced_submission_stops_the_agent_and_leaves_the_lease(db, worker_factory, routes, agent):
    """Invariant 5: a superseded worker ends as a fenced one does, lease untouched."""
    write_plan, records = agent
    write_plan(requests=[_request("one")], wait=6)
    routes.fence_submissions = True
    seed_attempt(db)
    worker, _, _ = _worker(worker_factory, routes)
    assert worker.run() == ExitCode.GENERATION_FENCED
    assert db.doc("leases/lease_1")["released_at"] is None


# --------------------------------------------------------------------------
# §3.3: the await park and the resume
# --------------------------------------------------------------------------


def _await_park(db, worker_factory, routes, agent) -> dict[str, Any]:
    write_plan, _ = agent
    write_plan(requests=[_request("one"), _request("two")], **{"await": True})
    seed_attempt(db)
    worker, _, _ = _worker(worker_factory, routes)
    assert worker.run() == ExitCode.PARKED
    return db.doc("tasks/task_1")


def test_await_checkpoints_parks_refunds_and_releases(db, worker_factory, routes, agent):
    task = _await_park(db, worker_factory, routes, agent)
    assert task["state"] == TaskState.PARKED.value
    assert task["park_reason"] == ParkReason.CHILDREN_INCOMPLETE.value
    assert task["current_lease_id"] is None
    # Invariant 1/4: the slot is given back, nothing waits.
    assert db.doc("leases/lease_1")["released_at"] is not None
    # Invariant 8: a checkpoint before the park.
    assert task["latest_checkpoint"]
    # The await does not spend an attempt (bounded).
    assert task["attempt_count"] == 0
    assert task["metadata"]["child_await_resumes"] == 1
    parked = [e for e in db.events("task_1") if e["type"] == EventType.PARKED.value]
    assert parked and parked[-1]["detail"]["attempt_refunded"] is True


def test_past_the_refund_bound_an_await_counts_as_an_attempt(db, worker_factory, routes, agent):
    """§5 F14."""
    write_plan, _ = agent
    write_plan(requests=[_request("one")], **{"await": True})
    seed_attempt(db)
    db.doc("tasks/task_1").setdefault("metadata", {})["child_await_resumes"] = 4
    worker, _, _ = _worker(worker_factory, routes)
    assert worker.run() == ExitCode.PARKED
    task = db.doc("tasks/task_1")
    assert task["attempt_count"] == 1 and task["metadata"]["child_await_resumes"] == 4


def test_an_await_with_no_live_child_is_ignored(db, worker_factory, routes, agent):
    """§5 F15."""
    write_plan, _ = agent
    write_plan(**{"await": True})
    seed_attempt(db)
    worker, _, _ = _worker(worker_factory, routes)
    assert worker.run() == ExitCode.OK
    assert db.doc("tasks/task_1")["state"] == TaskState.SUCCEEDED.value


def _park_over_an_ended_child(db, store, worker_factory, routes, agent) -> dict[str, Any]:
    """Attempt 1 submits a child that ends at once, then awaits; it must park."""
    key = f"tenants/{TENANT}/tasks/task_child1/attempts/att_c/artifacts/notes.md"
    store.upload_bytes(key, b"helper notes")
    routes.end_new_children = {
        "state": "SUCCEEDED",
        "result_summary": {"artifacts": [{"name": "notes.md", "uri": store.uri(key), "bytes": 12}]},
    }
    write_plan, _ = agent
    write_plan(requests=[_request("one")], **{"await": True})
    seed_attempt(db)
    worker, _, _ = _worker(worker_factory, routes)
    assert worker.run() == ExitCode.PARKED
    return db.doc("tasks/task_1")


def _resume(db, worker_factory, routes, task: dict[str, Any]):
    """Admission's next lease over the park's checkpoint and metadata."""
    metadata = dict(task["metadata"])
    seed_attempt(db, attempt_id="att_2", lease_id="lease_2", generation=2, attempt_count=1,
                 latest_checkpoint=task["latest_checkpoint"])
    db.doc("tasks/task_1")["metadata"] = metadata
    worker, _, _ = _worker(worker_factory, routes, attempt_id="att_2", lease_id="lease_2", generation=2)
    return worker


def test_an_await_after_a_child_ended_this_attempt_parks_for_its_result(
    db, store, worker_factory, routes, agent
):
    """§5 F20: results are staged at attempt start only, so a child that ended
    since then is parked for, and the resumed attempt is given its result."""
    task = _park_over_an_ended_child(db, store, worker_factory, routes, agent)
    assert task["state"] == TaskState.PARKED.value
    assert task["park_reason"] == ParkReason.CHILDREN_INCOMPLETE.value
    assert task["current_lease_id"] is None
    assert db.doc("leases/lease_1")["released_at"] is not None
    assert task["latest_checkpoint"]
    assert task["attempt_count"] == 0
    assert task["metadata"]["child_await_resumes"] == 1
    parked = [e for e in db.events("task_1") if e["type"] == EventType.PARKED.value]
    assert parked[-1]["detail"]["asked"] is True
    assert parked[-1]["detail"]["live_children"] == []

    write_plan, records = agent
    write_plan()
    assert _resume(db, worker_factory, routes, task).run() == ExitCode.OK
    seen = records()[-1]
    children = {c["task_id"]: c for c in seen["children_json"]["children"]}
    assert children["task_child1"]["state"] == "SUCCEEDED"
    assert children["task_child1"]["outputs"] == "staged"
    assert "task_child1/notes.md" in seen["staged"]
    assert db.doc("tasks/task_1")["state"] == TaskState.SUCCEEDED.value


def test_a_repeated_await_after_the_results_were_delivered_is_ignored(
    db, store, worker_factory, routes, agent
):
    """§5 F15: this attempt was given every known child's end, so no loop."""
    task = _park_over_an_ended_child(db, store, worker_factory, routes, agent)
    write_plan, records = agent
    write_plan(**{"await": True})
    assert _resume(db, worker_factory, routes, task).run() == ExitCode.OK
    assert [c["task_id"] for c in records()[-1]["children_json"]["children"]] == ["task_child1"]
    resumed = db.doc("tasks/task_1")
    assert resumed["state"] == TaskState.SUCCEEDED.value
    assert resumed["metadata"]["child_await_resumes"] == 1


def test_a_second_child_ending_after_the_first_was_delivered_parks_again(
    db, store, worker_factory, routes, agent
):
    """§5 F20: child one was delivered at the start of attempt 2, child two was not."""
    task = _park_over_an_ended_child(db, store, worker_factory, routes, agent)
    write_plan, records = agent
    write_plan(requests=[_request("two")], **{"await": True})
    assert _resume(db, worker_factory, routes, task).run() == ExitCode.PARKED
    seen = records()[-1]
    assert [c["task_id"] for c in seen["children_json"]["children"]] == ["task_child1"]
    assert seen["responses"]["two"]["task_id"] == "task_child2"
    parked = db.doc("tasks/task_1")
    assert parked["state"] == TaskState.PARKED.value
    assert parked["park_reason"] == ParkReason.CHILDREN_INCOMPLETE.value
    assert parked["metadata"]["child_await_resumes"] == 2


def test_a_failed_agent_fails_its_attempt_and_keeps_its_children(db, worker_factory, routes, agent):
    """§3.3 step 8 / F4: no park on a non-zero exit; the children are not touched."""
    write_plan, _ = agent
    write_plan(requests=[_request("one")], exit=3)
    seed_attempt(db)
    worker, _, _ = _worker(worker_factory, routes)
    worker.run()
    task = db.doc("tasks/task_1")
    assert task["state"] != TaskState.PARKED.value
    assert db.doc("tasks/task_child1")["state"] == "READY"


def test_the_resumed_attempt_stages_its_childrens_results_before_the_agent(
    db, store, worker_factory, routes, agent
):
    task = _await_park(db, worker_factory, routes, agent)
    checkpoint = task["latest_checkpoint"]
    # The children end: one succeeded with an artifact in its tenant prefix,
    # one was cancelled by the await deadline.
    key = f"tenants/{TENANT}/tasks/task_child1/attempts/att_c/artifacts/notes.md"
    store.upload_bytes(key, b"helper notes")
    uri = store.uri(key)
    db.doc("tasks/task_child1").update(
        {"state": "SUCCEEDED", "result_summary": {"artifacts": [{"name": "notes.md", "uri": uri, "bytes": 12}]}}
    )
    db.doc("tasks/task_child2").update({"state": "CANCELLED", "end_cause": "child_cascade"})

    write_plan, records = agent
    write_plan()
    # Admission's next lease: attempt_count back to 1 after the refund, and the
    # metadata the park wrote kept (seed_attempt rewrites the document).
    metadata = dict(task["metadata"])
    seed_attempt(db, attempt_id="att_2", lease_id="lease_2", generation=2, attempt_count=1,
                 latest_checkpoint=checkpoint)
    db.doc("tasks/task_1")["metadata"] = metadata
    second, _, _ = _worker(worker_factory, routes, attempt_id="att_2", lease_id="lease_2", generation=2)
    assert second.run() == ExitCode.OK
    seen = records()[-1]
    children = {c["task_id"]: c for c in seen["children_json"]["children"]}
    assert children["task_child1"]["state"] == "SUCCEEDED"
    assert children["task_child1"]["outputs"] == "staged"
    assert children["task_child1"]["request_id"] == "one"
    assert children["task_child2"]["end_cause"] == "child_cascade"
    assert "task_child1/notes.md" in seen["staged"]
    assert db.doc("tasks/task_1")["state"] == TaskState.SUCCEEDED.value


def test_a_resume_without_a_child_path_parks_rather_than_succeed_over_its_children(
    db, worker_factory, routes, agent
):
    """§3.3 step 8 when the path is unavailable: the restored spool records
    children this attempt cannot list, so it parks conservatively; the
    scheduler's sweep reads them and promotes it once they are done."""
    task = _await_park(db, worker_factory, routes, agent)
    checkpoint = task["latest_checkpoint"]
    write_plan, _ = agent
    write_plan()
    metadata = dict(task["metadata"])
    seed_attempt(db, attempt_id="att_2", lease_id="lease_2", generation=2, attempt_count=1,
                 latest_checkpoint=checkpoint)
    db.doc("tasks/task_1")["metadata"] = metadata
    second, _, _ = _worker(
        worker_factory, routes, attempt_id="att_2", lease_id="lease_2", generation=2,
        memory=MemoryProtection(FAILED, "prctl refused in this test"),
    )
    assert second.run() == ExitCode.PARKED
    resumed = db.doc("tasks/task_1")
    assert resumed["state"] == TaskState.PARKED.value
    assert resumed["park_reason"] == ParkReason.CHILDREN_INCOMPLETE.value
    parked = [e for e in db.events("task_1") if e["type"] == EventType.PARKED.value]
    assert parked[-1]["detail"]["child_path"] == "worker_unprotected"
    assert parked[-1]["detail"]["live_children"] is None


def test_without_a_child_path_or_recorded_children_the_attempt_finishes(
    db, worker_factory, routes, agent
):
    seed_attempt(db)
    worker, _, _ = _worker(
        worker_factory, routes, memory=MemoryProtection(FAILED, "prctl refused in this test")
    )
    assert worker.run() == ExitCode.OK
    assert db.doc("tasks/task_1")["state"] == TaskState.SUCCEEDED.value


# --------------------------------------------------------------------------
# §3.4: a cascaded child ends CHILD_CASCADE
# --------------------------------------------------------------------------


def test_a_child_cancelled_because_of_its_parent_ends_child_cascade(db, worker_factory):
    seed_attempt(db, cancel_requested=True)
    db.doc("tasks/task_1").setdefault("metadata", {})["child_cascade"] = {
        "why": "parent_cancelled", "parent_task_id": "task_parent",
    }
    worker, _, _ = worker_factory()
    assert worker.run() == ExitCode.CANCELLED
    assert db.doc("tasks/task_1")["end_cause"] == "child_cascade"


def test_an_ordinary_cancel_stays_cancel_requested(db, worker_factory):
    seed_attempt(db, cancel_requested=True)
    worker, _, _ = worker_factory()
    assert worker.run() == ExitCode.CANCELLED
    assert db.doc("tasks/task_1")["end_cause"] == "cancel_requested"


def test_a_park_answers_every_request_even_when_the_api_is_down(
    db, worker_factory, routes, agent, monkeypatch
):
    """§5 F2/F3: bounded retries, then a retryable refusal; never an unanswered park."""
    write_plan, records = agent
    write_plan(requests=[_request("one")], wait=0.2, **{"await": True})
    calls = {"n": 0}
    real = routes.call

    def down(method, path, *, body=None, headers=None):
        if method == "POST" and path.endswith("/children"):
            calls["n"] += 1
            raise children_mod.ChildApiError(503, "upstream_unavailable", "", retryable=True)
        return real(method, path, body=body, headers=headers)

    routes.call = down
    written: dict[str, dict] = {}
    real_write = children_mod._write_atomic

    def spy(path, document):
        written[path.name] = document
        return real_write(path, document)

    monkeypatch.setattr(children_mod, "_write_atomic", spy)
    seed_attempt(db)
    worker, _, _ = _worker(worker_factory, routes, child_submit_retry_seconds=1)
    rc = worker.run()
    assert calls["n"] >= 2, "a retryable failure is retried within the bound"
    assert written["one.json"]["refused"]["code"] == "api_unavailable"
    assert written["one.json"]["refused"]["retryable"] is True
    # No child was ever made, so nothing is live: the await is ignored.
    assert rc == ExitCode.OK


# --------------------------------------------------------------------------
# The time bound: one child_submit_retry_seconds per tick and per drain
# --------------------------------------------------------------------------


class _Log:
    def info(self, *a: Any, **k: Any) -> None: ...
    def warning(self, *a: Any, **k: Any) -> None: ...


class _AlwaysUnavailable:
    """An API that answers every call 503 and costs one second of the fake clock."""

    def __init__(self, clock: list[float]) -> None:
        self.clock = clock
        self.calls = 0

    def call(self, method, path, *, body=None, headers=None):
        self.calls += 1
        self.clock[0] += 1.0
        raise children_mod.ChildApiError(503, "upstream_unavailable", "", retryable=True)


def _bare_path(tmp_path, api, clock: list[float], *, retry: int = 10, per_tick: int = 4):
    from types import SimpleNamespace

    cfg = SimpleNamespace(
        child_submit_retry_seconds=retry, max_child_requests_per_tick=per_tick,
        max_child_request_bytes=262144, tenant_id=TENANT, attempt_id="att_1",
        lease_id="lease_1", generation=1, task_id="task_1", swarm_api_url=None,
        swarm_api_audience=None, child_nonce=NONCE,
    )

    def sleep(seconds: float) -> None:
        clock[0] += seconds

    path = children_mod.ChildPath(
        cfg, logger=_Log(), memory=None, api=api, sleep=sleep, clock=lambda: clock[0],
        wall=lambda: 1_790_000_000.0 + clock[0],
    )
    path._key = children_mod.AttemptKey()
    path.unavailable = None
    work = tmp_path / "work"
    path.prepare(work)
    return path, work


def _spool(work, n: int) -> None:
    for i in range(n):
        (children_mod.ChildPath.spool(work) / "requests" / f"r{i}.json").write_text(
            json.dumps(_request(f"r{i}"))
        )


def test_a_drain_spends_one_retry_bound_in_total_not_one_per_request(tmp_path):
    clock = [0.0]
    api = _AlwaysUnavailable(clock)
    path, work = _bare_path(tmp_path, api, clock, retry=10)
    _spool(work, 6)
    answered = path.drain(work)
    assert answered == 6, "every request is answered before a park"
    assert clock[0] <= 10 + 1.0, f"the drain took {clock[0]} s of a 10 s bound"
    responses = children_mod.ChildPath.spool(work) / "responses"
    for i in range(6):
        refusal = json.loads((responses / f"r{i}.json").read_text())["refused"]
        assert refusal["code"] == "api_unavailable" and refusal["retryable"] is True
    assert not list((children_mod.ChildPath.spool(work) / "requests").glob("*.json"))


def test_a_tick_spends_one_retry_bound_in_total(tmp_path):
    clock = [0.0]
    api = _AlwaysUnavailable(clock)
    path, work = _bare_path(tmp_path, api, clock, retry=10, per_tick=4)
    _spool(work, 4)
    path.tick(work)
    assert clock[0] <= 10 + 1.0, f"the tick took {clock[0]} s of a 10 s bound"


def test_tick_limit_none_means_every_request_and_the_default_is_the_per_tick_cap(tmp_path):
    class Created:
        def __init__(self) -> None:
            self.n = 0

        def call(self, method, path, *, body=None, headers=None):
            self.n += 1
            return 201, {"task": {"id": f"task_c{self.n}"}, "created": True}

    clock = [0.0]
    path, work = _bare_path(tmp_path, Created(), clock, per_tick=2)
    _spool(work, 5)
    assert path.tick(work) == 2
    assert path.tick(work, limit=None) == 3


def test_undelivered_children_are_the_known_ones_not_listed_as_ended(tmp_path):
    """§3.3 step 3: agents and run kinds, held in memory and never read back."""

    class Listing:
        down = True

        def call(self, method, path, *, body=None, headers=None):
            if self.down:
                raise children_mod.ChildApiError(403, "refused", "", retryable=False)
            return 200, {"children": [
                {"task_id": "task_ended", "state": "FAILED"},
                {"task_id": "task_live", "state": "RUNNING"},
                {"child_id": "run_ended", "kind": "issue_run", "state": "DONE", "ended": True},
                {"child_id": "run_live", "kind": "issue_run", "state": "STARTED", "ended": False},
            ]}

    api = Listing()
    path, work = _bare_path(tmp_path, api, [0.0])
    assert path.undelivered_children(work) == []
    known = [("task_id", "task_ended"), ("task_id", "task_live"), ("task_id", "task_unlisted"),
             ("child_id", "run_ended"), ("child_id", "run_live")]
    for key, child in known:
        (path.spool(work) / "responses" / f"{child}.json").write_text(json.dumps({key: child}))
    everything = sorted(child for _, child in known)
    assert path.undelivered_children(work) == everything

    # A listing that was unavailable delivers nothing.
    path.stage_results(work, store=None, max_total_bytes=0)
    assert path.undelivered_children(work) == everything

    api.down = False
    path.stage_results(work, store=None, max_total_bytes=0)
    assert path.undelivered_children(work) == ["run_live", "task_live", "task_unlisted"]
    # The agent can write to results/; deleting the file changes nothing.
    (path.spool(work) / "results" / "children.json").unlink()
    assert path.undelivered_children(work) == ["run_live", "task_live", "task_unlisted"]


# --------------------------------------------------------------------------
# What the agent is told: the guide in the spool, one line in the prompt
# --------------------------------------------------------------------------


def test_the_docs_copy_of_the_agent_guide_is_the_one_the_worker_writes():
    from pathlib import Path

    doc = (Path(__file__).resolve().parents[3] / "docs" / "child-tasks-for-agents.md").read_text()
    assert doc.endswith(children_mod.AGENT_GUIDE), (
        "docs/child-tasks-for-agents.md must end with agent_worker.children.AGENT_GUIDE, verbatim"
    )


def test_the_guide_states_the_formats_the_worker_reads_and_writes():
    guide = children_mod.AGENT_GUIDE
    for field in sorted(children_mod.CHILD_FIELDS):
        assert f"`{field}`" in guide, f"the guide does not name the request field {field}"
    for path in ("requests/<request_id>.json", "responses/<request_id>.json", "`await`",
                 "results/children.json", "results/<task_id>/"):
        assert path in guide
    assert children_mod.Refusal("x", "y", retryable=True).as_dict()["refused"].keys() == {
        "code", "message", "retryable"
    }


def test_the_spool_carries_the_guide_and_the_agent_sees_it(db, worker_factory, routes, agent):
    write_plan, records = agent
    seed_attempt(db)
    worker, _, _ = _worker(worker_factory, routes)
    assert worker.run() == ExitCode.OK
    (seen,) = records()
    assert seen["guide"] == children_mod.AGENT_GUIDE


def test_a_cli_runner_names_the_guide_only_when_the_agent_has_a_spool(tmp_path, monkeypatch):
    from test_issue_input import _prompt

    monkeypatch.delenv("SWARM_CHILDREN", raising=False)
    without, _, _ = _prompt(tmp_path, monkeypatch, {"prompt": "do it"}, issue_text=None)
    assert "SWARM_CHILDREN" not in without and children_mod.GUIDE_NAME not in without

    spool = str(tmp_path / "work" / ".swarm-children")
    monkeypatch.setenv("SWARM_CHILDREN", spool)
    with_path, _, _ = _prompt(tmp_path, monkeypatch, {"prompt": "do it"}, issue_text=None)
    assert with_path.startswith(f"do it\n\n{children_mod.prompt_line(spool)}\n\n")
