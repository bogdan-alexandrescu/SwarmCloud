"""The small services' broad handlers after issue 54's review (step 7).

Each handler reviewed here was kept or made to log; none was given the FIX
verdict, because none returns a default its caller reads as an answer. What
these tests hold is the behaviour each verdict relies on:

    the scheduler's push decoding logs an undecodable payload by type and
    still routes the wake by its attributes (LOG)
    the speech GPU reader says once, by type, why it has no reading (LOG)
    a checkpoint manifest that cannot be read ages to None, never to a number
    the caller could act on (KEEP)
    the reconciler's finish wake answers False on a transport failure and
    never raises (KEEP)
    the reconciler's profile backend answers None, "every backend is a
    candidate", when the profile cannot be resolved (KEEP)
"""

from __future__ import annotations

import base64
import json
import logging
import sys
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from reconciler import repair
from reconciler.checkpoints import manifest_age_seconds
from reconciler.finishwake import PubSubFinishAnnouncer
from swarm_common.states import TaskState

# swarm-speech is not a workspace package (its image carries GPU libraries);
# its own tests put the app on sys.path the same way (tests/unit/speech).
_SPEECH = str(Path(__file__).resolve().parents[3] / "apps" / "swarm-speech")
if _SPEECH not in sys.path:
    sys.path.insert(0, _SPEECH)


def _envelope(data: bytes, attributes: dict[str, str]) -> dict:
    return {
        "message": {
            "data": base64.b64encode(data).decode("ascii"),
            "attributes": attributes,
            "messageId": "m-1",
        }
    }


def test_an_undecodable_push_payload_is_logged_by_type_and_routed_by_attributes(caplog):
    from scheduler.main import decode_push_envelope

    body_text = "payload-" + "x" * 12
    body = _envelope(b"\xff\xfe" + body_text.encode(), {"reason": "task_finished"})
    with caplog.at_level(logging.WARNING, logger="scheduler.main"):
        decoded = decode_push_envelope(body)

    assert decoded["reason"] == "task_finished"
    assert decoded["message_id"] == "m-1"
    [record] = [r for r in caplog.records if r.name == "scheduler.main"]
    assert record.levelno == logging.WARNING
    assert "UnicodeDecodeError" in record.getMessage()
    assert body_text not in record.getMessage()


def test_a_decodable_push_payload_logs_nothing(caplog):
    from scheduler.main import decode_push_envelope

    body = _envelope(json.dumps({"reason": "tick"}).encode(), {})
    with caplog.at_level(logging.WARNING, logger="scheduler.main"):
        assert decode_push_envelope(body)["reason"] == "tick"
    assert not [r for r in caplog.records if r.name == "scheduler.main"]


def test_the_gpu_reader_says_once_why_it_has_no_reading(monkeypatch, caplog):
    from swarm_speech.telemetry import nvml_reader

    calls = []

    def broken_init():
        calls.append("init")
        raise RuntimeError("driver/library version mismatch")

    fake = types.ModuleType("pynvml")
    fake.nvmlInit = broken_init
    monkeypatch.setitem(sys.modules, "pynvml", fake)

    read = nvml_reader()
    with caplog.at_level(logging.INFO, logger="swarm_speech.telemetry"):
        assert read() is None
        assert read() is None

    assert calls == ["init"], "a broken reader is not retried"
    records = [r for r in caplog.records if r.name == "swarm_speech.telemetry"]
    assert len(records) == 1
    assert "RuntimeError" in records[0].getMessage()
    assert "mismatch" not in records[0].getMessage()


@pytest.mark.parametrize(
    "raw",
    [b"", b"\xff", b"not json", b"[]", b"{}", b'{"created_at": "yesterday"}'],
    ids=["empty", "not-utf8", "not-json", "a-list", "no-stamp", "bad-stamp"],
)
def test_an_unreadable_manifest_has_no_age(raw):
    assert manifest_age_seconds(raw, now=datetime.now(timezone.utc)) is None


def test_a_readable_manifest_has_its_age():
    now = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)
    raw = json.dumps({"created_at": (now - timedelta(seconds=90)).isoformat()}).encode()
    assert manifest_age_seconds(raw, now=now) == 90.0


class _DeadSession:
    def post(self, *args, **kwargs):
        raise ConnectionError("connection reset by peer")


def test_a_finish_wake_that_cannot_reach_pubsub_answers_false():
    announcer = PubSubFinishAnnouncer("projects/p/topics/t", session=_DeadSession())
    assert announcer.announce(task_id="task_a", tenant_id="eng", state=TaskState.FAILED) is False


def test_an_unresolvable_profile_leaves_every_backend_a_candidate(monkeypatch):
    profile_name = next(iter(repair.RUNNER_PROFILES))

    def unresolvable(profile):
        raise KeyError(profile.resource_class)

    monkeypatch.setattr(repair, "resolve_backend", unresolvable)
    finding = SimpleNamespace(task_id="task_a")
    snapshot = SimpleNamespace(tasks={"task_a": SimpleNamespace(runner_profile=profile_name)})
    assert repair.Reconciler._profile_backend(finding, snapshot) is None
