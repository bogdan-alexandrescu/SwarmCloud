# source-text: contract - the silent-except review is a property of the handlers' source: which broad handlers swallow silently and whether each says why in a comment
"""Every broad handler under apps/ that swallows silently says why (issue 54).

Issue 54's first item selected ruff's BLE001, S110 and S112 and marked every
existing site inline, so only a NEW silent broad except fails CI. Its second
item is a review of the old ones: a handler that catches bare `except`,
`Exception` or `BaseException` (alone or in a tuple) and whose body has no
`raise`, no use of the bound exception and no logging call hides a failure from
everyone, and a caller that reads its default (None, False, 0, '', {}, []) as
an answer cannot tell "failed" from "no". Each such handler is fixed (narrowed,
or made to return an outcome the caller can tell apart), made to log, or kept
with a comment inside the handler saying why swallowing is right.

ruff cannot hold that result: its markers say a site was seen, not that the
silence was reasoned about. So this guard walks the AST itself and reads
comments with `tokenize`. A silent handler in a reviewed file needs a comment
between its `except` line and its last line that is more than a noqa marker.
UNREVIEWED lists the files the review has not reached yet; each review step
removes the files it finished, and a file listed there must still hold a
silent handler, so the list cannot go slack. HELD names a file another live
lane owns, with the issue that holds it.

Standard library only, offline; it reads source code, never docs prose.
"""

from __future__ import annotations

import ast
import io
import re
import textwrap
import tokenize
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
APPS = REPO / "apps"

#: The logging calls that make a handler not silent: a call whose attribute or
#: name is one of these, or starts with "log" or "_log".
LOG_CALLS = frozenset(
    {"debug", "info", "warning", "warn", "error", "exception", "critical", "log", "print"}
)

#: Files held by another live lane; their handlers are reviewed when it lands.
HELD = {"apps/agent-worker/agent_worker/prepublish.py": "issue 472"}

#: Files whose silent handlers have not been reviewed yet. Each review step of
#: issue 54 removes the files it finished; never add to it.
UNREVIEWED = (
    "apps/agent-worker/agent_worker/browser_login.py",
    "apps/agent-worker/agent_worker/buildinfo.py",
    "apps/agent-worker/agent_worker/children.py",
    "apps/agent-worker/agent_worker/contextpack/__init__.py",
    "apps/agent-worker/agent_worker/contextpack/rank.py",
    "apps/agent-worker/agent_worker/contextpack/tasktype.py",
    "apps/agent-worker/agent_worker/egress.py",
    "apps/agent-worker/agent_worker/egress_ticket.py",
    "apps/agent-worker/agent_worker/finishwake.py",
    "apps/agent-worker/agent_worker/judge/poststeps.py",
    "apps/agent-worker/agent_worker/livegate/__main__.py",
    "apps/agent-worker/agent_worker/livegate/cdpproxy.py",
    "apps/agent-worker/agent_worker/livegate/device.py",
    "apps/agent-worker/agent_worker/livegate/egress.py",
    "apps/agent-worker/agent_worker/livegate/qatarget.py",
    "apps/agent-worker/agent_worker/livegate/session.py",
    "apps/agent-worker/agent_worker/livegate/tabs.py",
    "apps/agent-worker/agent_worker/metrics.py",
    "apps/agent-worker/agent_worker/post_verdict.py",
    "apps/agent-worker/agent_worker/procman.py",
    "apps/agent-worker/agent_worker/qa_identity.py",
    "apps/agent-worker/agent_worker/qa_target.py",
    "apps/agent-worker/agent_worker/runners/budget_note_hook.py",
    "apps/agent-worker/agent_worker/runners/cliagent.py",
    "apps/agent-worker/agent_worker/runners/gate_wait_hook.py",
    "apps/agent-worker/agent_worker/runners/graph_hint_hook.py",
    "apps/agent-worker/agent_worker/runners/guards_repeat_hook.py",
    "apps/agent-worker/agent_worker/runners/jev_launch.py",
    "apps/agent-worker/agent_worker/runners/question_bridge.py",
    "apps/agent-worker/agent_worker/runners/stdin_hook.py",
    "apps/agent-worker/agent_worker/scratchusage.py",
    "apps/agent-worker/agent_worker/startup.py",
    "apps/agent-worker/agent_worker/verdict.py",
    "apps/jev-client/swarm_jev/client.py",
    "apps/quota-broker/quota_broker/oauth.py",
    "apps/reconciler/reconciler/checkpoints.py",
    "apps/reconciler/reconciler/finishwake.py",
    "apps/reconciler/reconciler/repair.py",
    "apps/scheduler/scheduler/main.py",
    "apps/swarm-api/swarm_api/approvals.py",
    "apps/swarm-api/swarm_api/auth.py",
    "apps/swarm-api/swarm_api/awaitinput.py",
    "apps/swarm-api/swarm_api/brokerclient.py",
    "apps/swarm-api/swarm_api/children.py",
    "apps/swarm-api/swarm_api/cronexpr.py",
    "apps/swarm-api/swarm_api/delegation.py",
    "apps/swarm-api/swarm_api/failuredigest.py",
    "apps/swarm-api/swarm_api/forge.py",
    "apps/swarm-api/swarm_api/forge_installation.py",
    "apps/swarm-api/swarm_api/forgeapp.py",
    "apps/swarm-api/swarm_api/forgewrite.py",
    "apps/swarm-api/swarm_api/gittokens.py",
    "apps/swarm-api/swarm_api/groups.py",
    "apps/swarm-api/swarm_api/judgment.py",
    "apps/swarm-api/swarm_api/live.py",
    "apps/swarm-api/swarm_api/main.py",
    "apps/swarm-api/swarm_api/notifications.py",
    "apps/swarm-api/swarm_api/outcomes.py",
    "apps/swarm-api/swarm_api/routes/accounts.py",
    "apps/swarm-api/swarm_api/routes/admin.py",
    "apps/swarm-api/swarm_api/routes/last_admin.py",
    "apps/swarm-api/swarm_api/routes/live.py",
    "apps/swarm-api/swarm_api/routes/people.py",
    "apps/swarm-api/swarm_api/routes/plugin_catalogue.py",
    "apps/swarm-api/swarm_api/routes/runs.py",
    "apps/swarm-api/swarm_api/routes/setup.py",
    "apps/swarm-api/swarm_api/schedtypes/pr_shepherd.py",
    "apps/swarm-api/swarm_api/search.py",
    "apps/swarm-api/swarm_api/voice/readback.py",
    "apps/swarm-api/swarm_api/voice/speech_relay.py",
    "apps/swarm-egress/swarm_egress/server.py",
    "apps/swarm-install/swarm_install/doctor.py",
    "apps/swarm-install/swarm_install/engine.py",
    "apps/swarm-install/swarm_install/remains.py",
    "apps/swarm-install/swarm_install/steps/__init__.py",
    "apps/swarm-install/swarm_install/steps/edge.py",
    "apps/swarm-install/swarm_install/steps/identity.py",
    "apps/swarm-install/swarm_install/upgrade.py",
    "apps/swarm-install/swarm_install/verbs/install.py",
    "apps/swarm-live/swarm_live/rendezvous.py",
    "apps/swarm-mcp/swarm_mcp/details.py",
    "apps/swarm-mcp/swarm_mcp/launch.py",
    "apps/swarm-mcp/swarm_mcp/sc.py",
    "apps/swarm-mcp/swarm_mcp/server.py",
    "apps/swarm-mcp/swarm_mcp/signin.py",
    "apps/swarm-mcp/swarm_mcp/workflows.py",
    "apps/swarm-speech/swarm_speech/boot.py",
    "apps/swarm-speech/swarm_speech/server.py",
    "apps/swarm-speech/swarm_speech/telemetry.py",
    "apps/swarm-typesafe-fwd/swarm_typesafe_fwd/forwarder.py",
    "apps/swarm-typesafe-fwd/swarm_typesafe_fwd/server.py",
)


def _is_broad(node: ast.expr | None) -> bool:
    if node is None:
        return True
    if isinstance(node, ast.Tuple):
        return any(_is_broad(e) for e in node.elts)
    if isinstance(node, ast.Name):
        return node.id in ("Exception", "BaseException")
    if isinstance(node, ast.Attribute):
        return node.attr in ("Exception", "BaseException")
    return False


def _is_log_call(node: ast.Call) -> bool:
    func = node.func
    if isinstance(func, ast.Attribute):
        name = func.attr
    elif isinstance(func, ast.Name):
        name = func.id
    else:
        return False
    return name in LOG_CALLS or name.startswith(("log", "_log"))


def _is_silent(handler: ast.ExceptHandler) -> bool:
    if not _is_broad(handler.type):
        return False
    for stmt in handler.body:
        for node in ast.walk(stmt):
            if isinstance(node, ast.Raise):
                return False
            if handler.name and isinstance(node, ast.Name) and node.id == handler.name:
                return False
            if isinstance(node, ast.Call) and _is_log_call(node):
                return False
    return True


_NOQA = re.compile(r"^\s*noqa\b(?::\s*[A-Z]+[0-9]+(?:\s*,\s*[A-Z]+[0-9]+)*)?", re.IGNORECASE)


def _reason_lines(source: str) -> set[int]:
    """Lines carrying a comment that is more than a noqa marker."""
    lines: set[int] = set()
    for tok in tokenize.generate_tokens(io.StringIO(source).readline):
        if tok.type != tokenize.COMMENT:
            continue
        text = _NOQA.sub("", tok.string.lstrip("#"), count=1)
        if re.search(r"[A-Za-z]{2,}", text):
            lines.add(tok.start[0])
    return lines


def silent_handlers(source: str, filename: str = "<src>") -> list[tuple[int, bool]]:
    """(except line, has a reason comment) for every silent broad handler."""
    tree = ast.parse(source, filename)
    reasons = _reason_lines(source)
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler) and _is_silent(node):
            span = range(node.lineno, (node.end_lineno or node.lineno) + 1)
            found.append((node.lineno, any(line in reasons for line in span)))
    return sorted(found)


def _app_sources() -> list[Path]:
    paths = []
    for path in sorted(APPS.rglob("*.py")):
        rel = path.relative_to(REPO)
        if "tests" in rel.parts or "node_modules" in rel.parts or rel.parts[1] == "swarm-ui":
            continue
        paths.append(path)
    return paths


def _census() -> dict[str, list[tuple[int, bool]]]:
    census = {}
    for path in _app_sources():
        rel = path.relative_to(REPO).as_posix()
        handlers = silent_handlers(path.read_text(encoding="utf-8"), rel)
        if handlers:
            census[rel] = handlers
    return census


@pytest.fixture(scope="module")
def census() -> dict[str, list[tuple[int, bool]]]:
    return _census()


def test_the_census_reads_the_tree(census):
    # An empty census is not a pass: the walk must have found the apps.
    assert len(_app_sources()) > 100
    assert census, "no silent broad handler found anywhere: the walk read nothing"


def test_every_silent_handler_outside_the_lists_says_why(census):
    unexplained = [
        f"{rel}:{line}"
        for rel, handlers in census.items()
        if rel not in UNREVIEWED and rel not in HELD
        for line, has_reason in handlers
        if not has_reason
    ]
    assert not unexplained, (
        "a broad handler swallows silently with no reason written in it -- narrow it, "
        "log it with the module's logger, or say inside the handler why silence is right: "
        + ", ".join(unexplained)
    )


def slack_entries(unreviewed: tuple[str, ...], census: dict) -> list[str]:
    """The files in `unreviewed` that hold no silent handler any more."""
    return [rel for rel in unreviewed if rel not in census]


def test_unreviewed_never_goes_slack(census):
    assert list(UNREVIEWED) == sorted(set(UNREVIEWED)), "keep UNREVIEWED sorted, no repeats"
    missing = [rel for rel in UNREVIEWED if not (REPO / rel).is_file()]
    assert not missing, f"UNREVIEWED names files that no longer exist: {missing}"
    slack = slack_entries(UNREVIEWED, census)
    assert not slack, (
        f"these files have no silent broad handler left -- remove them from UNREVIEWED: {slack}"
    )
    assert not set(UNREVIEWED) & set(HELD)


def test_held_is_only_the_file_another_lane_owns():
    assert HELD == {"apps/agent-worker/agent_worker/prepublish.py": "issue 472"}


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        pytest.param(
            """
            try:
                x = f()
            except Exception:  # noqa: BLE001
                return None
            """,
            [(4, False)],
            id="silent-return",
        ),
        pytest.param(
            """
            try:
                f()
            except (OSError, BaseException):  # noqa: S110
                pass
            """,
            [(4, False)],
            id="silent-pass-in-a-tuple",
        ),
        pytest.param(
            """
            try:
                f()
            except:
                x = 0
            """,
            [(4, False)],
            id="silent-bare",
        ),
        pytest.param(
            """
            try:
                f()
            except Exception as exc:
                log.warning("f failed: %s", type(exc).__name__)
            """,
            [],
            id="logged",
        ),
        pytest.param(
            """
            try:
                f()
            except Exception:
                _log_failure()
            """,
            [],
            id="logged-through-a-helper",
        ),
        pytest.param(
            """
            try:
                f()
            except Exception:
                cleanup()
                raise
            """,
            [],
            id="re-raised",
        ),
        pytest.param(
            """
            try:
                f()
            except Exception as exc:
                errors.append(exc)
            """,
            [],
            id="uses-the-exception",
        ),
        pytest.param(
            """
            try:
                f()
            except ValueError:
                pass
            """,
            [],
            id="narrow",
        ),
        pytest.param(
            """
            try:
                f()
            except Exception:  # noqa: BLE001
                # The hook's stdout is a protocol: a log line would corrupt it.
                pass
            """,
            [(4, True)],
            id="commented",
        ),
        pytest.param(
            """
            try:
                f()
            except Exception:  # noqa: BLE001 -- best effort, the file may be gone
                pass
            """,
            [(4, True)],
            id="reason-after-the-marker",
        ),
        pytest.param(
            """
            try:
                f()
            except Exception:  # noqa: BLE001, S110
                pass
            # a comment after the handler is not inside it
            """,
            [(4, False)],
            id="comment-outside-the-handler",
        ),
    ],
)
def test_the_census_rules(source, expected):
    assert silent_handlers(textwrap.dedent(source)) == expected


def test_the_guard_fails_on_an_unexplained_handler_in_a_reviewed_file(tmp_path):
    # The same check the tree test makes, fed a file that is in neither list.
    src = "def f():\n    try:\n        g()\n    except Exception:  # noqa: BLE001\n        return None\n"
    assert silent_handlers(src) == [(4, False)]
    commented = src.replace("return None", "# g is optional; None means absent.\n        return None")
    assert silent_handlers(commented) == [(4, True)]


def test_a_reviewed_file_left_in_unreviewed_is_slack():
    # A file whose last silent handler was fixed drops out of the census, and
    # the same check the tree test makes then names it.
    fixed = "def f():\n    try:\n        g()\n    except ValueError:\n        return None\n"
    census = {"apps/x/still.py": [(4, False)]}
    if silent_handlers(fixed):
        census["apps/x/fixed.py"] = silent_handlers(fixed)
    assert slack_entries(("apps/x/fixed.py", "apps/x/still.py"), census) == ["apps/x/fixed.py"]
