"""The claude CLI's argv holds no system-prompt text (GitHub issue 519).

The claude-code runner passed the whole appended system prompt -- the tool
moments (`system_note`), the standing paragraphs and what `run_cli_agent`
adds -- as ONE argv value. The CLI's `/proc/<pid>/cmdline` then held
"vitest", "pytest" and the rest of those paragraphs, so an agent's own
`pgrep -f "[v]ite"` or `pkill -f pytest` matched its own CLI and killed it
(exit 143, "claude-code terminated by SIGTERM"). The text now goes in a file
in the runner's private `.swarm-claude-code` directory, named to the CLI with
`--append-system-prompt-file <path>`.

Held here against the real runner (`claude_code.body`) over a fake CLI that
records, at each start, its argv and the text of the file its system-prompt
flag names -- for a first start, a resumed session, a finish pass, a fresh
session after a context-ceiling stop and a fresh session from a swap's
hand-off:

1. no argv element holds `system_note`'s text or any standing paragraph's,
   whole or one of its lines, and none holds a newline;
2. no argv element holds "vitest", "pytest", "uvicorn" or "postgres";
3. exactly one system-prompt file flag is passed; its value is a path inside
   `<work_dir>/.swarm-claude-code/`, and the file holds every paragraph once,
   word for word and in the order the argv value had them;
4. the plain `--append-system-prompt` (text on argv) is not passed at all.

MUTATIONS: pass the text back on argv (1, 2, 4 fail); have
`with_system_paragraphs` put its paragraphs in argv (1, 2 fail); append them
to the file twice, once for `argv` and once for `base_argv` (3 fails).
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

from agent_worker import cachedirs
from agent_worker.runners import ceiling, claude_code, cliagent
from test_context_ceiling import FAKE_CLI as PLAYING_CLI
from test_context_ceiling import _resume_from
from test_standing_paragraphs_system_prompt import _ctx, _install

FILE_FLAG = "--append-system-prompt-file"
PLAIN_FLAG = "--append-system-prompt"
WORDS = ("vitest", "pytest", "uvicorn", "postgres")

#: Records each start's argv and the text of the file its system-prompt file
#: flag names, READ AT START TIME (a later runner start rewrites the file),
#: in `$HOME/prompts.jsonl`, then plays test_context_ceiling's stream CLI with
#: the same argv and stdin.
RECORDING_CLI = r'''#!{python}
import json, os, sys
argv = sys.argv[1:]
flag = "{flag}"
text = None
if flag in argv[:-1]:
    with open(argv[argv.index(flag) + 1], encoding="utf-8") as f:
        text = f.read()
with open(os.path.join(os.environ["HOME"], "prompts.jsonl"), "a") as f:
    f.write(json.dumps({{"argv": argv, "file_text": text}}) + "\n")
os.execv("{python}", ["{python}", "{playing}", *argv])
'''

FINISHING = "The suite is still running, I'll report."


@pytest.fixture
def root():
    """The runner's whole tree, in a directory whose path holds none of WORDS.

    pytest's `tmp_path` lies under `pytest-of-<user>/pytest-N`, and the argv
    legitimately carries paths under the work directory (`--settings`,
    `--mcp-config`, the system-prompt file). Rather than strip or skip
    path-valued elements -- which would hide a leak inside one -- the work
    directory is placed where its path cannot match, so check 2 runs on every
    element whole."""
    path = Path(tempfile.mkdtemp(prefix="argvcheck-")).resolve()
    try:
        assert not any(word in str(path) for word in WORDS), \
            f"the scratch parent {path} itself names a process word"
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


def _setup(root: Path, monkeypatch, *steps: dict):
    _install(root, monkeypatch)
    playing = root / "playing-cli"
    playing.write_text(PLAYING_CLI.format(python=sys.executable))
    playing.chmod(0o755)
    cli = root / "recording-cli"
    cli.write_text(RECORDING_CLI.format(python=sys.executable, flag=FILE_FLAG, playing=playing))
    cli.chmod(0o755)
    monkeypatch.setenv("CLAUDE_CODE_BIN", str(cli))
    ctx = _ctx(root)
    (ctx.work_dir / "plan.json").write_text(json.dumps(list(steps)))
    return ctx


def _starts(ctx) -> list[dict]:
    lines = (ctx.work_dir / "prompts.jsonl").read_text().splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def _scenario(name: str, root: Path, monkeypatch) -> tuple[object, list[dict]]:
    """(ctx, every recorded start) of one way a session starts."""
    if name == "first":
        ctx = _setup(root, monkeypatch, {"contexts": [1_000]})
        claude_code.body(ctx)
    elif name == "resume":
        ctx = _setup(root, monkeypatch, {"contexts": [1_000]})
        _resume_from(ctx, monkeypatch, 60_000)
        claude_code.body(ctx)
        assert "--resume" in _starts(ctx)[0]["argv"], "the start resumed"
    elif name == "finish-pass":
        ctx = _setup(root, monkeypatch, {"contexts": [1_000], "answer": FINISHING},
                     {"contexts": [1_000]})
        out = claude_code.body(ctx)
        assert out.get("resumed_to_finish") is True, "a finish pass ran"
    elif name == "ceiling-stop":
        ctx = _setup(root, monkeypatch,
                     {"contexts": [50_000, 210_000, 220_000, 230_000], "pause": 0.5},
                     {"contexts": [1_000, 2_000]})
        out = claude_code.body(ctx)
        assert len(out["context_ceiling"]["stops"]) == 1, "the ceiling stopped a session"
    elif name == "swap-handoff":
        ctx = _setup(root, monkeypatch, {"contexts": [2_000], "creations": [228_000]},
                     {"contexts": [1_000, 2_000]})
        _resume_from(ctx, monkeypatch, 60_000)
        claude_code.body(ctx)
        claude_code.body(ctx)
        assert "--resume" not in _starts(ctx)[-1]["argv"], "the second move handed off"
    else:  # pragma: no cover - the parametrize list below is the whole set
        raise AssertionError(name)
    starts = _starts(ctx)
    assert len(starts) >= (1 if name in ("first", "resume") else 2), starts
    return ctx, starts


SCENARIOS = ["first", "resume", "finish-pass", "ceiling-stop", "swap-handoff"]


def _paragraphs() -> list[str]:
    """Every system paragraph, in the order the old argv value had them:
    `system_note` first, then the runner's standing paragraphs, then what
    `run_cli_agent` appends (the ceiling's note, then publishing)."""
    note = claude_code.system_note(graph=False, jev=True)
    assert note
    return [
        note,
        claude_code.RELATED_TESTS_NOTE,
        cachedirs.scratch_note(own_volume=False),  # TMPDIR is under SWARM_WORKSPACE here
        claude_code.SAVED_OUTPUT_NOTE,
        claude_code.SUBAGENT_NOTE,
        claude_code.JEV_DECIDE_NOTE,
        ceiling.HANDOFF_NOTE,
        cliagent.PUBLISH_PARAGRAPH,
    ]


def _fragments() -> list[str]:
    """Each paragraph whole and each of its non-trivial lines: a partial leak
    of one line onto argv fails as surely as the whole."""
    out: list[str] = []
    for paragraph in _paragraphs():
        out.append(paragraph)
        out += [line.strip() for line in paragraph.splitlines() if len(line.strip()) >= 20]
    return out


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_no_argv_element_holds_system_prompt_text(root, monkeypatch, scenario):
    _, starts = _scenario(scenario, root, monkeypatch)
    fragments = _fragments()
    for n, start in enumerate(starts):
        for element in start["argv"]:
            assert "\n" not in element, (scenario, n, element[:80])
            for fragment in fragments:
                assert fragment not in element, (scenario, n, fragment[:60])


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_no_argv_element_names_a_test_or_server_process(root, monkeypatch, scenario):
    # What an agent's own `pgrep -f` / `pkill -f` matches on (issue 519).
    _, starts = _scenario(scenario, root, monkeypatch)
    for n, start in enumerate(starts):
        for element in start["argv"]:
            for word in WORDS:
                assert word not in element, (scenario, n, word, element[:80])


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_the_system_prompt_is_one_private_file_with_each_paragraph_once(
        root, monkeypatch, scenario):
    ctx, starts = _scenario(scenario, root, monkeypatch)
    private = (Path(ctx.work_dir) / claude_code.SETTINGS_DIR_NAME).resolve()
    expected = "\n\n".join(_paragraphs())
    for n, start in enumerate(starts):
        argv = start["argv"]
        assert argv.count(FILE_FLAG) == 1, (scenario, n)
        path = Path(argv[argv.index(FILE_FLAG) + 1])
        assert path.is_absolute(), (scenario, n, str(path))
        assert path.resolve().parent == private, (scenario, n, str(path))
        assert start["file_text"] == expected, (scenario, n)
        for paragraph in _paragraphs():
            assert start["file_text"].count(paragraph) == 1, (scenario, n, paragraph[:60])


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_the_plain_text_flag_is_not_passed(root, monkeypatch, scenario):
    _, starts = _scenario(scenario, root, monkeypatch)
    for n, start in enumerate(starts):
        assert PLAIN_FLAG not in start["argv"], (scenario, n)


def test_the_flag_constant_names_the_file_form():
    assert claude_code.APPEND_SYSTEM_PROMPT_FLAG == FILE_FLAG
    assert claude_code.SPEC.system_prompt_flag == FILE_FLAG
    for word in (*WORDS, "vite"):
        assert word not in claude_code.SYSTEM_PROMPT_FILE_NAME


def test_a_file_a_previous_attempt_left_is_replaced_not_appended(root, monkeypatch):
    ctx = _setup(root, monkeypatch, {"contexts": [1_000]})
    private = Path(ctx.work_dir) / claude_code.SETTINGS_DIR_NAME
    private.mkdir(parents=True, exist_ok=True)
    left = private / claude_code.SYSTEM_PROMPT_FILE_NAME
    left.write_text("LEFT BY AN EARLIER ATTEMPT\n")
    claude_code.body(ctx)
    (start,) = _starts(ctx)
    assert start["file_text"] == "\n\n".join(_paragraphs())
    assert oct(left.stat().st_mode & 0o777) == oct(0o600)
    assert not os.path.islink(left)
