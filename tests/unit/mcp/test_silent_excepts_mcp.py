"""The MCP bridge's broad handlers that swallow a failure (issue 54, step 6).

Every one was kept: each returns a value its caller already reads as "could
not be read" (no label, no display name, no details, `(None, None)` for the
title's workspace and submitter), never as an answer, and the SessionStart
hook's mode exits 0 with nothing on stdout because that output is the hook's
protocol. These tests pin those outcomes so a later change cannot turn one of
them into an answer or into a failed launch.
"""

from __future__ import annotations

import io

from swarm_mcp import details, launch, sc, workflows


class _Unreachable:
    """A SwarmCloud client whose every call fails, as with no network."""

    def __getattr__(self, name):
        def fail(*_args, **_kwargs):
            raise ConnectionError(f"{name}: no network")

        return fail


def test_labels_and_display_names_that_cannot_be_read_are_empty_not_a_failed_launch():
    assert details.account_labels(_Unreachable()) == {}
    assert workflows.workspace_names(_Unreachable()) == {}


def test_a_title_whose_tenant_cannot_be_read_says_not_reported():
    assert launch._submitting(_Unreachable()) == (None, None)


def test_a_workflow_whose_read_fails_has_no_details_and_the_others_keep_theirs(monkeypatch):
    def fetch(_client, workflow_id):
        if workflow_id == "wf-broken":
            raise ConnectionError("no network")
        return {"workflow": {"workflow_id": workflow_id}}

    monkeypatch.setattr(workflows, "fetch", fetch)
    got = launch._read_workflows(object(), ["wf-ok", "wf-broken"])
    assert got == {"wf-ok": {"workflow": {"workflow_id": "wf-ok"}}}


def test_the_session_start_hook_prints_nothing_and_exits_0_when_swarmcloud_cannot_answer(monkeypatch):
    def broken(*_args, **_kwargs):
        raise RuntimeError("the hook's later reads failed too")

    monkeypatch.setattr(sc, "session_start_context", broken)
    out = io.StringIO()
    code = sc.cmd_workflows(_Unreachable(), sc.build_parser().parse_args(["workflows", "--session-start"]), out)
    assert code == sc.EXIT_OK
    assert out.getvalue() == ""


def test_a_failed_read_in_the_hook_is_none_not_an_empty_listing():
    def read():
        raise ConnectionError("no network")

    assert sc._quietly(read) is None
    assert sc.own_or_project(None, "workflows", "sid", None) is None
