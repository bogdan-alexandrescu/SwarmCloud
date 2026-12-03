"""Issue 54, step 5: swarm-api's remaining silent broad handlers.

The review of the last silent broad handlers in swarm-api found two whose
default a caller read as an answer; each is held here.

  * The QA-identity front-door guard (`auth.qa_origin_refused`) answered
    "not the QA account" for ANY verifier failure, so a cross-origin write
    from the QA account passed the guard whenever the verifier faulted here
    (a certificate fetch, say) and recovered before authentication verified
    again. A rejected assertion (AuthError) is still "not the QA account";
    any other fault now propagates and fails the request.
  * The search key (`search.SecretManagerKey.read`) read a payload that is
    not UTF-8 as "", and "" as `KEY_EMPTY`: a broken key was reported as an
    empty one. It is now `KEY_ERROR`, saying it is not UTF-8.

The rest of the step's handlers log, or keep their silence with a reason
written in the handler; two of the logging ones are pinned here too.

No cloud credentials, no emulator, no network; every secret-shaped value is
built at runtime.
"""

from __future__ import annotations

import logging
import secrets
from types import SimpleNamespace
from typing import Any

import pytest

from swarm_common.identity import AuthError

from swarm_api import failuredigest
from swarm_api.auth import qa_origin_refused
from swarm_api.search import KEY_EMPTY, KEY_ERROR, KeyUnavailable, SecretManagerKey

QA = "qa-console" + "@" + "qa-project.iam.gserviceaccount.com"
CONSOLE = "https://console.example.com"
SETTINGS = SimpleNamespace(qa_identity_console_account=QA, console_url=CONSOLE)


class _Iap:
    configured = True

    def __init__(self, outcome: Any) -> None:
        self.outcome = outcome

    def verify(self, assertion: str) -> dict[str, Any]:
        if isinstance(self.outcome, BaseException):
            raise self.outcome
        return dict(self.outcome)


def _refused(iap: _Iap) -> bool:
    # Not JWT-shaped, so the guard has no unverified claim to pass it over on.
    return qa_origin_refused(SETTINGS, iap, method="POST", origin="https://elsewhere.example",
                             assertion="iap-" + secrets.token_hex(8))


def test_a_qa_write_from_another_origin_is_refused() -> None:
    assert _refused(_Iap({"email": QA})) is True


def test_a_rejected_assertion_is_not_the_qa_account() -> None:
    assert _refused(_Iap(AuthError("IAP assertion verification failed"))) is False


def test_a_verifier_fault_is_not_read_as_not_the_qa_account() -> None:
    # Before: any exception answered False, and the write went on past the
    # guard. Now the fault fails the request instead.
    with pytest.raises(ConnectionError):
        _refused(_Iap(ConnectionError("certificate fetch failed")))


class _Payload:
    def __init__(self, data: bytes) -> None:
        self.payload = SimpleNamespace(data=data)


class _Versions:
    def __init__(self, data: bytes) -> None:
        self.data = data

    def access_secret_version(self, request: dict[str, Any]) -> _Payload:
        return _Payload(self.data)


def _read(data: bytes) -> KeyUnavailable | str:
    key = SecretManagerKey("test-project", "search-key", client=_Versions(data))
    try:
        return key.read()
    except KeyUnavailable as exc:
        return exc


def test_a_key_that_is_not_utf8_is_not_reported_as_empty() -> None:
    outcome = _read(b"\xff\xfe" + secrets.token_bytes(4) + b"\xff")
    assert isinstance(outcome, KeyUnavailable)
    assert outcome.kind == KEY_ERROR, outcome.kind
    assert "UTF-8" in str(outcome)


def test_an_empty_key_is_still_empty_and_a_good_key_is_read() -> None:
    empty = _read(b"  \n")
    assert isinstance(empty, KeyUnavailable) and empty.kind == KEY_EMPTY
    value = secrets.token_hex(12)
    assert _read(value.encode("utf-8") + b"\n") == value


def test_a_failed_digest_read_is_logged_by_type_only(caplog) -> None:
    hidden = secrets.token_hex(12)

    def broken() -> str:
        raise RuntimeError(hidden)

    with caplog.at_level(logging.WARNING, logger=failuredigest.__name__):
        assert failuredigest._safe(broken) is None
    assert "RuntimeError" in caplog.text
    assert hidden not in caplog.text
