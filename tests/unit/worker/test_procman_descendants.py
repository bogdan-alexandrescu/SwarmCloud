"""Stopping a child also stops what it left running in other sessions (issue 492).

`ChildProcess.terminate` signals the child's own process GROUP. Claude Code
runs every Bash tool command in its own session and group, so a command still
running when the runner stopped the CLI survived the stop, was re-parented to
pid 1 and kept its memory into the next session -- 7.8 GiB in task_7897ae15,
and the container was OOM-killed 15 s into the fresh one.

`terminate(..., sweep_descendants=True)` snapshots the child's descendants by
parent pid while it is alive and, once it is dead, stops every one that
survived (SIGTERM, a grace, SIGKILL), then reads /proc again for survivors.

The real-process tests signal only processes this test started: every one is
in the test's own tree, and the cleanup kills a pid only when its command line
carries this test's marker. The fabricated-/proc tests signal nothing at all:
their killers record.
"""

from __future__ import annotations

import os
import secrets
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from agent_worker import procman
from agent_worker.logs import build_logger
from agent_worker.procman import ChildProcess, ProcStat

#: Starts a sleeping grandchild in its own session (a Bash tool command),
#: writes its pid to argv[1], then sleeps; argv[2] is the test's marker, which
#: the grandchild carries too. argv[3], when "ignore", makes the grandchild
#: ignore SIGTERM.
PARENT = (
    "import os, signal, subprocess, sys, time\n"
    "path, marker, mode = sys.argv[1], sys.argv[2], sys.argv[3]\n"
    "code = ('import signal, time\\n'\n"
    "        + ('signal.signal(signal.SIGTERM, signal.SIG_IGN)\\n' if mode == 'ignore' else '')\n"
    "        + 'open(__import__(\"sys\").argv[1] + \".ready\", \"w\").close()\\n'\n"
    "        + 'time.sleep(120)\\n')\n"
    "p = subprocess.Popen([sys.executable, '-c', code, path, marker], start_new_session=True,\n"
    "                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,\n"
    "                     stderr=subprocess.DEVNULL)\n"
    "with open(path + '.tmp', 'w') as f:\n"
    "    f.write(str(p.pid))\n"
    "os.rename(path + '.tmp', path)\n"
    "time.sleep(120)\n"
)


@pytest.fixture
def logger(log_stream):
    return build_logger(
        task_id="t", attempt_id="a", tenant_id="eng", generation=1,
        runner_profile="mock", stream=log_stream,
    )


def _alive(pid: int) -> bool:
    """Alive and not a zombie: a killed process awaiting its reaper is gone."""
    try:
        raw = Path(f"/proc/{pid}/stat").read_text()
    except OSError:
        return False
    return raw[raw.rindex(")") + 2 :].split()[0] != "Z"


def _kill_if_ours(pid: int, marker: str) -> None:
    try:
        argv = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
    except OSError:
        return
    if marker.encode() in argv:
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def _wait_for(path: Path, seconds: float = 10.0) -> None:
    end = time.monotonic() + seconds
    while not path.exists():
        assert time.monotonic() < end, f"{path.name} never appeared"
        time.sleep(0.02)


def _started(tmp_path: Path, logger, marker: str, mode: str = "plain") -> tuple[ChildProcess, int]:
    pid_file = tmp_path / "grandchild.pid"
    child = ChildProcess(
        [sys.executable, "-c", PARENT, str(pid_file), marker, mode],
        cwd=tmp_path,
        env={"PATH": "/usr/bin:/bin"},
        stdout_path=tmp_path / "out.log",
        stderr_path=tmp_path / "err.log",
        max_stdout_bytes=10_000,
        max_stderr_bytes=10_000,
        logger=logger,
    )
    child.start()
    _wait_for(pid_file)
    grandchild = int(pid_file.read_text())
    _wait_for(Path(str(pid_file) + ".ready"))
    return child, grandchild


def _settled(pid: int, alive: bool, seconds: float = 5.0) -> bool:
    end = time.monotonic() + seconds
    while _alive(pid) != alive and time.monotonic() < end:
        time.sleep(0.02)
    return _alive(pid) == alive


def test_the_sweep_stops_a_grandchild_in_its_own_session(tmp_path, logger):
    marker = "swarm-sweep-" + secrets.token_hex(6)
    child, grandchild = _started(tmp_path, logger, marker)
    try:
        assert os.getsid(grandchild) == grandchild != os.getsid(child.pid)
        child.terminate(5.0, reason="test", sweep_descendants=True)
        child.finish()
        assert child.poll() is not None
        # MUTATION: signal only the child's group and the grandchild lives on.
        assert _settled(grandchild, alive=False)
        assert child.sweep_survivors == ()
    finally:
        _kill_if_ours(grandchild, marker)


def test_without_the_sweep_the_grandchild_survives_as_today(tmp_path, logger):
    marker = "swarm-sweep-" + secrets.token_hex(6)
    child, grandchild = _started(tmp_path, logger, marker)
    try:
        child.terminate(5.0, reason="test")
        child.finish()
        assert child.poll() is not None
        time.sleep(0.3)
        assert _alive(grandchild), "the default stop signals the child's group only"
    finally:
        _kill_if_ours(grandchild, marker)
    assert _settled(grandchild, alive=False)


def test_a_grandchild_that_ignores_sigterm_is_killed_after_the_grace(tmp_path, logger, monkeypatch):
    monkeypatch.setattr(procman, "LEFTOVER_SWEEP_GRACE_SECONDS", 0.5)
    marker = "swarm-sweep-" + secrets.token_hex(6)
    child, grandchild = _started(tmp_path, logger, marker, mode="ignore")
    try:
        started = time.monotonic()
        child.terminate(5.0, reason="test", sweep_descendants=True)
        assert time.monotonic() - started >= 0.5, "SIGTERM first, then the grace"
        child.finish()
        assert _settled(grandchild, alive=False)
    finally:
        _kill_if_ours(grandchild, marker)


def test_a_process_outside_the_childs_tree_and_the_caller_survive_the_sweep(tmp_path, logger):
    marker = "swarm-sweep-" + secrets.token_hex(6)
    bystander = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(120)", marker],
        start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    child, grandchild = _started(tmp_path, logger, marker)
    try:
        child.terminate(5.0, reason="test", sweep_descendants=True)
        child.finish()
        assert _settled(grandchild, alive=False)
        assert bystander.poll() is None, "not a descendant: never signalled"
        assert _alive(os.getpid())
    finally:
        _kill_if_ours(grandchild, marker)
        bystander.kill()
        bystander.wait(10)


def test_nothing_is_swept_when_the_child_has_already_exited(tmp_path, logger, monkeypatch):
    marker = "swarm-sweep-" + secrets.token_hex(6)
    child, grandchild = _started(tmp_path, logger, marker)
    try:
        os.killpg(child.pid, signal.SIGKILL)  # the child's own group, which the test started
        child.wait(10)
        monkeypatch.setattr(procman, "snapshot_descendants",
                            lambda *a, **k: pytest.fail("swept a child that had exited"))
        child.terminate(5.0, reason="test", sweep_descendants=True)
        child.finish()
        assert _alive(grandchild)
    finally:
        _kill_if_ours(grandchild, marker)


# ---------------------------------------------------------------------------
# A fabricated /proc: the snapshot, the targets, the survivors. Nothing real
# is signalled; the killers record.
# ---------------------------------------------------------------------------

SELF, PARENT_PID, CHILD = 500, 400, 600


def _stat(root: Path, pid: int, *, ppid: int, pgid: int, sid: int, start: int,
          name: str = "sleep", state: str = "S", argv: str = "") -> None:
    entry = root / str(pid)
    entry.mkdir(exist_ok=True)
    # Fields 3-22 after the name; 22 (starttime) is the 20th of them.
    rest = [state, str(ppid), str(pgid), str(sid)] + ["0"] * 15 + [str(start)] + ["0"] * 10
    (entry / "stat").write_text(f"{pid} ({name}) " + " ".join(rest) + "\n")
    if argv:
        (entry / "cmdline").write_text(argv.replace(" ", "\0"))


def _base(root: Path) -> None:
    _stat(root, 1, ppid=0, pgid=1, sid=1, start=1, name="tini")
    _stat(root, PARENT_PID, ppid=1, pgid=PARENT_PID, sid=PARENT_PID, start=10, name="worker")
    _stat(root, SELF, ppid=PARENT_PID, pgid=SELF, sid=SELF, start=20, name="runner")
    (root / "self").mkdir()  # not a pid: skipped


class Recorder:
    def __init__(self) -> None:
        self.calls: list[tuple[str, int, int]] = []

    def process(self, pid: int, sig: int) -> None:
        self.calls.append(("pid", pid, sig))

    def group(self, pgid: int, sig: int) -> None:
        self.calls.append(("group", pgid, sig))

    def targets(self) -> set[tuple[str, int]]:
        return {(kind, ident) for kind, ident, _ in self.calls}


class Lines:
    def __init__(self) -> None:
        self.lines: list[tuple[str, str, dict]] = []

    def _add(self, level: str, message: str, **fields) -> None:
        self.lines.append((level, message, fields))

    def info(self, message: str, **fields) -> None:
        self._add("info", message, **fields)

    def warning(self, message: str, **fields) -> None:
        self._add("warning", message, **fields)

    def error(self, message: str, **fields) -> None:
        self._add("error", message, **fields)


def _sweep(root: Path, snapshot, recorder: Recorder, log: Lines):
    return procman.sweep_leftovers(
        snapshot, handled_group=CHILD, logger=log, proc_root=str(root),
        self_pid=SELF, parent_pid=PARENT_PID, signal_process=recorder.process,
        signal_group=recorder.group, grace_seconds=0.0, sleep=lambda _s: None,
    )


def test_the_snapshot_reads_the_childs_descendants_by_parent_pid(tmp_path):
    root = tmp_path / "proc"
    root.mkdir()
    _base(root)
    _stat(root, CHILD, ppid=SELF, pgid=CHILD, sid=CHILD, start=30, name="claude")
    _stat(root, 700, ppid=CHILD, pgid=700, sid=700, start=40, name="bash")
    _stat(root, 701, ppid=700, pgid=700, sid=700, start=41, name="node")
    _stat(root, 800, ppid=1, pgid=800, sid=800, start=42, name="other")
    # A name with spaces and parentheses: split after the LAST ')'.
    _stat(root, 702, ppid=CHILD, pgid=702, sid=CHILD, start=43, name="a) (b")
    snap = procman.snapshot_descendants(CHILD, proc_root=str(root))
    assert {(p.pid, p.start, p.pgid, p.sid, p.name) for p in snap} == {
        (700, 40, 700, 700, "bash"), (701, 41, 700, 700, "node"), (702, 43, 702, CHILD, "a) (b")}


def test_a_reused_pid_is_never_signalled(tmp_path):
    root = tmp_path / "proc"
    root.mkdir()
    _base(root)
    snapshot = (ProcStat(pid=700, ppid=CHILD, pgid=700, sid=700, start=40, state="S", name="bash"),)
    # pid 700 is alive, but with another start time: a different process.
    _stat(root, 700, ppid=1, pgid=700, sid=700, start=999, name="bash")
    recorder, log = Recorder(), Lines()
    survivors = _sweep(root, snapshot, recorder, log)
    # MUTATION: match on pid alone and the stranger is signalled.
    assert recorder.calls == []
    assert survivors == ()


def test_pid_1_the_caller_its_parent_and_their_groups_and_sessions_are_never_signalled(tmp_path):
    root = tmp_path / "proc"
    root.mkdir()
    _base(root)
    table = [
        # pid 1, the caller, its parent themselves.
        ProcStat(pid=1, ppid=0, pgid=1, sid=1, start=1, state="S", name="tini"),
        ProcStat(pid=SELF, ppid=PARENT_PID, pgid=SELF, sid=SELF, start=20, state="S", name="runner"),
        ProcStat(pid=PARENT_PID, ppid=1, pgid=PARENT_PID, sid=PARENT_PID, start=10, state="S",
                 name="worker"),
        # In the caller's group; in the parent's session; in pid 1's group.
        ProcStat(pid=701, ppid=CHILD, pgid=SELF, sid=SELF, start=51, state="S", name="a"),
        ProcStat(pid=702, ppid=CHILD, pgid=702, sid=PARENT_PID, start=52, state="S", name="b"),
        ProcStat(pid=703, ppid=CHILD, pgid=1, sid=703, start=53, state="S", name="c"),
        # In the child's own group, which its stop already handled.
        ProcStat(pid=704, ppid=CHILD, pgid=CHILD, sid=CHILD, start=54, state="S", name="d"),
        # The one a sweep is for: its own session and group.
        ProcStat(pid=705, ppid=CHILD, pgid=705, sid=705, start=55, state="S", name="e"),
    ]
    for p in table:
        _stat(root, p.pid, ppid=p.ppid, pgid=p.pgid, sid=p.sid, start=p.start, name=p.name)
    recorder, log = Recorder(), Lines()
    _sweep(root, tuple(table), recorder, log)
    signalled = recorder.targets()
    assert signalled == {("pid", 705), ("group", 705)}
    for ident in (1, SELF, PARENT_PID, CHILD, 0):
        assert ("pid", ident) not in signalled and ("group", ident) not in signalled
    protected = procman._protected_ids(procman._proc_stat_table(str(root)), self_pid=SELF,
                                       parent_pid=PARENT_PID, handled_group=CHILD)
    assert {1, SELF, PARENT_PID} <= protected.pids
    assert {1, SELF, PARENT_PID, CHILD} <= protected.groups
    assert {1, SELF, PARENT_PID} <= protected.sessions


def test_the_sweep_follows_what_a_leftover_forked_since_the_snapshot(tmp_path):
    root = tmp_path / "proc"
    root.mkdir()
    _base(root)
    snapshot = (ProcStat(pid=700, ppid=CHILD, pgid=700, sid=700, start=40, state="S", name="npm"),)
    _stat(root, 700, ppid=1, pgid=700, sid=700, start=40, name="npm")
    _stat(root, 710, ppid=700, pgid=710, sid=710, start=60, name="node")
    recorder, log = Recorder(), Lines()
    _sweep(root, snapshot, recorder, log)
    assert {("pid", 700), ("group", 700), ("pid", 710), ("group", 710)} <= recorder.targets()
    kills = {(kind, ident) for kind, ident, sig in recorder.calls if sig == signal.SIGKILL}
    terms = {(kind, ident) for kind, ident, sig in recorder.calls if sig == signal.SIGTERM}
    assert ("group", 700) in terms and ("group", 700) in kills, "SIGTERM, then SIGKILL"


def test_a_survivor_is_returned_and_logged_by_pid_and_name_never_argv(tmp_path):
    root = tmp_path / "proc"
    root.mkdir()
    _base(root)
    secret = "s-" + secrets.token_hex(8)
    _stat(root, 700, ppid=1, pgid=700, sid=700, start=40, name="dev-server",
          argv=f"node server.js --key {secret}")
    snapshot = (ProcStat(pid=700, ppid=CHILD, pgid=700, sid=700, start=40, state="S",
                         name="dev-server"),)
    recorder, log = Recorder(), Lines()
    survivors = _sweep(root, snapshot, recorder, log)  # the recorder kills nothing
    assert [(p.pid, p.name) for p in survivors] == [(700, "dev-server")]
    (warning,) = [line for line in log.lines if line[0] == "warning"]
    assert warning[2]["survivors"] == [{"pid": 700, "name": "dev-server"}]
    assert secret not in repr(log.lines) and "server.js" not in repr(log.lines)


def test_an_unreadable_proc_never_raises_and_signals_nothing(tmp_path):
    recorder, log = Recorder(), Lines()
    snapshot = (ProcStat(pid=700, ppid=CHILD, pgid=700, sid=700, start=40, state="S", name="x"),)
    assert _sweep(tmp_path / "missing", snapshot, recorder, log) == ()
    assert recorder.calls == []
    assert any(level == "warning" for level, _, _ in log.lines)
    assert procman.snapshot_descendants(CHILD, proc_root=str(tmp_path / "missing")) == ()


def test_a_zombie_counts_as_gone(tmp_path):
    root = tmp_path / "proc"
    root.mkdir()
    _base(root)
    _stat(root, 700, ppid=1, pgid=700, sid=700, start=40, state="Z", name="bash")
    snapshot = (ProcStat(pid=700, ppid=CHILD, pgid=700, sid=700, start=40, state="S", name="bash"),)
    recorder, log = Recorder(), Lines()
    assert _sweep(root, snapshot, recorder, log) == ()
    assert recorder.calls == []
