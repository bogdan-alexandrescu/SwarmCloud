"""Every start of the claude-code CLI says the account switch is intended.

From 2.1.341 `claude -p` stops before continuing a session that another
account or API key started, unless told the switch is intended with
`--allow-account-switch` or `CLAUDE_CODE_DISABLE_ACCOUNT_DIALOG=1`. The worker
continues sessions under another pool account on purpose: the swap at a turn
boundary, the runner's own finish, wrap-up, repair and pre-publish resumes, the
answered-question resume and a next attempt's resume after a checkpoint. So the
claude-code runner puts the variable -- never the flag, which 2.1.330 refuses --
into the environment it builds for the CLI (`claude_code.ACCOUNT_SWITCH_ENV`).
These pin:

  * the CLI's environment carries it on a first start, on a resume after a
    move, and on both runs of a real two-run swap through the worker;
  * the codex runner's does not;
  * a value in the worker's environment or the caller's input is not what
    reaches the CLI: the platform's "1" is.

These run the real runners against a fake CLI that records what it was given.

MUTATION: drop `ACCOUNT_SWITCH_ENV: "1"` from `claude_code.body`'s `env` ->
every claude-code assertion here is red.
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path

from agent_worker.errors import ExitCode
from agent_worker.runners import claude_code, cliagent, codex

import test_swap_runs
from test_account_hot_swap import FakeBroker
from test_codex_session_resume import _anthropic_key, _ctx, _openai_key

VAR = "CLAUDE_CODE_DISABLE_ACCOUNT_DIALOG"

#: A claude/codex stand-in: records argv and whether (and how) the variable was
#: set in `$HOME/runs.jsonl`, then succeeds naming `$HOME/session`.
FAKE_CLI = r'''#!/usr/bin/env python3
import json, os, pathlib, sys
home = pathlib.Path(os.environ["HOME"])
sys.stdin.read()
with (home / "runs.jsonl").open("a") as f:
    f.write(json.dumps({"argv": sys.argv[1:], "switch": os.environ.get(VAR)}) + "\n")
session = (home / "session").read_text().strip()
if sys.argv[1:2] == ["exec"]:
    print("done")
    sys.exit(0)
print(json.dumps({"type": "system", "subtype": "init", "session_id": session}), flush=True)
print(json.dumps({"type": "result", "subtype": "success", "is_error": False,
                  "session_id": session, "result": "done"}))
'''.replace("VAR", repr(VAR))


def _install(tmp_path: Path, monkeypatch, bin_env: str, session: str):
    ctx = _ctx(tmp_path)
    cli = tmp_path / "fake-cli"
    cli.write_text(FAKE_CLI)
    cli.chmod(0o755)
    monkeypatch.setenv(bin_env, str(cli))
    (ctx.work_dir / "session").write_text(session)
    for name in (
        "CLAUDE_CODE_ARGS", "CODEX_ARGS", "CLAUDE_CODE_OAUTH_TOKEN", "MODEL", VAR,
        "SWARM_CHILDREN", "SWARM_GIT", cliagent.ACCOUNT_STREAM_ENV, cliagent.ACCOUNT_MOVE_ENV,
        cliagent.RESUME_SESSION_ENV, cliagent.RESUME_REASON_ENV, cliagent.SESSION_FILE_ENV,
    ):
        monkeypatch.delenv(name, raising=False)
    return ctx


def _runs(ctx) -> list[dict]:
    path = ctx.work_dir / "runs.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def test_the_platform_constant_is_the_clis_documented_variable():
    assert claude_code.ACCOUNT_SWITCH_ENV == VAR


def test_a_first_claude_code_start_carries_the_switch(tmp_path, monkeypatch):
    ctx = _install(tmp_path, monkeypatch, "CLAUDE_CODE_BIN", str(uuid.uuid4()))
    monkeypatch.setenv("ANTHROPIC_API_KEY", _anthropic_key())

    claude_code.body(ctx)

    (run,) = _runs(ctx)
    assert "--resume" not in run["argv"]
    assert run["switch"] == "1"
    # The variable, never the flag: 2.1.330 refuses an unknown flag.
    assert "--allow-account-switch" not in run["argv"]


def test_a_resume_after_an_account_move_carries_the_switch(tmp_path, monkeypatch):
    session = str(uuid.uuid4())
    ctx = _install(tmp_path, monkeypatch, "CLAUDE_CODE_BIN", session)
    monkeypatch.setenv("ANTHROPIC_API_KEY", _anthropic_key())
    monkeypatch.setenv(cliagent.RESUME_SESSION_ENV, session)
    monkeypatch.setenv(cliagent.RESUME_REASON_ENV, cliagent.RESUME_MOVED)

    claude_code.body(ctx)

    (run,) = _runs(ctx)
    assert run["argv"][run["argv"].index("--resume") + 1] == session
    assert run["switch"] == "1"
    assert "--allow-account-switch" not in run["argv"]


def test_the_codex_runner_does_not_set_it(tmp_path, monkeypatch):
    ctx = _install(tmp_path, monkeypatch, "CODEX_BIN", str(uuid.uuid4()))
    monkeypatch.setenv("OPENAI_API_KEY", _openai_key())
    # Not even when the worker's own environment holds it.
    monkeypatch.setenv(VAR, "1")

    codex.body(ctx)

    (run,) = _runs(ctx)
    assert run["switch"] is None


def test_a_caller_or_environment_value_is_not_what_reaches_the_cli(tmp_path, monkeypatch):
    ctx = _install(tmp_path, monkeypatch, "CLAUDE_CODE_BIN", str(uuid.uuid4()))
    monkeypatch.setenv("ANTHROPIC_API_KEY", _anthropic_key())
    monkeypatch.setenv(VAR, "0")
    ctx.payload = {"prompt": "do the work", "env": {VAR: "0"}, VAR: "0"}

    claude_code.body(ctx)

    (run,) = _runs(ctx)
    assert run["switch"] == "1"


# -- a real swap through the worker -------------------------------------------

#: test_swap_runs's fake CLI, recording the variable beside each run's resume.
SWAP_CLI = test_swap_runs.FAKE_CLI.replace(
    'f.write(json.dumps({"resume": resume}) + "\\n")',
    f'f.write(json.dumps({{"resume": resume, "switch": os.environ.get({VAR!r})}}) + "\\n")',
    1,
)


def test_both_runs_of_an_account_swap_carry_the_switch(
    db, worker_factory, tmp_path, monkeypatch, log_stream
):
    assert SWAP_CLI != test_swap_runs.FAKE_CLI
    binary = tmp_path / "fake-claude"
    plan = tmp_path / "plan"
    plan.mkdir()
    binary.write_text(SWAP_CLI.replace("PLAN_DIR", repr(str(plan)), 1))
    binary.chmod(0o755)
    monkeypatch.setenv("CLAUDE_CODE_BIN", str(binary))
    monkeypatch.delenv("CLAUDE_CODE_ARGS", raising=False)
    monkeypatch.delenv(VAR, raising=False)

    code, summary = test_swap_runs._run(
        db, worker_factory, tmp_path, FakeBroker(), modes=["exhaust", "finish"])

    assert code == ExitCode.OK, log_stream.getvalue()[-3000:]
    assert [r["after_swap"] for r in summary["runs"]] == [False, True]
    runs = [json.loads(line) for line in (plan / "runs.jsonl").read_text().splitlines()]
    assert len(runs) == 2
    assert runs[0]["resume"] is None and runs[1]["resume"], runs
    assert [r["switch"] for r in runs] == ["1", "1"]
