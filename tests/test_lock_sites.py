"""Every write path must hold its lock while it writes.

A race cannot show a missing lock reliably, so these tests check the lock
directly. While a function runs, each write to a lock-protected file is
intercepted, and at that moment a second, separate ``FileLock`` on the same
lock file must fail to acquire. If a ``with <lock>:`` is removed or turned
into a no-op, the second lock succeeds and the test fails, every time.

The same is checked for the read that comes before the write. Reads are
intercepted too (``Path.read_text``, ``Path.open`` for reading and
``Path.glob``), and the last read of the protected data before the first write
must also have happened while the lock was held. Otherwise moving the read
outside the lock (so two writers read the same old records, and the second
write loses the first) would pass.

One test per lock site (12), plus one that the next id is chosen under the lock,
plus two for ``edit_work_package`` (its write and read are under the lock, and the
caller's ``plan`` runs under it too: 15 tests in all). The sites are: ledger.append;
state.append_work_package, append_work_package_with_new_id, update_wp_state,
update_work_package_fields, edit_work_package, declare_workstream; support._mutate_ticket,
_mutate_incident, new_ticket, save_reply_draft, open_incident,
record_maintenance, add_maintenance_task.
"""
from pathlib import Path

import filelock
import pytest

from build_platform import ledger, state, support
from build_platform.schemas import Config, WorkPackage, WPState
from build_platform.state import init_state_tree, save_config

T0 = "2026-01-05T00:00:00+00:00"
REAL_FILELOCK = filelock.FileLock

WP_FIELDS = {
    "title": "t", "workstream": "backend", "deliverable_id": "D-a",
    "tier": 1, "executor_persona": "build-backend-sme", "spec": "s",
    "acceptance": ["a"], "state": "defined", "created_by": "t",
    "created_at": "2026-05-25T10:00:00Z",
}


@pytest.fixture
def proj(tmp_path: Path) -> Path:
    init_state_tree(tmp_path)
    save_config(tmp_path, Config())
    support.init_support(tmp_path)
    return tmp_path


class Probe:
    """Records, for every write to a protected file, whether its lock was held."""

    def __init__(self, root: Path):
        self.root = root
        # (how, name, held); how is "open", "write_text", "replace" for writes
        # and "read_text", "read_open", "glob" for reads.
        self.events: list[tuple[str, str, bool]] = []
        sd = state.state_dir(root)
        self.targets = {
            "work-packages.jsonl": sd / "work-packages.jsonl.lock",
            ledger.ledger_path(root).name: Path(str(ledger.ledger_path(root)) + ".lock"),
            "tickets.jsonl": support.support_dir(root) / ".support.lock",
            "incidents.jsonl": support.support_dir(root) / ".support.lock",
            "maintenance.yml": support.support_dir(root) / ".support.lock",
        }
        self.drafts = support.support_dir(root) / "drafts"
        self.drafts_lock = support.support_dir(root) / ".support.lock"

    def _lock_for(self, path: Path) -> Path | None:
        if path == self.drafts or path.parent == self.drafts:
            return self.drafts_lock
        name = path.name[:-4] if path.name.endswith(".tmp") else path.name
        if path.parent in (state.state_dir(self.root), support.support_dir(self.root),
                           ledger.ledger_path(self.root).parent):
            return self.targets.get(name)
        return None

    def check(self, how: str, path: Path) -> None:
        lock_file = self._lock_for(Path(path))
        if lock_file is None:
            return
        other = REAL_FILELOCK(str(lock_file))
        try:
            other.acquire(timeout=0)
        except filelock.Timeout:
            held = True
        else:
            held = False
            other.release()
        self.events.append((how, Path(path).name, held))

    def writes_to(self, name: str) -> list[bool]:
        return [held for how, n, held in self.events
                if (n == name or n == name + ".tmp") and not how.startswith(("read", "glob"))]

    def assert_read_held(self, read_name: str, write_name: str | None = None) -> None:
        """The last read of ``read_name`` before the first write to ``write_name``
        (default: the same name) must have happened under the lock."""
        write_name = write_name or read_name
        names = {write_name, write_name + ".tmp"}
        reads_before: list[bool] = []
        saw_write = False
        for how, n, held in self.events:
            if n in names and not how.startswith(("read", "glob")):
                saw_write = True
                break
            if n == read_name and how.startswith(("read", "glob")):
                reads_before.append(held)
        assert saw_write, f"no write to {write_name} was seen, so the test proves nothing"
        assert reads_before, f"no read of {read_name} before the write was seen"
        assert reads_before[-1], f"{read_name} was read before the write without its lock held"

    def assert_held(self, *names: str) -> None:
        for name in names:
            seen = self.writes_to(name)
            assert seen, f"no write to {name} was seen, so the test proves nothing"
            assert all(seen), f"{name} was written without its lock held"


@pytest.fixture
def probe(proj: Path, monkeypatch) -> Probe:
    p = Probe(proj)
    real_open, real_write_text, real_replace = Path.open, Path.write_text, Path.replace
    real_read_text, real_glob = Path.read_text, Path.glob

    def spy_open(self, mode="r", *a, **kw):
        if any(c in mode for c in "awx+"):
            p.check("open", self)
        else:
            p.check("read_open", self)
        return real_open(self, mode, *a, **kw)

    def spy_read_text(self, *a, **kw):
        p.check("read_text", self)
        return real_read_text(self, *a, **kw)

    def spy_glob(self, *a, **kw):
        p.check("glob", self)
        return real_glob(self, *a, **kw)

    def spy_write_text(self, *a, **kw):
        p.check("write_text", self)
        return real_write_text(self, *a, **kw)

    def spy_replace(self, target):
        p.check("replace", Path(target))
        return real_replace(self, target)

    monkeypatch.setattr(Path, "open", spy_open)
    monkeypatch.setattr(Path, "write_text", spy_write_text)
    monkeypatch.setattr(Path, "replace", spy_replace)
    monkeypatch.setattr(Path, "read_text", spy_read_text)
    monkeypatch.setattr(Path, "glob", spy_glob)
    return p


def _wp(root: Path) -> WorkPackage:
    return state.append_work_package_with_new_id(root, dict(WP_FIELDS))


def _ticket(root: Path) -> str:
    return support.new_ticket(root, title="x", by="user:a", at=T0).id


# --------------------------------------------------------------------- ledger

def test_ledger_append_holds_the_ledger_lock(proj, probe):
    ledger.append(proj, "test.event", actor="t")  # the first append has nothing to read
    probe.events.clear()
    ledger.append(proj, "test.event", actor="t")
    probe.assert_held(ledger.ledger_path(proj).name)
    probe.assert_read_held(ledger.ledger_path(proj).name)


# ---------------------------------------------------------------------- state

def test_append_work_package_holds_the_wp_lock(proj, probe):
    wp = WorkPackage(id="WP-0001", **WP_FIELDS)
    state.append_work_package(proj, wp)
    probe.assert_held("work-packages.jsonl")


def test_append_with_new_id_holds_the_wp_lock(proj, probe):
    _wp(proj)
    probe.assert_held("work-packages.jsonl")


def test_next_id_is_read_under_the_wp_lock(proj, monkeypatch):
    """The id must be chosen inside the lock, or two writers can pick the same one."""
    _wp(proj)
    lock_file = state.state_dir(proj) / "work-packages.jsonl.lock"
    real = state.next_wp_id
    seen = []

    def spy(root):
        other = REAL_FILELOCK(str(lock_file))
        try:
            other.acquire(timeout=0)
        except filelock.Timeout:
            seen.append(True)
        else:
            other.release()
            seen.append(False)
        return real(root)

    monkeypatch.setattr(state, "next_wp_id", spy)
    _wp(proj)
    assert seen == [True]


def test_update_wp_state_holds_the_wp_lock(proj, probe):
    wp = _wp(proj)
    probe.events.clear()
    state.update_wp_state(proj, wp.id, WPState.DISPATCHED, by="t", event="e")
    probe.assert_held("work-packages.jsonl")
    probe.assert_read_held("work-packages.jsonl")


def test_update_work_package_fields_holds_the_wp_lock(proj, probe):
    wp = _wp(proj)
    probe.events.clear()
    state.update_work_package_fields(proj, wp.id, {"title": "new"}, by="t", event="e")
    probe.assert_held("work-packages.jsonl")
    probe.assert_read_held("work-packages.jsonl")


def test_edit_work_package_builds_the_edit_under_the_wp_lock(proj, probe):
    """The plan callback sees the package, so it must run with the lock held."""
    wp = _wp(proj)
    probe.events.clear()
    held_when_planned = []

    def plan(current):
        second = REAL_FILELOCK(str(state.state_dir(proj) / "work-packages.jsonl.lock"), timeout=0)
        try:
            second.acquire()
        except filelock.Timeout:
            held_when_planned.append(True)
        else:
            second.release()
            held_when_planned.append(False)
        return {"spec": current.spec + " more"}, "e"

    state.edit_work_package(proj, wp.id, plan, by="t")
    assert held_when_planned == [True]
    probe.assert_held("work-packages.jsonl")
    probe.assert_read_held("work-packages.jsonl")


def test_declare_workstream_reads_and_writes_under_its_lock(proj, monkeypatch):
    from build_platform.schemas import Workstream
    seen = []
    real_load = state.load_workstreams

    def spy(root):
        second = REAL_FILELOCK(str(state.state_dir(root) / "workstreams.yml.lock"), timeout=0)
        try:
            second.acquire()
        except filelock.Timeout:
            seen.append(True)
        else:
            second.release()
            seen.append(False)
        return real_load(root)

    state.save_workstreams(proj, [])
    monkeypatch.setattr(state, "load_workstreams", spy)
    assert state.declare_workstream(proj, Workstream(
        id="w", owner_persona="build-backend-sme", review_persona="x", description="d"))
    assert seen == [True]


# -------------------------------------------------------------------- support

def test_mutate_ticket_holds_the_support_lock(proj, probe):
    tid = _ticket(proj)
    probe.events.clear()
    support.triage_ticket(proj, tid, severity="sev2", by="user:a", at=T0)
    probe.assert_held("tickets.jsonl")
    probe.assert_read_held("tickets.jsonl")


def test_mutate_incident_holds_the_support_lock(proj, probe):
    inc = support.open_incident(proj, title="i", severity="sev2", by="user:a", at=T0)
    probe.events.clear()
    support.add_incident_note(proj, inc.id, "note", by="user:a", at=T0)
    probe.assert_held("incidents.jsonl")
    probe.assert_read_held("incidents.jsonl")


def test_new_ticket_holds_the_support_lock(proj, probe):
    _ticket(proj)
    probe.assert_held("tickets.jsonl")
    probe.assert_read_held("tickets.jsonl")


def test_save_reply_draft_holds_the_support_lock(proj, probe):
    tid = _ticket(proj)
    probe.events.clear()
    path = support.save_reply_draft(proj, tid, "hello", by="user:a", at=T0)
    assert path.exists()
    probe.assert_held(path.name)
    probe.assert_read_held("drafts", path.name)


def test_open_incident_holds_the_support_lock(proj, probe):
    support.open_incident(proj, title="i", severity="sev2", by="user:a", at=T0)
    probe.assert_held("incidents.jsonl")
    probe.assert_read_held("incidents.jsonl")


def test_record_maintenance_holds_the_support_lock(proj, probe):
    support.record_maintenance(proj, "deps-patching", by="user:a", at=T0)
    probe.assert_held("maintenance.yml")
    probe.assert_read_held("maintenance.yml")


def test_add_maintenance_task_holds_the_support_lock(proj, probe):
    support.add_maintenance_task(proj, task_id="extra-task", title="t", cadence_days=7,
                                 owner_persona="build-maintenance-sme", by="user:a", at=T0)
    probe.assert_held("maintenance.yml")
    probe.assert_read_held("maintenance.yml")
