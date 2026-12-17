"""A change saved without its ledger record must be found and must never help a gate.

A real second process holds the ledger lock while a real command runs. The
command still saves the work-package change (state writes never wait on the
ledger), but its ledger record is skipped. These tests check what then happens
to gates (T1), to `govern verify` and `govern status` (T2), and to the words and
exit code on the command line (T3).
"""
import json
import subprocess
import sys
from pathlib import Path

import pytest

from build_platform import gates, ledger, locking
from build_platform.cli.complete import complete_cmd
from build_platform.cli.dispatch import dispatch_cmd
from build_platform.cli.gate import gate_group
from build_platform.cli.govern import govern_group
from build_platform.cli.main import cli
from build_platform.cli.transition import transition_cmd
from build_platform.schemas import WPState
from build_platform.state import load_config, load_wp_state

from .test_governance import _init, _package, _to_review, _verdict
from .test_lock_timeout import WAIT, Held, ledger_lock


@pytest.fixture(autouse=True)
def short_wait(monkeypatch):
    monkeypatch.setattr(locking, "LOCK_TIMEOUT", WAIT)


def _approved_then_sent_back(root: Path):
    """A package with every gate passed, then sent back for rework."""
    runner = _init(root)
    wp = _package(runner, root)
    _to_review(runner, root, wp)
    assert _verdict(runner, root, wp, "code-review", "build-code-review-sme").exit_code == 0
    assert _verdict(runner, root, wp, "qa", "build-qa-sme").exit_code == 0
    r = runner.invoke(transition_cmd, ["--root", str(root), "--wp", wp, "--to", "defined",
                                       "--by", "user:m", "--reason", "rework"])
    assert r.exit_code == 0, r.output
    return runner, wp


def _dispatch_with_ledger_stuck(runner, root: Path, wp: str):
    with Held(ledger_lock(root)):
        r = runner.invoke(cli, ["dispatch", "--root", str(root), "--wp", wp, "--json"])
    assert r.exit_code == 0, r.output
    assert load_wp_state(root)[wp].state == WPState.DISPATCHED
    return r


def _status(root: Path, wp: str) -> dict:
    return gates.gate_status(root, load_wp_state(root)[wp], load_config(root))


# ------------------------------------------------------------ T1: gates

def test_a_dispatch_the_ledger_lacks_does_not_keep_old_approvals_valid(tmp_path):
    runner, wp = _approved_then_sent_back(tmp_path)
    _dispatch_with_ledger_stuck(runner, tmp_path, wp)
    # The ledger has no new dispatch record, so the ledger alone would still
    # count the approvals from before the rework.
    assert gates._cycle_start(ledger.records_for_wp(tmp_path, wp)) < \
        max(r["seq"] for r in ledger.records_for_wp(tmp_path, wp) if r["kind"] == "gate.verdict")

    status = _status(tmp_path, wp)
    assert status["missing"] == ["code-review", "qa"]
    assert not status["satisfied"]
    assert len(status["ledger_gaps"]) == 1

    r = runner.invoke(gate_group, ["status", "--root", str(tmp_path), "--wp", wp])
    assert r.exit_code == 0
    assert "----  code-review" in r.output and "----  qa" in r.output
    assert "no ledger" in r.output

    r = runner.invoke(complete_cmd, ["--root", str(tmp_path), "--wp", wp, "--json"])
    assert r.exit_code == 6, r.output
    assert "code-review" in r.output and "qa" in r.output
    assert load_wp_state(tmp_path)[wp].state == WPState.DISPATCHED


def test_the_done_transition_is_also_refused(tmp_path):
    runner, wp = _approved_then_sent_back(tmp_path)
    _dispatch_with_ledger_stuck(runner, tmp_path, wp)
    r = runner.invoke(transition_cmd, ["--root", str(tmp_path), "--wp", wp, "--to", "done",
                                       "--by", "user:m", "--reason", "x"])
    assert r.exit_code == 6, r.output
    assert load_wp_state(tmp_path)[wp].state == WPState.DISPATCHED


def test_verdicts_given_after_the_gap_count_again(tmp_path):
    runner, wp = _approved_then_sent_back(tmp_path)
    _dispatch_with_ledger_stuck(runner, tmp_path, wp)
    floor = max(g["at"] for g in _status(tmp_path, wp)["ledger_gaps"])
    later = "2999-01-01T00:00:00+00:00"
    assert later > floor
    for gate, who in (("code-review", "build-code-review-sme"), ("qa", "build-qa-sme")):
        ledger.append(tmp_path, "gate.verdict", actor=who, wp_id=wp, at=later, data={
            "gate": gate, "verdict": "pass", "findings": [], "evidence": [], "notes": ""})
    assert _status(tmp_path, wp)["satisfied"]


def test_no_gap_means_the_old_rule_is_unchanged(tmp_path):
    runner, wp = _approved_then_sent_back(tmp_path)
    r = runner.invoke(dispatch_cmd, ["--root", str(tmp_path), "--wp", wp, "--json"])
    assert r.exit_code == 0, r.output
    status = _status(tmp_path, wp)
    assert status["ledger_gaps"] == []
    assert status["missing"] == ["code-review", "qa"]  # stale because the ledger saw the dispatch


def test_a_missing_edit_record_does_not_hide_valid_verdicts(tmp_path):
    runner = _init(tmp_path)
    wp = _package(runner, tmp_path)
    _to_review(runner, tmp_path, wp)
    _verdict(runner, tmp_path, wp, "code-review", "build-code-review-sme")
    _verdict(runner, tmp_path, wp, "qa", "build-qa-sme")
    from build_platform.cli.package_edit import edit_cmd
    with Held(ledger_lock(tmp_path)):
        r = runner.invoke(edit_cmd, ["--root", str(tmp_path), "--wp", wp, "--title", "new"])
    assert r.exit_code == 0, r.output
    status = _status(tmp_path, wp)
    assert [g["kind"] for g in status["ledger_gaps"]] == ["edit"]
    assert status["satisfied"]  # an edit never starts a new cycle


# ------------------------------------------------------------ T2: find it

def test_verify_and_status_report_the_unrecorded_change(tmp_path):
    runner, wp = _approved_then_sent_back(tmp_path)
    assert runner.invoke(govern_group, ["verify", "--root", str(tmp_path)]).exit_code == 0
    _dispatch_with_ledger_stuck(runner, tmp_path, wp)

    r = runner.invoke(govern_group, ["verify", "--root", str(tmp_path)])
    assert r.exit_code == 1
    assert "unrecorded" in r.output and wp in r.output and "no ledger record" in r.output
    assert "Traceback" not in r.output

    r = runner.invoke(govern_group, ["verify", "--root", str(tmp_path), "--json"])
    result = json.loads(r.output)
    assert not result["ok"]
    assert [(u["wp_id"], u["kind"]) for u in result["unrecorded"]] == [(wp, "state")]
    assert result["unrecorded"][0]["event"].startswith("tier-2 brief")
    # The chain itself is fine. The dispatch can also rewrite an audit file whose new ledger
    # record was skipped too, which verify then reports as a changed file.
    types = {p["type"] for p in result["problems"]}
    assert "unrecorded" in types and types <= {"unrecorded", "file-changed"}

    r = runner.invoke(govern_group, ["status", "--root", str(tmp_path)])
    assert "PROBLEMS" in r.output and "NO LEDGER RECORD" in r.output and wp in r.output


def test_a_normal_project_has_no_gaps(tmp_path):
    runner, wp = _approved_then_sent_back(tmp_path)
    runner.invoke(dispatch_cmd, ["--root", str(tmp_path), "--wp", wp, "--json"])
    result = ledger.verify(tmp_path)
    assert result["ok"] and result["unrecorded"] == []


def test_two_identical_events_need_two_records(tmp_path):
    runner, wp = _approved_then_sent_back(tmp_path)
    path = tmp_path / ".brains-build" / "work-packages.jsonl"
    rec = json.loads(path.read_text().splitlines()[0])
    rec["history"].append(rec["history"][-1])  # the same event twice, one record
    path.write_text(json.dumps(rec) + "\n")
    assert len(ledger.unrecorded_history(tmp_path)) == 1


def test_a_project_without_a_work_package_file_has_no_gaps(tmp_path):
    (tmp_path / ".brains-build").mkdir()
    assert ledger.unrecorded_history(tmp_path) == []


# ------------------------------------------------------------ T3: the words

def test_try_append_says_the_change_was_saved_and_not_to_repeat_it(tmp_path):
    runner, wp = _approved_then_sent_back(tmp_path)
    r = _dispatch_with_ledger_stuck(runner, tmp_path, wp)
    assert "The change was saved, but its ledger record (wp.state) was NOT written" in r.output
    assert "Do not run the command again" in r.output
    assert str(ledger_lock(tmp_path)) in r.output
    assert "nothing was written" not in r.output


def _bbp_process(args: list[str]) -> subprocess.CompletedProcess:
    """Run `bbp` in a real process, with the wait shortened as the tests do."""
    code = ("import build_platform.locking as l; l.LOCK_TIMEOUT = %r; "
            "from build_platform.cli.main import cli; cli()" % WAIT)
    return subprocess.run([sys.executable, "-c", code, *args], capture_output=True, text=True,
                          timeout=120)


def test_a_timed_out_command_shows_a_plain_error_and_exits_1(tmp_path):
    runner = _init(tmp_path)
    wp = _package(runner, tmp_path)
    _to_review(runner, tmp_path, wp)
    before = ledger.ledger_path(tmp_path).read_bytes()
    with Held(ledger_lock(tmp_path)):
        p = _bbp_process(["gate", "record", "--root", str(tmp_path), "--wp", wp,
                          "--gate", "qa", "--verdict", "pass", "--by", "build-qa-sme"])
    assert p.returncode == 1
    assert "Traceback" not in p.stderr and "Traceback" not in p.stdout
    assert p.stderr.startswith("Error: Could not get the lock")
    assert "nothing was written" in p.stderr
    assert str(ledger_lock(tmp_path)) in p.stderr
    assert ledger.ledger_path(tmp_path).read_bytes() == before
    assert ledger.verify(tmp_path)["ok"]


def test_through_the_cli_group_the_error_is_plain_too(tmp_path):
    runner = _init(tmp_path)
    wp = _package(runner, tmp_path)
    _to_review(runner, tmp_path, wp)
    with Held(ledger_lock(tmp_path)):
        r = runner.invoke(cli, ["gate", "record", "--root", str(tmp_path), "--wp", wp,
                                "--gate", "qa", "--verdict", "pass", "--by", "build-qa-sme"])
    assert r.exit_code == 1
    assert r.output.startswith("Error: Could not get the lock")
    assert isinstance(r.exception, SystemExit)
