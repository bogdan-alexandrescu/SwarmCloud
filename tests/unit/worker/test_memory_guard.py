"""The sampler sacrifices the agent's biggest process before the kernel takes the worker (archived issue 2504).

Five claude-code attempts (f-013, f-014, f-039, f-040, f-041) filled their
container with an agent's pytest, tsc and dev servers, and the kernel's OOM
killer took the whole container -- worker included -- so each ended
`lost_worker`. `ResourceSampler` read `memory.current` and `memory.max` and
did nothing with them.

What is pinned here:

  * at 95% or more of `memory.max` the guard SIGKILLs exactly the largest
    descendant of the runner, and below it nothing;
  * the worker, the runner (`child.pid`) and the agent CLI (the runner's
    direct children) are never chosen, even when one of them is the largest,
    and nor is a process outside the runner's tree or group;
  * no candidate means no kill and no exception, and a reader or kill that
    raises does not take the sampler down;
  * one kill, then a cooldown, so the kernel can reclaim before the next
    reading is acted on;
  * each kill is recorded for the worker to drain, and counted on the usage;
  * against the real process table: a real `sleep` grandchild under a
    `start_new_session` child is killed, and only it.

No test signals a process it did not spawn (issue 518: run inside an agent's
container, a widened victim rule once SIGKILLed the agent's own CLI). It is
enforced, not trusted to `memory_guard_victim`: a test that runs the guard over
the real process table passes `kill=OwnTreeKill(...)`, which signals only the
pids that test started and records any other; and the autouse fixture in this
directory's conftest.py replaces the sampler's default kill
(`metrics._signal_process`) with a recorder that signals nothing and fails the
test at teardown, so a sampler built without `kill=` can never deliver a signal.
The worker's pid is passed to the guard explicitly (`worker_pid`), never read
from `os.getpid()`, which under pytest is pytest.

And since issue 492, a same-uid process re-parented to pid 1 -- a Bash tool
command that ran in its own session and outlived its CLI -- is a candidate
too, as is anything under it; another uid, an unknown uid, pid 1, the worker's
own children and the worker's own ancestors never are. Imports are inside the
tests so each one fails on its own.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

GIB = 1024**3
LIMIT = 8 * GIB

RUNNER, CLI, BASH, PYTEST, NODE, OUTSIDER = 1000, 1001, 1002, 1003, 1004, 2000
#: The worker in a scripted table: a fixed pid, never this test's own.
WORKER = 900
ORPHAN, ORPHAN_CHILD = 4000, 4001
UID = os.getuid()
OTHER_UID = UID + 1


class NoCpu:
    source = "scripted"

    def cumulative(self) -> float | None:
        return None

    def consumed(self) -> float | None:
        return None


class Clock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


class Kills:
    def __init__(self) -> None:
        self.sent: list[tuple[int, int]] = []

    def __call__(self, pid: int, sig: int) -> None:
        self.sent.append((pid, sig))


class OwnTreeKill:
    """A kill that signals only the pids its test spawned (issue 518).

    Any other pid is recorded in `.escaped` and NOT signalled, so a victim rule
    that wanders out of the test's tree -- to the worker, the agent CLI or
    pytest itself -- cannot hurt the container the test runs in.
    """

    def __init__(self, allowed: set[int]) -> None:
        self.allowed = frozenset(allowed)
        self.escaped: list[int] = []

    def __call__(self, pid: int, sig: int) -> None:
        if pid in self.allowed:
            os.kill(pid, sig)
        else:
            self.escaped.append(pid)


def _tree(*, worker_rss: int = 300 << 20, runner_rss: int = 80 << 20, cli_rss: int = 400 << 20):
    from agent_worker.metrics import ProcessInfo

    worker = WORKER
    return [
        ProcessInfo(pid=worker, ppid=1, pgid=worker, rss_bytes=worker_rss, name="python", uid=UID),
        # procman starts the runner with start_new_session: its own group.
        ProcessInfo(pid=RUNNER, ppid=worker, pgid=RUNNER, rss_bytes=runner_rss, name="python", uid=UID),
        ProcessInfo(pid=CLI, ppid=RUNNER, pgid=RUNNER, rss_bytes=cli_rss, name="claude", uid=UID),
        ProcessInfo(pid=BASH, ppid=CLI, pgid=RUNNER, rss_bytes=4 << 20, name="bash", uid=UID),
        ProcessInfo(pid=PYTEST, ppid=BASH, pgid=RUNNER, rss_bytes=4 * GIB, name="pytest", uid=UID),
        ProcessInfo(pid=NODE, ppid=BASH, pgid=RUNNER, rss_bytes=1 * GIB, name="node", uid=UID),
        # Not the agent's: another uid, another session, and the biggest of all.
        ProcessInfo(pid=OUTSIDER, ppid=1, pgid=OUTSIDER, rss_bytes=10 * GIB, name="other", uid=OTHER_UID),
    ]


def _sampler(*, fraction_of_max: float, table, kill, clock=None, current=None, interval=2.0, worker_pid=WORKER):
    from agent_worker.metrics import ResourceSampler

    reading = {"current": int(LIMIT * fraction_of_max)} if current is None else current
    return ResourceSampler(
        pid_provider=lambda: RUNNER,
        disk_provider=lambda: 0,
        memory_limit_bytes=LIMIT,
        interval_seconds=interval,
        cpu_meter=NoCpu(),
        clock=clock or Clock(),
        memory_current_reader=lambda: reading["current"],
        memory_stat_reader=dict,
        memory_max_reader=lambda: LIMIT,
        process_table=table,
        kill=kill,
        worker_pid=worker_pid,
    )


def test_the_guard_fraction_is_above_the_near_miss_and_below_the_limit():
    from agent_worker.metrics import MEMORY_GUARD_FRACTION, NEAR_MISS_FRACTION

    assert MEMORY_GUARD_FRACTION == 0.95
    assert NEAR_MISS_FRACTION < MEMORY_GUARD_FRACTION < 1.0


def test_at_96_percent_exactly_the_largest_descendant_is_killed():
    kills = Kills()
    sampler = _sampler(fraction_of_max=0.96, table=_tree, kill=kills)

    sampler.sample_once()

    assert kills.sent == [(PYTEST, signal.SIGKILL)]


def test_at_94_percent_nothing_is_killed():
    kills = Kills()
    sampler = _sampler(fraction_of_max=0.94, table=_tree, kill=kills)

    sampler.sample_once()
    sampler.sample_once()

    assert kills.sent == []
    assert sampler.drain_guard_kills() == []
    assert sampler.usage.memory_guard_kills == 0


@pytest.mark.parametrize(
    "biggest",
    [
        {"worker_rss": 20 * GIB},
        {"runner_rss": 20 * GIB},
        {"cli_rss": 20 * GIB},
    ],
    ids=["worker", "runner", "cli"],
)
def test_the_worker_the_runner_and_the_cli_are_never_chosen(biggest):
    kills = Kills()
    sampler = _sampler(fraction_of_max=0.99, table=lambda: _tree(**biggest), kill=kills)

    sampler.sample_once()

    assert kills.sent == [(PYTEST, signal.SIGKILL)]
    chosen = [pid for pid, _ in kills.sent]
    assert WORKER not in chosen and RUNNER not in chosen and CLI not in chosen


def test_a_process_outside_the_runners_tree_and_group_is_never_chosen():
    """What is still never the agent's: another uid under pid 1, a process
    whose uid could not be read, and the worker's own children (its git)."""
    from agent_worker.metrics import ProcessInfo

    worker = WORKER
    table = [
        ProcessInfo(pid=worker, ppid=1, pgid=worker, rss_bytes=1 * GIB, name="python", uid=UID),
        ProcessInfo(pid=RUNNER, ppid=worker, pgid=RUNNER, rss_bytes=1 * GIB, name="python", uid=UID),
        ProcessInfo(pid=CLI, ppid=RUNNER, pgid=RUNNER, rss_bytes=1 * GIB, name="claude", uid=UID),
        ProcessInfo(pid=OUTSIDER, ppid=1, pgid=OUTSIDER, rss_bytes=10 * GIB, name="other", uid=OTHER_UID),
        ProcessInfo(pid=OUTSIDER + 2, ppid=1, pgid=OUTSIDER + 2, rss_bytes=11 * GIB, name="unknown", uid=None),
        # A sibling of the runner, in the worker's group: not the agent's.
        ProcessInfo(pid=OUTSIDER + 1, ppid=worker, pgid=worker, rss_bytes=9 * GIB, name="git", uid=UID),
    ]
    kills = Kills()
    sampler = _sampler(fraction_of_max=0.99, table=lambda: table, kill=kills)

    sampler.sample_once()

    assert kills.sent == []
    assert sampler.drain_guard_kills() == []


def _orphan(pid: int = ORPHAN, *, ppid: int = 1, rss: int = 7 * GIB, uid: int | None = UID, name: str = "tsc"):
    """A Bash tool command that ran in its own session and outlived its CLI:
    re-parented to pid 1, its own group, the worker's uid (issue 492)."""
    from agent_worker.metrics import ProcessInfo

    return ProcessInfo(pid=pid, ppid=ppid, pgid=pid if ppid == 1 else ppid, rss_bytes=rss, name=name, uid=uid)


def test_an_orphan_under_pid_1_of_this_uid_is_the_victim():
    kills = Kills()
    table = _tree() + [_orphan()]
    sampler = _sampler(fraction_of_max=0.97, table=lambda: table, kill=kills)

    sampler.sample_once()

    assert kills.sent == [(ORPHAN, signal.SIGKILL)]
    assert sampler.drain_guard_kills()[0]["name"] == "tsc"


def test_a_descendant_of_an_orphan_is_a_candidate_too():
    from agent_worker.metrics import memory_guard_victim

    table = _tree() + [_orphan(rss=10 << 20, name="sh"), _orphan(ORPHAN_CHILD, ppid=ORPHAN, rss=8 * GIB, name="node")]

    victim = memory_guard_victim(table, RUNNER, worker_pid=WORKER)

    assert victim is not None and victim.pid == ORPHAN_CHILD


@pytest.mark.parametrize(
    ("orphan_rss", "expected"),
    [(7 * GIB, ORPHAN), (2 * GIB, PYTEST)],
    ids=["orphan-largest", "runner-tree-largest"],
)
def test_the_largest_of_the_runners_tree_and_the_orphans_wins(orphan_rss, expected):
    from agent_worker.metrics import memory_guard_victim

    victim = memory_guard_victim(_tree() + [_orphan(rss=orphan_rss)], RUNNER, worker_pid=WORKER)

    assert victim is not None and victim.pid == expected


@pytest.mark.parametrize(
    "who",
    ["worker", "runner", "cli", "pid-1", "other-uid", "unknown-uid", "worker-child"],
)
def test_never_chosen_however_large_even_with_orphans_considered(who):
    """Each protected or foreign process is made the largest of all, beside a
    small same-uid orphan: the orphan is chosen, never it."""
    from agent_worker.metrics import ProcessInfo, memory_guard_victim

    huge = 50 * GIB
    worker = WORKER
    extra: list[ProcessInfo] = [_orphan(rss=100 << 20)]
    sizes: dict[str, int] = {}
    if who == "worker":
        sizes["worker_rss"] = huge
    elif who == "runner":
        sizes["runner_rss"] = huge
    elif who == "cli":
        sizes["cli_rss"] = huge
    elif who == "pid-1":
        extra.append(ProcessInfo(pid=1, ppid=0, pgid=1, rss_bytes=huge, name="tini", uid=UID))
    elif who == "other-uid":
        extra.append(_orphan(5000, rss=huge, uid=OTHER_UID, name="other"))
    elif who == "unknown-uid":
        extra.append(_orphan(5000, rss=huge, uid=None, name="unknown"))
    else:
        extra.append(ProcessInfo(pid=5000, ppid=worker, pgid=worker, rss_bytes=huge, name="git", uid=UID))
    # The runner's own tree is kept small so only the orphan can win.
    table = [p for p in _tree(**sizes) if p.pid not in (PYTEST, NODE)] + extra

    victim = memory_guard_victim(table, RUNNER, worker_pid=WORKER)

    assert victim is not None and victim.pid == ORPHAN


def test_the_workers_own_ancestors_under_pid_1_and_their_trees_are_never_chosen():
    """An orphan whose tree holds the worker is the worker's own launcher
    (a shell, a supervisor): neither it nor anything under it is the agent's."""
    from agent_worker.metrics import ProcessInfo, memory_guard_victim

    worker = WORKER
    table = [
        ProcessInfo(pid=6000, ppid=1, pgid=6000, rss_bytes=9 * GIB, name="supervisor", uid=UID),
        ProcessInfo(pid=6001, ppid=6000, pgid=6000, rss_bytes=8 * GIB, name="sibling", uid=UID),
        ProcessInfo(pid=worker, ppid=6000, pgid=6000, rss_bytes=1 * GIB, name="python", uid=UID),
        ProcessInfo(pid=RUNNER, ppid=worker, pgid=RUNNER, rss_bytes=1 * GIB, name="python", uid=UID),
        ProcessInfo(pid=CLI, ppid=RUNNER, pgid=RUNNER, rss_bytes=1 * GIB, name="claude", uid=UID),
    ]

    assert memory_guard_victim(table, RUNNER, worker_pid=WORKER) is None


def test_when_the_worker_is_pid_1_its_children_are_not_orphans():
    """Without an init the worker's own helpers are the children of pid 1."""
    from agent_worker.metrics import ProcessInfo, memory_guard_victim

    table = [
        ProcessInfo(pid=1, ppid=0, pgid=1, rss_bytes=1 * GIB, name="python", uid=UID),
        ProcessInfo(pid=RUNNER, ppid=1, pgid=RUNNER, rss_bytes=1 * GIB, name="python", uid=UID),
        ProcessInfo(pid=CLI, ppid=RUNNER, pgid=RUNNER, rss_bytes=1 * GIB, name="claude", uid=UID),
        ProcessInfo(pid=7000, ppid=1, pgid=1, rss_bytes=9 * GIB, name="git", uid=UID),
    ]

    assert memory_guard_victim(table, RUNNER, worker_pid=1) is None


def test_a_process_in_the_runners_group_but_reparented_away_is_still_a_candidate():
    from agent_worker.metrics import ProcessInfo

    table = _tree() + [
        # A daemonised dev server: double-forked to init, still in the group.
        ProcessInfo(pid=3000, ppid=1, pgid=RUNNER, rss_bytes=6 * GIB, name="next-server", uid=UID),
    ]
    kills = Kills()
    sampler = _sampler(fraction_of_max=0.97, table=lambda: table, kill=kills)

    sampler.sample_once()

    assert kills.sent == [(3000, signal.SIGKILL)]


def test_with_no_candidate_nothing_is_killed_and_nothing_raises():
    from agent_worker.metrics import ProcessInfo

    worker = WORKER
    table = [
        ProcessInfo(pid=worker, ppid=1, pgid=worker, rss_bytes=1 * GIB, name="python"),
        ProcessInfo(pid=RUNNER, ppid=worker, pgid=RUNNER, rss_bytes=1 * GIB, name="python"),
        ProcessInfo(pid=CLI, ppid=RUNNER, pgid=RUNNER, rss_bytes=6 * GIB, name="claude"),
    ]
    kills = Kills()
    sampler = _sampler(fraction_of_max=0.99, table=lambda: table, kill=kills)

    sampler.sample_once()
    sampler.sample_once()

    assert kills.sent == []
    assert sampler.drain_guard_kills() == []
    assert sampler.usage.samples == 2


def test_a_reader_or_a_kill_that_raises_does_not_take_the_sampler_down():
    def broken_table():
        raise OSError("no /proc")

    def broken_kill(pid: int, sig: int) -> None:
        raise ProcessLookupError(pid)

    for table, kill in ((broken_table, Kills()), (_tree, broken_kill)):
        sampler = _sampler(fraction_of_max=0.99, table=table, kill=kill)
        sampler.sample_once()
        assert sampler.usage.samples == 1

    from agent_worker.metrics import ResourceSampler

    def broken_reader() -> int | None:
        raise RuntimeError("cgroup gone")

    kills = Kills()
    sampler = ResourceSampler(
        pid_provider=lambda: RUNNER,
        disk_provider=lambda: 0,
        memory_limit_bytes=LIMIT,
        cpu_meter=NoCpu(),
        clock=Clock(),
        memory_current_reader=broken_reader,
        memory_max_reader=lambda: LIMIT,
        process_table=_tree,
        kill=kills,
        worker_pid=WORKER,
    )
    sampler.sample_once()
    assert kills.sent == []
    assert sampler.usage.samples == 1


def test_no_runner_or_no_limit_means_no_kill():
    from agent_worker.metrics import ResourceSampler

    for pid, limit in ((None, LIMIT), (RUNNER, None)):
        kills = Kills()
        sampler = ResourceSampler(
            pid_provider=lambda pid=pid: pid,
            disk_provider=lambda: 0,
            memory_limit_bytes=LIMIT,
            cpu_meter=NoCpu(),
            clock=Clock(),
            memory_current_reader=lambda: LIMIT,
            memory_max_reader=lambda limit=limit: limit,
            process_table=_tree,
            kill=kills,
            worker_pid=WORKER,
        )
        sampler.sample_once()
        assert kills.sent == []


def test_one_kill_then_a_cooldown_of_two_sample_intervals():
    alive = {PYTEST, NODE}

    def table():
        return [p for p in _tree() if p.pid not in (PYTEST, NODE) or p.pid in alive]

    kills = Kills()

    def kill(pid: int, sig: int) -> None:
        kills(pid, sig)
        alive.discard(pid)

    clock = Clock()
    sampler = _sampler(fraction_of_max=0.98, table=table, kill=kill, clock=clock, interval=2.0)

    sampler.sample_once()
    assert kills.sent == [(PYTEST, signal.SIGKILL)]

    # Still over the line one interval later: the kernel has not reclaimed yet.
    clock.now += 2.0
    sampler.sample_once()
    clock.now += 1.9
    sampler.sample_once()
    assert kills.sent == [(PYTEST, signal.SIGKILL)]

    # Past two intervals and still over: the next largest goes.
    clock.now += 0.2
    sampler.sample_once()
    assert kills.sent == [(PYTEST, signal.SIGKILL), (NODE, signal.SIGKILL)]
    assert sampler.usage.memory_guard_kills == 2


def test_each_kill_is_recorded_once_for_the_worker_to_drain():
    kills = Kills()
    current = {"current": int(LIMIT * 0.96)}
    sampler = _sampler(fraction_of_max=0.96, table=_tree, kill=kills, current=current)

    sampler.sample_once()

    recorded = sampler.drain_guard_kills()
    assert recorded == [
        {
            "pid": PYTEST,
            "name": "pytest",
            "rss_bytes": 4 * GIB,
            "memory_current_bytes": int(LIMIT * 0.96),
            "working_set_bytes": int(LIMIT * 0.96),
            "memory_max_bytes": LIMIT,
        }
    ]
    # Served once; and no argv, which could carry a secret.
    assert sampler.drain_guard_kills() == []
    assert all("argv" not in k and "cmdline" not in k for k in recorded)
    assert sampler.usage.memory_guard_kills == 1


def test_the_kill_count_survives_combining_runners():
    from agent_worker.metrics import ResourceUsage, combine_usage

    combined = combine_usage(
        [ResourceUsage(memory_guard_kills=1), ResourceUsage(), ResourceUsage(memory_guard_kills=2)]
    )

    assert combined is not None
    assert combined.memory_guard_kills == 3


def test_the_proc_table_reads_pid_ppid_pgid_rss_and_name_of_this_process():
    if not Path("/proc/self/stat").exists():
        pytest.skip("no procfs")
    from agent_worker.metrics import proc_process_table

    mine = {p.pid: p for p in proc_process_table()}[os.getpid()]

    assert mine.ppid == os.getppid()
    assert mine.pgid == os.getpgid(0)
    assert mine.rss_bytes > 0
    assert mine.name
    assert mine.uid == os.getuid()


def test_the_proc_table_gives_no_uid_when_status_cannot_be_read(monkeypatch):
    if not Path("/proc/self/stat").exists():
        pytest.skip("no procfs")
    from agent_worker import metrics

    monkeypatch.setattr(metrics, "_proc_uid", lambda entry: None)
    mine = {p.pid: p for p in metrics.proc_process_table()}[os.getpid()]

    assert mine.uid is None


def _children_of(pid: int) -> list[int]:
    out = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            raw = (entry / "stat").read_text()
        except OSError:
            continue
        if int(raw[raw.rindex(")") + 2 :].split()[1]) == pid:
            out.append(int(entry.name))
    return out


def _alive(pid: int) -> bool:
    try:
        raw = (Path("/proc") / str(pid) / "stat").read_text()
    except OSError:
        return False
    return raw[raw.rindex(")") + 2 :].split()[0] != "Z"


def _tree_of(root: int) -> set[int]:
    """`root` and every live descendant of it by parent pid."""
    out, stack = set(), [root]
    while stack:
        pid = stack.pop()
        if pid not in out:
            out.add(pid)
            stack.extend(_children_of(pid))
    return out


def test_a_real_sleep_grandchild_is_killed_and_only_it():
    """Confined to the tree it starts (issue 492): the guard now also weighs
    same-uid processes under pid 1, and in a container where the worker running
    this test is one of them, the real table and the real `os.kill` could take
    that worker. So the table is the real rows of this test's runner tree plus
    fabricated ones, and the kill signals only the `sleep` (issue 518)."""
    if not Path("/proc/self/stat").exists():
        pytest.skip("no procfs")
    from agent_worker.metrics import ProcessInfo, ResourceSampler, proc_process_table

    # runner (own session) -> sh, the "CLI" -> sleep, the agent's process.
    # `; sleep 60` after the first keeps sh from exec'ing into it.
    runner = subprocess.Popen(  # noqa: S603 - fixed argv
        [
            sys.executable,
            "-c",
            "import subprocess, time; subprocess.Popen(['sh', '-c', 'sleep 60; sleep 60']).wait(); time.sleep(60)",
        ],
        start_new_session=True,
    )
    try:
        cli: list[int] = []
        sleeper: list[int] = []
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and not sleeper:
            cli = _children_of(runner.pid)
            sleeper = _children_of(cli[0]) if cli else []
            if not sleeper:
                time.sleep(0.05)
        assert cli and sleeper, "the tree did not come up"

        def confined_table() -> list[ProcessInfo]:
            tree = _tree_of(runner.pid)
            mine = [p for p in proc_process_table() if p.pid in tree]
            # Fabricated, never signalled: this worker, and a huge process of
            # another uid under pid 1 that must not be chosen.
            return mine + [
                ProcessInfo(pid=os.getpid(), ppid=1, pgid=os.getpid(), rss_bytes=1 << 20, name="python", uid=UID),
                ProcessInfo(pid=2**22 + 1, ppid=1, pgid=2**22 + 1, rss_bytes=100 * GIB, name="other", uid=OTHER_UID),
            ]

        # Only the `sleep` this test started may be signalled: not the runner,
        # not the sh, and nothing outside the tree (issue 518).
        kill = OwnTreeKill({sleeper[0]})
        sampler = ResourceSampler(
            pid_provider=lambda: runner.pid,
            disk_provider=lambda: 0,
            memory_limit_bytes=LIMIT,
            cpu_meter=NoCpu(),
            clock=Clock(),
            memory_current_reader=lambda: LIMIT,
            # The real `memory.stat` would subtract this container's cache
            # from a scripted `memory.current`.
            memory_stat_reader=dict,
            memory_max_reader=lambda: LIMIT,
            process_table=confined_table,
            kill=kill,
        )
        sampler.sample_once()

        kills = sampler.drain_guard_kills()
        assert [k["pid"] for k in kills] == [sleeper[0]]
        assert kill.escaped == []
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and _alive(sleeper[0]):
            time.sleep(0.05)
        assert not _alive(sleeper[0])
        assert runner.poll() is None and _alive(cli[0]) and _alive(os.getpid())
    finally:
        os.killpg(runner.pid, signal.SIGKILL)
        runner.wait(timeout=10)


def _decoy() -> subprocess.Popen:
    """A `sleep 60` this test owns, in its own session: the only process it may signal."""
    return subprocess.Popen(["sleep", "60"], start_new_session=True)  # noqa: S603,S607 - fixed argv


def _end(decoy: subprocess.Popen) -> None:
    decoy.kill()
    decoy.wait(timeout=10)


def test_a_guarded_kill_refuses_a_pid_outside_its_tree():
    decoy = _decoy()
    try:
        kill = OwnTreeKill(set())

        kill(decoy.pid, signal.SIGKILL)

        time.sleep(0.1)
        assert decoy.poll() is None
        assert kill.escaped == [decoy.pid]
    finally:
        _end(decoy)


def test_a_real_table_sampler_built_without_a_kill_cannot_signal_a_real_process(
    monkeypatch, _guard_kill_refused
):
    """Red first (issue 518): a victim rule that widens past the test's tree.

    The patched rule stands for any `memory_guard_victim` that returns a process
    the test did not mean to touch -- on the day of the issue, the agent's own
    CLI. With the default kill left in place, the conftest's refusal must take
    the signal: the decoy lives and the attempt is recorded.
    """
    if not Path("/proc/self/stat").exists():
        pytest.skip("no procfs")
    from agent_worker import metrics
    from agent_worker.metrics import ProcessInfo, ResourceSampler

    decoy = _decoy()
    try:
        victim = ProcessInfo(pid=decoy.pid, ppid=os.getpid(), pgid=decoy.pid, rss_bytes=1 << 20, name="sleep")
        monkeypatch.setattr(metrics, "memory_guard_victim", lambda *args, **kwargs: victim)
        sampler = ResourceSampler(
            pid_provider=lambda: decoy.pid,
            disk_provider=lambda: 0,
            memory_limit_bytes=LIMIT,
            cpu_meter=NoCpu(),
            clock=Clock(),
            memory_current_reader=lambda: LIMIT,
            memory_stat_reader=dict,
            memory_max_reader=lambda: LIMIT,
        )

        sampler.sample_once()

        time.sleep(0.1)
        assert decoy.poll() is None, "the sampler's default kill reached a real process"
        assert [pid for pid, _ in _guard_kill_refused] == [decoy.pid]
        _guard_kill_refused.clear()
    finally:
        _end(decoy)


def _victim(table, runner, worker):
    from agent_worker.metrics import memory_guard_victim

    return memory_guard_victim(table, runner, worker_pid=worker)


def test_the_worker_pid_passed_in_is_never_chosen_even_when_it_is_the_largest_in_the_group():
    from agent_worker.metrics import ProcessInfo

    table = _tree() + [
        # The worker, reparented and in the runner's group: the largest of all.
        ProcessInfo(pid=5000, ppid=1, pgid=RUNNER, rss_bytes=30 * GIB, name="python"),
    ]

    chosen = _victim(table, RUNNER, 5000)

    assert chosen is not None and chosen.pid == PYTEST


def test_the_guard_does_not_read_its_own_pid():
    """Under pytest `os.getpid()` is pytest, not the worker: it must not be consulted.

    This process sits in the runner's group as the largest; the worker is
    another pid. Only a function that ignores `os.getpid()` picks this pid --
    a pure call on a scripted table, so nothing is signalled.
    """
    from agent_worker.metrics import ProcessInfo

    me = os.getpid()
    table = [p for p in _tree() if p.pid != me] + [
        ProcessInfo(pid=me, ppid=BASH, pgid=RUNNER, rss_bytes=30 * GIB, name="pytest"),
    ]

    chosen = _victim(table, RUNNER, WORKER)

    assert chosen is not None and chosen.pid == me


def test_the_worker_pid_is_required_and_keyword_only():
    import inspect

    from agent_worker.metrics import memory_guard_victim

    parameter = inspect.signature(memory_guard_victim).parameters["worker_pid"]
    assert parameter.kind is inspect.Parameter.KEYWORD_ONLY
    assert parameter.default is inspect.Parameter.empty


def test_an_ancestor_of_the_worker_is_never_chosen():
    from agent_worker.metrics import ProcessInfo

    grandparent, parent, worker = 4000, 4001, 4002
    table = _tree() + [
        # The worker's parent and grandparent, both (somehow) in the runner's
        # group and far larger than anything of the agent's.
        ProcessInfo(pid=grandparent, ppid=1, pgid=RUNNER, rss_bytes=40 * GIB, name="claude"),
        ProcessInfo(pid=parent, ppid=grandparent, pgid=RUNNER, rss_bytes=30 * GIB, name="bash"),
        ProcessInfo(pid=worker, ppid=parent, pgid=worker, rss_bytes=1 * GIB, name="python"),
    ]

    chosen = _victim(table, RUNNER, worker)

    assert chosen is not None and chosen.pid == PYTEST


def test_a_caller_that_is_not_the_worker_cannot_make_the_workers_tree_a_candidate():
    """The issue 518 incident under issue 492's orphan rule: tini is pid 1, the
    worker its same-uid child with the agent's CLI the largest process under it,
    and the caller is a pytest the agent left under pid 1, guarding a runner of
    its own. Protecting the caller's pid instead of the worker's would choose
    the CLI; given the worker's pid, only the orphan (that pytest) is left. A
    pure call on a scripted table: nothing is signalled."""
    from agent_worker.metrics import ProcessInfo, memory_guard_victim

    me = os.getpid()
    mine = me + 1
    table = [p for p in _tree(cli_rss=30 * GIB) if p.pid not in (me, mine)] + [
        ProcessInfo(pid=me, ppid=1, pgid=me, rss_bytes=1 * GIB, name="pytest", uid=UID),
        ProcessInfo(pid=mine, ppid=me, pgid=mine, rss_bytes=1 << 20, name="python", uid=UID),
    ]

    chosen = memory_guard_victim(table, mine, worker_pid=WORKER)

    assert chosen is not None and chosen.pid == me


def test_an_ancestry_loop_in_the_table_ends():
    from agent_worker.metrics import ProcessInfo

    table = _tree() + [
        # A table read mid-reparenting can show a loop; the walk must stop.
        ProcessInfo(pid=4000, ppid=4001, pgid=RUNNER, rss_bytes=40 * GIB, name="a"),
        ProcessInfo(pid=4001, ppid=4000, pgid=RUNNER, rss_bytes=30 * GIB, name="b"),
    ]

    chosen = _victim(table, RUNNER, 4001)

    assert chosen is not None and chosen.pid == PYTEST


def test_the_sampler_passes_its_worker_pid_to_the_guard():
    from agent_worker.metrics import ProcessInfo

    table = _tree() + [
        ProcessInfo(pid=5000, ppid=1, pgid=RUNNER, rss_bytes=30 * GIB, name="python"),
    ]
    kills = Kills()
    sampler = _sampler(fraction_of_max=0.99, table=lambda: table, kill=kills, worker_pid=5000)

    sampler.sample_once()

    assert kills.sent == [(PYTEST, signal.SIGKILL)]


def test_the_sampler_defaults_the_worker_pid_to_its_own_process():
    """The worker builds the sampler, so its own pid is the worker's (lifecycle.py passes none)."""
    from agent_worker.metrics import ProcessInfo, ResourceSampler

    me = os.getpid()
    table = [p for p in _tree() if p.pid != me] + [
        ProcessInfo(pid=me, ppid=1, pgid=RUNNER, rss_bytes=30 * GIB, name="python"),
    ]
    kills = Kills()
    sampler = ResourceSampler(
        pid_provider=lambda: RUNNER,
        disk_provider=lambda: 0,
        memory_limit_bytes=LIMIT,
        cpu_meter=NoCpu(),
        clock=Clock(),
        memory_current_reader=lambda: LIMIT,
        memory_stat_reader=dict,
        memory_max_reader=lambda: LIMIT,
        process_table=lambda: table,
        kill=kills,
    )

    sampler.sample_once()

    assert kills.sent == [(PYTEST, signal.SIGKILL)]


def test_the_worker_logs_each_kill_when_it_reaps_the_runner(
    db, worker_factory, monkeypatch, tmp_path: Path
):
    from agent_worker import metrics
    from agent_worker.metrics import ResourceUsage

    from worker_seeds import seed_attempt

    monkeypatch.setattr(metrics, "CGROUP_ROOT", tmp_path / "no-cgroup-here")
    seed_attempt(db)
    worker, _, _ = worker_factory()
    warnings: list[tuple[str, dict]] = []
    monkeypatch.setattr(worker.log, "warning", lambda msg, **kw: warnings.append((msg, kw)))
    kill = {
        "pid": PYTEST,
        "name": "pytest",
        "rss_bytes": 4 * GIB,
        "memory_current_bytes": int(LIMIT * 0.96),
        "working_set_bytes": int(LIMIT * 0.95),
        "memory_max_bytes": LIMIT,
    }

    class Guarded:
        usage = ResourceUsage(peak_rss_bytes=100, memory_guard_kills=1)

        def __init__(self) -> None:
            self.kills = [dict(kill)]

        def stop(self):
            return self.usage

        def drain_points(self):
            return []

        def drain_guard_kills(self):
            out, self.kills = self.kills, []
            return out

    worker._sampler = Guarded()
    worker._stop_sampler()

    logged = [kw for msg, kw in warnings if msg == "memory guard killed the agent's largest process"]
    assert logged == [kill]
    assert worker._attempt_usage().memory_guard_kills == 1


def test_the_exported_usage_line_carries_the_kill_count():
    import io
    import json

    from agent_worker.logs import StructuredLogger
    from agent_worker.metrics import LoggingMetricsExporter, ResourceUsage

    stream = io.StringIO()
    LoggingMetricsExporter(StructuredLogger(stream=stream)).export(
        ResourceUsage(memory_guard_kills=2), {"tenant_id": "eng"}
    )

    line = json.loads(stream.getvalue().strip().splitlines()[-1])
    assert line["memory_guard_kills"] == 2
