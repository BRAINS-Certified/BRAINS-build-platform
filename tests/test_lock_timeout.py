"""A stuck lock holder must not block writers forever.

A real second process holds the lock and never lets go. Each write path must
then give up after the (shortened) timeout with an error that names the lock
file and says what to do, leave every record file byte for byte as it was, and
keep the ledger verifying. ``ledger.try_append`` must return and warn instead
of raising.
"""
import subprocess
import sys
import time
from pathlib import Path

import filelock
import pytest

from build_platform import ledger, locking, state, support
from build_platform.schemas import Config, WPState
from build_platform.state import init_state_tree, save_config

T0 = "2026-01-05T00:00:00+00:00"
WP_FIELDS = {
    "title": "t", "workstream": "backend", "deliverable_id": "D-a",
    "tier": 1, "executor_persona": "build-backend-sme", "spec": "s",
    "acceptance": ["a"], "state": "defined", "created_by": "t",
    "created_at": "2026-05-25T10:00:00Z",
}
HOLDER = """
import sys
import filelock
lock = filelock.FileLock(sys.argv[1])
lock.acquire()
print("READY", flush=True)
sys.stdin.read()
"""
WAIT = 0.4


@pytest.fixture
def proj(tmp_path: Path, monkeypatch) -> Path:
    init_state_tree(tmp_path)
    save_config(tmp_path, Config())
    support.init_support(tmp_path)
    monkeypatch.setattr(locking, "LOCK_TIMEOUT", WAIT)
    return tmp_path


class Held:
    """Hold one lock file from another process until the block ends."""

    def __init__(self, lock_file: Path):
        self.lock_file = lock_file

    def __enter__(self):
        self.p = subprocess.Popen([sys.executable, "-c", HOLDER, str(self.lock_file)],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        assert self.p.stdout.readline().strip() == "READY"
        return self

    def __exit__(self, *exc):
        self.p.stdin.close()
        self.p.wait(timeout=30)


def ledger_lock(root: Path) -> Path:
    return Path(str(ledger.ledger_path(root)) + ".lock")


def wp_lock(root: Path) -> Path:
    return state.state_dir(root) / "work-packages.jsonl.lock"


def support_lock(root: Path) -> Path:
    return support.support_dir(root) / ".support.lock"


def snapshot(root: Path) -> dict[str, bytes]:
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*"))
            if p.is_file() and p.suffix != ".lock"}


def seed(root: Path) -> str:
    wp = state.append_work_package_with_new_id(root, dict(WP_FIELDS))
    support.new_ticket(root, title="x", by="user:a", at=T0)
    return wp.id


def test_default_timeout_is_sixty_seconds():
    assert locking.LOCK_TIMEOUT == 60


def test_no_lock_helper_waits_forever(proj):
    for lock in (ledger._lock(proj), state._wp_lock(proj), support._lock(proj)):
        assert lock.timeout == WAIT


def assert_clear_error(exc: BaseException, lock_file: Path) -> None:
    text = str(exc)
    assert str(lock_file) in text
    assert "nothing was written" in text
    assert "Wait for it to finish" in text
    assert "run the command again" in text


WRITERS = {
    "ledger.append": (ledger_lock,
                      lambda r, wid: ledger.append(r, "test.event", actor="t")),
    "state.append_work_package_with_new_id": (
        wp_lock, lambda r, wid: state.append_work_package_with_new_id(r, dict(WP_FIELDS))),
    "state.update_wp_state": (
        wp_lock, lambda r, wid: state.update_wp_state(
            r, wid, WPState.DISPATCHED, by="t", event="e")),
    "state.update_work_package_fields": (
        wp_lock, lambda r, wid: state.update_work_package_fields(
            r, wid, {"title": "new"}, by="t", event="e")),
    "support.new_ticket": (
        support_lock, lambda r, wid: support.new_ticket(r, title="y", by="user:a", at=T0)),
    "support.open_incident": (
        support_lock, lambda r, wid: support.open_incident(
            r, title="i", severity="sev2", by="user:a", at=T0)),
    "support.record_maintenance": (
        support_lock, lambda r, wid: support.record_maintenance(
            r, "deps-patching", by="user:a", at=T0)),
}


@pytest.mark.parametrize("name", sorted(WRITERS))
def test_held_lock_gives_a_clear_error_and_changes_nothing(proj, name):
    lock_for, call = WRITERS[name]
    wid = seed(proj)
    before = snapshot(proj)
    with Held(lock_for(proj)):
        t0 = time.monotonic()
        with pytest.raises(locking.LockTimeoutError) as info:
            call(proj, wid)
        elapsed = time.monotonic() - t0
    assert WAIT * 0.8 <= elapsed < WAIT + 10
    assert isinstance(info.value, filelock.Timeout)
    assert_clear_error(info.value, lock_for(proj))
    assert snapshot(proj) == before
    assert ledger.verify(proj)["ok"]
    # Once the holder is gone the same call works.
    call(proj, wid)
    assert ledger.verify(proj)["ok"]


def test_try_append_gives_up_and_warns(proj, capsys):
    seed(proj)
    before = snapshot(proj)
    with Held(ledger_lock(proj)):
        t0 = time.monotonic()
        result = ledger.try_append(proj, "test.event", actor="t")
        elapsed = time.monotonic() - t0
    assert result is None
    assert elapsed < WAIT + 10
    err = capsys.readouterr().err
    assert "The change was saved, but its ledger record (test.event) was NOT written" in err
    assert "Do not run the command again" in err
    assert "nothing was written" not in err
    assert str(ledger_lock(proj)) in err
    assert snapshot(proj) == before
    assert ledger.verify(proj)["ok"]
    assert "Free the lock" in err  # this one really is a lock timeout


def test_try_append_says_free_the_lock_only_for_a_lock_error(proj, capsys, monkeypatch):
    """A non-lock failure (a full disk, a permission error, ...) must not be
    told to "free the lock": that is not the fix, and saying so is misleading
    (WP-0081 rework 2, R7)."""
    seed(proj)

    def boom(*a, **k):
        raise OSError("No space left on device")

    monkeypatch.setattr(ledger, "append", boom)
    result = ledger.try_append(proj, "test.event", actor="t")
    assert result is None
    err = capsys.readouterr().err
    assert "No space left on device" in err
    assert "Free the lock" not in err
    assert "Fix the problem above, then run" in err


def test_a_stuck_ledger_lock_does_not_stop_a_state_change(proj, capsys):
    """State writes use try_append: the work-package update lands, the ledger record is skipped."""
    wid = seed(proj)
    records_before = ledger.verify(proj)["records"]
    with Held(ledger_lock(proj)):
        state.update_wp_state(proj, wid, WPState.DISPATCHED, by="t", event="e")
    assert state.load_wp_state(proj)[wid].state == WPState.DISPATCHED
    assert "ledger record (wp.state) was NOT written" in capsys.readouterr().err
    report = ledger.verify(proj)
    assert report["records"] == records_before  # the ledger itself was not touched
    # ...and verify says plainly that the change has no record.
    assert not report["ok"]
    assert [(u["wp_id"], u["kind"]) for u in report["unrecorded"]] == [(wid, "state")]
    assert {p["type"] for p in report["problems"]} == {"unrecorded"}


def test_a_stuck_state_lock_blocks_state_writes_only_for_the_timeout(proj):
    wid = seed(proj)
    with Held(wp_lock(proj)):
        with pytest.raises(locking.LockTimeoutError):
            state.update_wp_state(proj, wid, WPState.DISPATCHED, by="t", event="e")
        # a different lock is unaffected
        ledger.append(proj, "test.event", actor="t")
