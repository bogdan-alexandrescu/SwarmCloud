"""The live gate's and the runners' handlers that used to swallow silently (issue 54).

Issue 54 reviews every broad handler that neither logs, re-raises nor uses
what it caught. In the live gate and the runner hooks most stay silent with a
reason written in the handler (a CLI hook whose stdout is a protocol, a close
of what is already gone, a poll loop). None of these handlers' defaults is
read as an answer that cannot be told apart from a failure: an unread page is
{}, an unread counter None (printed as such), an unread cookie jar None (not
signed in: fail closed), an unread page address "" (not secure: fail closed).
So nothing here changed what it returns; these LOG a failure nobody saw:

  * the gate's OOM-kill counter and a page's address and title (`LiveGate`);
  * the controlled page's re-check (`CdpProxy._recheck_page`);
  * the QA sign-in's cookie read and typing into its form (`SignIn`), by
    exception type only, never its text: it could carry what was typed;
  * the runner's Jev client (`cliagent._jev_client`) and the Jev launcher's
    profile secret names (`jev_launch.secret_env_names`), by type only.

No credentials, no network.
"""

from __future__ import annotations

import asyncio
import logging
from types import SimpleNamespace
from typing import Any

from agent_worker.livegate import __main__ as gate_main
from agent_worker.livegate import qatarget
from agent_worker.livegate.cdpproxy import CdpProxy
from agent_worker.runners import cliagent, jev_launch


class Boom(RuntimeError):
    pass


def _boom(*_args: Any, **_kwargs: Any) -> Any:
    raise Boom("the text may carry what was typed")


async def _aboom(*_args: Any, **_kwargs: Any) -> Any:
    raise Boom("the text may carry what was typed")


def test_an_unread_oom_counter_is_none_and_logged(caplog):
    gate = SimpleNamespace(deps=SimpleNamespace(oom_kills=_boom))
    with caplog.at_level(logging.INFO, logger="agent_worker.livegate"):
        assert gate_main.LiveGate._oom_kills(gate) is None
    assert "OOM-kill counter did not read (Boom)" in caplog.text


def test_an_unread_page_is_empty_and_logged(caplog):
    gate = SimpleNamespace(proxy=SimpleNamespace(call=_aboom), wiped=False, browser_closed=False)
    with caplog.at_level(logging.INFO, logger="agent_worker.livegate"):
        assert asyncio.run(gate_main.LiveGate._page_info(gate, "T1")) == {}
    assert "address and title did not read (Boom)" in caplog.text
    assert "may carry" not in caplog.text


def test_an_unread_controlled_page_is_logged(caplog):
    proxy = SimpleNamespace(_url=_aboom, _controlled="another", _granted_blank=False)
    with caplog.at_level(logging.INFO, logger="agent_worker.livegate.cdpproxy"):
        asyncio.run(CdpProxy._recheck_page(proxy, "T1", False))
    assert "controlled page's address did not read (Boom)" in caplog.text


class _Cdp:
    """Focus answers yes; every other method fails."""

    async def call(self, method: str, params: Any = None, session: Any = None) -> Any:
        if method == "Runtime.evaluate":
            return {"result": {"value": True}}
        raise Boom("the text may carry what was typed")


def _sign_in() -> qatarget.SignIn:
    return qatarget.SignIn(_Cdp(), qatarget.QaTarget(lambda e, f: None))


def test_a_failed_typing_is_false_and_logged_by_type_only(caplog):
    with caplog.at_level(logging.INFO, logger=qatarget.log.name):
        assert asyncio.run(_sign_in()._type("#user", "input", "secret-typed")) is False
    assert "typing into the login form failed (Boom)" in caplog.text
    assert "secret-typed" not in caplog.text and "may carry" not in caplog.text


def test_an_unread_cookie_jar_is_none_and_logged(caplog):
    with caplog.at_level(logging.INFO, logger=qatarget.log.name):
        assert asyncio.run(_sign_in()._session_cookies()) is None
    assert "session cookies did not read (Boom)" in caplog.text


def test_a_jev_client_that_fails_to_load_is_none_and_logged(monkeypatch, capsys):
    from agent_worker.judge import attempt

    monkeypatch.setattr(attempt, "load", _boom)
    spec = SimpleNamespace(name="claude-code", key_env="K", alt_key_envs=())
    assert cliagent._jev_client(spec) is None
    err = capsys.readouterr().err
    assert "jev did not start" in err and "Boom" in err
    assert "may carry" not in err


def test_profile_secret_names_that_fail_to_load_are_said_on_stderr(monkeypatch, capsys):
    import swarm_common.profiles as profiles

    monkeypatch.setattr(profiles, "RUNNER_PROFILES", SimpleNamespace(get=_boom))
    names = jev_launch.secret_env_names({jev_launch.PROFILE_ENV: "some-profile"})
    assert names == ""
    captured = capsys.readouterr()
    assert "profile's secret names did not load (Boom)" in captured.err
    assert captured.out == ""
    assert "may carry" not in captured.err

