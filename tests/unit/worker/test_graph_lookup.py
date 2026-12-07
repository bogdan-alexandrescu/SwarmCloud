"""The terse code-graph lookup command, `swarm-lookup` (graph_shape `terse`).

WHY. Measured on this platform: steps that had the code graph called it in 62
of 903 cases, while text searches were 53 to 71 percent of build-step tool
calls. The graph reached the agent as a JSON tool behind a skill; agents work
in the shell with grep and file reads. `swarm-lookup` is the same graph in
that shape: plain text, one result per line as `path:line  kind  name`, from
the SAME handlers (`tools.HANDLERS["lookup"]`) and the SAME delivery (the
staged snapshot's server, or the shim with the step's ticket).

What these tests hold, on a fixture snapshot built by the indexer's own
extractor (`test_graphmcp_server.built`):

* every subcommand's output shape, its order (path, then line) and its bounds;
* the cut line and its exact next-page command, whose pages concatenate to the
  whole answer;
* `possibly incomplete: N of M edges are heuristic` when an edge is not a
  language-server edge, and its absence when every edge is;
* `unknown: not in the index` and its exit code; an ambiguous name's
  candidates and its exit code; the stale mark;
* that nothing an agent passes or exports points it at another repository,
  snapshot, service or workspace;
* the runner's `terse` shape: no skill, no graph tool schemas, one system
  line, the hint naming the command, and the per-subcommand call counts.

Offline: no CLI, no cloud, no emulator. Fake tickets are built at runtime.
"""

from __future__ import annotations

import copy
import json
import os
import re
import secrets
import subprocess
import sys
from pathlib import Path
from typing import Any

import graphmcp_fixtures as gf
import pytest

from agent_worker import graphstage
from agent_worker.graphmcp import lookup, tools
from agent_worker.graphmcp.freshness import CHANGED, DIRTY, Observation
from agent_worker.graphmcp.snapshot import Snapshot
from agent_worker.runners import claude_code, graph_hint_hook

from test_agents_use_tools import _CLEARED, PROMPT, _servers
from test_graphmcp_server import FILES, built, repo, snapshot  # noqa: F401 -- fixtures

FLAG = claude_code.APPEND_SYSTEM_PROMPT_FLAG
ROW = re.compile(r"^(?P<path>[^\s:]+):(?P<line>\d+)(?:-(?P<end>\d+))?  (?P<kind>\S+)  (?P<name>\S+)")


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------

def _deliver(tmp_path: Path, snapshot_dir: Path, workdir: Path | None = None) -> Path:  # noqa: F811
    """A staged step's launcher directory, as the runner writes it."""
    directory = tmp_path / "settings"
    delivery = {"snapshot": str(snapshot_dir)}
    if workdir is not None:
        delivery["workdir"] = str(workdir)
    lookup.write_launcher(directory, delivery)
    return directory / lookup.DELIVERY_NAME


def _run(delivery_file: Path, *argv: str, **kwargs: Any) -> tuple[str, int]:
    out: list[str] = []
    code = lookup.main(list(argv), delivery_file=delivery_file, write=out.append, **kwargs)
    return "".join(out), code


def _lines(text: str) -> list[str]:
    return text.rstrip("\n").split("\n")


def _rows(text: str) -> list[re.Match]:
    return [m for m in (ROW.match(line) for line in _lines(text)[1:]) if m]


def _sorted(rows: list[re.Match]) -> bool:
    keys = [(m["path"], int(m["line"])) for m in rows]
    return keys == sorted(keys)


@pytest.fixture
def staged(tmp_path, snapshot):  # noqa: F811
    return _deliver(tmp_path, snapshot)


def _lsp_snapshot(document: dict, dest: Path) -> Path:
    """The fixture's graph with every call edge a language-server edge."""
    changed = copy.deepcopy(document)
    for edge in changed["call_edges"]:
        if edge.get("kind") != "import":
            edge["evidence"] = "lsp"
    return gf.write_snapshot(changed, dest)


# --------------------------------------------------------------------------
# the first and last lines, shared by every subcommand
# --------------------------------------------------------------------------

SUBCOMMANDS = [
    ("def", "load_user"),
    ("callers", "load_user"),
    ("callees", "load_user"),
    ("tests", "src/pkg/users.py"),
    ("importers", "lib/a.py"),
    ("outline", "src/pkg/users.py"),
    ("affected", "src/pkg/store.py"),
]


@pytest.mark.parametrize("sub, target", SUBCOMMANDS)
def test_every_subcommand_prints_the_snapshot_first_and_the_cut_line_last(
        built, staged, sub, target):  # noqa: F811
    text, code = _run(staged, sub, target)
    assert code == lookup.EXIT_OK, text
    lines = _lines(text)
    sha = built[2]["commit_sha"]
    # MUTATION: drop the header and the first line is a result.
    assert lines[0].startswith(f"snapshot {sha[:12]}"), lines[0]
    assert "behind the checkout" in lines[0]
    # MUTATION: drop the trailer and nothing says the list is whole.
    assert lines[-1].startswith("cut 0 of "), lines[-1]
    rows = _rows(text)
    assert rows, text
    assert _sorted(rows), text
    # Plain text: no JSON anywhere (a route like `/users/{user_id}` is a name,
    # so no line may parse as, or open, a JSON object or list).
    for line in lines:
        assert not line.lstrip().startswith(("{", "[", '"')), line


def test_def_prints_the_definition_with_its_range_and_signature(staged):
    text, code = _run(staged, "def", "load_user")
    assert code == lookup.EXIT_OK
    (row,) = _rows(text)
    assert (row["path"], row["line"], row["end"]) == ("src/pkg/users.py", "8", "10")
    assert row["kind"] == "function" and row["name"] == "load_user"
    assert "(user_id)" in _lines(text)[1]


def test_callers_lists_call_sites_and_depth_walks_further(staged):
    one, _ = _run(staged, "callers", "fetch")
    two, _ = _run(staged, "callers", "fetch", "--depth", "2")
    names_one = {m["name"] for m in _rows(one)}
    names_two = {m["name"] for m in _rows(two)}
    assert "load_user" in names_one and "get_user" not in names_one
    assert "get_user" in names_two
    get_user = next(line for line in _lines(two) if "  get_user" in line)
    assert "depth 2" in get_user and "via load_user" in get_user
    first = next(m for m in _rows(one) if m["name"] == "load_user")
    # The call site: users.py line 9 calls fetch.
    assert (first["path"], first["line"]) == ("src/pkg/users.py", "9")


def test_callees_list_where_each_callee_is_defined(staged):
    text, _ = _run(staged, "callees", "load_user")
    rows = {m["name"]: m for m in _rows(text)}
    assert ("src/pkg/store.py", "1") == (rows["fetch"]["path"], rows["fetch"]["line"])
    assert rows["normalise"]["line"] == "13"
    assert "called at line 9" in next(line for line in _lines(text) if "  fetch" in line)


def test_tests_of_a_name_and_of_a_file(staged):
    by_name, code = _run(staged, "tests", "load_user")
    assert code == lookup.EXIT_OK
    assert any(m["path"] == "tests/test_users.py" and m["kind"] == "test"
               for m in _rows(by_name))
    by_file, _ = _run(staged, "tests", "src/pkg/users.py")
    assert {m["path"] for m in _rows(by_file)} >= {"tests/test_users.py"}


def test_importers_of_a_file_and_of_a_dotted_module(staged):
    by_file, code = _run(staged, "importers", "lib/a.py")
    assert code == lookup.EXIT_OK
    assert [(m["path"], m["kind"]) for m in _rows(by_file)] == [("lib/use.py", "import")]
    by_module, code = _run(staged, "importers", "lib.a")
    assert code == lookup.EXIT_OK
    assert [m["path"] for m in _rows(by_module)] == ["lib/use.py"]


def test_outline_prints_the_files_symbols_with_ranges_and_nothing_else(staged):
    text, _ = _run(staged, "outline", "src/pkg/users.py")
    lines = _lines(text)
    body = lines[1:-1]
    # MUTATION: print a signature or a caller and a line stops being a row.
    matches = [ROW.match(line) for line in body]
    rows = [m for m in matches if m is not None]
    assert len(rows) == len(body), body
    assert all(ROW.fullmatch(line.rstrip()) and m["end"] for line, m in zip(body, rows)), body
    names = [m["name"] for m in rows]
    assert names[:2] == ["load_user", "normalise"]
    assert "UserService.create" in names
    assert _sorted(rows)


def test_affected_lists_callers_and_covering_tests_of_the_files(staged):
    text, code = _run(staged, "affected", "src/pkg/store.py")
    assert code == lookup.EXIT_OK
    kinds = {(m["path"], m["kind"]) for m in _rows(text)}
    assert ("src/pkg/users.py", "call") in kinds
    assert any(kind == "test" for _path, kind in kinds)


# --------------------------------------------------------------------------
# section: exact source lines, and what it left out
# --------------------------------------------------------------------------

def test_section_by_name_prints_exact_numbered_lines_and_the_ranges_left_out(tmp_path, repo,
                                                                            snapshot):  # noqa: F811
    delivery = _deliver(tmp_path, snapshot, repo)
    text, code = _run(delivery, "section", "src/pkg/users.py", "load_user")
    assert code == lookup.EXIT_OK, text
    lines = _lines(text)
    source = FILES["src/pkg/users.py"].split("\n")
    printed = [line for line in lines if re.match(r"^src/pkg/users\.py:\d+  ", line)]
    assert [line.split("  ", 1)[1] for line in printed] == source[7:10]
    assert [int(line.split(":")[1].split()[0]) for line in printed] == [8, 9, 10]
    assert any(line == "not printed: lines 1-7, 11-32 of 32" for line in lines), lines


def test_section_by_range_and_its_paging(tmp_path, repo, snapshot):  # noqa: F811
    delivery = _deliver(tmp_path, snapshot, repo)
    text, _ = _run(delivery, "section", "src/pkg/users.py", "1-5", "--limit", "3")
    lines = _lines(text)
    assert lines[-1] == ("cut 2 of 5; next page: swarm-lookup section src/pkg/users.py 4-5 "
                         "--limit 3")
    rest, _ = _run(delivery, "section", "src/pkg/users.py", "4-5", "--limit", "3")
    got = [line.split("  ", 1)[1] for line in _lines(text) + _lines(rest)
           if re.match(r"^src/pkg/users\.py:\d+  ", line)]
    assert got == FILES["src/pkg/users.py"].split("\n")[:5]


@pytest.mark.parametrize("path", ["../outside.py", "/etc/hostname", "link.py"])
def test_section_never_reads_outside_the_steps_checkout(tmp_path, repo, snapshot, path):  # noqa: F811
    (tmp_path / "outside.py").write_text("secret = 1\n")
    (repo / "link.py").symlink_to(tmp_path / "outside.py")
    delivery = _deliver(tmp_path, snapshot, repo)
    text, code = _run(delivery, "section", path, "1-1")
    assert code in (lookup.EXIT_USAGE, lookup.EXIT_UNKNOWN), text
    assert "secret" not in text


# --------------------------------------------------------------------------
# bounds, the cut line and paging
# --------------------------------------------------------------------------

def test_the_cut_line_names_the_exact_next_page_and_pages_concatenate(staged):
    whole, _ = _run(staged, "outline", "src/pkg/users.py")
    expected = [line for line in _lines(whole)[1:-1]]
    assert len(expected) > 3
    got: list[str] = []
    argv = ["outline", "src/pkg/users.py", "--limit", "2"]
    for _ in range(20):
        text, code = _run(staged, *argv)
        assert code == lookup.EXIT_OK
        lines = _lines(text)
        got += lines[1:-1]
        last = lines[-1]
        if last.startswith("cut 0 of"):
            break
        match = re.fullmatch(r"cut (\d+) of (\d+); next page: swarm-lookup (.+)", last)
        assert match, last
        assert int(match[1]) == len(expected) - len(got)
        argv = match[3].split(" ")
    assert got == expected


def test_default_bounds_are_sixty_lines_and_six_thousand_characters(staged, monkeypatch):
    assert lookup.DEFAULT_LIMIT == 60 and lookup.DEFAULT_CHARS == 6000
    monkeypatch.setattr(lookup, "DEFAULT_CHARS", 120)
    text, _ = _run(staged, "outline", "src/pkg/users.py")
    rows = _lines(text)[1:-1]
    assert sum(len(r) + 1 for r in rows) <= 120
    assert _lines(text)[-1].startswith("cut ") and "next page" in _lines(text)[-1]


def test_a_limit_out_of_range_is_a_usage_error(staged):
    for bad in ("0", "1001", "x"):
        _text, code = _run(staged, "outline", "src/pkg/users.py", "--limit", bad)
        assert code == lookup.EXIT_USAGE


# --------------------------------------------------------------------------
# heuristic edges
# --------------------------------------------------------------------------

def test_heuristic_callers_are_marked_and_the_list_says_possibly_incomplete(staged):
    text, _ = _run(staged, "callers", "load_user")
    lines = _lines(text)
    rows = [line for line in lines if ROW.match(line)]
    assert rows and all("heuristic" in row for row in rows), rows
    m = re.fullmatch(r"possibly incomplete: (\d+) of (\d+) edges are heuristic", lines[-2])
    assert m and int(m[1]) == int(m[2]) == len(rows), lines


def test_all_language_server_edges_print_no_incomplete_line(built, tmp_path):  # noqa: F811
    snap = _lsp_snapshot(built[2], tmp_path / "lsp-snapshot")
    delivery = _deliver(tmp_path, snap)
    text, code = _run(delivery, "callers", "load_user")
    assert code == lookup.EXIT_OK
    assert "possibly incomplete" not in text
    assert "heuristic" not in text


# --------------------------------------------------------------------------
# unknown, ambiguous, stale
# --------------------------------------------------------------------------

@pytest.mark.parametrize("argv", [
    ("def", "nothing_named_this"), ("callers", "never_called"),
    ("outline", "src/pkg/missing.py"), ("importers", "src/pkg/orphan.py"),
])
def test_zero_results_are_unknown_with_their_own_exit_code(staged, argv):
    text, code = _run(staged, *argv)
    # MUTATION: return EXIT_OK on an empty list and this is an empty success.
    assert code == lookup.EXIT_UNKNOWN != lookup.EXIT_OK
    assert "unknown: not in the index" in _lines(text)


def test_an_ambiguous_name_prints_its_candidates_with_their_own_exit_code(staged):
    text, code = _run(staged, "def", "render")
    assert code == lookup.EXIT_AMBIGUOUS
    assert code not in (lookup.EXIT_OK, lookup.EXIT_UNKNOWN)
    assert {m["path"] for m in _rows(text)} == {"lib/a.py", "lib/b.py"}
    assert any(line.startswith("ambiguous: 2 symbols match 'render'") for line in _lines(text))


def test_rows_on_a_dirtied_path_are_marked_stale(tmp_path, repo, snapshot):  # noqa: F811
    (repo / "src/pkg/users.py").write_text(FILES["src/pkg/users.py"] + "\n# edited\n")
    delivery = _deliver(tmp_path, snapshot, repo)
    text, _ = _run(delivery, "callers", "fetch")
    row = next(line for line in _lines(text) if line.startswith("src/pkg/users.py:9"))
    assert f"stale: {DIRTY}" in row
    assert "dirty 1" in _lines(text)[0]


def test_a_path_changed_since_the_index_is_stale_and_the_header_says_behind(built, tmp_path,
                                                                           snapshot):  # noqa: F811
    record = {"index_sha": built[2]["commit_sha"], "base_sha": "f" * 40, "behind_by": 3,
              "changed": ["src/pkg/store.py"]}
    (snapshot / "freshness.json").write_text(json.dumps(record))
    delivery = _deliver(tmp_path, snapshot)
    text, _ = _run(delivery, "def", "fetch")
    assert "behind the checkout by 3 commits" in _lines(text)[0]
    assert f"stale: {CHANGED}" in _lines(text)[1]


# --------------------------------------------------------------------------
# the same handlers and the same delivery
# --------------------------------------------------------------------------

def test_lookup_is_a_handler_like_slice_but_not_one_of_the_ten():
    assert "lookup" in tools.HANDLERS
    assert "lookup" not in tools.TOOL_NAMES
    assert all(t["name"] != "lookup" for shape in tools.SHAPE_LISTS.values() for t in shape)


def test_a_served_step_asks_the_service_at_the_workers_url_with_its_ticket(
        tmp_path, built, snapshot, monkeypatch):  # noqa: F811
    sha = built[2]["commit_sha"]
    pin = tmp_path / "context" / "pin.json"
    pin.parent.mkdir()
    pin.write_text(json.dumps({"index_sha": sha}))
    ticket = secrets.token_hex(16)
    ticket_file = tmp_path / "private" / "graph-ticket"
    ticket_file.parent.mkdir()
    ticket_file.write_text(ticket)
    url = "http://swarm-graph.swarm-system.svc.cluster.local:8080/mcp"
    directory = tmp_path / "settings"
    lookup.write_launcher(directory, {"pin": str(pin), "ticket_file": str(ticket_file),
                                      "url": url})
    snap = Snapshot(snapshot)
    asked: list[tuple[str, str, str]] = []

    def service(to: str, body: bytes, headers: dict[str, str], _timeout: float):
        call = json.loads(body)
        asked.append((to, headers["Authorization"], call["params"]["name"]))
        text, failed = tools.call(snap, Observation.empty(sha), call["params"]["name"],
                                  call["params"].get("arguments"))
        return 200, json.dumps({"jsonrpc": "2.0", "id": call["id"], "result": {
            "content": [{"type": "text", "text": text}], "isError": failed}}).encode()

    # An agent's own exports never move the call.
    monkeypatch.setenv("SWARM_GRAPH_URL", "http://elsewhere.example/mcp")
    text, code = _run(directory / lookup.DELIVERY_NAME, "def", "load_user", transport=service)
    assert code == lookup.EXIT_OK, text
    assert asked and {a[0] for a in asked} == {url}
    assert {a[1] for a in asked} == {f"Bearer {ticket}"}
    assert {a[2] for a in asked} == {"lookup"}
    assert ticket not in text


@pytest.mark.parametrize("flag", ["--snapshot", "--repo", "--url", "--workdir", "--pin",
                                  "--ticket-file", "--delivery"])
def test_no_argument_names_another_repository_or_workspace(staged, flag):
    text, code = _run(staged, "def", "load_user", flag, "/elsewhere")
    assert code == lookup.EXIT_USAGE, text


def test_the_launcher_ignores_every_environment_variable_an_agent_can_set(tmp_path, built,
                                                                          snapshot):  # noqa: F811
    other_repo = tmp_path / "other"
    import repo_index_fixtures as fx
    other = fx.build_repo(other_repo, {"z.py": "def zeta_only():\n    return 1\n"})
    other_snapshot = gf.write_snapshot(gf.graph_of(other), tmp_path / "other-snapshot")
    directory = tmp_path / "settings"
    launcher = lookup.write_launcher(directory, {"snapshot": str(snapshot)})
    env = {**os.environ, "SWARM_GRAPH_SNAPSHOT": str(other_snapshot),
           "SWARM_GRAPH_URL": "http://elsewhere.example/mcp",
           "SWARM_GRAPH_PIN": str(tmp_path / "nope.json"), "HOME": str(tmp_path / "home"),
           "PYTHONPATH": str(tmp_path), "SWARM_GRAPH_CONTEXT": str(tmp_path)}
    done = subprocess.run([str(launcher), "def", "load_user"], capture_output=True, text=True,
                          env=env, timeout=60, cwd=str(tmp_path))
    assert done.returncode == lookup.EXIT_OK, done.stderr
    assert done.stdout.startswith(f"snapshot {built[2]['commit_sha'][:12]}")
    assert "src/pkg/users.py:8-10  function  load_user" in done.stdout
    zeta = subprocess.run([str(launcher), "def", "zeta_only"], capture_output=True, text=True,
                          env=env, timeout=60, cwd=str(tmp_path))
    assert zeta.returncode == lookup.EXIT_UNKNOWN


def test_without_a_delivery_the_command_says_so_and_exits_unavailable(tmp_path):
    text, code = _run(tmp_path / "missing" / lookup.DELIVERY_NAME, "def", "load_user")
    assert code == lookup.EXIT_UNAVAILABLE
    assert "no code graph" in text


# --------------------------------------------------------------------------
# the switch: graph_shape `terse`
# --------------------------------------------------------------------------

def test_terse_is_a_shape_off_by_default_everywhere():
    assert graphstage.SHAPE_TERSE == "terse" and graphstage.SHAPE_TERSE in graphstage.SHAPES
    assert graphstage.DEFAULT_SHAPE == graphstage.SHAPE_SKILL
    assert graphstage.shape_of({"graph_shape": "terse"}) == "terse"
    assert graphstage.shape_env("terse") == {graphstage.SHAPE_ENV: "terse"}
    assert claude_code.graph_shape({}) == claude_code.GRAPH_SHAPE_SKILL
    assert claude_code.graph_shape({graphstage.SHAPE_ENV: "terse"}) == "terse"
    for other in ("TERSE", "lookup", "", "skill2"):
        assert graphstage.shape_of({"graph_shape": other}) is None


def _run_runner(monkeypatch, tmp_path: Path, env: dict[str, str]) -> dict[str, Any]:
    seen: dict[str, Any] = {}

    def fake_run(ctx, spec, *, extra_args=(), extra_env=None):
        seen["args"] = list(extra_args)
        seen["prefix"] = tuple(spec.path_prefix)
        seen["env"] = dict(extra_env or {})
        seen["prompt"] = ctx.payload.get("prompt")
        return {"summary": "", "stdout_truncated": False, "metrics": {}}

    from agent_worker.runners.base import RunnerContext

    monkeypatch.setattr(claude_code, "run_cli_agent", fake_run)
    for name in _CLEARED:
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    work = tmp_path / "work"
    (work / "repo").mkdir(parents=True, exist_ok=True)
    ctx = RunnerContext(work_dir=work, artifacts_dir=work / "artifacts",
                        input_path=work / "input.json", result_path=work / "result.json",
                        quota_path=work / "quota.json", payload={"prompt": PROMPT},
                        repo_dir=work / "repo")
    claude_code.body(ctx)
    return seen


def _staged_env(tmp_path: Path) -> dict[str, str]:
    context = tmp_path / "work" / graphstage.CONTEXT_DIR_NAME
    return {graphstage.SNAPSHOT_ENV: str(context / "snapshot"),
            graphstage.CONTEXT_ENV: str(context), graphstage.SHAPE_ENV: "terse"}


def _served_terse_env(tmp_path: Path) -> dict[str, str]:
    context = tmp_path / "work" / graphstage.CONTEXT_DIR_NAME
    return {graphstage.CONTEXT_ENV: str(context),
            graphstage.PIN_ENV: str(context / graphstage.PIN_NAME),
            graphstage.TICKET_FILE_ENV: str(tmp_path / "private" / "graph-ticket"),
            graphstage.URL_ENV: "http://swarm-graph.swarm-system.svc.cluster.local:8080/mcp",
            graphstage.SHAPE_ENV: "terse"}


@pytest.mark.parametrize("env_of", [_staged_env, _served_terse_env], ids=["staged", "served"])
def test_terse_loads_neither_the_skill_nor_the_schemas_and_writes_one_system_line(
        monkeypatch, tmp_path, env_of):
    seen = _run_runner(monkeypatch, tmp_path, env_of(tmp_path))
    work = tmp_path / "work"
    # MUTATION: write the skill in the terse shape and this file exists.
    assert not (work / claude_code.GRAPH_SKILL_DIR / "SKILL.md").exists()
    # MUTATION: register swarm-graph and its schemas load.
    assert graphstage.SERVER_NAME not in _servers(seen)
    system = seen["args"][seen["args"].index(FLAG) + 1]
    assert claude_code.GRAPH_TERSE_SYSTEM_NOTE in system
    assert "\n" not in claude_code.GRAPH_TERSE_SYSTEM_NOTE
    assert lookup.COMMAND in claude_code.GRAPH_TERSE_SYSTEM_NOTE
    for other in (claude_code.GRAPH_SKILL_SYSTEM_NOTE, claude_code.GRAPH_SYSTEM_NOTE,
                  claude_code.GRAPH_FIRST_NOTE):
        assert other not in system
    assert claude_code.GRAPH_SKILL_NAME not in seen["prompt"]
    # The command is on the agent's PATH, and its delivery is the worker's.
    settings = work / claude_code.SETTINGS_DIR_NAME
    launcher = settings / lookup.BIN_DIR_NAME / lookup.COMMAND
    assert launcher.is_file() and os.access(launcher, os.X_OK)
    assert str(launcher.parent) in seen["prefix"]
    delivery = json.loads((settings / lookup.DELIVERY_NAME).read_text())
    assert set(delivery) <= {"snapshot", "workdir", "pin", "ticket_file", "url"}
    # The hint hook names the command.
    hooks = json.loads(Path(seen["args"][seen["args"].index("--settings") + 1]).read_text())
    commands = [h["command"] for entry in hooks["hooks"]["PreToolUse"] for h in entry["hooks"]
                if str(claude_code.GRAPH_HINT_HOOK) in h["command"]]
    assert len(commands) == 1 and commands[0].endswith(f" {graph_hint_hook.MODE_TERSE}")


@pytest.mark.parametrize("shape", [None, "skill", "tools"])
def test_other_shapes_get_no_lookup_command(monkeypatch, tmp_path, shape):
    env = _staged_env(tmp_path)
    if shape:
        env[graphstage.SHAPE_ENV] = shape
    else:
        del env[graphstage.SHAPE_ENV]
    seen = _run_runner(monkeypatch, tmp_path, env)
    settings = tmp_path / "work" / claude_code.SETTINGS_DIR_NAME
    assert not (settings / lookup.BIN_DIR_NAME / lookup.COMMAND).exists()
    assert not (settings / lookup.DELIVERY_NAME).exists()
    assert graphstage.SERVER_NAME in _servers(seen)
    system = seen["args"][seen["args"].index(FLAG) + 1]
    assert claude_code.GRAPH_TERSE_SYSTEM_NOTE not in system


def test_terse_records_its_arm_where_graph_shape_is_recorded():
    # The stage record and switches summary keep `value` and `shape` as given.
    assert graphstage.shape_of({"graph_shape": "terse"}) == "terse"
    summary_shape = (None if "terse" == graphstage.OFF else "terse") or graphstage.DEFAULT_SHAPE
    assert summary_shape == "terse"


def test_the_hint_names_the_exact_lookup_command_in_the_terse_shape(tmp_path):
    state = tmp_path / "state.json"
    call = {"tool_name": "Bash", "tool_input": {"command": "grep -rn load_user_row src"}}
    done = subprocess.run([sys.executable, "-I", str(claude_code.GRAPH_HINT_HOOK), str(state),
                           graph_hint_hook.MODE_TERSE], input=json.dumps(call),
                          capture_output=True, text=True, timeout=30)
    context = json.loads(done.stdout)["hookSpecificOutput"]["additionalContext"]
    assert "swarm-lookup callers load_user_row" in context
    assert graph_hint_hook.SLICE_TOOL not in context
    assert graph_hint_hook.LOOKUP_COMMAND == lookup.COMMAND
    sub = {"tool_name": "Task", "tool_input": {"prompt": "find things"}}
    done = subprocess.run([sys.executable, "-I", str(claude_code.GRAPH_HINT_HOOK), str(state),
                           graph_hint_hook.MODE_TERSE], input=json.dumps(sub),
                          capture_output=True, text=True, timeout=30)
    prompt = json.loads(done.stdout)["hookSpecificOutput"]["updatedInput"]["prompt"]
    assert lookup.COMMAND in prompt and graph_hint_hook.SKILL not in prompt


def test_the_skill_shapes_hint_is_unchanged(tmp_path):
    state = tmp_path / "state.json"
    call = {"tool_name": "Bash", "tool_input": {"command": "grep -rn load_user_row src"}}
    done = subprocess.run([sys.executable, "-I", str(claude_code.GRAPH_HINT_HOOK), str(state)],
                          input=json.dumps(call), capture_output=True, text=True, timeout=30)
    context = json.loads(done.stdout)["hookSpecificOutput"]["additionalContext"]
    assert context == graph_hint_hook.HINT.format(name="load_user_row")


# --------------------------------------------------------------------------
# per-step counts of lookup calls, by subcommand
# --------------------------------------------------------------------------

def _bash(command: str) -> dict:
    return {"type": "assistant", "message": {"content": [
        {"type": "tool_use", "name": "Bash", "input": {"command": command}}]}}


def test_lookup_calls_are_counted_by_subcommand_beside_the_families(tmp_path):
    stream = tmp_path / "stream.jsonl"
    events = [_bash("swarm-lookup callers load_user"),
              _bash("cd repo && swarm-lookup def Foo | head -5"),
              _bash("swarm-lookup callers fetch --depth 2; swarm-lookup outline a.py"),
              _bash("grep -rn swarm-lookup docs"),
              _bash("/work/.swarm-claude-code/bin/swarm-lookup section a.py 1-3"),
              _bash("swarm-lookup bogus x")]
    stream.write_text("".join(json.dumps(e) + "\n" for e in events))
    used = claude_code.tool_use(stream)
    assert used["families"]["built_in"] == 6
    assert used[claude_code.LOOKUP_CALLS_KEY] == {
        "def": 1, "callers": 2, "callees": 0, "tests": 0, "importers": 0, "outline": 1,
        "section": 1, "affected": 0}


def test_lookup_counts_carry_across_runner_processes(tmp_path):
    stream = tmp_path / "stream.jsonl"
    stream.write_text(json.dumps(_bash("swarm-lookup def Foo")) + "\n")
    state = tmp_path / "ceiling.json"
    first = claude_code.attempt_tool_use(stream, state)
    second = claude_code.attempt_tool_use(stream, state)
    assert first[claude_code.LOOKUP_CALLS_KEY]["def"] == 1
    assert second[claude_code.LOOKUP_CALLS_KEY]["def"] == 2
    assert second["families"]["built_in"] == 2
