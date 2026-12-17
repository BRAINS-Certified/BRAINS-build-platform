"""Ledger, gates, stage gates, controls and the evidence pack."""
import json
import subprocess
from pathlib import Path

import pytest
from click.testing import CliRunner

from build_platform import controls, gates, ledger, lifecycle
from build_platform.cli.complete import complete_cmd
from build_platform.cli.dispatch import dispatch_cmd
from build_platform.cli.gate import gate_group
from build_platform.cli.govern import govern_group
from build_platform.cli.init import init_cmd
from build_platform.cli.loop import loop_cmd
from build_platform.cli.main import cli
from build_platform.cli.package import package_cmd
from build_platform.cli.phase import phase_group
from build_platform.cli.status import status_cmd
from build_platform.cli.submit import submit_cmd
from build_platform.cli.transition import transition_cmd
from build_platform.schemas import Config, OllamaConfig, ProjectConfig, WPState
from build_platform.state import load_config, load_wp_state, save_config


def _init(root: Path, *extra: str) -> CliRunner:
    runner = CliRunner()
    r = runner.invoke(init_cmd, [
        "--root", str(root), "--name", "demo", "--mission", "m", "--stack", "python",
        "--deliverable", "D-a:Title:why:accept", "--test-command", "true", "--json", *extra,
    ])
    assert r.exit_code == 0, r.output
    return runner


def _package(runner: CliRunner, root: Path, *extra: str, tier: str = "2") -> str:
    r = runner.invoke(package_cmd, [
        "--root", str(root), "--title", "thing", "--workstream", "backend",
        "--deliverable", "D-a", "--tier", tier, "--executor", "build-backend-sme",
        "--spec", "do it", "--file", "app.py", "--accept", "works", "--json", *extra,
    ])
    assert r.exit_code == 0, r.output
    return json.loads(r.output)["wp_id"]


def _to_review(runner: CliRunner, root: Path, wp: str) -> None:
    r = runner.invoke(dispatch_cmd, ["--root", str(root), "--wp", wp, "--json"])
    assert r.exit_code == 0, r.output
    r = runner.invoke(submit_cmd, ["--root", str(root), "--wp", wp, "--file", "app.py",
                                   "--model", "sonnet", "--json"])
    assert r.exit_code == 0, r.output


def _verdict(runner, root, wp, gate, by, verdict="pass"):
    return runner.invoke(gate_group, ["record", "--root", str(root), "--wp", wp, "--gate", gate,
                                      "--verdict", verdict, "--by", by, "--json"])


# ---------------------------------------------------------------- ledger

def test_ledger_chain_links_and_verifies(tmp_path):
    (tmp_path / ".brains-build").mkdir()
    a = ledger.append(tmp_path, "x", actor="user:a", data={"n": 1})
    b = ledger.append(tmp_path, "y", actor="user:a")
    assert a["seq"] == 1 and a["prev"] == ledger.GENESIS
    assert b["seq"] == 2 and b["prev"] == a["hash"]
    result = ledger.verify(tmp_path)
    assert result["ok"] and result["records"] == 2 and result["head"] == b["hash"]


def test_ledger_detects_edited_record(tmp_path):
    (tmp_path / ".brains-build").mkdir()
    for i in range(3):
        ledger.append(tmp_path, "x", actor="user:a", data={"n": i})
    path = ledger.ledger_path(tmp_path)
    lines = path.read_text().splitlines()
    rec = json.loads(lines[1])
    rec["data"]["n"] = 99
    lines[1] = json.dumps(rec, separators=(",", ":"))
    path.write_text("\n".join(lines) + "\n")
    result = ledger.verify(tmp_path)
    assert not result["ok"]
    assert {"content"} <= {p["type"] for p in result["problems"]}


def test_ledger_detects_deleted_record(tmp_path):
    (tmp_path / ".brains-build").mkdir()
    for i in range(3):
        ledger.append(tmp_path, "x", actor="user:a", data={"n": i})
    path = ledger.ledger_path(tmp_path)
    lines = path.read_text().splitlines()
    path.write_text("\n".join([lines[0], lines[2]]) + "\n")
    types = {p["type"] for p in ledger.verify(tmp_path)["problems"]}
    assert {"sequence", "chain"} <= types


def test_ledger_detects_audit_file_edited_after_the_fact(tmp_path):
    runner = _init(tmp_path)
    wp = _package(runner, tmp_path)
    runner.invoke(dispatch_cmd, ["--root", str(tmp_path), "--wp", wp, "--json"])
    assert ledger.verify(tmp_path)["ok"]
    audit_file = next((tmp_path / ".brains-build" / "audit").glob("WP-*.md"))
    audit_file.write_text(audit_file.read_text() + "\nedited\n")
    result = ledger.verify(tmp_path)
    assert [p["type"] for p in result["problems"]] == ["file-changed"]


def test_actor_env_override(monkeypatch):
    monkeypatch.setenv("BBP_ACTOR", "user:ci")
    assert ledger.current_actor() == "user:ci"


# ---------------------------------------------------------------- gates

def test_required_gates_follow_tier_risk_and_tags(tmp_path):
    runner = _init(tmp_path)
    plain = _package(runner, tmp_path)
    tier1 = _package(runner, tmp_path, tier="1")
    risky = _package(runner, tmp_path, "--risk", "high", "--sensitive", "pii",
                     "--sensitive", "ui", "--gate", "architecture")
    config = load_config(tmp_path)
    wps = load_wp_state(tmp_path)
    assert gates.required_gates(wps[plain], config) == ["code-review", "qa"]
    assert gates.required_gates(wps[tier1], config) == ["orchestrator-review", "qa"]
    assert gates.required_gates(wps[risky], config) == [
        "code-review", "qa", "security", "privacy", "accessibility", "architecture",
        "human-approval"]


def test_complete_refused_until_gates_pass(tmp_path):
    runner = _init(tmp_path)
    wp = _package(runner, tmp_path)
    _to_review(runner, tmp_path, wp)
    r = runner.invoke(complete_cmd, ["--root", str(tmp_path), "--wp", wp, "--json"])
    assert r.exit_code == 6
    assert _verdict(runner, tmp_path, wp, "code-review", "build-code-review-sme").exit_code == 0
    r = runner.invoke(complete_cmd, ["--root", str(tmp_path), "--wp", wp, "--json"])
    assert r.exit_code == 6 and "qa" in r.output
    assert _verdict(runner, tmp_path, wp, "qa", "build-qa-sme").exit_code == 0
    r = runner.invoke(complete_cmd, ["--root", str(tmp_path), "--wp", wp, "--json"])
    assert r.exit_code == 0, r.output
    assert load_wp_state(tmp_path)[wp].state == WPState.DONE
    assert ledger.verify(tmp_path)["ok"]


def test_failed_gate_blocks_and_a_later_pass_clears_it(tmp_path):
    runner = _init(tmp_path)
    wp = _package(runner, tmp_path)
    _to_review(runner, tmp_path, wp)
    _verdict(runner, tmp_path, wp, "code-review", "build-code-review-sme")
    _verdict(runner, tmp_path, wp, "qa", "build-qa-sme", "fail")
    assert runner.invoke(complete_cmd, ["--root", str(tmp_path), "--wp", wp]).exit_code == 6
    _verdict(runner, tmp_path, wp, "qa", "build-qa-sme", "pass")
    assert runner.invoke(complete_cmd, ["--root", str(tmp_path), "--wp", wp]).exit_code == 0


def test_separation_of_duties(tmp_path):
    runner = _init(tmp_path)
    wp = _package(runner, tmp_path)
    _to_review(runner, tmp_path, wp)
    r = _verdict(runner, tmp_path, wp, "code-review", "build-backend-sme")
    assert r.exit_code == 2 and "Separation of duties" in r.output


def test_human_approval_must_be_a_person(tmp_path):
    runner = _init(tmp_path)
    wp = _package(runner, tmp_path, "--risk", "high")
    _to_review(runner, tmp_path, wp)
    assert _verdict(runner, tmp_path, wp, "human-approval", "build-pmo-lead").exit_code == 2
    assert _verdict(runner, tmp_path, wp, "human-approval", "user:matthew").exit_code == 0


def test_rework_makes_old_verdicts_stale(tmp_path):
    runner = _init(tmp_path)
    wp = _package(runner, tmp_path)
    _to_review(runner, tmp_path, wp)
    _verdict(runner, tmp_path, wp, "code-review", "build-code-review-sme")
    _verdict(runner, tmp_path, wp, "qa", "build-qa-sme")
    runner.invoke(transition_cmd, ["--root", str(tmp_path), "--wp", wp, "--to", "defined",
                                   "--by", "user:m", "--reason", "rework"])
    _to_review(runner, tmp_path, wp)
    status = gates.gate_status(tmp_path, load_wp_state(tmp_path)[wp], load_config(tmp_path))
    assert status["missing"] == ["code-review", "qa"]


def test_a_send_back_alone_starts_a_new_round_even_with_no_redispatch(tmp_path):
    """WP-0081 rework 2, R5: a move back to `defined` (or `blocked`) starts a
    new round on its own, even if the WP is never formally re-dispatched
    before review resumes (security #1848, finding 3)."""
    runner = _init(tmp_path)
    wp = _package(runner, tmp_path)
    _to_review(runner, tmp_path, wp)
    _verdict(runner, tmp_path, wp, "code-review", "build-code-review-sme")
    _verdict(runner, tmp_path, wp, "qa", "build-qa-sme")
    status = gates.gate_status(tmp_path, load_wp_state(tmp_path)[wp], load_config(tmp_path))
    assert status["satisfied"]

    r = runner.invoke(transition_cmd, ["--root", str(tmp_path), "--wp", wp, "--to", "defined",
                                       "--by", "user:m", "--reason", "rework"])
    assert r.exit_code == 0, r.output
    # Straight back to in_review, with no `dispatch` in between.
    r = runner.invoke(transition_cmd, ["--root", str(tmp_path), "--wp", wp, "--to", "in_review",
                                       "--by", "build-backend-sme", "--reason", "resubmitted"])
    assert r.exit_code == 0, r.output

    status = gates.gate_status(tmp_path, load_wp_state(tmp_path)[wp], load_config(tmp_path))
    assert status["missing"] == ["code-review", "qa"]
    assert not status["satisfied"]


def test_override_needs_person_and_reason_and_is_recorded(tmp_path):
    runner = _init(tmp_path)
    wp = _package(runner, tmp_path)
    _to_review(runner, tmp_path, wp)
    base = ["--root", str(tmp_path), "--wp", wp, "--override", "--json"]
    assert runner.invoke(complete_cmd, [*base, "--by", "user:m"]).exit_code == 2
    assert runner.invoke(complete_cmd, [*base, "--by", "build-pmo-lead",
                                        "--reason", "x"]).exit_code == 2
    r = runner.invoke(complete_cmd, [*base, "--by", "user:m", "--reason", "hotfix"])
    assert r.exit_code == 0, r.output
    overrides = [x for x in ledger.load_records(tmp_path) if x["kind"] == "override"]
    assert overrides[0]["actor"] == "user:m"
    assert overrides[0]["data"]["skipped_gates"] == ["code-review", "qa"]


def test_transition_to_done_is_guarded(tmp_path):
    runner = _init(tmp_path)
    wp = _package(runner, tmp_path)
    args = ["--root", str(tmp_path), "--wp", wp, "--to", "done", "--reason", "r", "--json"]
    assert runner.invoke(transition_cmd, [*args, "--by", "user:m"]).exit_code == 6
    assert runner.invoke(transition_cmd, [*args, "--by", "bot", "--override"]).exit_code == 2
    assert runner.invoke(transition_cmd, [*args, "--by", "user:m", "--override"]).exit_code == 0


def test_legacy_config_is_not_enforced_until_enabled(tmp_path):
    runner = _init(tmp_path)
    save_config(tmp_path, Config(ollama=OllamaConfig(), project=ProjectConfig(test_command="")))
    config = load_config(tmp_path)
    assert config.tier1.engine == "local" and config.governance.enforce_gates is False
    r = runner.invoke(govern_group, ["enable", "--root", str(tmp_path), "--by", "user:m"])
    assert r.exit_code == 0, r.output
    assert load_config(tmp_path).governance.enforce_gates is True


def test_auto_refused_for_risky_or_sensitive_work(tmp_path):
    runner = _init(tmp_path)
    base = ["--root", str(tmp_path), "--title", "t", "--workstream", "backend",
            "--deliverable", "D-a", "--tier", "1", "--executor", "build-mechanic",
            "--spec", "s", "--accept", "a", "--autonomy", "auto", "--json"]
    assert runner.invoke(package_cmd, [*base, "--sensitive", "auth"]).exit_code == 2
    assert runner.invoke(package_cmd, [*base, "--risk", "medium"]).exit_code == 2
    assert runner.invoke(package_cmd, base).exit_code == 0


# ---------------------------------------------------------------- engine + scope

def test_tier1_subagent_engine_emits_brief(tmp_path):
    runner = _init(tmp_path)
    wp = _package(runner, tmp_path, tier="1")
    r = runner.invoke(dispatch_cmd, ["--root", str(tmp_path), "--wp", wp, "--json"])
    payload = json.loads(r.output)
    assert payload["engine"] == "subagent" and payload["persona"] == "build-mechanic"
    assert Path(payload["brief"]).exists()
    assert payload["required_gates"] == ["orchestrator-review", "qa"]


def test_loop_hands_queue_to_session_for_subagent_engine(tmp_path):
    runner = _init(tmp_path)
    _package(runner, tmp_path, "--autonomy", "auto", tier="1")
    r = runner.invoke(loop_cmd, ["--root", str(tmp_path), "--json"])
    payload = json.loads(r.output)
    assert r.exit_code == 0 and payload["session_driven"] and len(payload["queue"]) == 1


def _git(root, *args):
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


def test_submit_refuses_out_of_scope_changes(tmp_path):
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "config", "user.email", "t@example.com")
    _git(tmp_path, "config", "user.name", "t")
    (tmp_path / "app.py").write_text("x = 1\n")
    (tmp_path / "other.py").write_text("y = 1\n")
    (tmp_path / "dirty.py").write_text("z = 1\n")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-qm", "init")
    (tmp_path / "dirty.py").write_text("z = 2\n")  # uncommitted before dispatch: ignored
    runner = _init(tmp_path)
    wp = _package(runner, tmp_path)
    runner.invoke(dispatch_cmd, ["--root", str(tmp_path), "--wp", wp, "--json"])
    (tmp_path / "app.py").write_text("x = 2\n")
    (tmp_path / "other.py").write_text("y = 2\n")
    r = runner.invoke(submit_cmd, ["--root", str(tmp_path), "--wp", wp, "--json"])
    assert r.exit_code == 4 and "other.py" in r.output and "dirty.py" not in r.output
    _git(tmp_path, "checkout", "other.py")
    r = runner.invoke(submit_cmd, ["--root", str(tmp_path), "--wp", wp, "--json"])
    assert r.exit_code == 0, r.output
    assert json.loads(r.output)["scope"]["changed"] == ["app.py"]


def test_submit_blocks_when_tests_fail(tmp_path):
    runner = _init(tmp_path)
    config = load_config(tmp_path)
    config.project.test_command = "false"
    save_config(tmp_path, config)
    wp = _package(runner, tmp_path)
    runner.invoke(dispatch_cmd, ["--root", str(tmp_path), "--wp", wp, "--json"])
    r = runner.invoke(submit_cmd, ["--root", str(tmp_path), "--wp", wp, "--json"])
    assert r.exit_code == 5
    assert load_wp_state(tmp_path)[wp].state == WPState.BLOCKED


def test_status_next_lists_ready_work(tmp_path):
    runner = _init(tmp_path)
    first = _package(runner, tmp_path)
    _package(runner, tmp_path, "--depends-on", first)
    r = runner.invoke(status_cmd, ["--root", str(tmp_path), "--next", "--json"])
    assert [w["id"] for w in json.loads(r.output)["ready"]] == [first]


# ---------------------------------------------------------------- lifecycle

def test_profiles_and_phases_load():
    spec = lifecycle.load_profiles()
    assert list(spec["phases"]) == lifecycle.PHASES
    assert set(spec["profiles"]) == {"starter", "standard", "saas", "regulated"}
    assert lifecycle.profile("regulated")["human_approval_risks"] == ["medium", "high"]
    with pytest.raises(KeyError):
        lifecycle.profile("nope")


def test_profile_sets_human_approval_policy(tmp_path):
    _init(tmp_path, "--profile", "regulated")
    config = load_config(tmp_path)
    assert config.profile == "regulated"
    assert config.governance.human_approval_risks == ["medium", "high"]


def test_phase_advance_needs_checklist_and_person(tmp_path):
    runner = _init(tmp_path)
    assert lifecycle.current_phase(tmp_path) == "discover"
    base = ["advance", "--root", str(tmp_path), "--json"]
    r = runner.invoke(phase_group, [*base, "--by", "user:m", "--met", "problem"])
    assert r.exit_code == 2 and "not met or waived" in r.output
    full = ["--met", "problem", "--met", "model", "--met", "go", "--waive", "risks:tiny tool"]
    assert runner.invoke(phase_group, [*base, "--by", "build-pmo-lead", *full]).exit_code == 2
    r = runner.invoke(phase_group, [*base, "--by", "user:m", *full])
    assert r.exit_code == 0, r.output
    assert lifecycle.current_phase(tmp_path) == "define"
    history = lifecycle.phase_history(tmp_path)
    assert history[-1]["waived"] == [{"id": "risks", "reason": "tiny tool"}]


def test_phase_set_and_init_phase(tmp_path):
    runner = _init(tmp_path, "--phase", "build")
    assert lifecycle.current_phase(tmp_path) == "build"
    r = runner.invoke(phase_group, ["set", "--root", str(tmp_path), "--to", "operate",
                                    "--by", "user:m", "--reason", "already live"])
    assert r.exit_code == 0 and lifecycle.current_phase(tmp_path) == "operate"


# ---------------------------------------------------------------- controls + evidence

def test_controls_map_only_to_known_frameworks_and_measures():
    spec = controls.load_controls()
    ids = [c["id"] for c in spec["controls"]]
    assert len(ids) == len(set(ids))
    for c in spec["controls"]:
        assert c["measure"] in controls.MEASURES
        assert set(c["maps"]) <= set(spec["frameworks"])
        assert all(refs for refs in c["maps"].values())


def _closed_project(tmp_path):
    runner = _init(tmp_path)
    wp = _package(runner, tmp_path, "--sensitive", "auth")
    _to_review(runner, tmp_path, wp)
    for gate, by in (("code-review", "build-code-review-sme"), ("qa", "build-qa-sme"),
                     ("security", "build-security-sme")):
        assert _verdict(runner, tmp_path, wp, gate, by).exit_code == 0
    assert runner.invoke(complete_cmd, ["--root", str(tmp_path), "--wp", wp]).exit_code == 0
    return runner, wp


def test_assess_reports_met_controls(tmp_path):
    _closed_project(tmp_path)
    result = controls.assess(tmp_path)
    by_id = {c["id"]: c for c in result["controls"]}
    for cid in ("BBP-01", "BBP-02", "BBP-03", "BBP-04", "BBP-05", "BBP-07"):
        assert by_id[cid]["status"] == "met", (cid, by_id[cid]["detail"])
    assert by_id["BBP-12"]["status"] == "n/a"
    assert "A.8.15" in result["frameworks"]["iso27001"]["clauses"]
    assert "GOVERN 1.4" in result["frameworks"]["nist-ai-rmf"]["clauses"]


def test_assess_flags_override_as_not_covered(tmp_path):
    runner = _init(tmp_path)
    wp = _package(runner, tmp_path)
    _to_review(runner, tmp_path, wp)
    runner.invoke(complete_cmd, ["--root", str(tmp_path), "--wp", wp, "--override",
                                 "--by", "user:m", "--reason", "hotfix"])
    by_id = {c["id"]: c for c in controls.assess(tmp_path)["controls"]}
    assert by_id["BBP-03"]["status"] == "not-met"
    assert by_id["BBP-07"]["status"] == "met"


def test_evidence_pack_is_complete_and_self_checking(tmp_path):
    runner, wp = _closed_project(tmp_path)
    out = tmp_path / "pack"
    r = runner.invoke(govern_group, ["evidence", "--root", str(tmp_path), "--out", str(out),
                                     "--json"])
    assert r.exit_code == 0, r.output
    for name in ("README.md", "controls.json", "traceability.csv", "ledger.jsonl",
                 "decisions.md", "MANIFEST.json"):
        assert (out / name).exists(), name
    manifest = json.loads((out / "MANIFEST.json").read_text())
    for entry in manifest["files"]:
        assert ledger.sha256_file(out / entry["file"]) == entry["sha256"]
    readme = (out / "README.md").read_text()
    assert "not a certification" in readme and "ISO/IEC 27001:2022" in readme
    assert wp in (out / "traceability.csv").read_text()


def test_govern_verify_exit_codes(tmp_path):
    runner, _ = _closed_project(tmp_path)
    assert runner.invoke(govern_group, ["verify", "--root", str(tmp_path)]).exit_code == 0
    path = ledger.ledger_path(tmp_path)
    path.write_text(path.read_text().replace('"pass"', '"fail"', 1))
    assert runner.invoke(govern_group, ["verify", "--root", str(tmp_path)]).exit_code == 1


def test_unified_cli_lists_commands():
    r = CliRunner().invoke(cli, ["--help"])
    for name in ("dispatch", "submit", "complete", "gate", "govern", "phase", "support"):
        assert name in r.output


def test_pre_ledger_project_is_treated_as_build_phase(tmp_path):
    (tmp_path / ".brains-build").mkdir()
    assert lifecycle.current_phase(tmp_path) == "build"


def test_scope_check_ignores_test_run_leftovers(tmp_path):
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "config", "user.email", "t@example.com")
    _git(tmp_path, "config", "user.name", "t")
    (tmp_path / "app.py").write_text("x = 1\n")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-qm", "init")
    runner = _init(tmp_path)
    wp = _package(runner, tmp_path)
    runner.invoke(dispatch_cmd, ["--root", str(tmp_path), "--wp", wp, "--json"])
    (tmp_path / "app.py").write_text("x = 2\n")
    (tmp_path / "__pycache__").mkdir()
    (tmp_path / "__pycache__" / "app.cpython-312.pyc").write_bytes(b"x")
    (tmp_path / ".pytest_cache").mkdir()
    (tmp_path / ".pytest_cache" / "README.md").write_text("x")
    r = runner.invoke(submit_cmd, ["--root", str(tmp_path), "--wp", wp, "--json"])
    assert r.exit_code == 0, r.output
    assert json.loads(r.output)["scope"]["changed"] == ["app.py"]


def test_status_shows_phase_profile_and_deliverables_before_any_work(tmp_path):
    runner = _init(tmp_path, "--profile", "saas")
    payload = json.loads(runner.invoke(status_cmd, ["--root", str(tmp_path), "--json"]).output)
    assert payload["phase"] == "discover" and payload["profile"] == "saas"
    assert payload["deliverables"] == [
        {"id": "D-a", "title": "Title", "state": "not_started", "work_packages": 0, "done": 0}]
    text = runner.invoke(status_cmd, ["--root", str(tmp_path)]).output
    assert "Phase: discover" in text and "D-a" in text
