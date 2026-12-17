"""Parallel commands must not lose each other's changes.

Every command that changes a package, a ticket, an incident, a workstream or a
persona is run by several real processes at once. Each process waits at a
barrier (a file that appears when all of them have started) so they really do
overlap. Afterwards every change must be there, and the ledger must still
verify (no history event without its record).

``test_edit_*_race`` also checks the one race that no amount of waiting can make
reliable: another edit lands between this command's first read and its write.
"""
import subprocess
import sys
import time
from pathlib import Path

import pytest
from click.testing import CliRunner

from build_platform import ledger, state, support
from build_platform.cli import package_edit
from build_platform.cli.package_edit import edit_cmd
from build_platform.cli.persona import persona_group
from build_platform.state import load_work_packages, load_workstreams

from .test_governance import _init, _package

N = 6
WRAPPER = """
import sys, time, pathlib
go = pathlib.Path(sys.argv[1])
ready = pathlib.Path(sys.argv[2])
from build_platform.cli.main import cli
ready.touch()
deadline = time.time() + 60
while not go.exists() and time.time() < deadline:
    time.sleep(0.005)
sys.argv = ["bbp"] + sys.argv[3:]
cli()
"""


def run_parallel(tmp: Path, commands: list[list[str]]) -> list[subprocess.CompletedProcess]:
    """Start every command, release them together, return their results."""
    go = tmp / "go"
    go.unlink(missing_ok=True)
    procs, readies = [], []
    for i, args in enumerate(commands):
        ready = tmp / f"ready-{i}"
        ready.unlink(missing_ok=True)
        readies.append(ready)
        procs.append(subprocess.Popen(
            [sys.executable, "-c", WRAPPER, str(go), str(ready), *args],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True))
    deadline = time.time() + 60
    while not all(r.exists() for r in readies) and time.time() < deadline:
        time.sleep(0.01)
    go.touch()
    out = []
    for p in procs:
        stdout, stderr = p.communicate(timeout=120)
        out.append(subprocess.CompletedProcess(p.args, p.returncode, stdout, stderr))
    return out


def all_ok(results):
    for r in results:
        assert r.returncode == 0, r.stdout + r.stderr


@pytest.fixture
def project(tmp_path):
    runner = _init(tmp_path)
    wp = _package(runner, tmp_path)
    return tmp_path, wp


# ----------------------------------------------------------------- packages

def test_parallel_append_spec_keeps_every_text(project):
    root, wp = project
    results = run_parallel(root, [
        ["edit", "--root", str(root), "--wp", wp, "--append-spec", f"TEXT-{i}"] for i in range(N)])
    all_ok(results)
    spec = state.load_wp_state(root)[wp].spec
    assert spec.startswith("do it")
    for i in range(N):
        assert f"TEXT-{i}" in spec, f"edit {i} reported success but its text is gone"
    assert ledger.verify(root)["ok"]


def test_parallel_list_edits_keep_every_item(project):
    root, wp = project
    cmds = []
    for i in range(N):
        cmds.append(["edit", "--root", str(root), "--wp", wp, "--add-file", f"f{i}.py",
                     "--add-accept", f"accept-{i}", "--add-consult", f"build-c{i}"])
    all_ok(run_parallel(root, cmds))
    got = state.load_wp_state(root)[wp]
    assert {f"f{i}.py" for i in range(N)} <= set(got.spec_files)
    assert {f"accept-{i}" for i in range(N)} <= set(got.acceptance)
    assert {f"build-c{i}" for i in range(N)} <= set(got.consult)
    assert len(got.history) == N
    assert ledger.verify(root)["ok"]


def test_parallel_scalar_edits_all_land_in_history(project):
    root, wp = project
    cmds = [["edit", "--root", str(root), "--wp", wp, "--title", f"title-{i}"] for i in range(N)]
    all_ok(run_parallel(root, cmds))
    got = state.load_wp_state(root)[wp]
    assert got.title.startswith("title-")
    assert len(got.history) == N
    assert ledger.verify(root)["ok"]


def test_parallel_state_changes_keep_every_history_event(project):
    root, wp = project
    code = ("import sys; from pathlib import Path; from build_platform import state; "
            "from build_platform.schemas import WPState; "
            "state.update_wp_state(Path(sys.argv[1]), sys.argv[2], WPState.BLOCKED, "
            "by='t', event='ev-' + sys.argv[3])")
    procs = [subprocess.Popen([sys.executable, "-c", code, str(root), wp, str(i)],
                              stderr=subprocess.PIPE, text=True) for i in range(N)]
    for p in procs:
        assert p.wait(timeout=120) == 0, p.stderr.read()
    events = [h.event for h in state.load_wp_state(root)[wp].history]
    assert sorted(events) == sorted(f"ev-{i}" for i in range(N))
    assert ledger.verify(root)["ok"]


def test_parallel_package_creation_gives_distinct_ids_and_declares_each_workstream(tmp_path):
    runner = _init(tmp_path)
    cmds = [["package", "--root", str(tmp_path), "--title", f"p{i}", "--workstream", f"ws{i}",
             "--deliverable", "D-a", "--tier", "2", "--executor", "build-backend-sme",
             "--spec", "s", "--file", "a.py", "--accept", "ok", "--json"] for i in range(N)]
    all_ok(run_parallel(tmp_path, cmds))
    assert runner is not None
    ids = [w.id for w in load_work_packages(tmp_path)]
    assert len(ids) == N and len(set(ids)) == N
    declared = {w.id for w in load_workstreams(tmp_path)}
    assert {f"ws{i}" for i in range(N)} <= declared, "a workstream declaration was lost"
    assert ledger.verify(tmp_path)["ok"]


# ----------------------------------------------------------------- personas

def test_parallel_persona_register_lets_exactly_one_win(tmp_path):
    _init(tmp_path)
    cmds = [["persona", "register", "--root", str(tmp_path), "--id", "build-parallel-sme",
             "--description", f"d{i}", "--mission", f"mission {i}", "--json"] for i in range(N)]
    results = run_parallel(tmp_path, cmds)
    codes = sorted(r.returncode for r in results)
    assert codes == [0] + [3] * (N - 1), [r.stdout + r.stderr for r in results]
    winner = next(i for i, r in enumerate(results) if r.returncode == 0)
    text = (tmp_path / ".brains-build" / "personas" / "build-parallel-sme.md").read_text()
    assert f"mission {winner}" in text and text.count("mission ") >= 1


def test_register_without_force_never_overwrites(tmp_path):
    _init(tmp_path)
    args = ["register", "--root", str(tmp_path), "--id", "build-keep-sme",
            "--description", "d", "--mission", "first"]
    runner = CliRunner()
    assert runner.invoke(persona_group, args).exit_code == 0
    r = runner.invoke(persona_group, [*args[:-1], "second"])
    assert r.exit_code == 3
    assert "first" in (tmp_path / ".brains-build" / "personas" / "build-keep-sme.md").read_text()
    assert runner.invoke(persona_group, [*args[:-1], "second", "--force"]).exit_code == 0


# ------------------------------------------------------------------ support

@pytest.fixture
def support_project(tmp_path):
    _init(tmp_path)
    support.init_support(tmp_path)
    return tmp_path


def test_parallel_tickets_and_triage(support_project):
    root = support_project
    all_ok(run_parallel(root, [
        ["support", "ticket", "new", "--root", str(root), "--title", f"t{i}", "--by", "user:a"]
        for i in range(N)]))
    tickets = support.load_tickets(root)
    assert sorted(t.id for t in tickets) == [f"TKT-{i:04d}" for i in range(1, N + 1)]
    all_ok(run_parallel(root, [
        ["support", "ticket", "triage", "--root", str(root), "--id", "TKT-0001",
         "--severity", "sev3", "--assignee", f"build-a{i}", "--by", "user:a"] for i in range(N)]))
    t = support.get_ticket(root, "TKT-0001")
    assert len(t.history) == 1 + N, "a triage reported success but its history event is gone"
    assert ledger.verify(root)["ok"]


def test_parallel_incidents_and_notes(support_project):
    root = support_project
    all_ok(run_parallel(root, [
        ["support", "incident", "open", "--root", str(root), "--title", f"i{i}",
         "--severity", "sev2", "--by", "user:a"] for i in range(N)]))
    incidents = support.load_incidents(root)
    assert len({i.id for i in incidents}) == N
    all_ok(run_parallel(root, [
        ["support", "incident", "note", "--root", str(root), "--id", incidents[0].id,
         "--note", f"note-{i}", "--by", "user:a"] for i in range(N)]))
    notes = [n.note for n in support.get_incident(root, incidents[0].id).timeline]
    assert {f"note-{i}" for i in range(N)} <= set(notes)
    assert ledger.verify(root)["ok"]


def test_parallel_maintenance_tasks(support_project):
    root = support_project
    all_ok(run_parallel(root, [
        ["support", "maintenance", "add", "--root", str(root), "--id", f"task-{i}",
         "--title", f"x{i}", "--cadence-days", "7", "--owner", "build-backend-sme",
         "--by", "user:a"] for i in range(N)]))
    ids = {t.id for t in support.load_maintenance(root)}
    assert {f"task-{i}" for i in range(N)} <= ids


# ----------------------------------------------------- the race, made certain

def _race_during_first_read(monkeypatch, root: Path, wp: str, other: list[str]) -> None:
    """After the command under test has read the package, another edit runs to the end."""
    real = package_edit.load_wp_state
    fired = []

    def load_then_race(path):
        snapshot = real(path)
        if not fired:
            fired.append(1)
            r = CliRunner().invoke(edit_cmd, ["--root", str(root), "--wp", wp, *other])
            assert r.exit_code == 0, r.output
        return snapshot

    monkeypatch.setattr(package_edit, "load_wp_state", load_then_race)


def test_edit_append_spec_race(project, monkeypatch):
    root, wp = project
    _race_during_first_read(monkeypatch, root, wp, ["--append-spec", "FROM-OTHER"])
    r = CliRunner().invoke(edit_cmd, ["--root", str(root), "--wp", wp,
                                      "--append-spec", "FROM-THIS"])
    assert r.exit_code == 0, r.output
    spec = state.load_wp_state(root)[wp].spec
    assert "FROM-OTHER" in spec and "FROM-THIS" in spec


def test_edit_list_race(project, monkeypatch):
    root, wp = project
    _race_during_first_read(monkeypatch, root, wp, ["--add-file", "other.py"])
    r = CliRunner().invoke(edit_cmd, ["--root", str(root), "--wp", wp, "--add-file", "mine.py"])
    assert r.exit_code == 0, r.output
    files = state.load_wp_state(root)[wp].spec_files
    assert "other.py" in files and "mine.py" in files


def test_edit_that_becomes_a_no_op_under_the_lock_changes_nothing(project, monkeypatch):
    """The same change landing first from another command leaves nothing for this one."""
    root, wp = project
    _race_during_first_read(monkeypatch, root, wp, ["--title", "same"])
    r = CliRunner().invoke(edit_cmd, ["--root", str(root), "--wp", wp, "--title", "same"])
    assert r.exit_code == 1
    assert len(state.load_wp_state(root)[wp].history) == 1


# ----------------------------------------------------------- audit (R1)

AUDIT_N = 8
AUDIT_WRAPPER = """
import sys, time, pathlib
from datetime import datetime, timezone
go = pathlib.Path(sys.argv[1])
ready = pathlib.Path(sys.argv[2])
root = pathlib.Path(sys.argv[3])
from build_platform.audit import AuditEntry, write_audit
ready.touch()
deadline = time.time() + 60
while not go.exists() and time.time() < deadline:
    time.sleep(0.002)
e = AuditEntry(wp_id="WP-0001",
               timestamp=datetime.now(timezone.utc).isoformat(timespec="seconds"),
               persona="build-backend-sme", model="m", tier=2, runtime_seconds=1.0,
               result="done")
p = write_audit(root, e)
print(p.name)
"""


def _run_parallel_audit(tmp: Path, n: int) -> list[subprocess.CompletedProcess]:
    """Same barrier as `run_parallel`, but for direct `write_audit` calls."""
    go = tmp / "go-audit"
    go.unlink(missing_ok=True)
    procs, readies = [], []
    for i in range(n):
        ready = tmp / f"ready-audit-{i}"
        ready.unlink(missing_ok=True)
        readies.append(ready)
        procs.append(subprocess.Popen(
            [sys.executable, "-c", AUDIT_WRAPPER, str(go), str(ready), str(tmp)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True))
    deadline = time.time() + 60
    while not all(r.exists() for r in readies) and time.time() < deadline:
        time.sleep(0.01)
    go.touch()
    out = []
    for p in procs:
        stdout, stderr = p.communicate(timeout=120)
        out.append(subprocess.CompletedProcess(p.args, p.returncode, stdout, stderr))
    return out


def test_parallel_audit_writes_never_overwrite_each_other(tmp_path):
    """Several writers racing for the same wp_id and the same second-resolution
    timestamp must each keep their own file: before the fix, `write_audit`
    named the file by wp_id and second and wrote it with no lock and no
    exclusive create, so the later writers silently overwrote the earlier
    ones' file (about one run in four lost at least one file under this much
    overlap, every time all writers landed in the same second)."""
    from build_platform.state import init_state_tree
    init_state_tree(tmp_path)
    results = _run_parallel_audit(tmp_path, AUDIT_N)
    for r in results:
        assert r.returncode == 0, r.stdout + r.stderr
    names = [r.stdout.strip() for r in results]
    assert len(set(names)) == AUDIT_N, f"two writers were handed the same audit filename: {names}"
    audit_dir = tmp_path / ".brains-build" / "audit"
    on_disk = sorted(p.name for p in audit_dir.glob("*.md"))
    assert on_disk == sorted(names), (
        f"a later write overwrote an earlier one: reported {sorted(names)}, found {on_disk}")
    index_lines = [ln for ln in (audit_dir / "index.jsonl").read_text(encoding="utf-8").splitlines()
                   if ln.strip()]
    assert len(index_lines) == AUDIT_N
    v = ledger.verify(tmp_path)
    assert v["ok"], v["problems"]
