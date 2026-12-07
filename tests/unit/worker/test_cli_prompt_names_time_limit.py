"""A claude-code or codex step is told how long it has (archived issue 2139).

Measured 2026-10-23 by the failure-review schedule: three claude-code agents
(f-003, f-007, f-015) started the tenant's whole pytest suite in the
background and polled it with ~600 s `sleep` calls, and were killed mid-sleep
at the step's 7200 s limit (exit 137); one dependant review was cancelled
`failed_parent` (f-004). Nothing in the prompt named the limit:
`run_cli_agent` resolved it only after the prompt was built, and at the
deadline the watched loop terminates the CLI without a word to the agent.

So every prompt carries one platform line, built by `cliagent.time_limit_line`,
naming the limit in minutes and its end time in UTC, and telling the agent to
commit before then -- and not to run tests in the background and poll them
with sleep. A fresh start
with a repository has it last in the user prompt, PUBLISH_PARAGRAPH ending
claude-code's system prompt (`--append-system-prompt-file`, 2026-11-23; codex keeps
PUBLISH_PARAGRAPH last in its prompt, just after the line); one without a
repository has it last. A session resumed to wrap up
before the limit is told what is left (test_cli_wrap_up_before_deadline.py).
So is a resumed session (an account move, a credential reload) and the
finish pass, from the time left at that moment (owner decision 2026-10-28).

These run the real runner against a fake CLI that records what arrived on its
stdin. `is_limit_line` and `without_limit_line` are imported by the tests that
hold a whole prompt, so they hold this line through `time_limit_line` instead
of restating its text.

MUTATIONS: drop the line from the fresh-start path in `run_cli_agent` (the
repository and no-repository tests go red); compute it from the platform
default instead of `limits.timeout_seconds` (every "120 minutes" assertion
goes red).
"""

from __future__ import annotations

import json
import re
import secrets as pysecrets
import time
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

from agent_worker.runners import claude_code, cliagent
from agent_worker.runners.base import RunnerContext
from agent_worker.runners.limits import TIMEOUT_ENV

LIMIT_SECONDS = 7200
SESSION = "sess-" + "b2c3d4e5f6071829"
_END = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ")
_MINUTES = re.compile(r"\b(\d+) minutes?\b")


def is_limit_line(text: str) -> bool:
    """True when `text` is one `time_limit_line` output, whole. The end time
    moves with the clock, so the minutes and the end time are read back out
    of the line and it is compared with what `time_limit_line` builds for
    them."""
    ends, minutes = _END.findall(text), _MINUTES.findall(text)
    if len(ends) != 1 or len(minutes) != 1:
        return False
    end = datetime.strptime(ends[0], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    seconds = int(minutes[0]) * 60
    return text == cliagent.time_limit_line(seconds, now=end - timedelta(seconds=seconds))


def without_limit_line(prompt: str) -> str:
    """`prompt` less its last paragraph, which must be the limit line."""
    body, _, last = prompt.rstrip().rpartition("\n\n")
    assert is_limit_line(last), prompt[-800:]
    return body


def _anthropic_key() -> str:
    # Built at runtime: no credential-shaped literal in this file.
    return "sk-ant-" + "api03-" + pysecrets.token_hex(16)


def _ctx(tmp_path: Path, payload: dict, *, repo: bool) -> RunnerContext:
    work = tmp_path / "work"
    artifacts = tmp_path / "artifacts"
    work.mkdir(parents=True, exist_ok=True)
    artifacts.mkdir(parents=True, exist_ok=True)
    checkout = None
    if repo:
        checkout = work / "repo"
        checkout.mkdir()
    return RunnerContext(
        work_dir=work,
        artifacts_dir=artifacts,
        input_path=work / "input.json",
        result_path=work / "result.json",
        quota_path=work / "quota.json",
        payload=payload,
        repo_dir=checkout,
    )


#: Records each start in `$HOME/runs.jsonl`: its argv and its whole stdin.
FAKE_CLI = r'''#!/usr/bin/env python3
import json, os, pathlib, sys
home = pathlib.Path(os.environ["HOME"])
stdin = sys.stdin.read()
with (home / "runs.jsonl").open("a") as f:
    f.write(json.dumps({"argv": sys.argv[1:], "stdin": stdin}) + "\n")
print(json.dumps({"type": "system", "subtype": "init", "session_id": "SESSION"}), flush=True)
print(json.dumps({"type": "result", "subtype": "success", "is_error": False,
                  "session_id": "SESSION", "result": "All done.", "total_cost_usd": 0.1,
                  "num_turns": 1}), flush=True)
'''.replace("SESSION", SESSION)


def _install(tmp_path: Path, monkeypatch) -> None:
    cli = tmp_path / "fake-cli"
    cli.write_text(FAKE_CLI)
    cli.chmod(0o755)
    monkeypatch.setenv("CLAUDE_CODE_BIN", str(cli))
    for name in (
        "CLAUDE_CODE_ARGS", "CLAUDE_CODE_OAUTH_TOKEN", "MODEL", "SWARM_CHILDREN", "SWARM_GIT",
        cliagent.ACCOUNT_STREAM_ENV, cliagent.RESUME_SESSION_ENV, cliagent.RESUME_REASON_ENV,
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", _anthropic_key())
    # The step's limit, the way the worker hands it over: the platform ceiling
    # `resolve_limits` reads, exported from WorkerConfig.
    monkeypatch.setenv(TIMEOUT_ENV, str(LIMIT_SECONDS))


def _stdin(ctx: RunnerContext) -> str:
    path = ctx.work_dir / "runs.jsonl"
    (run,) = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    return run["stdin"]


def _run(ctx: RunnerContext) -> tuple[str, float, float]:
    before = time.time()
    claude_code.body(ctx)
    return _stdin(ctx), before, time.time()


def _assert_is_the_limit_line(paragraph: str, before: float, after: float) -> None:
    """`paragraph` is time_limit_line's output for this run: 120 minutes, and
    an end time within a few seconds of now + 7200 s."""
    (end_text,) = _END.findall(paragraph)
    end = datetime.strptime(end_text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    assert before + LIMIT_SECONDS - 5 <= end.timestamp() <= after + LIMIT_SECONDS + 5, end_text
    assert "120 minutes" in paragraph, paragraph
    started = end - timedelta(seconds=LIMIT_SECONDS)
    assert paragraph == cliagent.time_limit_line(LIMIT_SECONDS, now=started)


def test_repository_prompt_names_the_limit_before_the_publish_paragraph(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path, {"prompt": "fix it"}, repo=True)
    _install(tmp_path, monkeypatch)

    prompt, before, after = _run(ctx)

    # claude-code's PUBLISH_PARAGRAPH is a standing paragraph: it ends the
    # system prompt (`--append-system-prompt-file`, 2026-11-23), and the limit
    # line, which varies per step, ends the user prompt.
    argv = _runs(ctx)[0]["argv"]
    flag = claude_code.APPEND_SYSTEM_PROMPT_FLAG
    assert argv.count(flag) == 1, argv
    system = claude_code.appended_system_prompt(argv)
    assert system.rstrip().split("\n\n")[-1] == cliagent.PUBLISH_PARAGRAPH, system[-800:]
    assert (system + prompt).count(cliagent.PUBLISH_PARAGRAPH) == 1
    paragraphs = prompt.rstrip().split("\n\n")
    _assert_is_the_limit_line(paragraphs[-1], before, after)
    assert (system + prompt).count("120 minutes") == 1, "one limit line, not one per paragraph"


def test_prompt_without_repository_names_the_limit(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path, {"prompt": "summarise the notes"}, repo=False)
    _install(tmp_path, monkeypatch)

    prompt, before, after = _run(ctx)

    assert prompt.startswith("summarise the notes\n\n"), prompt[:200]
    assert cliagent.PUBLISH_PARAGRAPH not in prompt
    assert cliagent.PUBLISH_PARAGRAPH not in json.dumps(_runs(ctx)[0]["argv"])
    _assert_is_the_limit_line(prompt.rstrip().split("\n\n")[-1], before, after)


def test_limit_line_forbids_background_suites_polled_with_sleep():
    now = datetime(2026, 10, 23, 18, 0, 0, tzinfo=timezone.utc)
    line = cliagent.time_limit_line(LIMIT_SECONDS, now=now)

    assert "120 minutes" in line, line
    assert "2026-10-23T20:00:00Z" in line, line
    # Minutes rounded down: 7259 s is still 120 whole minutes.
    assert "120 minutes" in cliagent.time_limit_line(7259, now=now)
    lowered = line.lower()
    for phrase in ("commit", "before", "background", "sleep", "foreground"):
        assert phrase in lowered, phrase
    # ONE-PLACE (2026-11-03): the pull request's files are PUBLISH_PARAGRAPH's
    # and which tests to run is RELATED_TESTS_NOTE's; neither is restated here.
    assert "pull request" not in lowered and "related" not in lowered, line
    # A CLI that echoes the line is not misread as a 429 or a dead credential,
    # at any limit a profile is likely to carry.
    markers = (*cliagent._RATE_LIMIT_MARKERS, *cliagent._CREDENTIAL_MARKERS)
    for seconds in (600, 1800, 3600, LIMIT_SECONDS, 4 * 3600, 24 * 3600):
        text = cliagent.time_limit_line(seconds, now=now).lower()
        assert [m for m in markers if m in text] == [], seconds


# A RESUMED SESSION AND THE FINISH PASS ARE TOLD WHAT IS LEFT (archived issue 2139, owner
# decision 2026-10-28). An account move, a credential reload or a finish pass
# continues a session that was told its limit at the start, an hour ago
# perhaps; each is told again, from the time left at that moment.

T0 = datetime(2026, 10, 28, 6, 0, 0, tzinfo=timezone.utc)
MOVED_SECONDS = 2700


class _Clock:
    """The fake wall clock `cliagent.time_limit_line` reads."""

    def __init__(self) -> None:
        self.now = T0

    def install(self, monkeypatch) -> None:
        clock = self

        class _FakeDatetime(datetime):
            @classmethod
            def now(cls, tz=None):  # noqa: D401 - datetime's own signature
                return clock.now if tz is None else clock.now.astimezone(tz)

        monkeypatch.setattr(cliagent, "datetime", _FakeDatetime)


def _runs(ctx: RunnerContext) -> list[dict]:
    path = ctx.work_dir / "runs.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def test_a_resumed_session_is_told_the_time_left_at_the_resume(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path, {"prompt": "fix it"}, repo=True)
    _install(tmp_path, monkeypatch)
    clock = _Clock()
    clock.install(monkeypatch)
    claude_code.body(ctx)

    # 45 minutes later the worker restarts the runner on another account,
    # with the time left as its limit (lifecycle, archived issue 2363).
    clock.now = T0 + timedelta(seconds=MOVED_SECONDS)
    monkeypatch.setenv(TIMEOUT_ENV, str(LIMIT_SECONDS - MOVED_SECONDS))
    monkeypatch.setenv(cliagent.RESUME_SESSION_ENV, SESSION)
    monkeypatch.setenv(cliagent.RESUME_REASON_ENV, cliagent.RESUME_MOVED)
    claude_code.body(ctx)

    first, resumed = _runs(ctx)
    assert first["argv"].count("--resume") == 0 and "--resume" in resumed["argv"]
    stdin = resumed["stdin"]
    # MUTATION: send RESUME_PROMPT alone on a resume -> red (no limit line).
    assert without_limit_line(stdin) == cliagent.RESUME_PROMPT
    # MUTATION: build the resume's line from the start's limit or clock -> red.
    assert stdin.rstrip().rpartition("\n\n")[2] == cliagent.time_limit_line(
        LIMIT_SECONDS - MOVED_SECONDS, now=clock.now)
    assert "75 minutes" in stdin and "2026-10-28T08:00:00Z" in stdin, stdin


#: The first start announces pending work; the second (the finish pass) ends.
FAKE_CLI_PENDING = FAKE_CLI.replace(
    '"result": "All done."',
    '"result": ("The suite is still running; I\'ll report the result once it finishes."'
    ' if len((home / "runs.jsonl").read_text().splitlines()) == 1 else "All done.")',
)


def test_the_finish_pass_is_told_the_time_left_after_the_first_start(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path, {"prompt": "fix it"}, repo=True)
    _install(tmp_path, monkeypatch)
    (tmp_path / "fake-cli").write_text(FAKE_CLI_PENDING)
    clock = _Clock()
    clock.install(monkeypatch)

    # The first start takes 45 minutes, on both the wall clock and the
    # duration the step's budget is counted from.
    def moved(real):
        def run(*args, **kwargs):
            result = real(*args, **kwargs)
            if clock.now == T0:
                clock.now = T0 + timedelta(seconds=MOVED_SECONDS)
                return replace(result, duration_seconds=MOVED_SECONDS)
            return result
        return run

    monkeypatch.setattr(cliagent, "run_child", moved(cliagent.run_child))
    monkeypatch.setattr(cliagent, "_run_watched", moved(cliagent._run_watched))

    out = claude_code.body(ctx)

    first, finish = _runs(ctx)
    assert out.get("resumed_to_finish") is True, out
    assert first["stdin"].count("120 minutes") == 1
    stdin = finish["stdin"]
    # MUTATION: send FINISH_PROMPT alone in the finish pass -> red.
    assert without_limit_line(stdin) == cliagent.FINISH_PROMPT
    # MUTATION: build the finish pass's line from `limits.timeout_seconds` -> red.
    assert stdin.rstrip().rpartition("\n\n")[2] == cliagent.time_limit_line(
        LIMIT_SECONDS - MOVED_SECONDS, now=clock.now)
    assert "75 minutes" in stdin and "2026-10-28T08:00:00Z" in stdin, stdin
