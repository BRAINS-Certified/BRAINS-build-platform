"""Locking behaviour across real processes.

The tool takes a ``filelock.FileLock`` in ledger.py, state.py and support.py.
These tests use separate processes, because threads in one process do not
show what the operating system lock does. They guard the filelock 4 move:
parallel writers, a timeout, a stale lock file and a crash while holding.
"""
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import filelock
import pytest

from build_platform import ledger, state, support

PROCESSES = 6
PER_PROCESS = 8
LEDGER_PROCESSES = 8
LEDGER_PER_PROCESS = 40


def _run(code: str, *args: str) -> subprocess.Popen:
    return subprocess.Popen(
        [sys.executable, "-c", code, *args],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )


def _finish(procs: list[subprocess.Popen]) -> None:
    for p in procs:
        out, err = p.communicate(timeout=120)
        assert p.returncode == 0, err or out


LEDGER_WRITER = """
import sys
from pathlib import Path
from build_platform import ledger
root = Path(sys.argv[1]); n = int(sys.argv[2]); who = sys.argv[3]
if len(sys.argv) > 4:        # start barrier: say READY, then wait for GO on stdin
    print("READY", flush=True)
    sys.stdin.readline()
for i in range(n):
    ledger.append(root, "test.event", actor=who, data={"i": i})
"""

WP_WRITER = """
import sys
from pathlib import Path
from build_platform.schemas import WPState, WPTier
from build_platform.state import append_work_package_with_new_id
root = Path(sys.argv[1]); n = int(sys.argv[2])
for i in range(n):
    append_work_package_with_new_id(root, {
        "title": "t", "workstream": "backend", "deliverable_id": "D-a",
        "tier": WPTier.ONE, "executor_persona": "build-backend-sme", "spec": "s",
        "spec_files": [], "acceptance": ["a"], "depends_on": [], "consult": [],
        "state": WPState.DEFINED, "created_by": "tester",
        "created_at": "2026-05-25T10:00:00Z", "history": [],
    })
"""

# Holds the lock, prints READY, then either waits for stdin to close or dies.
HOLDER = """
import os, sys, time
import filelock
lock = filelock.FileLock(sys.argv[1])
lock.acquire()
print("READY", flush=True)
if sys.argv[2] == "crash":
    os._exit(9)          # no release, no cleanup
if sys.argv[2] == "wait":
    sys.stdin.read()
"""

LOCK_FACTORIES = {
    "ledger": lambda root: ledger._lock(root),
    "state": lambda root: state._wp_lock(root),
    "support": lambda root: support._lock(root),
}


@pytest.fixture
def root(tmp_path: Path) -> Path:
    state.init_state_tree(tmp_path)
    support.support_dir(tmp_path).mkdir(parents=True, exist_ok=True)
    return tmp_path


def test_parallel_ledger_writers_keep_one_unbroken_chain(root: Path):
    """All writers are started, then released together, so they really overlap."""
    procs = [_run(LEDGER_WRITER, str(root), str(LEDGER_PER_PROCESS), f"w{i}", "barrier")
             for i in range(LEDGER_PROCESSES)]
    try:
        for p in procs:
            assert p.stdout.readline().strip() == "READY"
        for p in procs:
            p.stdin.write("GO\n")
            p.stdin.flush()
    except BaseException:
        for p in procs:
            p.kill()
        raise
    _finish(procs)
    total = LEDGER_PROCESSES * LEDGER_PER_PROCESS
    lines = [json.loads(x) for x in ledger.ledger_path(root).read_text().splitlines() if x]
    assert [r["seq"] for r in lines] == list(range(1, total + 1))
    result = ledger.verify(root)
    assert result["ok"], result["problems"]
    assert result["records"] == total


def test_parallel_work_package_writers_never_share_an_id(root: Path):
    procs = [_run(WP_WRITER, str(root), str(PER_PROCESS)) for _ in range(PROCESSES)]
    _finish(procs)
    ids = [wp.id for wp in state.load_work_packages(root)]
    total = PROCESSES * PER_PROCESS
    assert len(ids) == total
    assert len(set(ids)) == total
    assert sorted(ids) == [f"WP-{n:04d}" for n in range(1, total + 1)]


@pytest.mark.parametrize("name", sorted(LOCK_FACTORIES))
def test_second_process_times_out_while_lock_is_held(root: Path, name: str):
    lock = LOCK_FACTORIES[name](root)
    holder = _run(HOLDER, lock.lock_file, "wait")
    try:
        assert holder.stdout.readline().strip() == "READY"
        started = time.monotonic()
        with pytest.raises(filelock.Timeout):
            LOCK_FACTORIES[name](root).acquire(timeout=0.3)
        assert 0.25 <= time.monotonic() - started < 5
        holder.stdin.close()
        holder.wait(timeout=30)
        with LOCK_FACTORIES[name](root).acquire(timeout=5):
            pass
    finally:
        if holder.poll() is None:
            holder.kill()
            holder.communicate()


@pytest.mark.parametrize("name", sorted(LOCK_FACTORIES))
def test_stale_lock_file_does_not_block(root: Path, name: str):
    """A lock file left behind by a dead process, even an old one with junk in it."""
    lock = LOCK_FACTORIES[name](root)
    stale = Path(lock.lock_file)
    stale.write_text("pid 999999 left this behind\n")
    old = time.time() - 30 * 86400
    os.utime(stale, (old, old))
    with LOCK_FACTORIES[name](root).acquire(timeout=2):
        pass


def test_stale_lock_file_does_not_block_a_real_write(root: Path):
    stale = Path(str(ledger.ledger_path(root)) + ".lock")
    stale.write_text("stale")
    old = time.time() - 30 * 86400
    os.utime(stale, (old, old))
    rec = ledger.append(root, "test.event", actor="t")
    assert rec["seq"] == 1
    wp = state.append_work_package_with_new_id(root, json.loads(json.dumps({
        "title": "t", "workstream": "backend", "deliverable_id": "D-a",
        "tier": 1, "executor_persona": "build-backend-sme", "spec": "s",
        "acceptance": ["a"], "state": "defined", "created_by": "t",
        "created_at": "2026-05-25T10:00:00Z",
    })))
    assert wp.id == "WP-0001"


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals")
@pytest.mark.parametrize("how", ["crash", "kill"])
@pytest.mark.parametrize("name", sorted(LOCK_FACTORIES))
def test_crash_while_holding_frees_the_lock(root: Path, name: str, how: str):
    lock = LOCK_FACTORIES[name](root)
    holder = _run(HOLDER, lock.lock_file, "crash" if how == "crash" else "wait")
    try:
        assert holder.stdout.readline().strip() == "READY"
        if how == "kill":
            with pytest.raises(filelock.Timeout):
                LOCK_FACTORIES[name](root).acquire(timeout=0.2)
            os.kill(holder.pid, signal.SIGKILL)
        holder.wait(timeout=30)
        with LOCK_FACTORIES[name](root).acquire(timeout=5):
            pass
    finally:
        if holder.poll() is None:
            holder.kill()
        holder.communicate()



@pytest.mark.skipif(not hasattr(signal, "SIGKILL"), reason="needs SIGKILL")
def test_ledger_stays_valid_after_a_writer_is_killed_mid_stream(root: Path):
    ledger.append(root, "test.event", actor="before")
    victim = _run(LEDGER_WRITER, str(root), "100000", "victim")
    try:
        # Wait until the victim has really written, instead of a fixed sleep.
        deadline = time.monotonic() + 60
        while '"actor":"victim"' not in ledger.ledger_path(root).read_text():
            assert victim.poll() is None, "victim exited before writing"
            assert time.monotonic() < deadline, "victim never wrote a record"
            time.sleep(0.01)
        os.kill(victim.pid, signal.SIGKILL)
    finally:
        if victim.poll() is None:
            victim.kill()
        victim.communicate()
    ledger.append(root, "test.event", actor="after", data={"mark": "after"})
    result = ledger.verify(root)
    assert result["ok"], result["problems"]
    assert ledger.head(root)["actor"] == "after"
    assert result["records"] >= 3
