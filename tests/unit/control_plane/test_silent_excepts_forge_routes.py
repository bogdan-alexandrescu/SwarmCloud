"""Issue 54, step 4: swarm-api's forge, git-token and route handlers.

The review of the silent broad handlers in swarm-api's forge clients, the git
token probe and the routes found two whose default a caller read as an
answer; each is held here.

  * The git-token redaction filter (`gittokens._LiteralFilter`) answered
    "pass" for a record it could not format WITHOUT masking it, so a record
    whose arguments carried the token went on unmasked, its `exc_text` too.
  * The probe's `_Forge.get` read a 200 whose body is not JSON as "no data",
    and `read_merge` reads "no data" as "no branch rule": a broken answer
    became `merge: ok`. It is now unanswered, as a 5xx is.

No cloud credentials, no emulator, no network: the forge is a fake
transport and every token-shaped value is built at runtime.
"""

from __future__ import annotations

import logging
import secrets

from swarm_api import forge
from swarm_api.gittokens import _LiteralFilter

from .test_git_token_probe import ProbeForge, checks, classic_value, key_of, run


def _unformattable(literal: str) -> logging.LogRecord:
    # "%d" with a str argument: `getMessage` raises TypeError.
    return logging.LogRecord("swarm_api.test", logging.WARNING, __file__, 1,
                             "probe answered %d", (literal,), None)


def test_a_record_the_filter_cannot_format_does_not_pass_with_the_token() -> None:
    literal = secrets.token_hex(16)
    record = _unformattable(literal)
    _LiteralFilter(literal).filter(record)
    # Logging's error path prints a broken record's msg and args raw.
    assert literal not in str(record.msg)
    assert literal not in repr(record.args)


def test_an_unformattable_records_exc_text_is_still_masked() -> None:
    literal = secrets.token_hex(16)
    record = _unformattable(literal)
    record.exc_text = f"Traceback: the request carried {literal}"
    _LiteralFilter(literal).filter(record)
    assert literal not in (record.exc_text or "")


def test_a_formattable_record_is_masked_as_before() -> None:
    literal = secrets.token_hex(16)
    record = logging.LogRecord("swarm_api.test", logging.WARNING, __file__, 1,
                               "sent %s", (literal,), None)
    assert _LiteralFilter(literal).filter(record) is True
    assert literal not in record.getMessage()
    assert "sent" in record.getMessage()


class _GarbledRules(ProbeForge):
    """GitHub as the probe sees it, but the branch-rules read answers a 200
    whose body is not JSON (a proxy's page, a truncated answer)."""

    def __call__(self, url: str, headers: dict[str, str], timeout: float) -> forge.ProbeResponse:
        answer = super().__call__(url, headers, timeout)
        if key_of(url) != "rules":
            return answer
        return forge.ProbeResponse(status=200, headers=answer.headers,
                                   body=b"<html>not the rules</html>")


def test_a_200_that_is_not_json_is_unanswered_never_no_branch_rule() -> None:
    result = run(classic_value(), _GarbledRules())
    merge = checks(result)["merge"]
    assert merge is None, merge
    assert not result.complete
    assert "not JSON" in (result.error or "")
    # The body is a forge answer: it never reaches the error text.
    assert "<html>" not in (result.error or "")


def test_a_healthy_probe_still_reads_merge_ok() -> None:
    result = run(classic_value(), ProbeForge())
    assert checks(result)["merge"].state == "ok"
    assert result.complete
