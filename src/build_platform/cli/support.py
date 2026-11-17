"""`support` — tickets, incidents, maintenance and reporting for a live product.

No command here sends anything to a customer. Replies are saved as drafts for
a person to review and send.
"""
import json
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import click

from build_platform import support
from build_platform.cli._common import emit, fail, resolve_root
from build_platform.state import load_config, save_config

_root = click.option("--root", type=click.Path(file_okay=False), default=None)
_json = click.option("--json", "as_json", is_flag=True)
_by = click.option("--by", default=None, help="Persona id, or user:<name> for a person.")


def _run(as_json: bool, fn):
    """Run a support operation, turning SupportError into a clean CLI failure."""
    try:
        return fn()
    except support.SupportError as exc:
        fail(str(exc), as_json, 2)


def _dump(model) -> dict:
    return model.model_dump(mode="json")


@click.group("support")
def support_group():
    """Ongoing support: tickets, incidents, maintenance, reports."""


@support_group.command("init")
@_root
@_by
@_json
def init_cmd(root, by, as_json):
    """Set up the support tree and switch support on for this project."""
    root_path = resolve_root(root)
    sd = support.init_support(root_path)
    try:
        config = load_config(root_path)
        if not config.support.enabled:
            config.support.enabled = True
            save_config(root_path, config)
    except Exception as exc:  # noqa: BLE001
        fail(f"Support tree created at {sd}, but config could not be updated: {exc}",
             as_json, 2)
    tasks = support.load_maintenance(root_path)
    emit({"ok": True, "support_dir": str(sd), "maintenance_tasks": len(tasks)}, as_json,
         f"Support is set up at {sd} with {len(tasks)} maintenance tasks.")


# -------------------------------------------------------------------- tickets

@support_group.group("ticket")
def ticket_group():
    """Support tickets."""


@ticket_group.command("new")
@_root
@click.option("--title", required=True)
@click.option("--description", default="")
@click.option("--source", type=click.Choice(support.SOURCES), default="manual",
              show_default=True)
@click.option("--reporter", default="")
@click.option("--external-ref", default=None, help="Outside reference, e.g. an issue URL.")
@click.option("--severity", type=click.Choice(support.SEVERITIES), default=None)
@click.option("--category", type=click.Choice(support.CATEGORIES), default="other",
              show_default=True)
@_by
@_json
def ticket_new(root, title, description, source, reporter, external_ref, severity,
               category, by, as_json):
    """Log a new ticket."""
    root_path = resolve_root(root)
    t = _run(as_json, lambda: support.new_ticket(
        root_path, title=title, description=description, source=source, reporter=reporter,
        external_ref=external_ref, severity=severity, category=category, by=by))
    emit({"ok": True, "ticket": _dump(t)}, as_json, f"Created {t.id}: {t.title}")


@ticket_group.command("list")
@_root
@click.option("--all", "show_all", is_flag=True, help="Include resolved and closed tickets.")
@click.option("--state", type=click.Choice(support.TICKET_STATES), default=None)
@_json
def ticket_list(root, show_all, state, as_json):
    """List tickets with where each stands against its targets."""
    root_path = resolve_root(root)
    sla = load_config(root_path).support.sla
    rows = []
    for t in support.load_tickets(root_path):
        if state and t.state != state:
            continue
        if not state and not show_all and t.state not in support.OPEN_TICKET_STATES:
            continue
        s = support.sla_status(t, sla)
        rows.append({"id": t.id, "title": t.title, "severity": t.severity, "state": t.state,
                     "assignee": t.assignee, "category": t.category,
                     "respond_breached": s["respond_breached"],
                     "resolve_breached": s["resolve_breached"],
                     "resolve_due": s["resolve_due"]})
    lines = [f"{r['id']}  {r['severity'] or 'untriaged':9}  {r['state']:11}  {r['title']}"
             + ("  [target missed]" if r["respond_breached"] or r["resolve_breached"] else "")
             for r in rows]
    emit({"tickets": rows}, as_json, "\n".join(lines) or "No tickets.")


@ticket_group.command("show")
@_root
@click.option("--id", "ticket_id", required=True)
@_json
def ticket_show(root, ticket_id, as_json):
    """Show one ticket in full."""
    root_path = resolve_root(root)
    t = _run(as_json, lambda: support.get_ticket(root_path, ticket_id))
    s = support.sla_status(t, load_config(root_path).support.sla)
    history = "\n".join(f"  {e.at} · {e.by} · {e.event}" for e in t.history)
    emit({"ticket": _dump(t), "sla": s}, as_json,
         f"{t.id} · {t.title}\n  severity: {t.severity or 'untriaged'} · state: {t.state} · "
         f"assignee: {t.assignee or 'none'}\n  respond by: {s['respond_due']} · "
         f"resolve by: {s['resolve_due']}\n{history}")


@ticket_group.command("triage")
@_root
@click.option("--id", "ticket_id", required=True)
@click.option("--severity", type=click.Choice(support.SEVERITIES), required=True)
@click.option("--category", type=click.Choice(support.CATEGORIES), default=None)
@click.option("--assignee", default=None)
@_by
@_json
def ticket_triage(root, ticket_id, severity, category, assignee, by, as_json):
    """Set severity, category and owner."""
    root_path = resolve_root(root)
    t = _run(as_json, lambda: support.triage_ticket(
        root_path, ticket_id, severity=severity, category=category, assignee=assignee, by=by))
    emit({"ok": True, "ticket": _dump(t)}, as_json,
         f"{t.id} triaged: {t.severity}, {t.category}, assignee {t.assignee or 'none'}.")


@ticket_group.command("state")
@_root
@click.option("--id", "ticket_id", required=True)
@click.option("--to", "new_state", type=click.Choice(support.TICKET_STATES), required=True)
@click.option("--note", default="")
@_by
@_json
def ticket_state(root, ticket_id, new_state, note, by, as_json):
    """Move a ticket to another state."""
    root_path = resolve_root(root)
    t = _run(as_json, lambda: support.update_ticket_state(
        root_path, ticket_id, new_state, by=by, note=note))
    emit({"ok": True, "ticket": _dump(t)}, as_json, f"{t.id} is now {t.state}.")


@ticket_group.command("respond")
@_root
@click.option("--id", "ticket_id", required=True)
@click.option("--note", default="")
@_by
@_json
def ticket_respond(root, ticket_id, note, by, as_json):
    """Record that a person sent the first response. Sends nothing itself."""
    root_path = resolve_root(root)
    t = _run(as_json, lambda: support.respond(root_path, ticket_id, by=by, note=note))
    emit({"ok": True, "ticket": _dump(t)}, as_json,
         f"{t.id}: first response recorded at {t.first_response_at}.")


@ticket_group.command("link")
@_root
@click.option("--id", "ticket_id", required=True)
@click.option("--wp", default=None, help="Work package that fixes it.")
@click.option("--incident", default=None)
@_by
@_json
def ticket_link(root, ticket_id, wp, incident, by, as_json):
    """Link a ticket to a work package or an incident."""
    root_path = resolve_root(root)
    t = _run(as_json, lambda: support.link_ticket(
        root_path, ticket_id, wp=wp, incident=incident, by=by))
    emit({"ok": True, "ticket": _dump(t)}, as_json, f"{t.id} linked.")


@ticket_group.command("draft")
@_root
@click.option("--id", "ticket_id", required=True)
@click.option("--text", default=None, help="Reply text.")
@click.option("--text-file", type=click.Path(exists=True, dir_okay=False), default=None)
@_by
@_json
def ticket_draft(root, ticket_id, text, text_file, by, as_json):
    """Save a customer reply as a draft. It is never sent."""
    root_path = resolve_root(root)
    if text_file:
        text = Path(text_file).read_text(encoding="utf-8")
    if not text:
        fail("Give --text or --text-file", as_json, 2)
    path = _run(as_json, lambda: support.save_reply_draft(root_path, ticket_id, text, by=by))
    emit({"ok": True, "draft": str(path), "sent": False}, as_json,
         f"Draft saved at {path}. Not sent: a person must review and send it.")


# ------------------------------------------------------------------ incidents

@support_group.group("incident")
def incident_group():
    """Incidents: open, track, resolve, review."""


@incident_group.command("open")
@_root
@click.option("--title", required=True)
@click.option("--severity", type=click.Choice(support.SEVERITIES), required=True)
@click.option("--impact", default="")
@click.option("--commander", default=None)
@click.option("--ticket", "tickets", multiple=True, help="Related ticket (repeatable).")
@_by
@_json
def incident_open(root, title, severity, impact, commander, tickets, by, as_json):
    """Open an incident."""
    root_path = resolve_root(root)
    i = _run(as_json, lambda: support.open_incident(
        root_path, title=title, severity=severity, impact=impact, commander=commander,
        tickets=list(tickets), by=by))
    emit({"ok": True, "incident": _dump(i)}, as_json, f"Opened {i.id} ({i.severity}): {i.title}")


@incident_group.command("note")
@_root
@click.option("--id", "inc_id", required=True)
@click.option("--note", required=True)
@_by
@_json
def incident_note(root, inc_id, note, by, as_json):
    """Add a line to the incident timeline."""
    root_path = resolve_root(root)
    i = _run(as_json, lambda: support.add_incident_note(root_path, inc_id, note, by=by))
    emit({"ok": True, "incident": _dump(i)}, as_json, f"{i.id}: note added.")


def _incident_state_cmd(name: str, target: str, doc: str):
    @incident_group.command(name, help=doc)
    @_root
    @click.option("--id", "inc_id", required=True)
    @click.option("--note", default="")
    @_by
    @_json
    def cmd(root, inc_id, note, by, as_json):
        root_path = resolve_root(root)
        i = _run(as_json, lambda: support.set_incident_state(
            root_path, inc_id, target, by=by, note=note))
        emit({"ok": True, "incident": _dump(i)}, as_json, f"{i.id} is now {i.state}.")
    return cmd


_incident_state_cmd("mitigate", "mitigated", "Mark the impact as contained.")
_incident_state_cmd("resolve", "resolved", "Mark the incident as resolved.")


@incident_group.command("review")
@_root
@click.option("--id", "inc_id", required=True)
@click.option("--root-cause", required=True)
@click.option("--what-happened", required=True)
@click.option("--went-well", default="")
@click.option("--went-badly", default="")
@click.option("--action", "actions", multiple=True, help="Follow-up action (repeatable).")
@click.option("--follow-up-wp", "follow_up_wps", multiple=True,
              help="Work package created for an action (repeatable).")
@_by
@_json
def incident_review(root, inc_id, root_cause, what_happened, went_well, went_badly,
                    actions, follow_up_wps, by, as_json):
    """Write the post-incident review and close the incident out."""
    root_path = resolve_root(root)
    i = _run(as_json, lambda: support.write_incident_review(
        root_path, inc_id, root_cause=root_cause, what_happened=what_happened,
        what_went_well=went_well, what_went_badly=went_badly, actions=list(actions),
        follow_up_wps=list(follow_up_wps), by=by))
    emit({"ok": True, "incident": _dump(i)}, as_json,
         f"{i.id} reviewed. Review at .brains-build/{i.review_file}.")


@incident_group.command("list")
@_root
@click.option("--all", "show_all", is_flag=True, help="Include reviewed incidents.")
@_json
def incident_list(root, show_all, as_json):
    """List incidents."""
    root_path = resolve_root(root)
    items = [i for i in support.load_incidents(root_path)
             if show_all or i.state != "reviewed"]
    lines = [f"{i.id}  {i.severity}  {i.state:9}  {i.title}" for i in items]
    emit({"incidents": [_dump(i) for i in items]}, as_json,
         "\n".join(lines) or "No incidents.")


# ---------------------------------------------------------------- maintenance

@support_group.group("maintenance")
def maintenance_group():
    """Recurring upkeep tasks."""


def _fmt_task(r: dict) -> str:
    when = "never done" if r["never_done"] else (
        f"{r['days_overdue']} days overdue" if r["due"] else f"last done {r['last_done_at']}")
    return f"{r['id']:26} every {r['cadence_days']:>3}d  {when}  ({r['owner_persona']})"


@maintenance_group.command("list")
@_root
@_json
def maintenance_list(root, as_json):
    """List every maintenance task."""
    root_path = resolve_root(root)
    rows = support.support_summary(root_path)["maintenance"]["rows"]
    emit({"tasks": rows}, as_json, "\n".join(_fmt_task(r) for r in rows) or "No tasks.")


@maintenance_group.command("due")
@_root
@_json
def maintenance_due_cmd(root, as_json):
    """List tasks that are due now."""
    root_path = resolve_root(root)
    rows = support.maintenance_due(root_path)
    emit({"due": rows}, as_json,
         "\n".join(_fmt_task(r) for r in rows) or "Nothing is due.")


@maintenance_group.command("done")
@_root
@click.option("--id", "task_id", required=True)
@click.option("--result", type=click.Choice(["ok", "issue"]), default="ok", show_default=True)
@click.option("--evidence", default=None, help="Path or link that shows it was done.")
@click.option("--notes", default="")
@_by
@_json
def maintenance_done(root, task_id, result, evidence, notes, by, as_json):
    """Record that a task was carried out."""
    root_path = resolve_root(root)
    t = _run(as_json, lambda: support.record_maintenance(
        root_path, task_id, result=result, evidence=evidence, by=by, notes=notes))
    emit({"ok": True, "task": _dump(t)}, as_json,
         f"{t.id} recorded as {t.last_result} at {t.last_done_at}.")


@maintenance_group.command("add")
@_root
@click.option("--id", "task_id", required=True)
@click.option("--title", required=True)
@click.option("--cadence-days", type=click.IntRange(min=1), required=True)
@click.option("--owner", "owner_persona", required=True)
@click.option("--notes", default="")
@_by
@_json
def maintenance_add(root, task_id, title, cadence_days, owner_persona, notes, by, as_json):
    """Add a recurring task."""
    root_path = resolve_root(root)
    t = _run(as_json, lambda: support.add_maintenance_task(
        root_path, task_id=task_id, title=title, cadence_days=cadence_days,
        owner_persona=owner_persona, notes=notes, by=by))
    emit({"ok": True, "task": _dump(t)}, as_json, f"Added {t.id}: every {t.cadence_days} days.")


# ------------------------------------------------------- summary and report

@support_group.command("summary")
@_root
@_json
def summary_cmd(root, as_json):
    """Counts for tickets, incidents, maintenance and targets."""
    root_path = resolve_root(root)
    s = support.support_summary(root_path)
    if not s["enabled"]:
        emit(s, as_json, "Support is not set up for this project. Run `support init`.")
        return
    tk, inc, mt = s["tickets"], s["incidents"], s["maintenance"]
    emit(s, as_json,
         f"Tickets: {tk['open']} open ({tk['untriaged']} untriaged), "
         f"{tk['respond_breached'] + tk['resolve_breached']} target(s) missed\n"
         f"Incidents: {inc['open']} open, {inc['awaiting_review']} awaiting review\n"
         f"Maintenance: {mt['overdue']} of {mt['total']} due")


@support_group.command("report")
@_root
@click.option("--since", required=True, help="Start, ISO date or timestamp (UTC).")
@click.option("--until", default=None, help="End, ISO date or timestamp (default: now).")
@click.option("--out", type=click.Path(dir_okay=False), default=None)
@_json
def report_cmd(root, since, until, out, as_json):
    """Write a period report in Markdown."""
    root_path = resolve_root(root)
    until = until or datetime.now(timezone.utc).isoformat(timespec="seconds")
    try:
        text = support.support_report(root_path, since, until)
    except support.SupportError as exc:
        fail(str(exc), as_json, 2)
    except ValueError as exc:
        fail(f"Could not read the dates: {exc}", as_json, 2)
    path = Path(out) if out else (
        support.support_dir(root_path) / "reports" / f"{until[:10]}.md")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    emit({"ok": True, "report": str(path)}, as_json, f"Report written to {path}.")


# -------------------------------------------------------------- github import

@support_group.command("import-github")
@_root
@click.option("--owner", required=True)
@click.option("--repo", required=True)
@click.option("--label", default="support", show_default=True)
@click.option("--dry-run", is_flag=True, help="Show what would be imported; change nothing.")
@_by
@_json
def import_github(root, owner, repo, label, dry_run, by, as_json):
    """Pull open GitHub issues with a label in as tickets. Read-only on GitHub."""
    root_path = resolve_root(root)
    if not support.is_initialised(root_path):
        fail("Support is not set up for this project. Run `support init`.", as_json, 2)
    if shutil.which("gh") is None:
        fail("The GitHub CLI (`gh`) is not installed, so issues cannot be imported.",
             as_json, 3)
    cmd = ["gh", "issue", "list", "--repo", f"{owner}/{repo}", "--label", label,
           "--state", "open", "--limit", "200",
           "--json", "number,title,body,author,url,createdAt"]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as exc:
        fail(f"Could not run `gh`: {exc}", as_json, 3)
    if proc.returncode != 0:
        fail("`gh` could not list issues. Check it is signed in (`gh auth status`) and can "
             f"read {owner}/{repo}. Detail: {proc.stderr.strip()[:300]}", as_json, 3)
    try:
        issues = json.loads(proc.stdout or "[]")
    except json.JSONDecodeError:
        fail("`gh` returned something that is not JSON.", as_json, 3)

    known = {t.external_ref for t in support.load_tickets(root_path) if t.external_ref}
    imported, skipped = [], []
    for issue in issues:
        ref = issue.get("url") or f"{owner}/{repo}#{issue.get('number')}"
        if ref in known:
            skipped.append(ref)
            continue
        if dry_run:
            imported.append({"external_ref": ref, "title": issue.get("title", "")})
            continue
        t = support.new_ticket(
            root_path, title=issue.get("title") or f"Issue {issue.get('number')}",
            description=issue.get("body") or "", source="github",
            reporter=(issue.get("author") or {}).get("login", ""),
            external_ref=ref, by=by, at=issue.get("createdAt"))
        known.add(ref)
        imported.append({"id": t.id, "external_ref": ref, "title": t.title})
    verb = "Would import" if dry_run else "Imported"
    emit({"ok": True, "dry_run": dry_run, "imported": imported, "skipped": skipped}, as_json,
         f"{verb} {len(imported)} issue(s); {len(skipped)} already had a ticket.")


if __name__ == "__main__":
    support_group()
