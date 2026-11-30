"""CLI coverage for `support`."""
import json
import subprocess
from pathlib import Path

import pytest
from click.testing import CliRunner

from build_platform import ledger, support
from build_platform.cli import support as cli
from build_platform.cli.support import support_group
from build_platform.schemas import Config
from build_platform.state import init_state_tree, load_config, save_config


@pytest.fixture
def root(tmp_path: Path) -> Path:
    init_state_tree(tmp_path)
    save_config(tmp_path, Config())
    return tmp_path


@pytest.fixture
def proj(root: Path) -> Path:
    run(root, "init")
    support.save_maintenance(root, [t.model_copy(update={"scheduled_from": None})
                                    for t in support.load_maintenance(root)])
    return root


def _runner() -> CliRunner:
    try:
        return CliRunner(mix_stderr=False)  # click < 8.2
    except TypeError:
        return CliRunner()  # click >= 8.2 always captures stderr separately


def run(root: Path, *args: str, ok: bool = True):
    result = _runner().invoke(support_group, [*args, "--root", str(root), "--json"])
    if ok:
        assert result.exit_code == 0, result.output
        return json.loads(result.stdout)
    assert result.exit_code != 0, result.output
    return json.loads(result.stderr)


def test_init_enables_support_in_config(root):
    assert load_config(root).support.enabled is False
    out = run(root, "init")
    assert out["ok"] and out["maintenance_tasks"] == 9
    assert load_config(root).support.enabled is True
    assert (root / ".brains-build" / "support" / "tickets.jsonl").exists()


def test_ticket_flow(proj):
    t = run(proj, "ticket", "new", "--title", "Cannot log in", "--reporter", "sam",
            "--by", "user:matt")["ticket"]
    assert t["id"] == "TKT-0001" and t["state"] == "new"
    t = run(proj, "ticket", "triage", "--id", "TKT-0001", "--severity", "sev2",
            "--category", "bug", "--assignee", "build-support-agent",
            "--by", "build-support-lead")["ticket"]
    assert t["severity"] == "sev2" and t["state"] == "triaged"
    t = run(proj, "ticket", "respond", "--id", "TKT-0001", "--by", "user:matt")["ticket"]
    assert t["first_response_at"]
    t = run(proj, "ticket", "state", "--id", "TKT-0001", "--to", "in_progress")["ticket"]
    assert t["state"] == "in_progress"
    t = run(proj, "ticket", "link", "--id", "TKT-0001", "--wp", "WP-0003")["ticket"]
    assert t["linked_wp"] == "WP-0003"
    shown = run(proj, "ticket", "show", "--id", "TKT-0001")
    assert shown["ticket"]["id"] == "TKT-0001" and "resolve_due" in shown["sla"]
    assert [r["id"] for r in run(proj, "ticket", "list")["tickets"]] == ["TKT-0001"]
    run(proj, "ticket", "state", "--id", "TKT-0001", "--to", "resolved")
    assert run(proj, "ticket", "list")["tickets"] == []
    assert len(run(proj, "ticket", "list", "--all")["tickets"]) == 1
    assert len(run(proj, "ticket", "list", "--state", "resolved")["tickets"]) == 1
    actors = {r["actor"] for r in ledger.iter_records(proj)}
    assert {"user:matt", "build-support-lead"} <= actors


def test_ticket_errors_are_clean(proj):
    err = run(proj, "ticket", "show", "--id", "TKT-0404", ok=False)
    assert "not found" in err["error"]
    run(proj, "ticket", "new", "--title", "x")
    err = run(proj, "ticket", "state", "--id", "TKT-0001", "--to", "new", ok=False)
    assert "already new" in err["error"]
    err = run(proj, "ticket", "link", "--id", "TKT-0001", ok=False)
    assert "link" in err["error"]


def test_commands_refuse_before_init(root):
    err = run(root, "ticket", "new", "--title", "x", ok=False)
    assert "support init" in err["error"]
    assert run(root, "summary")["enabled"] is False


def test_draft_is_saved_and_not_sent(proj, tmp_path):
    run(proj, "ticket", "new", "--title", "x")
    out = run(proj, "ticket", "draft", "--id", "TKT-0001", "--text", "Thanks for the report.",
              "--by", "build-support-agent")
    assert out["sent"] is False and Path(out["draft"]).name == "TKT-0001-1.md"
    assert "Thanks for the report." in Path(out["draft"]).read_text()
    f = tmp_path / "reply.txt"
    f.write_text("From a file")
    out = run(proj, "ticket", "draft", "--id", "TKT-0001", "--text-file", str(f))
    assert "From a file" in Path(out["draft"]).read_text()
    err = run(proj, "ticket", "draft", "--id", "TKT-0001", ok=False)
    assert "--text" in err["error"]


def test_incident_flow(proj):
    run(proj, "ticket", "new", "--title", "Site down")
    inc = run(proj, "incident", "open", "--title", "Outage", "--severity", "sev1",
              "--impact", "Everyone", "--ticket", "TKT-0001", "--by", "build-sre-sme")["incident"]
    assert inc["id"] == "INC-0001" and inc["tickets"] == ["TKT-0001"]
    run(proj, "incident", "note", "--id", "INC-0001", "--note", "Restarted the API")
    assert run(proj, "incident", "mitigate", "--id", "INC-0001")["incident"]["state"] == \
        "mitigated"
    assert run(proj, "incident", "resolve", "--id", "INC-0001")["incident"]["state"] == \
        "resolved"
    err = run(proj, "incident", "mitigate", "--id", "INC-0001", ok=False)
    assert "cannot move back" in err["error"]
    inc = run(proj, "incident", "review", "--id", "INC-0001", "--root-cause", "Bad deploy",
              "--what-happened", "API crashed", "--action", "Add canary",
              "--action", "Add alert", "--follow-up-wp", "WP-0009",
              "--by", "build-sre-sme")["incident"]
    assert inc["state"] == "reviewed" and inc["follow_up_wps"] == ["WP-0009"]
    review = proj / ".brains-build" / inc["review_file"]
    assert "Add canary" in review.read_text()
    assert ledger.verify(proj)["ok"]
    assert run(proj, "incident", "list")["incidents"] == []
    assert len(run(proj, "incident", "list", "--all")["incidents"]) == 1


def test_maintenance_flow(proj):
    assert len(run(proj, "maintenance", "list")["tasks"]) == 9
    assert len(run(proj, "maintenance", "due")["due"]) == 9
    t = run(proj, "maintenance", "done", "--id", "backup-restore-test", "--evidence",
            "restore-log.txt", "--by", "build-sre-sme")["task"]
    assert t["last_result"] == "ok" and t["last_evidence"] == "restore-log.txt"
    assert "backup-restore-test" not in {r["id"] for r in run(proj, "maintenance", "due")["due"]}
    run(proj, "maintenance", "add", "--id", "dr-drill", "--title", "DR drill",
        "--cadence-days", "180", "--owner", "build-sre-sme")
    assert len(run(proj, "maintenance", "list")["tasks"]) == 10
    err = run(proj, "maintenance", "done", "--id", "nope", ok=False)
    assert "not found" in err["error"]


def test_summary_and_human_output(proj):
    run(proj, "ticket", "new", "--title", "x", "--severity", "sev3")
    s = run(proj, "summary")
    assert s["enabled"] and s["tickets"]["open"] == 1 and s["maintenance"]["overdue"] == 9
    human = CliRunner().invoke(support_group, ["summary", "--root", str(proj)])
    assert "Tickets: 1 open" in human.output and "Maintenance: 9 of 9 due" in human.output


def test_report_default_and_explicit_path(proj, tmp_path):
    run(proj, "ticket", "new", "--title", "x", "--severity", "sev3")
    out = run(proj, "report", "--since", "2020-01-01", "--until", "2099-01-01T00:00:00+00:00")
    path = Path(out["report"])
    assert path == proj / ".brains-build" / "support" / "reports" / "2099-01-01.md"
    assert "- Tickets opened: 1" in path.read_text()
    target = tmp_path / "out" / "r.md"
    out = run(proj, "report", "--since", "2020-01-01", "--out", str(target))
    assert target.read_text().startswith("# Support report")
    err = run(proj, "report", "--since", "2030-01-01", "--until", "2020-01-01", ok=False)
    assert "after" in err["error"]
    err = run(proj, "report", "--since", "not-a-date", ok=False)
    assert "dates" in err["error"]


# -------------------------------------------------------------- github import

ISSUES = [
    {"number": 5, "title": "Export fails", "body": "Stack trace",
     "author": {"login": "octo"}, "url": "https://github.com/o/r/issues/5",
     "createdAt": "2026-01-02T03:04:05Z"},
    {"number": 6, "title": "Typo", "body": "", "author": None,
     "url": "https://github.com/o/r/issues/6", "createdAt": "2026-01-03T00:00:00Z"},
]


def fake_gh(monkeypatch, *, returncode=0, stdout=None, stderr=""):
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        return subprocess.CompletedProcess(
            cmd, returncode, stdout=json.dumps(ISSUES) if stdout is None else stdout,
            stderr=stderr)

    monkeypatch.setattr(cli.shutil, "which", lambda name: "/usr/bin/gh")
    monkeypatch.setattr(cli.subprocess, "run", fake_run)
    return calls


def test_import_github_creates_tickets_and_dedupes(proj, monkeypatch):
    calls = fake_gh(monkeypatch)
    out = run(proj, "import-github", "--owner", "o", "--repo", "r", "--by", "build-support-agent")
    assert len(out["imported"]) == 2 and out["skipped"] == []
    assert calls[0][:5] == ["gh", "issue", "list", "--repo", "o/r"]
    assert "support" in calls[0] and "open" in calls[0]
    tickets = support.load_tickets(proj)
    assert tickets[0].source == "github" and tickets[0].reporter == "octo"
    assert tickets[0].external_ref == "https://github.com/o/r/issues/5"
    assert tickets[0].created_at == "2026-01-02T03:04:05+00:00"
    assert tickets[1].reporter == ""
    out = run(proj, "import-github", "--owner", "o", "--repo", "r")
    assert out["imported"] == [] and len(out["skipped"]) == 2
    assert len(support.load_tickets(proj)) == 2


def test_import_github_dry_run_changes_nothing(proj, monkeypatch):
    fake_gh(monkeypatch)
    out = run(proj, "import-github", "--owner", "o", "--repo", "r", "--label", "help",
              "--dry-run")
    assert out["dry_run"] and len(out["imported"]) == 2
    assert support.load_tickets(proj) == [] and ledger.load_records(proj) == []


def test_import_github_when_gh_missing(proj, monkeypatch):
    monkeypatch.setattr(cli.shutil, "which", lambda name: None)
    err = run(proj, "import-github", "--owner", "o", "--repo", "r", ok=False)
    assert "not installed" in err["error"]


def test_import_github_when_gh_unauthenticated_or_garbled(proj, monkeypatch):
    fake_gh(monkeypatch, returncode=4, stdout="", stderr="gh auth login required")
    err = run(proj, "import-github", "--owner", "o", "--repo", "r", ok=False)
    assert "gh auth status" in err["error"] and "auth login required" in err["error"]
    fake_gh(monkeypatch, stdout="<html>")
    err = run(proj, "import-github", "--owner", "o", "--repo", "r", ok=False)
    assert "not JSON" in err["error"]


def test_import_github_refused_before_init(root, monkeypatch):
    fake_gh(monkeypatch)
    err = run(root, "import-github", "--owner", "o", "--repo", "r", ok=False)
    assert "support init" in err["error"]
