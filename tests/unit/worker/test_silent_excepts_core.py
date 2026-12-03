"""The worker's core handlers that used to swallow silently (issue 54).

Issue 54 reviews every broad handler that neither logs, re-raises nor uses
what it caught. The ones here are the worker's core sites whose review changed
behaviour:

  * FIX. A named browser login whose vault read FAILED was refused as
    `browser_login_unknown` -- "no browser login named X" -- the answer for a
    login that was never saved. `Vault.read` already answers None for a login
    that is gone, so anything it raises is Secret Manager failing: it is now
    refused as `browser_login_unavailable`, the cause the gate's own failure
    already carries.
  * FIX. A review verdict whose create-only write found an object at its key
    re-read that object to tell "the same bytes again" from "someone else's",
    and a read that failed was taken as someone else's: the review failed for
    good (`verdict_exists`, not retryable) over a store outage. The read now
    propagates, and the caller retries a store that failed.
  * LOG. The egress status ask still answers False when the gate cannot
    answer, but the failure is on the attempt's log, by exception type only.

No credentials, no network.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

import pytest

from agent_worker import post_verdict
from agent_worker.browser_login import BrowserLoginRefused, SessionCarrier, plan_for
from agent_worker.egress_ticket import BrowserEgress
from agent_worker.objectstore import LocalObjectStore, ObjectStoreError

PERSONAL = "u-alice-example-com"
NOW = datetime(2026, 10, 11, 12, 0, tzinfo=timezone.utc)


class Records:
    def __init__(self) -> None:
        self.items: list[tuple[str, dict[str, Any]]] = []

    def __call__(self, kind: str, detail: Any) -> None:
        self.items.append((kind, dict(detail)))


class Gate:
    def __init__(self) -> None:
        self.ops: list[str] = []

    def call(self, op: str, args: Any) -> dict[str, Any]:
        self.ops.append(op)
        return {}


class Slots:
    def provision(self, name: str) -> None:
        return None


class BrokenVault:
    """Secret Manager failing: neither a version nor a "not found"."""

    def read(self, name: str) -> str | None:
        raise ConnectionError("secret manager unreachable")

    def write(self, name: str, payload: str) -> None:
        raise AssertionError("nothing is written on a read")


class EmptyVault(BrokenVault):
    def read(self, name: str) -> str | None:
        return None


def _login_plan() -> Any:
    return plan_for(PERSONAL, {"task_id": "t-1", "tenant_id": PERSONAL, "workflow_id": None,
                               "input": {"prompt": "check", "browser_login": "github-qa"}})


def _carrier(vault: Any, gate: Gate) -> SessionCarrier:
    return SessionCarrier(vault, gate, slots=Slots(), record=Records(), now=lambda: NOW)


def test_a_login_whose_vault_read_fails_is_unavailable_not_unknown():
    gate = Gate()
    with pytest.raises(BrowserLoginRefused) as caught:
        _carrier(BrokenVault(), gate).before_agent(_login_plan())
    assert caught.value.cause == "browser_login_unavailable"
    # The refusal names the login, never what the vault said.
    assert "unreachable" not in str(caught.value)
    assert gate.ops == []


def test_a_login_the_vault_does_not_hold_is_still_unknown():
    with pytest.raises(BrowserLoginRefused) as caught:
        _carrier(EmptyVault(), Gate()).before_agent(_login_plan())
    assert caught.value.cause == "browser_login_unknown"


class UnreadableStore(LocalObjectStore):
    """A store whose reads fail while the object is there."""

    def download_bytes(self, key: str) -> bytes:
        raise ObjectStoreError("transient read failure")


def _review() -> bytes:
    return json.dumps({"verdict": "MERGE", "sha": "a" * 40, "title": "The head is reviewed",
                       "summary": "Looks right."}).encode()


def test_a_verdict_that_cannot_be_reread_is_a_store_failure_not_someone_elses(tmp_path):
    store = UnreadableStore(tmp_path / "gcs", bucket="bucket")
    key = post_verdict.verdict_key("eng", "wf_1", "task_r")
    # An attempt that died between its write and its finish left these bytes.
    LocalObjectStore.upload_bytes(store, key, _review())
    with pytest.raises(ObjectStoreError) as caught:
        post_verdict.publish_verdict(store, key, _review())
    # Not `VerdictAlreadyPublished`: the caller fails that one for good.
    assert not isinstance(caught.value, post_verdict.VerdictAlreadyPublished)


def test_a_different_verdict_that_reads_is_still_refused(tmp_path):
    store = LocalObjectStore(tmp_path / "gcs", bucket="bucket")
    key = post_verdict.verdict_key("eng", "wf_1", "task_r")
    store.upload_bytes(key, b'{"verdict": "NOT_YET"}')
    with pytest.raises(post_verdict.VerdictAlreadyPublished):
        post_verdict.publish_verdict(store, key, _review())


class Log:
    def __init__(self) -> None:
        self.lines: list[tuple[str, str, dict[str, Any]]] = []

    def warning(self, msg: str, **kw: Any) -> None:
        self.lines.append(("warning", msg, kw))


class SilentGate:
    def call(self, op: str, args: Any) -> dict[str, Any]:
        raise ConnectionRefusedError("ctl.sock " + "x" * 8)


def test_a_gate_that_cannot_say_its_egress_route_is_logged_by_type_and_asked_again():
    log = Log()
    egress = BrowserEgress(cfg=None, logger=log)
    assert egress.wanted(SilentGate()) is False
    assert egress.proxied is None  # asked again next time
    assert [(level, kw) for level, _, kw in log.lines] == [
        ("warning", {"error": "ConnectionRefusedError"})
    ]
    assert "ctl.sock" not in repr(log.lines)
