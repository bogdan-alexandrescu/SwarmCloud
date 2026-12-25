"""A provider-transient runner failure ends the ATTEMPT, not the task (issue 625).

When the claude-code CLI gives up on an Anthropic 529 Overloaded, a 5xx or a
network failure, the runner classifies it (`cliagent.classify_account_error`,
one of `ACCOUNT_ERROR_KINDS`). Before this change the kind reached only the
held pool account's health record and the worker ended the task FAILED on its
first attempt, so `on_step_failure=fail_workflow` swept the rest of its
workflow although two attempts were left.

These pin:

  * the runner carries the kind on its `RunnerFailure` with and without a held
    pool account, and `run_runner` writes it into result.json's `output`;
  * the worker ends such an attempt through `control.fail_retryably` with
    `PROVIDER_ERROR_RETRY_DELAY_SECONDS`: READY with a RETRYING event of cause
    `provider_error` while attempts last, FAILED `runner_error` on the last;
  * an ordinary non-zero exit still ends FAILED `runner_error`, a 429 still
    parks and a SIGTERM exit still ends CANCELLED;
  * an attempt that will run again publishes nothing; the last one publishes
    as a failed attempt always has.
"""

from __future__ import annotations

import dataclasses
import json
import secrets as pysecrets
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from agent_worker import gitpublish, lifecycle
from agent_worker.accountlease import Assignment, NoAccount
from agent_worker.runners import base as runner_base
from agent_worker.runners.base import EXIT_FAILED, EXIT_TERMINATED, RunnerContext, RunnerFailure, run_runner
from agent_worker.runners.cliagent import ACCOUNT_STREAM_ENV, CliAgentSpec, run_cli_agent
from swarm_common.states import EventType, TaskState

from worker_seeds import TENANT, seed_attempt, seed_tenant
from fakes import FakeSecretClient

FIRST = f"{TENANT}:first"


def _token() -> str:
    # Built at runtime: no credential-shaped literal in this file.
    return "sk-ant-" + "oat01-" + pysecrets.token_hex(16)


def _api_error(status: int, error_type: str, message: str) -> str:
    """What the CLI prints for an API error it gave up retrying."""
    body = json.dumps({"type": "error", "error": {"type": error_type, "message": message}})
    return f"API Error: {status} {body}"


OVERLOADED = _api_error(529, "overloaded_error", "Overloaded")
SERVER = _api_error(500, "api_error", "Internal server error")
RESET = "API Error: Connection error. (cause: read ECONNRESET)"
RATE_LIMITED = _api_error(429, "rate_limit_error", "Number of requests has exceeded your rate limit")
ORDINARY = "something broke"


def _failing_cli(tmp_path: Path, text: str) -> Path:
    """A CLI whose stream ends in `text` and exits 1."""
    script = tmp_path / "fake-cli"
    sid = str(uuid.uuid4())
    script.write_text(
        "#!" + sys.executable + "\n"
        "import json, sys\n"
        f"print(json.dumps({{'type': 'system', 'subtype': 'init', 'session_id': {sid!r}}}))\n"
        f"print(json.dumps({{'type': 'assistant', 'isApiErrorMessage': True, 'message': "
        f"{{'content': [{{'type': 'text', 'text': {text!r}}}]}}}}))\n"
        f"print(json.dumps({{'type': 'result', 'subtype': 'success', 'is_error': True, "
        f"'result': {text!r}}}))\n"
        "sys.exit(1)\n"
    )
    script.chmod(0o755)
    return script


# -- the runner carries the kind ----------------------------------------------


def _ctx(tmp_path: Path) -> RunnerContext:
    work, artifacts = tmp_path / "work", tmp_path / "artifacts"
    work.mkdir()
    artifacts.mkdir()
    return RunnerContext(work_dir=work, artifacts_dir=artifacts, input_path=work / "i",
                         result_path=work / "r", quota_path=work / "q",
                         payload={"prompt": "p"})


def _spec() -> CliAgentSpec:
    return CliAgentSpec(name="fake", provider="anthropic", binary_env="FAKE_BIN",
                        binary_default="fake", args_env="FAKE_ARGS", args_default=(),
                        key_env="FAKE_KEY", model_flag=None, resume_flag="--resume")


@pytest.mark.parametrize("held", [True, False], ids=["held-account", "no-account"])
def test_the_runner_failure_carries_the_provider_error_kind(tmp_path, monkeypatch, held):
    monkeypatch.setenv("FAKE_BIN", str(_failing_cli(tmp_path, OVERLOADED)))
    monkeypatch.setenv("FAKE_KEY", "k-" + pysecrets.token_hex(8))
    if held:
        monkeypatch.setenv(ACCOUNT_STREAM_ENV, str(tmp_path / "account-stream.json"))
    else:
        monkeypatch.delenv(ACCOUNT_STREAM_ENV, raising=False)
    with pytest.raises(RunnerFailure) as caught:
        run_cli_agent(_ctx(tmp_path), _spec())

    carried = getattr(caught.value, "provider_error", None)
    assert carried is not None and carried["kind"] == "overloaded"
    assert set(carried) == {"kind", "message"}
    assert "529" in carried["message"] and "\n" not in carried["message"]


def test_an_ordinary_runner_failure_carries_no_provider_error(tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_BIN", str(_failing_cli(tmp_path, ORDINARY)))
    monkeypatch.setenv("FAKE_KEY", "k-" + pysecrets.token_hex(8))
    monkeypatch.delenv(ACCOUNT_STREAM_ENV, raising=False)
    with pytest.raises(RunnerFailure) as caught:
        run_cli_agent(_ctx(tmp_path), _spec())
    assert getattr(caught.value, "provider_error", None) is None


def test_run_runner_writes_the_provider_error_into_result_json(tmp_path, monkeypatch):
    work = tmp_path / "work"
    work.mkdir()
    (work / "input.json").write_text("{}")
    for name, value in {
        "SWARM_WORK_DIR": str(work),
        "SWARM_ARTIFACTS_DIR": str(tmp_path / "artifacts"),
        "SWARM_INPUT": str(work / "input.json"),
        "SWARM_RESULT": str(work / "result.json"),
        "SWARM_QUOTA_SIGNAL": str(work / "quota.json"),
    }.items():
        monkeypatch.setenv(name, value)
    carried = {"kind": "overloaded", "message": "API Error: 529 overloaded"}

    def body(ctx):
        raise RunnerFailure("claude exited 1", spend={"cost_usd": 0.5},
                            provider_error=carried)

    assert run_runner(body, name="t") == EXIT_FAILED
    written = json.loads((work / "result.json").read_text())
    assert written["status"] == "failed"
    assert written["output"][runner_base.PROVIDER_ERROR_OUTPUT_KEY] == carried
    assert written["output"]["structured_output"] == {"cost_usd": 0.5}


# -- the worker ends the attempt retryably ------------------------------------


class _Reporter:
    """The quota broker's routes, recorded."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def report(self, *, provider, tenant_id, route, body):
        self.calls.append((route, json.loads(json.dumps(body))))


class _Broker:
    """One pool account, no other to move to."""

    def __init__(self) -> None:
        self.first = Assignment(
            account_id=FIRST,
            secret=f"swarm-account-{TENANT}--first",
            assignment_id="asg-1",
            account={"account_id": FIRST, "owner_tenant": TENANT, "label": "first"},
        )
        self.swaps: list[str] = []

    def assign(self, provider, *, exclude=(), **_kw):
        return self.first

    def release(self, account_id, assignment_id, *, unusable="", **_kw):
        return 0

    def swap(self, assignment, *, provider, reason, exclude=(), **_kw):
        self.swaps.append(reason)
        return NoAccount(reason="no_account_available")

    def hold_status(self, assignment, **_kw):
        return {"held": True, "move": None}

    def report_reading(self, assignment, windows):
        return True


@pytest.fixture
def claude(tmp_path, monkeypatch):
    """Points the claude-code runner at a fake CLI ending in `text`."""

    def _point(text: str) -> None:
        sub = tmp_path / "cli"
        sub.mkdir(exist_ok=True)
        monkeypatch.setenv("CLAUDE_CODE_BIN", str(_failing_cli(sub, text)))
        monkeypatch.delenv("CLAUDE_CODE_ARGS", raising=False)

    return _point


@pytest.fixture
def withheld(monkeypatch):
    """What `_publish_checked` was told: the reason the publish is withheld,
    None when the attempt may publish. A withheld publish pushes no branch
    (`_publish_git(publish=False)`)."""
    seen: list[str | None] = []
    original = gitpublish.GitPublishMixin._publish_checked

    def spy(self, summary, why):
        seen.append(why)
        return original(self, summary, why)

    monkeypatch.setattr(gitpublish.GitPublishMixin, "_publish_checked", spy)
    return seen


def _run_worker(db, worker_factory, *, held: bool, attempt_count: int = 1):
    reporter = _Reporter()
    seed_attempt(db, runner_profile="claude-code", task_input={"prompt": "do the work"},
                 attempt_count=attempt_count)
    seed_tenant(db, credentials=["anthropic"])
    secrets = FakeSecretClient({
        f"swarm-account-{TENANT}--first": _token(),
        f"swarm-tenant-{TENANT}-anthropic": _token(),
    })
    worker, _config, _ = worker_factory(
        runner_profile="claude-code", secret_client=secrets, quota_reporter=reporter,
    )
    broker = _Broker()
    if held:
        worker._account_broker = broker
    worker.run()
    return reporter, broker


def _events(db, kind: EventType) -> list[dict[str, Any]]:
    return [e for e in db.events("task_1") if e["type"] == kind.value]


def _as_utc(value: Any) -> datetime:
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _assert_retried(db, log_stream) -> None:
    task = db.doc("tasks/task_1")
    assert task["state"] == TaskState.READY.value, (task["state"], log_stream.getvalue()[-3000:])
    retrying = _events(db, EventType.RETRYING)
    assert len(retrying) == 1
    assert retrying[0]["detail"]["cause"] == "provider_error"
    eligible = _as_utc(task["next_eligible_at"])
    ahead = eligible - datetime.now(UTC)
    delay = getattr(lifecycle, "PROVIDER_ERROR_RETRY_DELAY_SECONDS", 60)
    assert timedelta(seconds=delay - 30) < ahead <= timedelta(seconds=delay)
    assert EventType.FAILED.value not in db.event_types("task_1")
    assert task.get("end_cause") is None


def test_an_overloaded_529_on_attempt_1_of_3_is_retried(
    db, worker_factory, claude, log_stream
):
    claude(OVERLOADED)
    reporter, broker = _run_worker(db, worker_factory, held=True)

    _assert_retried(db, log_stream)
    # The account's health record still hears of it, once; nothing halves.
    errors = [body for route, body in reporter.calls if route == "account-error"]
    assert [e["kind"] for e in errors] == ["overloaded"]
    assert not [r for r, _ in reporter.calls if r == "rate-limit"]
    assert broker.swaps == []


def test_an_overloaded_529_with_no_pool_account_is_retried(
    db, worker_factory, claude, log_stream
):
    claude(OVERLOADED)
    _run_worker(db, worker_factory, held=False)

    _assert_retried(db, log_stream)


@pytest.mark.parametrize("text", [SERVER, RESET], ids=["server_error", "network"])
def test_a_5xx_and_a_connection_reset_are_retried(
    db, worker_factory, claude, log_stream, text
):
    claude(text)
    _run_worker(db, worker_factory, held=False)

    _assert_retried(db, log_stream)


def test_the_last_attempt_of_a_provider_error_ends_failed_runner_error(
    db, worker_factory, claude, log_stream
):
    claude(OVERLOADED)
    _run_worker(db, worker_factory, held=False, attempt_count=3)

    task = db.doc("tasks/task_1")
    assert task["state"] == TaskState.FAILED.value, log_stream.getvalue()[-3000:]
    assert task["end_cause"] == "runner_error"
    assert "529" in task["last_error"]
    assert "oat01-" not in task["last_error"]


def test_an_ordinary_non_zero_exit_still_ends_failed_runner_error(
    db, worker_factory, claude, log_stream
):
    claude(ORDINARY)
    _run_worker(db, worker_factory, held=False)

    task = db.doc("tasks/task_1")
    assert task["state"] == TaskState.FAILED.value, log_stream.getvalue()[-3000:]
    assert task["end_cause"] == "runner_error"
    assert _events(db, EventType.RETRYING) == []


def test_a_429_still_parks_as_a_rate_limit(db, worker_factory, claude):
    claude(RATE_LIMITED)
    _run_worker(db, worker_factory, held=False)

    assert db.doc("tasks/task_1")["state"] == TaskState.PARKED.value
    assert _events(db, EventType.RETRYING) == []


def test_a_sigterm_exit_still_ends_cancelled_even_with_a_provider_error_kind(
    db, worker_factory, claude, monkeypatch, log_stream
):
    """The runner's exit is rewritten to EXIT_TERMINATED on its way into
    `_record_finalised`, with result.json still naming an overloaded 529: the
    stop is judged first and ends CANCELLED, as it always has."""
    original = lifecycle.Worker._record_finalised

    def as_terminated(self, result):
        return original(self, dataclasses.replace(result, exit_code=EXIT_TERMINATED))

    monkeypatch.setattr(lifecycle.Worker, "_record_finalised", as_terminated)
    claude(OVERLOADED)
    _run_worker(db, worker_factory, held=False)

    task = db.doc("tasks/task_1")
    assert task["state"] == TaskState.CANCELLED.value, log_stream.getvalue()[-3000:]
    assert _events(db, EventType.RETRYING) == []


def test_a_provider_error_attempt_with_attempts_left_publishes_nothing(
    db, worker_factory, claude, withheld
):
    claude(OVERLOADED)
    _run_worker(db, worker_factory, held=False)

    assert len(withheld) == 1
    assert withheld[0] is not None and "provider error" in withheld[0]
    # Withheld means `_publish_git(publish=False)`: no branch pushed, so the
    # attempt's summary names none.
    stored = db.doc("tasks/task_1").get("result_summary") or {}
    assert "branch" not in stored
    assert (stored.get("git") or {}).get("published") is not True


def test_the_last_provider_error_attempt_publishes_as_a_failed_attempt_does(
    db, worker_factory, claude, withheld
):
    claude(OVERLOADED)
    _run_worker(db, worker_factory, held=False, attempt_count=3)

    assert withheld == [None]


def test_an_ordinary_failure_is_not_withheld(db, worker_factory, claude, withheld):
    claude(ORDINARY)
    _run_worker(db, worker_factory, held=False)

    assert withheld == [None]
