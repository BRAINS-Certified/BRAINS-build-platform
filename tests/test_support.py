"""Support module: tickets, incidents, maintenance, summary, report."""
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from build_platform import ledger, support
from build_platform.schemas import Config, SupportSLA
from build_platform.state import init_state_tree, save_config

T0 = "2026-01-05T00:00:00+00:00"


def at(hours: float) -> str:
    from datetime import datetime, timedelta
    return (datetime.fromisoformat(T0) + timedelta(hours=hours)).isoformat(timespec="seconds")


def _unscheduled(root):
    """Drop the schedule start so never-done tasks read as due (pre-0.2 schedules)."""
    tasks = [t.model_copy(update={"scheduled_from": None}) for t in support.load_maintenance(root)]
    support.save_maintenance(root, tasks)


@pytest.fixture
def proj(tmp_path: Path) -> Path:
    init_state_tree(tmp_path)
    save_config(tmp_path, Config())
    support.init_support(tmp_path)
    _unscheduled(tmp_path)
    return tmp_path


def kinds(root: Path) -> list[str]:
    return [r["kind"] for r in ledger.iter_records(root)]


# ------------------------------------------------------------------- set-up

def test_init_creates_tree_and_default_maintenance(proj):
    sd = support.support_dir(proj)
    for sub in ("kb", "drafts", "incidents", "reports"):
        assert (sd / sub).is_dir()
    tasks = support.load_maintenance(proj)
    assert len(tasks) == len(support.DEFAULT_MAINTENANCE) == 9
    assert {t.id for t in tasks} >= {"deps-patching", "backup-restore-test"}


def test_init_is_idempotent_and_keeps_data(proj):
    support.new_ticket(proj, title="x", by="user:a", at=T0)
    support.record_maintenance(proj, "deps-patching", by="user:a", at=T0)
    support.init_support(proj)
    assert len(support.load_tickets(proj)) == 1
    assert support.load_maintenance(proj)[0].last_done_at == T0


def test_operations_refused_before_init(tmp_path):
    init_state_tree(tmp_path)
    with pytest.raises(support.SupportError, match="support init"):
        support.new_ticket(tmp_path, title="x")


# ------------------------------------------------------------------ tickets

def test_new_ticket_ids_are_sequential_and_ledgered(proj):
    a = support.new_ticket(proj, title="First", by="user:a", at=T0)
    b = support.new_ticket(proj, title="Second", by="user:a", at=T0)
    assert (a.id, b.id) == ("TKT-0001", "TKT-0002")
    assert a.state == "new" and a.severity is None and a.created_at == T0
    assert a.history[0].event == "created from manual"
    assert kinds(proj).count("support.ticket.created") == 2
    assert ledger.verify(proj)["ok"]


def test_new_ticket_rejects_bad_values_and_duplicate_refs(proj):
    with pytest.raises(support.SupportError):
        support.new_ticket(proj, title="x", severity="sev9")
    with pytest.raises(support.SupportError):
        support.new_ticket(proj, title="x", category="nope")
    support.new_ticket(proj, title="x", external_ref="gh#1")
    with pytest.raises(support.SupportError, match="already exists"):
        support.new_ticket(proj, title="y", external_ref="gh#1")


def test_triage_sets_fields_and_moves_new_to_triaged(proj):
    t = support.new_ticket(proj, title="x", at=T0)
    t = support.triage_ticket(proj, t.id, severity="sev2", category="bug",
                              assignee="build-support-agent", by="build-support-lead",
                              at=at(1))
    assert (t.severity, t.category, t.assignee, t.state) == (
        "sev2", "bug", "build-support-agent", "triaged")
    assert "support.ticket.triaged" in kinds(proj)
    # re-triage keeps the current state
    support.update_ticket_state(proj, t.id, "in_progress", at=at(2))
    t = support.triage_ticket(proj, t.id, severity="sev1", at=at(3))
    assert t.state == "in_progress" and t.severity == "sev1" and t.category == "bug"


def test_triage_refused_when_resolved_or_unknown(proj):
    t = support.new_ticket(proj, title="x", at=T0)
    support.update_ticket_state(proj, t.id, "resolved", at=at(1))
    with pytest.raises(support.SupportError):
        support.triage_ticket(proj, t.id, severity="sev1")
    with pytest.raises(support.SupportError, match="not found"):
        support.triage_ticket(proj, "TKT-9999", severity="sev1")


def test_state_transitions_stamp_times(proj):
    t = support.new_ticket(proj, title="x", at=T0)
    t = support.update_ticket_state(proj, t.id, "in_progress", by="user:a", at=at(1))
    assert t.first_response_at == at(1)
    t = support.update_ticket_state(proj, t.id, "waiting", at=at(2))
    assert t.first_response_at == at(1)  # first response is not overwritten
    t = support.update_ticket_state(proj, t.id, "resolved", at=at(3))
    assert t.resolved_at == at(3) and t.closed_at is None
    t = support.update_ticket_state(proj, t.id, "closed", at=at(4))
    assert t.closed_at == at(4) and t.resolved_at == at(3)
    assert [e.event for e in t.history][-1] == "resolved -> closed"
    assert kinds(proj).count("support.ticket.state") == 4


def test_resolve_or_close_directly_fills_missing_times(proj):
    a = support.new_ticket(proj, title="a", at=T0)
    a = support.update_ticket_state(proj, a.id, "resolved", at=at(1))
    assert a.first_response_at == at(1)
    b = support.new_ticket(proj, title="b", at=T0)
    b = support.update_ticket_state(proj, b.id, "closed", at=at(2))
    assert b.resolved_at == at(2) and b.closed_at == at(2)


def test_same_state_and_closed_guards_and_reopen(proj):
    t = support.new_ticket(proj, title="x", at=T0)
    with pytest.raises(support.SupportError, match="already new"):
        support.update_ticket_state(proj, t.id, "new")
    with pytest.raises(support.SupportError, match="Unknown ticket state"):
        support.update_ticket_state(proj, t.id, "bogus")
    support.update_ticket_state(proj, t.id, "closed", at=at(1))
    with pytest.raises(support.SupportError, match="closed"):
        support.update_ticket_state(proj, t.id, "waiting")
    t = support.update_ticket_state(proj, t.id, "in_progress", at=at(2))
    assert t.resolved_at is None and t.closed_at is None


def test_respond_sets_first_response_once(proj):
    t = support.new_ticket(proj, title="x", at=T0)
    t = support.respond(proj, t.id, by="user:a", note="emailed", at=at(1))
    assert t.first_response_at == at(1) and t.state == "new"
    t = support.respond(proj, t.id, by="user:a", at=at(5))
    assert t.first_response_at == at(1)


def test_link_ticket_to_wp_and_incident(proj):
    t = support.new_ticket(proj, title="x", at=T0)
    inc = support.open_incident(proj, title="Down", severity="sev1", at=T0)
    t = support.link_ticket(proj, t.id, wp="WP-0007", incident=inc.id, by="user:a", at=at(1))
    assert t.linked_wp == "WP-0007" and t.linked_incident == inc.id
    assert support.get_incident(proj, inc.id).tickets == [t.id]
    assert "support.ticket.linked" in kinds(proj)
    with pytest.raises(support.SupportError):
        support.link_ticket(proj, t.id)
    with pytest.raises(support.SupportError, match="not found"):
        support.link_ticket(proj, t.id, incident="INC-9999")


def test_reply_drafts_are_numbered_and_never_sent(proj):
    t = support.new_ticket(proj, title="Login fails", at=T0)
    p1 = support.save_reply_draft(proj, t.id, "Hello", by="build-support-agent", at=at(1))
    p2 = support.save_reply_draft(proj, t.id, "Hello again", by="build-support-agent", at=at(2))
    assert (p1.name, p2.name) == ("TKT-0001-1.md", "TKT-0001-2.md")
    assert p1.parent == support.support_dir(proj) / "drafts"
    assert "Not sent" in p1.read_text() and "Hello" in p1.read_text()
    drafts = [r for r in ledger.iter_records(proj) if r["kind"] == "support.ticket.draft"]
    assert len(drafts) == 2 and all(d["data"]["sent"] is False for d in drafts)
    assert support.get_ticket(proj, t.id).first_response_at is None


# ---------------------------------------------------------------------- SLA

def test_sla_within_targets(proj):
    t = support.new_ticket(proj, title="x", severity="sev2", at=T0)
    s = support.sla_status(t, SupportSLA(), at(1))
    assert s["respond_due"] == at(4) and s["resolve_due"] == at(48)
    assert not s["respond_breached"] and not s["resolve_breached"]
    assert s["minutes_to_respond_due"] == 180.0
    assert s["minutes_to_resolve_due"] == 47 * 60.0
    assert s["untriaged"] is False


def test_sla_breach_when_no_response_by_due(proj):
    t = support.new_ticket(proj, title="x", severity="sev1", at=T0)
    s = support.sla_status(t, SupportSLA(), at(2))
    assert s["respond_breached"] and not s["resolve_breached"]
    assert s["minutes_to_respond_due"] == -60.0
    assert support.sla_status(t, SupportSLA(), at(9))["resolve_breached"]


def test_sla_uses_actual_times_once_responded_and_resolved(proj):
    t = support.new_ticket(proj, title="x", severity="sev1", at=T0)
    support.respond(proj, t.id, at=at(0.5))
    t = support.update_ticket_state(proj, t.id, "resolved", at=at(7))
    s = support.sla_status(t, SupportSLA(), at(500))  # long after: still met
    assert not s["respond_breached"] and not s["resolve_breached"]
    assert s["minutes_to_respond_due"] is None and s["minutes_to_resolve_due"] is None
    late = support.new_ticket(proj, title="late", severity="sev1", at=T0)
    late = support.update_ticket_state(proj, late.id, "resolved", at=at(9))
    s = support.sla_status(late, SupportSLA(), at(9))
    assert s["respond_breached"] and s["resolve_breached"]


def test_sla_untriaged_runs_sev3_clock_and_is_flagged(proj):
    t = support.new_ticket(proj, title="x", at=T0)
    s = support.sla_status(t, SupportSLA(), at(1))
    assert s["untriaged"] and s["severity"] == "sev3" and s["respond_due"] == at(24)
    assert support.sla_status(t, SupportSLA(), at(25))["respond_breached"]


def test_sla_honours_custom_targets_and_string_or_datetime_now(proj):
    from datetime import datetime
    t = support.new_ticket(proj, title="x", severity="sev4", at=T0)
    sla = SupportSLA(respond_hours={"sev4": 2}, resolve_hours={"sev4": 3})
    assert support.sla_status(t, sla, at(2.5))["respond_breached"]
    assert not support.sla_status(t, sla, datetime.fromisoformat(at(2.5)))["resolve_breached"]


# ---------------------------------------------------------------- incidents

def test_incident_lifecycle(proj):
    t = support.new_ticket(proj, title="Site down", at=T0)
    inc = support.open_incident(proj, title="Outage", severity="sev1", impact="All users",
                                tickets=[t.id], by="build-sre-sme", at=T0)
    assert inc.id == "INC-0001" and inc.state == "open" and inc.commander == "build-sre-sme"
    assert support.get_ticket(proj, t.id).linked_incident == "INC-0001"
    inc = support.add_incident_note(proj, inc.id, "Rolled back", by="build-sre-sme", at=at(1))
    assert inc.timeline[-1].note == "Rolled back"
    inc = support.set_incident_state(proj, inc.id, "mitigated", at=at(1))
    assert inc.mitigated_at == at(1)
    inc = support.set_incident_state(proj, inc.id, "resolved", note="fixed", at=at(3))
    assert inc.resolved_at == at(3)
    ks = kinds(proj)
    assert "support.incident.opened" in ks and "support.incident.note" in ks
    assert ks.count("support.incident.state") == 2


def test_incident_state_guards(proj):
    inc = support.open_incident(proj, title="x", severity="sev2", at=T0)
    with pytest.raises(support.SupportError, match="written review"):
        support.set_incident_state(proj, inc.id, "reviewed")
    support.set_incident_state(proj, inc.id, "resolved", at=at(1))
    with pytest.raises(support.SupportError, match="cannot move back"):
        support.set_incident_state(proj, inc.id, "mitigated")
    with pytest.raises(support.SupportError):
        support.open_incident(proj, title="x", severity="high")
    with pytest.raises(support.SupportError, match="not found"):
        support.open_incident(proj, title="x", severity="sev1", tickets=["TKT-0404"])


def test_incident_review_writes_file_and_is_covered_by_ledger(proj):
    inc = support.open_incident(proj, title="Outage", severity="sev1", at=T0)
    support.set_incident_state(proj, inc.id, "resolved", at=at(2))
    inc = support.write_incident_review(
        proj, inc.id, root_cause="Expired certificate", what_happened="TLS failed",
        what_went_well="Fast rollback", what_went_badly="No alert",
        actions=["Add expiry alert"], follow_up_wps=["WP-0012"],
        by="build-sre-sme", at=at(30))
    assert inc.state == "reviewed" and inc.reviewed_at == at(30)
    assert inc.root_cause == "Expired certificate" and inc.follow_up_wps == ["WP-0012"]
    assert inc.review_file == "support/incidents/INC-0001-review.md"
    path = proj / ".brains-build" / inc.review_file
    text = path.read_text()
    assert "Expired certificate" in text and "Add expiry alert" in text
    assert "**Time to resolve:** 2.0 h" in text
    rec = [r for r in ledger.iter_records(proj) if r["kind"] == "support.incident.reviewed"][0]
    assert rec["data"]["file"] == inc.review_file
    assert rec["data"]["file_sha256"] == ledger.sha256_file(path)
    result = ledger.verify(proj)
    assert result["ok"] and result["files_checked"] == 1

    path.write_text(text.replace("Expired certificate", "Cosmic rays"))
    result = ledger.verify(proj)
    assert not result["ok"]
    assert result["problems"][0]["type"] == "file-changed"
    path.unlink()
    assert ledger.verify(proj)["problems"][0]["type"] == "file-missing"


def test_incident_review_from_open_sets_resolved_and_refuses_repeat(proj):
    inc = support.open_incident(proj, title="x", severity="sev3", at=T0)
    inc = support.write_incident_review(proj, inc.id, root_cause="r", what_happened="w",
                                        at=at(5))
    assert inc.resolved_at == at(5) and inc.state == "reviewed"
    with pytest.raises(support.SupportError, match="already been reviewed"):
        support.write_incident_review(proj, inc.id, root_cause="r", what_happened="w")


# -------------------------------------------------------------- maintenance

def test_maintenance_never_done_is_due(proj):
    due = support.maintenance_due(proj, T0)
    assert len(due) == 9
    assert all(r["never_done"] and r["days_overdue"] == 0.0 for r in due)


def test_maintenance_due_logic_after_completion(proj):
    t = support.record_maintenance(proj, "deps-patching", result="ok", evidence="run#1",
                                   by="build-maintenance-sme", notes="clean", at=T0)
    assert (t.last_done_at, t.last_result, t.last_evidence) == (T0, "ok", "run#1")
    ids = lambda now: {r["id"] for r in support.maintenance_due(proj, now)}  # noqa: E731
    assert "deps-patching" not in ids(at(24 * 6))
    assert "deps-patching" in ids(at(24 * 7))
    row = next(r for r in support.maintenance_due(proj, at(24 * 10))
               if r["id"] == "deps-patching")
    assert row["days_overdue"] == 3.0 and row["never_done"] is False
    rec = [r for r in ledger.iter_records(proj) if r["kind"] == "support.maintenance.done"][0]
    assert rec["data"]["task"] == "deps-patching" and rec["actor"] == "build-maintenance-sme"


def test_maintenance_guards_and_add(proj):
    with pytest.raises(support.SupportError, match="not found"):
        support.record_maintenance(proj, "nope")
    with pytest.raises(support.SupportError):
        support.record_maintenance(proj, "deps-patching", result="great")
    t = support.add_maintenance_task(proj, task_id="dr-drill", title="DR drill",
                                     cadence_days=180, owner_persona="build-sre-sme")
    assert t.id == "dr-drill" and len(support.load_maintenance(proj)) == 10
    with pytest.raises(support.SupportError, match="already exists"):
        support.add_maintenance_task(proj, task_id="dr-drill", title="x", cadence_days=1,
                                     owner_persona="p")


# ------------------------------------------------------------------ summary

SUMMARY_KEYS = {"enabled", "tickets", "incidents", "maintenance", "sla"}


def test_summary_when_not_initialised(tmp_path):
    s = support.support_summary(tmp_path)
    assert set(s) == SUMMARY_KEYS and s["enabled"] is False
    assert s["tickets"]["total"] == 0 and s["tickets"]["rows"] == []
    assert s["tickets"]["by_severity"] == {"sev1": 0, "sev2": 0, "sev3": 0, "sev4": 0}
    assert s["tickets"]["oldest_open_days"] is None
    assert s["incidents"] == {"open": 0, "awaiting_review": 0, "last_90d": 0,
                              "mttr_hours": None, "rows": []}
    assert s["maintenance"] == {"total": 0, "overdue": 0, "rows": []}
    assert s["sla"] == {"respond_met_pct": None, "resolve_met_pct": None}


def test_summary_shape_and_numbers(proj):
    a = support.new_ticket(proj, title="a", severity="sev1", at=T0)       # breached, open
    support.new_ticket(proj, title="b", at=at(40))                        # untriaged
    c = support.new_ticket(proj, title="c", severity="sev3", at=T0)       # resolved in time
    support.respond(proj, c.id, at=at(1))
    support.update_ticket_state(proj, c.id, "resolved", at=at(10))
    d = support.new_ticket(proj, title="d", severity="sev1", at=T0)       # resolved late
    support.update_ticket_state(proj, d.id, "resolved", at=at(20))
    i1 = support.open_incident(proj, title="i1", severity="sev1", at=T0)
    support.set_incident_state(proj, i1.id, "resolved", at=at(4))
    support.open_incident(proj, title="i2", severity="sev2", at=at(40))
    support.record_maintenance(proj, "deps-patching", at=at(40))

    s = support.support_summary(proj, now=at(48))
    assert set(s) == SUMMARY_KEYS and s["enabled"] is True
    tk = s["tickets"]
    assert (tk["total"], tk["open"], tk["untriaged"]) == (4, 2, 1)
    assert tk["by_severity"] == {"sev1": 1, "sev2": 0, "sev3": 0, "sev4": 0}
    assert tk["by_state"]["resolved"] == 2 and tk["by_state"]["new"] == 2
    assert tk["respond_breached"] == 1 and tk["resolve_breached"] == 1
    assert tk["oldest_open_days"] == 2.0
    row = next(r for r in tk["rows"] if r["id"] == a.id)
    assert {"id", "title", "severity", "state", "assignee", "age_hours", "respond_breached",
            "resolve_breached", "resolve_due"} <= set(row)
    assert row["age_hours"] == 48.0 and row["resolve_due"] == at(8)
    assert s["sla"] == {"respond_met_pct": 50.0, "resolve_met_pct": 50.0}
    inc = s["incidents"]
    assert (inc["open"], inc["awaiting_review"], inc["last_90d"]) == (1, 1, 2)
    assert inc["mttr_hours"] == 4.0 and len(inc["rows"]) == 2
    mt = s["maintenance"]
    assert mt["total"] == 9 and mt["overdue"] == 8
    assert {"id", "title", "cadence_days", "owner_persona", "last_done_at", "days_overdue",
            "last_result"} <= set(mt["rows"][0])


def test_summary_uses_project_sla_from_config(proj):
    cfg = Config()
    cfg.support.sla.respond_hours["sev4"] = 1
    save_config(proj, cfg)
    support.new_ticket(proj, title="x", severity="sev4", at=T0)
    assert support.support_summary(proj, now=at(2))["tickets"]["respond_breached"] == 1


# ------------------------------------------------------------------- report

def test_report_content(proj):
    a = support.new_ticket(proj, title="Login broken", severity="sev1", category="bug", at=at(1))
    support.update_ticket_state(proj, a.id, "resolved", at=at(30))          # both missed
    b = support.new_ticket(proj, title="How do I export", severity="sev4",
                           category="question", at=at(2))
    support.respond(proj, b.id, at=at(3))
    support.update_ticket_state(proj, b.id, "resolved", at=at(5))           # met
    support.new_ticket(proj, title="Outside period", category="bug", at=at(24 * 40))
    inc = support.open_incident(proj, title="Outage", severity="sev1", at=at(1))
    support.set_incident_state(proj, inc.id, "resolved", at=at(4))
    support.record_maintenance(proj, "deps-patching", by="build-maintenance-sme", at=at(6))

    text = support.support_report(proj, T0, at(24 * 7))
    assert text.startswith("# Support report")
    assert "- Tickets opened: 2" in text and "- Tickets resolved: 2" in text
    assert "- Open at period end: 0" in text
    assert "First response within target: 50.0% (1 of 2)" in text
    assert "Resolution within target: 50.0% (1 of 2)" in text
    assert "TKT-0001 (sev1) · Login broken · missed response and resolution target" in text
    assert "TKT-0002" not in text.split("## Missed targets")[1].split("## Incidents")[0]
    assert "- Incidents opened: 1" in text and "Mean time to resolve: 3.0 h" in text
    assert "INC-0001 (sev1) · Outage · resolved in 3.0 h · review outstanding" in text
    assert "Dependency and security patching · ok" in text
    assert "Backup restore test · never done" in text
    assert "- bug: 1" in text and "- question: 1" in text
    assert "## Recommendations" in text and "Support Lead" in text
    assert "Outside period" not in text


def test_report_empty_period_and_bad_range(proj):
    text = support.support_report(proj, T0, at(24))
    assert "- Tickets opened: 0" in text and "n/a" in text and "_None._" in text
    with pytest.raises(support.SupportError, match="after"):
        support.support_report(proj, at(24), T0)


def test_ledger_chain_stays_valid_across_all_operations(proj):
    t = support.new_ticket(proj, title="x", by="user:a", at=T0)
    support.triage_ticket(proj, t.id, severity="sev2", by="user:a", at=at(1))
    support.save_reply_draft(proj, t.id, "hi", by="user:a", at=at(1))
    inc = support.open_incident(proj, title="i", severity="sev2", tickets=[t.id], at=at(1))
    support.write_incident_review(proj, inc.id, root_cause="r", what_happened="w", at=at(2))
    support.record_maintenance(proj, "licence-check", at=at(2))
    result = ledger.verify(proj)
    assert result["ok"] and result["records"] == 6
    assert all(k.startswith("support.") for k in kinds(proj))


def test_fresh_schedule_is_in_date_until_one_cadence_passes(tmp_path):
    init_state_tree(tmp_path)
    save_config(tmp_path, Config())
    support.init_support(tmp_path)
    assert support.maintenance_due(tmp_path) == []
    start = support.load_maintenance(tmp_path)[0].scheduled_from
    later = (datetime.fromisoformat(start) + timedelta(days=8)).isoformat()
    assert {r["id"] for r in support.maintenance_due(tmp_path, later)} >= {"deps-patching"}
