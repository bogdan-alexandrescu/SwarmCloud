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
    as a failed attempt always has;
  * the retry is chosen from the error the run ENDED in
    (`cliagent.terminal_provider_error`), never from loose words elsewhere in
    the stream or on stderr. The event shapes in that section are recordings of
    claude 2.1.358 and codex-cli 0.154.0 run against a local server that
    answered 529, 500, 400 or dropped the connection, cut to the keys that matter.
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
from agent_worker.runners import cliagent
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


def _run_worker(db, worker_factory, *, held: bool, attempt_count: int = 1,
                profile: str = "claude-code"):
    reporter = _Reporter()
    seed_attempt(db, runner_profile=profile, task_input={"prompt": "do the work"},
                 attempt_count=attempt_count)
    seed_tenant(db, credentials=["openai" if profile == "codex" else "anthropic"])
    secrets = FakeSecretClient({
        f"swarm-account-{TENANT}--first": _token(),
        f"swarm-tenant-{TENANT}-anthropic": _token(),
        f"swarm-tenant-{TENANT}-openai": _token(),
    })
    worker, _config, _ = worker_factory(
        runner_profile=profile, secret_client=secrets, quota_reporter=reporter,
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


# -- the retry is chosen from the error the run ENDED in ------------------------

INIT = {"type": "system", "subtype": "init", "session_id": str(uuid.uuid4())}
THREAD = [{"type": "thread.started", "thread_id": str(uuid.uuid4())}, {"type": "turn.started"}]
API_RETRY = {"type": "system", "subtype": "api_retry", "attempt": 1, "max_retries": 2,
             "retry_delay_ms": 580, "error_status": 529, "error": "overloaded"}
MAX_TURNS = {"type": "result", "subtype": "error_max_turns", "is_error": True,
             "terminal_reason": "max_turns", "errors": ["Reached maximum number of turns (1)"]}
MCP_REFUSED = "MCP server docs: connect ECONNREFUSED 127.0.0.1:9 (connection refused)"
HIGH_DEMAND = "We're currently experiencing high demand, which may cause temporary errors."
CODEX_529 = "unexpected status 529 <unknown status code>: Overloaded, url: http://127.0.0.1:1/v1/responses"
CODEX_DROPPED = ("stream disconnected before completion: error sending request for url "
                 "(http://127.0.0.1:1/v1/responses)")


def _said(text: str, **fields: Any) -> dict[str, Any]:
    return {"type": "assistant", "parent_tool_use_id": None,
            "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}, **fields}


def _api_failed(text: str, status: int | None, **fields: Any) -> list[dict[str, Any]]:
    """The two events claude ends a run in when an API call failed for good."""
    return [
        _said(text, error="server_error", is_api_error_message=True, api_error_status=status, **fields),
        {"type": "result", "subtype": "success", "is_error": True, "terminal_reason": "api_error",
         "api_error_status": status, "result": text, **fields},
    ]


def _item(kind: str, **fields: Any) -> dict[str, Any]:
    return {"type": "item.completed", "item": {"id": "item_0", "type": kind, **fields}}


def _turn_failed(message: str) -> list[dict[str, Any]]:
    """codex prints the error twice: a top-level `error`, then `turn.failed`."""
    return [{"type": "error", "message": message},
            {"type": "turn.failed", "error": {"message": message}}]


UNSUPPORTED = json.dumps({"type": "error", "error": {
    "type": "invalid_request_error", "message": "The model is not supported with this account."}})


CODEX_400 = json.dumps({"type": "error", "status": 400, "error": {
    "type": "invalid_request_error", "message": "tool result: service unavailable"}})
BAD_ARGUMENT = "error: unexpected argument '--frob' found\n\nUsage: tool [OPTIONS]\n\nFor more information, try '--help'.\n"
CRASH = ("/opt/cli.js:10\n    x.y()\n      ^\n\nTypeError: Cannot read properties of undefined\n"
         "    at main (/opt/cli.js:10:7)\n\nNode.js v22.1.0\n")


def _during_execution(*errors: Any, **fields: Any) -> dict[str, Any]:
    return {"type": "result", "subtype": "error_during_execution", "is_error": True,
            "errors": list(errors), **fields}


@pytest.fixture
def cli(tmp_path, monkeypatch):
    """Points a profile's runner at a fake CLI printing `events`, `stderr`, exit 1."""

    def _point(profile: str, events: list[dict[str, Any]], stderr: str = "") -> None:
        script = tmp_path / "fake-ending-cli"
        stdout = "".join(json.dumps(e) + "\n" for e in events)
        script.write_text("#!" + sys.executable + "\nimport sys\n"
                          f"sys.stdout.write({stdout!r})\nsys.stderr.write({stderr!r})\n"
                          "sys.exit(1)\n")
        script.chmod(0o755)
        name = "CODEX" if profile == "codex" else "CLAUDE_CODE"
        monkeypatch.setenv(f"{name}_BIN", str(script))
        monkeypatch.delenv(f"{name}_ARGS", raising=False)

    return _point


PERMANENT = {
    "a-codex-command-output": ("codex", [
        *THREAD, _item("command_execution", command="curl localhost", exit_code=7,
                       aggregated_output="connection refused", status="failed"),
        *_turn_failed(UNSUPPORTED)], ""),
    "b-codex-agent-message": ("codex", [
        *THREAD, _item("agent_message", text="It answers service unavailable when overloaded."),
        *_turn_failed(UNSUPPORTED)], ""),
    "c-claude-max-turns-mcp-stderr": ("claude-code", [INIT, _said("working"), MAX_TURNS],
                                      MCP_REFUSED + "\n"),
    "d-claude-recovered-api-retry": ("claude-code", [INIT, API_RETRY, _said("working"), MAX_TURNS], ""),
    # `terminal_reason: api_error` is on EVERY API error, a permanent 400 too.
    "claude-400": ("claude-code", [INIT, *_api_failed("API Error: 400 unsupported model", 400)], ""),
    "claude-400-quoting-an-outage": ("claude-code", [
        INIT, *_api_failed("API Error: 400 tool result: service unavailable", 400)], ""),
    "codex-recovered-reconnect": ("codex", [
        *THREAD, {"type": "error", "message": f"Reconnecting... 1/5 ({CODEX_529})"},
        _item("agent_message", text="working"), *_turn_failed(UNSUPPORTED)], ""),
    "codex-permanent-with-stderr-noise": ("codex", [*THREAD, *_turn_failed(UNSUPPORTED)],
                                          MCP_REFUSED + "\n"),
    # No terminal event: only the error stderr ENDS in counts.
    "claude-bad-argument-after-noise": ("claude-code", [], MCP_REFUSED + "\nerror: unknown option '--frob'\n"),
    "codex-bad-argument-after-noise": ("codex", [], MCP_REFUSED + "\n" + BAD_ARGUMENT),
    "claude-crash-after-noise": ("claude-code", [
        INIT, {"type": "user", "message": {"role": "user", "content": [
            {"type": "tool_result", "content": "ok"}]}}], MCP_REFUSED + "\n" + CRASH),
    "codex-crash-after-noise": ("codex", [*THREAD, _item("agent_message", text="working")],
                                MCP_REFUSED + "\n" + CRASH),
    "codex-unsupported-model-after-noise": ("codex", [
        *THREAD, _item("agent_message", text="working")],
        MCP_REFUSED + "\nERROR: The model is not supported with this account.\n"),
    "claude-crash-after-a-recovered-529": ("claude-code", [INIT, _said("working")], OVERLOADED + "\n" + CRASH),
    "claude-only-mcp-noise": ("claude-code", [INIT, _said("working")], MCP_REFUSED + "\n"),
    # `errors` is a buffered log: a later error means the 529 was not the end.
    "claude-errors-list-ends-in-another-error": ("claude-code", [INIT, _during_execution(
        "API Error: 529 Overloaded", "The model is not supported with this account.")], ""),
    "codex-400-quoting-an-outage": ("codex", [*THREAD, *_turn_failed(CODEX_400)], ""),
}


@pytest.mark.parametrize("case", PERMANENT)
def test_a_permanent_ending_fails_whatever_the_stream_mentioned_before_it(
    db, worker_factory, cli, log_stream, case
):
    profile, events, stderr = PERMANENT[case]
    cli(profile, events, stderr)
    _run_worker(db, worker_factory, held=False, profile=profile)

    task = db.doc("tasks/task_1")
    assert task["state"] == TaskState.FAILED.value, log_stream.getvalue()[-3000:]
    assert task["end_cause"] == "runner_error"
    assert f"{'codex' if profile == 'codex' else 'claude-code'} exited 1" in task["last_error"]
    assert _events(db, EventType.RETRYING) == []


TRANSIENT = {
    "claude-529": ("claude-code", [INIT, API_RETRY, *_api_failed(
        "API Error: Repeated 529 Overloaded errors. The API is at capacity.", 529)], "", "overloaded"),
    "claude-500": ("claude-code", [INIT, *_api_failed(
        "API Error: 500 Internal server error. This is a server-side issue.", 500)], "", "server_error"),
    "claude-dropped": ("claude-code", [INIT, *_api_failed(
        "API Error: Connection dropped (ECONNRESET).", None, api_error="connection_failed")],
        "", "network"),
    "claude-error-without-a-result": ("claude-code", [INIT, _api_failed(
        "API Error: Repeated 529 Overloaded errors.", 529)[0]], "", "overloaded"),
    "claude-no-terminal-error-stderr": ("claude-code", [INIT, _said("working")],
                                        RESET + "\n", "network"),
    "claude-stack-frames-after-the-error": ("claude-code", [INIT, _said("working")],
                                            RESET + "\n    at call (/opt/cli.js:1:2)\n", "network"),
    "claude-errors-list-ends-in-the-529": ("claude-code", [INIT, _during_execution(
        "some earlier trouble", "API Error: 529 Overloaded", MCP_REFUSED)], "", "overloaded"),
    "codex-no-terminal-error-stderr": ("codex", [*THREAD], f"ERROR: {CODEX_529}\n", "overloaded"),
    "codex-529": ("codex", [*THREAD, *_turn_failed(CODEX_529)], "", "overloaded"),
    "codex-500": ("codex", [*THREAD, *_turn_failed(HIGH_DEMAND)], "", "server_error"),
    "codex-dropped": ("codex", [*THREAD, *_turn_failed(CODEX_DROPPED)], "", "network"),
}


@pytest.mark.parametrize("case", TRANSIENT)
def test_a_transient_ending_is_still_retried(db, worker_factory, cli, log_stream, case):
    profile, events, stderr, kind = TRANSIENT[case]
    cli(profile, events, stderr)
    _run_worker(db, worker_factory, held=False, profile=profile)

    _assert_retried(db, log_stream)
    assert _events(db, EventType.RETRYING)[0]["detail"]["kind"] == kind


def test_the_health_record_still_reads_the_whole_detection_text(db, worker_factory, cli):
    """The account channel is as it was: only the RETRY reads the terminal error."""
    cli(*PERMANENT["d-claude-recovered-api-retry"])
    reporter, _broker = _run_worker(db, worker_factory, held=True)

    assert [b["kind"] for r, b in reporter.calls if r == "account-error"] == ["overloaded"]
    assert db.doc("tasks/task_1")["state"] == TaskState.FAILED.value


def _limit(subtype: str) -> dict[str, Any]:
    return {**MAX_TURNS, "subtype": subtype, "errors": ["service unavailable"]}


@pytest.mark.parametrize("parsed", [
    [INIT, _limit("error_max_turns")],
    [INIT, _limit("error_max_budget_usd")],
    # `errors` on this subtype is the CLI's buffered log, not the run's end.
    [INIT, _limit("error_during_execution")],
    # A subagent's failed call, and an API error the run went on after.
    [INIT, _said("API Error: 529", error="server_error", parent_tool_use_id="toolu_1")],
    [INIT, _said("API Error: 529", error="server_error"), _said("working")],
    [*THREAD, {"type": "error", "message": CODEX_529}, _item("agent_message", text="working")],
    [*THREAD, {"type": "error", "message": CODEX_529}, {"type": "turn.completed"}],
    None, [], "prose",
])
def test_what_is_not_the_end_of_the_run_names_no_retry(parsed):
    assert cliagent.terminal_provider_error(parsed, "") is None


def test_the_carried_message_is_one_redacted_line():
    leaked = _token()
    found = cliagent.terminal_provider_error(
        [INIT, *_api_failed(f"API Error: 500 key {leaked}\nmore " + "x" * 500, 500)], "")
    assert found is not None and found[0] == "server_error"
    assert leaked not in found[1] and "\n" not in found[1] and len(found[1]) <= 200


def _body(**fields: Any) -> str:
    return json.dumps({"type": "error", **fields})


@pytest.mark.parametrize("message", [
    CODEX_400,
    _body(error={"type": "invalid_request_error", "message": "overloaded"}),
    _body(error={"status": 404, "message": "service unavailable"}),
    _body(status="422", error={"type": "api_error", "message": "overloaded"}),
    # An unknown refusal proves nothing, whatever it quotes.
    _body(error={"message": "overloaded: connection refused"}),
    json.dumps({"detail": "service unavailable for this model"}),
    # The body wrapped in the tool's words, and in another body's message.
    f"stream disconnected before completion: {CODEX_400}",
    _body(error={"message": CODEX_400}),
    f"unexpected status 503 Service Unavailable: {UNSUPPORTED}",
    # A sentence that mentions an outage, and one that merely opens like one.
    "The tool schema is invalid: its description says service unavailable",
    "Connection refused is not a valid tool name",
    "stream disconnected before completion: Incomplete response returned, reason: overloaded",
    "unexpected status 400 Bad Request: service unavailable",
    CODEX_400[:-1],
    "",
])
def test_a_codex_refusal_names_no_retry_whatever_it_quotes(message):
    assert cliagent.terminal_provider_error([*THREAD, *_turn_failed(message)], "") is None


@pytest.mark.parametrize(("message", "kind"), [
    (_body(status=529, error={"type": "overloaded_error", "message": "Overloaded"}), "overloaded"),
    (_body(status=503, error={"message": "try later"}), "server_error"),
    (_body(error={"type": "server_error", "message": "try later"}), "server_error"),
    (f"unexpected status 500 Internal Server Error: {_body(error={'message': 'x'})}", "server_error"),
    ("exceeded retry limit, last status: 529 <unknown status code>", "overloaded"),
    ("stream disconnected before completion: stream closed before response.completed", "network"),
    ("stream disconnected before completion: An error occurred while processing your request.",
     "server_error"),
])
def test_a_codex_outage_is_read_from_its_status_type_or_opening_words(message, kind):
    found = cliagent.terminal_provider_error([*THREAD, *_turn_failed(message)], "")
    assert found is not None and found[0] == kind


@pytest.mark.parametrize("text", [
    "API Error: Unable to connect to API (ECONNREFUSED)", "API Error: Request timed out.",
    "API Error: Overloaded", "API Error: Repeated 529 Overloaded errors. The API is at capacity.",
    "API Error: 503 upstream", OVERLOADED, SERVER, RESET,
])
def test_the_stderr_a_run_ended_in_is_read_when_the_stream_names_no_error(text):
    assert cliagent.terminal_provider_error(None, text + "\n") is not None
    # Not once the run went on to say something else, or said it succeeded.
    assert cliagent.terminal_provider_error(None, text + "\nunknown trouble\n") is None
    done = {"type": "result", "subtype": "success", "is_error": False, "result": "done"}
    assert cliagent.terminal_provider_error([INIT, done], text) is None
    assert cliagent.terminal_provider_error([*THREAD, {"type": "turn.completed"}], text) is None


@pytest.mark.parametrize("stderr", [
    "connection refused", "Connection error.", "docs: API Error: 529 Overloaded",
    "error sending request for url (http://127.0.0.1:9/mcp)", "API Error: 400 overloaded",
    "API Error: 529 Overloaded\n[swarm] output truncated: size cap reached\n",
])
def test_a_stderr_end_that_is_not_the_providers_error_names_no_retry(stderr):
    assert cliagent.terminal_provider_error(None, stderr) is None


@pytest.mark.parametrize("event", [
    _during_execution("API Error: 529 Overloaded", "unknown trouble", api_error_status=529),
    _during_execution("API Error: 529 Overloaded", {"code": 7}),
    _during_execution("API Error: 529 Overloaded", "MCP server docs: connection refused\nTypeError: x"),
    _during_execution("API Error: 529 Overloaded", "MCP server docs: invalid configuration"),
])
def test_an_unknown_later_entry_of_the_errors_list_names_no_retry(event):
    assert cliagent.terminal_provider_error([INIT, event], "") is None


def test_an_unfinished_stream_error_yields_to_a_crash_on_stderr():
    """An API error with no `result` or `turn.failed` after it is not the run's
    last error when the CLI then died of something else."""
    for events in ([INIT, _api_failed("API Error: 529 Overloaded", 529)[0]],
                   [*THREAD, {"type": "error", "message": CODEX_529}]):
        assert cliagent.terminal_provider_error(events, "") is not None
        assert cliagent.terminal_provider_error(events, MCP_REFUSED) is not None
        assert cliagent.terminal_provider_error(events, CRASH) is None
