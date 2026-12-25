"""The live gate keeps the platform's Chromium alive whatever page the agent
closes (issue 683).

MEASURED 2026-12-18 on two tasks: once the agent's first real navigation let
the sweep close the launch's about:blank tab, the agent's own page was the
browser's only window. Its script did the ordinary Playwright
`pg = ctx.new_page(); ...; pg.close()`, headed Chromium closed its last window
and quit with exit code 0, three times 20 s apart, and the gate counted every
exit as a crash (live_browser_crashed).

So before the proxy forwards a `Target.closeTarget`, `Page.close` or
`Target.disposeBrowserContext` that would leave no page, it opens a
gate-owned background about:blank in the default context, and only then
forwards the close. When the blank cannot be opened, the close is refused.

The scripted Chromium here forgets a target when it is closed, so its
`Target.getTargets` is true after the sweep and after the agent's close. No
test here runs Chromium, a network or a cloud credential.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

import test_live_cdp_proxy
from test_live_cdp_proxy import FakeChromium, World, run, settle


class ClosingChromium(FakeChromium):
    """The scripted Chromium, but a closed page is gone from its target list.

    `refuse_blank` makes it answer a `Target.createTarget` of about:blank
    with an error, as a browser that cannot open a page would.
    """

    def __init__(self) -> None:
        super().__init__()
        self.refuse_blank = False

    async def send(self, message: dict[str, Any]) -> None:
        method = message["method"]
        params = message.get("params", {})
        if self.refuse_blank and method == "Target.createTarget" and params.get("url") == "about:blank":
            self.received.append(message)
            self.queue.put_nowait({"id": message["id"], "error": {"code": -32000, "message": "cannot open"}})
            return
        await super().send(message)
        if method == "Target.closeTarget":
            self._forget(params.get("targetId"))
        elif method == "Page.close":
            # World.attach_page names a page's session "S-<targetId>".
            session = message.get("sessionId") or ""
            self._forget(session[2:] if session.startswith("S-") else None)
        elif method == "Target.disposeBrowserContext":
            for target, context in list(self.targets.items()):
                if context == params.get("browserContextId"):
                    self._forget(target)

    def _forget(self, target: Any) -> None:
        self.targets.pop(target, None)
        self.urls.pop(target, None)


@pytest.fixture
def closing(monkeypatch):
    """Every World built in the test talks to a `ClosingChromium`."""
    monkeypatch.setattr(test_live_cdp_proxy, "FakeChromium", ClosingChromium)


def _launch_tab(w: World, target: str = "T-launch") -> str:
    """The tab Chromium was launched on: about:blank, nobody's."""
    w.chromium.targets[target] = "DEFAULT"
    w.chromium.urls[target] = "about:blank"
    return target


async def _navigate(w: World, session: str, target: str, url: str) -> None:
    request = await w.send("Page.navigate", {"url": url}, session)
    assert "result" in w.agent.response(request)
    w.chromium.urls[target] = url
    await settle()


async def _open_page(w: World, url: str = "about:blank", **extra: Any) -> tuple[str, str]:
    """The agent's `ctx.new_page()`: create a page and attach it."""
    created = await w.send("Target.createTarget", {"url": url, **extra})
    target = w.agent.response(created)["result"]["targetId"]
    session = await w.attach_page(target)
    return target, session


async def _only_the_agents_page(w: World) -> tuple[str, str]:
    """The issue's state: the agent opened a page and navigated it, the sweep
    closed the launch's blank tab, and the agent's page is the only one."""
    launch = _launch_tab(w)
    await w.connect()
    await w.attach_page(launch)
    mine, session = await _open_page(w)
    await _navigate(w, session, mine, "https://example.com/")
    assert launch not in w.chromium.targets
    assert list(w.chromium.targets) == [mine]
    return mine, session


def _blanks_opened(w: World) -> list[int]:
    """Indexes in what Chromium received of the proxy's own about:blank opens."""
    return [
        n for n, m in enumerate(w.chromium.received)
        if m["method"] == "Target.createTarget" and m.get("params", {}).get("url") == "about:blank"
        and m.get("params", {}).get("background") is True
    ]


def _index(w: World, method: str, **params: Any) -> int:
    for n, m in enumerate(w.chromium.received):
        if m["method"] == method and all(m.get("params", {}).get(k) == v for k, v in params.items()):
            return n
    raise AssertionError(f"{method} {params} never reached Chromium")


def _pages(w: World) -> list[str]:
    return list(w.chromium.targets)


def test_closing_the_agents_only_page_opens_a_blank_first_and_chromium_keeps_a_page(tmp_path, closing):
    async def body():
        w = World(tmp_path)
        mine, _ = await _only_the_agents_page(w)
        before = len(w.chromium.received)
        close = await w.send("Target.closeTarget", {"targetId": mine})
        blanks = [n for n in _blanks_opened(w) if n >= before]
        assert len(blanks) == 1
        assert blanks[0] < _index(w, "Target.closeTarget", targetId=mine)
        assert "result" in w.agent.response(close)
        assert mine not in _pages(w)
        assert len(_pages(w)) == 1
        assert ("cdp_last_page_kept", {"method": "Target.closeTarget"}) in w.records
        await w.chromium.stop()

    run(body)


def test_page_close_of_the_only_page_opens_a_blank_first(tmp_path, closing):
    async def body():
        w = World(tmp_path)
        mine, session = await _only_the_agents_page(w)
        before = len(w.chromium.received)
        close = await w.send("Page.close", {}, session)
        blanks = [n for n in _blanks_opened(w) if n >= before]
        assert len(blanks) == 1
        assert blanks[0] < _index(w, "Page.close")
        assert "result" in w.agent.response(close)
        assert mine not in _pages(w) and len(_pages(w)) == 1
        await w.chromium.stop()

    run(body)


def test_a_close_that_leaves_another_page_behind_opens_nothing(tmp_path, closing):
    async def body():
        w = World(tmp_path)
        mine, _ = await _only_the_agents_page(w)
        other, _ = await _open_page(w)
        before = len(w.chromium.received)
        close = await w.send("Target.closeTarget", {"targetId": other})
        assert "result" in w.agent.response(close)
        sent = [m["method"] for m in w.chromium.received[before:]]
        assert "Target.createTarget" not in sent
        assert _pages(w) == [mine]
        assert not [e for e, _ in w.records if e == "cdp_last_page_kept"]
        await w.chromium.stop()

    run(body)


def test_two_closes_back_to_back_that_together_empty_the_browser_still_leave_a_page(tmp_path, closing):
    async def body():
        w = World(tmp_path)
        mine, _ = await _only_the_agents_page(w)
        other, _ = await _open_page(w)
        before = len(w.chromium.received)
        messages = [
            {"id": 901, "method": "Target.closeTarget", "params": {"targetId": mine}},
            {"id": 902, "method": "Target.closeTarget", "params": {"targetId": other}},
        ]
        await asyncio.gather(*(w.proxy.on_agent_message(w.conn, m) for m in messages))
        await settle()
        blanks = [n for n in _blanks_opened(w) if n >= before]
        assert len(blanks) == 1
        assert all("result" in w.agent.response(i) for i in (901, 902))
        assert len(_pages(w)) == 1 and not {mine, other} & set(_pages(w))
        await w.chromium.stop()

    run(body)


def test_disposing_the_context_that_holds_every_remaining_page_opens_a_blank_first(tmp_path, closing):
    async def body():
        w = World(tmp_path)
        launch = _launch_tab(w)
        await w.connect()
        await w.attach_page(launch)
        context = w.agent.response(await w.send("Target.createBrowserContext", {}))["result"]["browserContextId"]
        mine, session = await _open_page(w, browserContextId=context)
        await _navigate(w, session, mine, "https://example.com/")
        assert _pages(w) == [mine]
        before = len(w.chromium.received)
        dispose = await w.send("Target.disposeBrowserContext", {"browserContextId": context})
        blanks = [n for n in _blanks_opened(w) if n >= before]
        assert len(blanks) == 1
        assert blanks[0] < _index(w, "Target.disposeBrowserContext", browserContextId=context)
        assert "result" in w.agent.response(dispose)
        assert len(_pages(w)) == 1 and mine not in _pages(w)
        await w.chromium.stop()

    run(body)


def test_a_close_held_while_a_person_is_in_control_is_guarded_when_it_is_released(tmp_path, closing):
    async def body():
        w = World(tmp_path)
        mine, _ = await _only_the_agents_page(w)
        await w.proxy.pause()
        close = await w.send("Target.closeTarget", {"targetId": mine})
        assert w.agent.response(close) is None
        before = len(w.chromium.received)
        await w.proxy.resume()
        await settle()
        blanks = [n for n in _blanks_opened(w) if n >= before]
        assert len(blanks) == 1
        assert blanks[0] < _index(w, "Target.closeTarget", targetId=mine)
        assert "result" in w.agent.response(close)
        assert len(_pages(w)) == 1 and mine not in _pages(w)
        await w.chromium.stop()

    run(body)


def test_when_the_blank_cannot_be_opened_the_close_is_refused_and_not_forwarded(tmp_path, closing):
    async def body():
        lines: list[dict[str, Any]] = []
        w = World(tmp_path, on_action=lines.append)
        mine, _ = await _only_the_agents_page(w)
        w.chromium.refuse_blank = True
        close = await w.send("Target.closeTarget", {"targetId": mine})
        assert [m for m in w.chromium.from_agent("Target.closeTarget") if m["params"]["targetId"] == mine] == []
        error = w.agent.response(close)["error"]["message"]
        assert error.startswith("refused by the live gate:")
        assert _pages(w) == [mine]
        assert ("cdp_method_refused", {"method": "Target.closeTarget", "cause": "last_page"}) in w.records
        assert [line for line in lines if line.get("method") == "Target.closeTarget"
                and line.get("outcome") == "refused"]
        await w.chromium.stop()

    run(body)


def test_the_blank_the_proxy_opens_is_nobodys_in_the_default_context_and_in_the_background(tmp_path, closing):
    async def body():
        w = World(tmp_path)
        mine, _ = await _only_the_agents_page(w)
        before = len(w.chromium.received)
        await w.send("Target.closeTarget", {"targetId": mine})
        opened = [m for m in w.chromium.received[before:] if m["method"] == "Target.createTarget"]
        assert len(opened) == 1
        assert opened[0]["params"] == {"url": "about:blank", "background": True}
        assert "sessionId" not in opened[0]
        (blank,) = _pages(w)
        assert w.chromium.targets[blank] == "DEFAULT"
        assert blank not in w.proxy._agent_targets
        await w.chromium.stop()

    run(body)
