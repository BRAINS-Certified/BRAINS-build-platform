"""Ongoing support for a product after launch: tickets, incidents, maintenance.

State lives under ``.brains-build/support/``:

- ``tickets.jsonl``    one line per ticket, rewritten atomically under a lock
- ``incidents.jsonl``  one line per incident
- ``maintenance.yml``  recurring upkeep tasks and when each was last done
- ``incidents/``       post-incident review files (hashed into the ledger)
- ``drafts/``          customer reply drafts. Nothing here is ever sent.
- ``kb/``              knowledge-base articles
- ``reports/``         period reports

Every mutation appends a record to the project ledger.
"""
from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal

import filelock
from pydantic import BaseModel, Field
from ruamel.yaml import YAML

from build_platform import ledger
from build_platform.locking import file_lock
from build_platform.paths import state_dir
from build_platform.schemas import SupportSLA

_yaml = YAML(typ="safe")
_yaml.default_flow_style = False

SEVERITIES = ("sev1", "sev2", "sev3", "sev4")
CATEGORIES = ("bug", "question", "request", "incident", "billing", "access", "other")
SOURCES = ("manual", "github", "email", "form")
TICKET_STATES = ("new", "triaged", "in_progress", "waiting", "resolved", "closed")
OPEN_TICKET_STATES = ("new", "triaged", "in_progress", "waiting")
INCIDENT_STATES = ("open", "mitigated", "resolved", "reviewed")
UNTRIAGED_CLOCK = "sev3"  # untriaged tickets run the sev3 response clock

Severity = Literal["sev1", "sev2", "sev3", "sev4"]


class SupportError(ValueError):
    """A support operation was refused (unknown id, bad transition, bad value)."""


class HistoryEvent(BaseModel):
    at: str
    by: str
    event: str


class Ticket(BaseModel):
    id: str
    title: str
    description: str = ""
    source: Literal["manual", "github", "email", "form"] = "manual"
    reporter: str = ""
    external_ref: str | None = None
    severity: Severity | None = None
    category: Literal["bug", "question", "request", "incident", "billing", "access",
                      "other"] = "other"
    state: Literal["new", "triaged", "in_progress", "waiting", "resolved", "closed"] = "new"
    assignee: str | None = None
    created_at: str
    first_response_at: str | None = None
    resolved_at: str | None = None
    closed_at: str | None = None
    linked_wp: str | None = None
    linked_incident: str | None = None
    history: list[HistoryEvent] = Field(default_factory=list)


class TimelineNote(BaseModel):
    at: str
    by: str
    note: str


class Incident(BaseModel):
    id: str
    title: str
    severity: Severity
    state: Literal["open", "mitigated", "resolved", "reviewed"] = "open"
    impact: str = ""
    opened_at: str
    mitigated_at: str | None = None
    resolved_at: str | None = None
    reviewed_at: str | None = None
    commander: str | None = None
    timeline: list[TimelineNote] = Field(default_factory=list)
    root_cause: str | None = None
    review_file: str | None = None
    follow_up_wps: list[str] = Field(default_factory=list)
    tickets: list[str] = Field(default_factory=list)


class MaintenanceTask(BaseModel):
    id: str
    title: str
    cadence_days: int = Field(gt=0)
    owner_persona: str
    last_done_at: str | None = None
    last_result: Literal["ok", "issue"] | None = None
    last_evidence: str | None = None
    notes: str = ""
    # When the task joined the schedule. A task never done is due one cadence
    # after this, not immediately, so a fresh schedule is not "all overdue".
    scheduled_from: str | None = None


DEFAULT_MAINTENANCE: list[MaintenanceTask] = [
    MaintenanceTask(id="deps-patching", title="Dependency and security patching",
                    cadence_days=7, owner_persona="build-maintenance-sme"),
    MaintenanceTask(id="os-runtime-patching", title="Operating system and runtime patching",
                    cadence_days=30, owner_persona="build-maintenance-sme"),
    MaintenanceTask(id="backup-restore-test", title="Backup restore test",
                    cadence_days=30, owner_persona="build-sre-sme"),
    MaintenanceTask(id="cert-domain-expiry", title="Certificate and domain expiry check",
                    cadence_days=30, owner_persona="build-devops-sme"),
    MaintenanceTask(id="access-secrets-review", title="Access and secrets review",
                    cadence_days=90, owner_persona="build-security-sme"),
    MaintenanceTask(id="cost-usage-review", title="Cost and usage review",
                    cadence_days=30, owner_persona="build-devops-sme"),
    MaintenanceTask(id="uptime-error-budget", title="Uptime and error-budget review",
                    cadence_days=7, owner_persona="build-sre-sme"),
    MaintenanceTask(id="licence-check", title="Dependency licence check",
                    cadence_days=90, owner_persona="build-maintenance-sme"),
    MaintenanceTask(id="privacy-retention-review", title="Privacy and data-retention review",
                    cadence_days=180, owner_persona="build-privacy-legal-sme"),
]


# ---------------------------------------------------------------- time helpers

def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def _parse(value: str) -> datetime:
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _as_dt(now: datetime | str | None) -> datetime:
    if now is None:
        return datetime.now(timezone.utc)
    return _parse(now) if isinstance(now, str) else (
        now if now.tzinfo else now.replace(tzinfo=timezone.utc))


def _stamp(at: datetime | str | None) -> str:
    return _iso(_as_dt(at))


# ------------------------------------------------------------------- storage

def support_dir(project_root: Path) -> Path:
    return state_dir(project_root) / "support"


def is_initialised(project_root: Path) -> bool:
    return (support_dir(project_root) / "tickets.jsonl").exists()


def _lock(project_root: Path) -> filelock.FileLock:
    return file_lock(support_dir(project_root) / ".support.lock")


def _atomic_write(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def _require(project_root: Path) -> None:
    if not is_initialised(project_root):
        raise SupportError("Support is not set up for this project. Run `support init`.")


def init_support(project_root: Path) -> Path:
    """Create the support tree. Safe to re-run; never overwrites existing data."""
    sd = support_dir(project_root)
    for sub in ("", "kb", "drafts", "incidents", "reports"):
        (sd / sub).mkdir(parents=True, exist_ok=True)
    for name in ("tickets.jsonl", "incidents.jsonl"):
        if not (sd / name).exists():
            (sd / name).write_text("", encoding="utf-8")
    if not (sd / "maintenance.yml").exists():
        started = _iso(_as_dt(None))
        save_maintenance(project_root, [t.model_copy(update={"scheduled_from": started})
                                        for t in DEFAULT_MAINTENANCE])
    return sd


def _load_jsonl(path: Path, model: type[BaseModel]) -> list:
    if not path.exists():
        return []
    return [model.model_validate_json(line)
            for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _save_jsonl(path: Path, items: list[BaseModel]) -> None:
    lines = [json.dumps(i.model_dump(mode="json"), separators=(",", ":")) for i in items]
    _atomic_write(path, "\n".join(lines) + ("\n" if lines else ""))


def load_tickets(project_root: Path) -> list[Ticket]:
    return _load_jsonl(support_dir(project_root) / "tickets.jsonl", Ticket)


def save_tickets(project_root: Path, tickets: list[Ticket]) -> None:
    _save_jsonl(support_dir(project_root) / "tickets.jsonl", tickets)


def load_incidents(project_root: Path) -> list[Incident]:
    return _load_jsonl(support_dir(project_root) / "incidents.jsonl", Incident)


def save_incidents(project_root: Path, incidents: list[Incident]) -> None:
    _save_jsonl(support_dir(project_root) / "incidents.jsonl", incidents)


def load_maintenance(project_root: Path) -> list[MaintenanceTask]:
    path = support_dir(project_root) / "maintenance.yml"
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8") as f:
        data = _yaml.load(f) or {}
    return [MaintenanceTask.model_validate(t) for t in data.get("tasks", [])]


def save_maintenance(project_root: Path, tasks: list[MaintenanceTask]) -> None:
    path = support_dir(project_root) / "maintenance.yml"
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        _yaml.dump({"tasks": [t.model_dump(mode="json") for t in tasks]}, f)
    tmp.replace(path)


def _next_id(prefix: str, ids: list[str]) -> str:
    n = max((int(i.split("-")[1]) for i in ids), default=0) + 1
    return f"{prefix}-{n:04d}"


def get_ticket(project_root: Path, ticket_id: str) -> Ticket:
    for t in load_tickets(project_root):
        if t.id == ticket_id:
            return t
    raise SupportError(f"Ticket {ticket_id} not found")


def get_incident(project_root: Path, inc_id: str) -> Incident:
    for i in load_incidents(project_root):
        if i.id == inc_id:
            return i
    raise SupportError(f"Incident {inc_id} not found")


def _mutate_ticket(project_root: Path, ticket_id: str, fn) -> Ticket:
    _require(project_root)
    with _lock(project_root):
        tickets = load_tickets(project_root)
        for idx, t in enumerate(tickets):
            if t.id == ticket_id:
                tickets[idx] = fn(t)
                save_tickets(project_root, tickets)
                return tickets[idx]
    raise SupportError(f"Ticket {ticket_id} not found")


def _mutate_incident(project_root: Path, inc_id: str, fn) -> Incident:
    _require(project_root)
    with _lock(project_root):
        incidents = load_incidents(project_root)
        for idx, i in enumerate(incidents):
            if i.id == inc_id:
                incidents[idx] = fn(i)
                save_incidents(project_root, incidents)
                return incidents[idx]
    raise SupportError(f"Incident {inc_id} not found")


def _check(value: str | None, allowed: tuple[str, ...], what: str) -> None:
    if value is not None and value not in allowed:
        raise SupportError(f"Unknown {what} '{value}'. Use one of: {', '.join(allowed)}.")


# ------------------------------------------------------------------- tickets

def new_ticket(
    project_root: Path,
    *,
    title: str,
    description: str = "",
    source: str = "manual",
    reporter: str = "",
    external_ref: str | None = None,
    severity: str | None = None,
    category: str = "other",
    by: str | None = None,
    at: datetime | str | None = None,
) -> Ticket:
    _require(project_root)
    _check(source, SOURCES, "source")
    _check(severity, SEVERITIES, "severity")
    _check(category, CATEGORIES, "category")
    by = by or ledger.current_actor()
    stamp = _stamp(at)
    with _lock(project_root):
        tickets = load_tickets(project_root)
        if external_ref and any(t.external_ref == external_ref for t in tickets):
            raise SupportError(f"A ticket for {external_ref} already exists")
        ticket = Ticket(
            id=_next_id("TKT", [t.id for t in tickets]), title=title, description=description,
            source=source, reporter=reporter, external_ref=external_ref,
            severity=severity, category=category, created_at=stamp,
            history=[HistoryEvent(at=stamp, by=by, event=f"created from {source}")],
        )
        tickets.append(ticket)
        save_tickets(project_root, tickets)
    ledger.try_append(project_root, "support.ticket.created", actor=by, at=stamp, data={
        "ticket": ticket.id, "title": title, "source": source, "severity": severity,
        "category": category, "external_ref": external_ref,
    })
    return ticket


def triage_ticket(
    project_root: Path,
    ticket_id: str,
    *,
    severity: str,
    category: str | None = None,
    assignee: str | None = None,
    by: str | None = None,
    at: datetime | str | None = None,
) -> Ticket:
    _check(severity, SEVERITIES, "severity")
    _check(category, CATEGORIES, "category")
    by = by or ledger.current_actor()
    stamp = _stamp(at)

    def fn(t: Ticket) -> Ticket:
        if t.state in ("resolved", "closed"):
            raise SupportError(f"{t.id} is {t.state}; reopen it before triaging")
        update: dict[str, Any] = {"severity": severity}
        if category:
            update["category"] = category
        if assignee:
            update["assignee"] = assignee
        if t.state == "new":
            update["state"] = "triaged"
        event = f"triaged {severity}" + (f", {category}" if category else "") + (
            f", assigned to {assignee}" if assignee else "")
        update["history"] = [*t.history, HistoryEvent(at=stamp, by=by, event=event)]
        return t.model_copy(update=update)

    ticket = _mutate_ticket(project_root, ticket_id, fn)
    ledger.try_append(project_root, "support.ticket.triaged", actor=by, at=stamp, data={
        "ticket": ticket_id, "severity": severity, "category": ticket.category,
        "assignee": ticket.assignee,
    })
    return ticket


def update_ticket_state(
    project_root: Path,
    ticket_id: str,
    new_state: str,
    *,
    by: str | None = None,
    note: str = "",
    at: datetime | str | None = None,
) -> Ticket:
    _check(new_state, TICKET_STATES, "ticket state")
    by = by or ledger.current_actor()
    stamp = _stamp(at)
    before: dict[str, str] = {}

    def fn(t: Ticket) -> Ticket:
        if t.state == new_state:
            raise SupportError(f"{t.id} is already {new_state}")
        if t.state == "closed" and new_state != "in_progress":
            raise SupportError(f"{t.id} is closed; reopen it by moving to in_progress")
        before["state"] = t.state
        update: dict[str, Any] = {"state": new_state}
        if new_state in ("in_progress", "waiting") and not t.first_response_at:
            update["first_response_at"] = stamp
        if new_state == "resolved":
            update["resolved_at"] = stamp
            if not t.first_response_at:
                update["first_response_at"] = stamp
        if new_state == "closed":
            update["closed_at"] = stamp
            if not t.resolved_at:
                update["resolved_at"] = stamp
        if new_state in OPEN_TICKET_STATES and t.state in ("resolved", "closed"):
            update["resolved_at"] = None
            update["closed_at"] = None
        event = f"{t.state} -> {new_state}" + (f": {note}" if note else "")
        update["history"] = [*t.history, HistoryEvent(at=stamp, by=by, event=event)]
        return t.model_copy(update=update)

    ticket = _mutate_ticket(project_root, ticket_id, fn)
    ledger.try_append(project_root, "support.ticket.state", actor=by, at=stamp, data={
        "ticket": ticket_id, "from": before.get("state"), "to": new_state, "note": note,
    })
    return ticket


def respond(
    project_root: Path,
    ticket_id: str,
    *,
    by: str | None = None,
    note: str = "",
    at: datetime | str | None = None,
) -> Ticket:
    """Record that the reporter got a first response (a person sent it)."""
    by = by or ledger.current_actor()
    stamp = _stamp(at)

    def fn(t: Ticket) -> Ticket:
        update: dict[str, Any] = {"history": [*t.history, HistoryEvent(
            at=stamp, by=by, event="responded" + (f": {note}" if note else ""))]}
        if not t.first_response_at:
            update["first_response_at"] = stamp
        return t.model_copy(update=update)

    ticket = _mutate_ticket(project_root, ticket_id, fn)
    ledger.try_append(project_root, "support.ticket.state", actor=by, at=stamp, data={
        "ticket": ticket_id, "event": "responded", "note": note,
        "first_response_at": ticket.first_response_at,
    })
    return ticket


def link_ticket(
    project_root: Path,
    ticket_id: str,
    *,
    wp: str | None = None,
    incident: str | None = None,
    by: str | None = None,
    at: datetime | str | None = None,
) -> Ticket:
    if not wp and not incident:
        raise SupportError("Give a work package or an incident to link")
    by = by or ledger.current_actor()
    stamp = _stamp(at)
    if incident:
        get_incident(project_root, incident)

    def fn(t: Ticket) -> Ticket:
        update: dict[str, Any] = {}
        parts = []
        if wp:
            update["linked_wp"] = wp
            parts.append(f"work package {wp}")
        if incident:
            update["linked_incident"] = incident
            parts.append(f"incident {incident}")
        update["history"] = [*t.history, HistoryEvent(
            at=stamp, by=by, event="linked to " + " and ".join(parts))]
        return t.model_copy(update=update)

    ticket = _mutate_ticket(project_root, ticket_id, fn)
    if incident:
        def add(i: Incident) -> Incident:
            if ticket_id in i.tickets:
                return i
            return i.model_copy(update={"tickets": [*i.tickets, ticket_id]})
        _mutate_incident(project_root, incident, add)
    ledger.try_append(project_root, "support.ticket.linked", actor=by, at=stamp, data={
        "ticket": ticket_id, "wp": wp, "incident": incident,
    })
    return ticket


def save_reply_draft(
    project_root: Path,
    ticket_id: str,
    text: str,
    *,
    by: str | None = None,
    at: datetime | str | None = None,
) -> Path:
    """Save a customer reply as a draft file. Nothing is sent, ever."""
    _require(project_root)
    ticket = get_ticket(project_root, ticket_id)
    by = by or ledger.current_actor()
    stamp = _stamp(at)
    drafts = support_dir(project_root) / "drafts"
    drafts.mkdir(parents=True, exist_ok=True)
    with _lock(project_root):
        n = len(list(drafts.glob(f"{ticket_id}-*.md"))) + 1
        path = drafts / f"{ticket_id}-{n}.md"
        path.write_text(
            f"# DRAFT reply for {ticket_id}: {ticket.title}\n\n"
            f"> Draft only. Not sent. A person must review and send it.\n"
            f"> Drafted by {by} at {stamp}.\n\n{text.rstrip()}\n",
            encoding="utf-8",
        )
    rel = path.relative_to(state_dir(project_root)).as_posix()

    def fn(t: Ticket) -> Ticket:
        return t.model_copy(update={"history": [*t.history, HistoryEvent(
            at=stamp, by=by, event=f"reply drafted ({rel})")]})

    _mutate_ticket(project_root, ticket_id, fn)
    ledger.try_append(project_root, "support.ticket.draft", actor=by, at=stamp, data={
        "ticket": ticket_id, "draft": rel, "sent": False,
    })
    return path


def sla_status(ticket: Ticket, sla: SupportSLA, now: datetime | str | None = None) -> dict:
    """Where a ticket stands against its response and resolution targets."""
    now_dt = _as_dt(now)
    created = _parse(ticket.created_at)
    untriaged = ticket.severity is None
    sev = ticket.severity or UNTRIAGED_CLOCK
    respond_due = created + timedelta(hours=float(sla.respond_hours.get(sev, 24)))
    resolve_due = created + timedelta(hours=float(sla.resolve_hours.get(sev, 120)))
    responded = _parse(ticket.first_response_at) if ticket.first_response_at else None
    resolved = _parse(ticket.resolved_at) if ticket.resolved_at else None
    respond_breached = (responded or now_dt) > respond_due
    resolve_breached = (resolved or now_dt) > resolve_due
    return {
        "ticket": ticket.id,
        "severity": sev,
        "untriaged": untriaged,
        "respond_due": _iso(respond_due),
        "resolve_due": _iso(resolve_due),
        "responded": responded is not None,
        "resolved": resolved is not None,
        "respond_breached": respond_breached,
        "resolve_breached": resolve_breached,
        "minutes_to_respond_due": (
            None if responded else round((respond_due - now_dt).total_seconds() / 60, 1)),
        "minutes_to_resolve_due": (
            None if resolved else round((resolve_due - now_dt).total_seconds() / 60, 1)),
    }


# ----------------------------------------------------------------- incidents

def open_incident(
    project_root: Path,
    *,
    title: str,
    severity: str,
    impact: str = "",
    commander: str | None = None,
    tickets: list[str] | None = None,
    by: str | None = None,
    at: datetime | str | None = None,
) -> Incident:
    _require(project_root)
    _check(severity, SEVERITIES, "severity")
    by = by or ledger.current_actor()
    stamp = _stamp(at)
    for tid in tickets or []:
        get_ticket(project_root, tid)
    with _lock(project_root):
        incidents = load_incidents(project_root)
        incident = Incident(
            id=_next_id("INC", [i.id for i in incidents]), title=title, severity=severity,
            impact=impact, opened_at=stamp, commander=commander or by,
            timeline=[TimelineNote(at=stamp, by=by, note=f"Incident opened ({severity})")],
            tickets=list(tickets or []),
        )
        incidents.append(incident)
        save_incidents(project_root, incidents)
    for tid in tickets or []:
        _mutate_ticket(project_root, tid, lambda t: t.model_copy(update={
            "linked_incident": incident.id,
            "history": [*t.history, HistoryEvent(
                at=stamp, by=by, event=f"linked to incident {incident.id}")],
        }))
    ledger.try_append(project_root, "support.incident.opened", actor=by, at=stamp, data={
        "incident": incident.id, "title": title, "severity": severity, "impact": impact,
        "commander": incident.commander, "tickets": incident.tickets,
    })
    return incident


def add_incident_note(
    project_root: Path,
    inc_id: str,
    note: str,
    *,
    by: str | None = None,
    at: datetime | str | None = None,
) -> Incident:
    by = by or ledger.current_actor()
    stamp = _stamp(at)
    incident = _mutate_incident(project_root, inc_id, lambda i: i.model_copy(update={
        "timeline": [*i.timeline, TimelineNote(at=stamp, by=by, note=note)]}))
    ledger.try_append(project_root, "support.incident.note", actor=by, at=stamp, data={
        "incident": inc_id, "note": note,
    })
    return incident


_INCIDENT_ORDER = {s: n for n, s in enumerate(INCIDENT_STATES)}


def set_incident_state(
    project_root: Path,
    inc_id: str,
    new_state: str,
    *,
    by: str | None = None,
    note: str = "",
    at: datetime | str | None = None,
) -> Incident:
    _check(new_state, INCIDENT_STATES, "incident state")
    by = by or ledger.current_actor()
    stamp = _stamp(at)
    before: dict[str, str] = {}

    def fn(i: Incident) -> Incident:
        if _INCIDENT_ORDER[new_state] <= _INCIDENT_ORDER[i.state]:
            raise SupportError(f"{i.id} is {i.state}; it cannot move back to {new_state}")
        if new_state == "reviewed" and not i.review_file:
            raise SupportError(f"{i.id} needs a written review: use `incident review`")
        before["state"] = i.state
        update: dict[str, Any] = {"state": new_state}
        if new_state == "mitigated":
            update["mitigated_at"] = stamp
        if new_state == "resolved":
            update["resolved_at"] = stamp
        if new_state == "reviewed":
            update["reviewed_at"] = stamp
            if not i.resolved_at:
                update["resolved_at"] = stamp
        text = f"State: {i.state} -> {new_state}" + (f". {note}" if note else "")
        update["timeline"] = [*i.timeline, TimelineNote(at=stamp, by=by, note=text)]
        return i.model_copy(update=update)

    incident = _mutate_incident(project_root, inc_id, fn)
    ledger.try_append(project_root, "support.incident.state", actor=by, at=stamp, data={
        "incident": inc_id, "from": before.get("state"), "to": new_state, "note": note,
    })
    return incident


def _bullets(items: list[str]) -> str:
    return "\n".join(f"- {x}" for x in items) if items else "_None recorded._"


def write_incident_review(
    project_root: Path,
    inc_id: str,
    *,
    root_cause: str,
    what_happened: str,
    what_went_well: str = "",
    what_went_badly: str = "",
    actions: list[str] | None = None,
    follow_up_wps: list[str] | None = None,
    by: str | None = None,
    at: datetime | str | None = None,
) -> Incident:
    """Write the post-incident review, vouch for it in the ledger, mark reviewed."""
    _require(project_root)
    by = by or ledger.current_actor()
    stamp = _stamp(at)
    incident = get_incident(project_root, inc_id)
    if incident.state == "reviewed":
        raise SupportError(f"{inc_id} has already been reviewed")
    actions = actions or []
    follow_up_wps = follow_up_wps or []
    end = incident.resolved_at or stamp
    hours = round((_parse(end) - _parse(incident.opened_at)).total_seconds() / 3600, 2)
    timeline = "\n".join(f"- {n.at} · {n.by} · {n.note}" for n in incident.timeline)
    body = (
        f"# Post-incident review: {inc_id}\n\n"
        f"**Title:** {incident.title}\n"
        f"**Severity:** {incident.severity}\n"
        f"**Opened:** {incident.opened_at}\n"
        f"**Resolved:** {end}\n"
        f"**Time to resolve:** {hours} h\n"
        f"**Commander:** {incident.commander or '_None_'}\n"
        f"**Reviewed by:** {by} at {stamp}\n"
        f"**Tickets:** {', '.join(incident.tickets) or '_None_'}\n\n"
        f"## Impact\n{incident.impact or '_Not recorded._'}\n\n"
        f"## What happened\n{what_happened}\n\n"
        f"## Root cause\n{root_cause}\n\n"
        f"## What went well\n{what_went_well or '_Not recorded._'}\n\n"
        f"## What went badly\n{what_went_badly or '_Not recorded._'}\n\n"
        f"## Actions\n{_bullets(actions)}\n\n"
        f"## Follow-up work packages\n{_bullets(follow_up_wps)}\n\n"
        f"## Timeline\n{timeline}\n"
    )
    path = support_dir(project_root) / "incidents" / f"{inc_id}-review.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write(path, body)
    rel = path.relative_to(state_dir(project_root)).as_posix()

    def fn(i: Incident) -> Incident:
        update: dict[str, Any] = {
            "state": "reviewed", "reviewed_at": stamp, "root_cause": root_cause,
            "review_file": rel,
            "follow_up_wps": [*i.follow_up_wps,
                              *[w for w in follow_up_wps if w not in i.follow_up_wps]],
            "timeline": [*i.timeline, TimelineNote(
                at=stamp, by=by, note=f"Post-incident review written ({rel})")],
        }
        if not i.resolved_at:
            update["resolved_at"] = stamp
        return i.model_copy(update=update)

    updated = _mutate_incident(project_root, inc_id, fn)
    ledger.try_append(project_root, "support.incident.reviewed", actor=by, at=stamp, data={
        "incident": inc_id, "file": rel, "file_sha256": ledger.sha256_file(path),
        "root_cause": root_cause, "actions": actions, "follow_up_wps": updated.follow_up_wps,
    })
    return updated


# --------------------------------------------------------------- maintenance

def maintenance_due(project_root: Path, now: datetime | str | None = None) -> list[dict]:
    """Tasks that are due now. A task never done is due."""
    return [r for r in _maintenance_rows(project_root, now) if r["due"]]


def _maintenance_rows(project_root: Path, now: datetime | str | None = None) -> list[dict]:
    now_dt = _as_dt(now)
    rows = []
    for t in load_maintenance(project_root):
        if t.last_done_at:
            due_at = _parse(t.last_done_at) + timedelta(days=t.cadence_days)
            days_overdue = round((now_dt - due_at).total_seconds() / 86400, 1)
            due = days_overdue >= 0
            next_due = _iso(due_at)
        elif t.scheduled_from:
            due_at = _parse(t.scheduled_from) + timedelta(days=t.cadence_days)
            days_overdue = round((now_dt - due_at).total_seconds() / 86400, 1)
            due = days_overdue >= 0
            next_due = _iso(due_at)
        else:
            days_overdue, due, next_due = 0.0, True, None
        rows.append({
            "id": t.id, "title": t.title, "cadence_days": t.cadence_days,
            "owner_persona": t.owner_persona, "last_done_at": t.last_done_at,
            "last_result": t.last_result, "last_evidence": t.last_evidence,
            "next_due": next_due, "never_done": t.last_done_at is None,
            "due": due, "days_overdue": max(days_overdue, 0.0) if due else 0.0,
        })
    return rows


def record_maintenance(
    project_root: Path,
    task_id: str,
    *,
    result: str = "ok",
    evidence: str | None = None,
    by: str | None = None,
    notes: str = "",
    at: datetime | str | None = None,
) -> MaintenanceTask:
    _require(project_root)
    _check(result, ("ok", "issue"), "result")
    by = by or ledger.current_actor()
    stamp = _stamp(at)
    with _lock(project_root):
        tasks = load_maintenance(project_root)
        for idx, t in enumerate(tasks):
            if t.id == task_id:
                tasks[idx] = t.model_copy(update={
                    "last_done_at": stamp, "last_result": result,
                    "last_evidence": evidence, "notes": notes or t.notes,
                })
                save_maintenance(project_root, tasks)
                done = tasks[idx]
                break
        else:
            raise SupportError(f"Maintenance task {task_id} not found")
    ledger.try_append(project_root, "support.maintenance.done", actor=by, at=stamp, data={
        "task": task_id, "title": done.title, "result": result, "evidence": evidence,
        "notes": notes,
    })
    return done


def add_maintenance_task(
    project_root: Path,
    *,
    task_id: str,
    title: str,
    cadence_days: int,
    owner_persona: str,
    notes: str = "",
    by: str | None = None,
    at: datetime | str | None = None,
) -> MaintenanceTask:
    _require(project_root)
    by = by or ledger.current_actor()
    with _lock(project_root):
        tasks = load_maintenance(project_root)
        if any(t.id == task_id for t in tasks):
            raise SupportError(f"Maintenance task {task_id} already exists")
        task = MaintenanceTask(id=task_id, title=title, cadence_days=cadence_days,
                               owner_persona=owner_persona, notes=notes)
        tasks.append(task)
        save_maintenance(project_root, tasks)
    ledger.try_append(project_root, "support.maintenance.added", actor=by, at=_stamp(at), data={
        "task": task_id, "title": title, "cadence_days": cadence_days,
        "owner_persona": owner_persona,
    })
    return task


# ------------------------------------------------------- summary and report

def _pct(met: int, total: int) -> float | None:
    return round(100 * met / total, 1) if total else None


def _empty_summary() -> dict:
    return {
        "enabled": False,
        "tickets": {"total": 0, "open": 0, "untriaged": 0,
                    "by_severity": {s: 0 for s in SEVERITIES},
                    "by_state": {s: 0 for s in TICKET_STATES},
                    "respond_breached": 0, "resolve_breached": 0,
                    "oldest_open_days": None, "rows": []},
        "incidents": {"open": 0, "awaiting_review": 0, "last_90d": 0,
                      "mttr_hours": None, "rows": []},
        "maintenance": {"total": 0, "overdue": 0, "rows": []},
        "sla": {"respond_met_pct": None, "resolve_met_pct": None},
    }


def _load_sla(project_root: Path) -> SupportSLA:
    try:
        from build_platform.state import load_config  # noqa: PLC0415
        return load_config(project_root).support.sla
    except Exception:  # noqa: BLE001 - missing or unreadable config: use default targets
        return SupportSLA()


def _mttr(incidents: list[Incident]) -> float | None:
    spans = [(_parse(i.resolved_at) - _parse(i.opened_at)).total_seconds() / 3600
             for i in incidents if i.resolved_at]
    return round(sum(spans) / len(spans), 2) if spans else None


def support_summary(
    project_root: Path,
    now: datetime | str | None = None,
    sla: SupportSLA | None = None,
) -> dict:
    """Numbers for dashboards. Safe when support has never been set up."""
    if not is_initialised(project_root):
        return _empty_summary()
    now_dt = _as_dt(now)
    sla = sla or _load_sla(project_root)
    tickets = load_tickets(project_root)
    incidents = load_incidents(project_root)
    window = now_dt - timedelta(days=90)

    out = _empty_summary()
    out["enabled"] = True
    tk = out["tickets"]
    tk["total"] = len(tickets)
    open_tickets = [t for t in tickets if t.state in OPEN_TICKET_STATES]
    tk["open"] = len(open_tickets)
    tk["untriaged"] = sum(1 for t in open_tickets if t.severity is None)
    for t in tickets:
        tk["by_state"][t.state] += 1
    for t in open_tickets:
        if t.severity:
            tk["by_severity"][t.severity] += 1
    rows = []
    for t in open_tickets:
        s = sla_status(t, sla, now_dt)
        age = (now_dt - _parse(t.created_at)).total_seconds() / 3600
        rows.append({
            "id": t.id, "title": t.title, "severity": t.severity, "state": t.state,
            "assignee": t.assignee, "category": t.category, "age_hours": round(age, 1),
            "respond_breached": s["respond_breached"],
            "resolve_breached": s["resolve_breached"],
            "respond_due": s["respond_due"], "resolve_due": s["resolve_due"],
        })
    rows.sort(key=lambda r: (r["severity"] or "sev0", -r["age_hours"]))
    tk["rows"] = rows
    tk["respond_breached"] = sum(1 for r in rows if r["respond_breached"])
    tk["resolve_breached"] = sum(1 for r in rows if r["resolve_breached"])
    tk["oldest_open_days"] = (
        round(max(r["age_hours"] for r in rows) / 24, 1) if rows else None)

    recent = [t for t in tickets if _parse(t.created_at) >= window]
    responded = [t for t in recent if t.first_response_at]
    resolved = [t for t in recent if t.resolved_at]
    out["sla"]["respond_met_pct"] = _pct(
        sum(1 for t in responded if not sla_status(t, sla, now_dt)["respond_breached"]),
        len(responded))
    out["sla"]["resolve_met_pct"] = _pct(
        sum(1 for t in resolved if not sla_status(t, sla, now_dt)["resolve_breached"]),
        len(resolved))

    inc = out["incidents"]
    inc["open"] = sum(1 for i in incidents if i.state in ("open", "mitigated"))
    inc["awaiting_review"] = sum(1 for i in incidents if i.state == "resolved")
    recent_inc = [i for i in incidents if _parse(i.opened_at) >= window]
    inc["last_90d"] = len(recent_inc)
    inc["mttr_hours"] = _mttr(recent_inc)
    inc["rows"] = [{
        "id": i.id, "title": i.title, "severity": i.severity, "state": i.state,
        "opened_at": i.opened_at, "resolved_at": i.resolved_at, "commander": i.commander,
        "review_file": i.review_file, "follow_up_wps": i.follow_up_wps,
    } for i in sorted(incidents, key=lambda i: i.opened_at, reverse=True)
        if i.state != "reviewed" or _parse(i.opened_at) >= window]

    m_rows = _maintenance_rows(project_root, now_dt)
    out["maintenance"] = {
        "total": len(m_rows),
        "overdue": sum(1 for r in m_rows if r["due"]),
        "rows": [{k: r[k] for k in ("id", "title", "cadence_days", "owner_persona",
                                    "last_done_at", "days_overdue", "last_result",
                                    "due", "never_done")} for r in m_rows],
    }
    return out


def support_report(
    project_root: Path,
    since_iso: str,
    until_iso: str,
    sla: SupportSLA | None = None,
) -> str:
    """Markdown summary of support activity between two instants."""
    _require(project_root)
    since, until = _parse(since_iso), _parse(until_iso)
    if until <= since:
        raise SupportError("--until must be after --since")
    sla = sla or _load_sla(project_root)
    tickets = load_tickets(project_root)
    incidents = load_incidents(project_root)

    def within(value: str | None) -> bool:
        return bool(value) and since <= _parse(value) < until

    opened = [t for t in tickets if within(t.created_at)]
    resolved = [t for t in tickets if within(t.resolved_at)]
    still_open = [t for t in tickets if _parse(t.created_at) < until and (
        not t.resolved_at or _parse(t.resolved_at) >= until)]
    responded = [t for t in opened if t.first_response_at]
    respond_met = [t for t in responded if not sla_status(t, sla, until)["respond_breached"]]
    resolve_met = [t for t in resolved if not sla_status(t, sla, until)["resolve_breached"]]
    breaches = []
    for t in {t.id: t for t in [*opened, *resolved, *still_open]}.values():
        s = sla_status(t, sla, until)
        kinds = [k for k, hit in (("response", s["respond_breached"]),
                                  ("resolution", s["resolve_breached"])) if hit]
        if kinds:
            breaches.append(f"- {t.id} ({s['severity']}{', untriaged' if s['untriaged'] else ''})"
                            f" · {t.title} · missed {' and '.join(kinds)} target")
    cats = Counter(t.category for t in opened).most_common(5)
    sevs = Counter(t.severity or "untriaged" for t in opened)

    period_inc = [i for i in incidents if within(i.opened_at)]
    inc_lines = []
    for i in period_inc:
        if i.resolved_at:
            hrs = round((_parse(i.resolved_at) - _parse(i.opened_at)).total_seconds() / 3600, 2)
            took = f"resolved in {hrs} h"
        else:
            took = "not yet resolved"
        review = "reviewed" if i.state == "reviewed" else "review outstanding"
        inc_lines.append(f"- {i.id} ({i.severity}) · {i.title} · {took} · {review}")
    mttr = _mttr(period_inc)

    done = [r for r in ledger.iter_records(project_root)
            if r["kind"] == "support.maintenance.done" and within(r["at"])]
    done_lines = [f"- {r['data'].get('title') or r['data']['task']} · {r['data']['result']}"
                  f" · {r['at']} · {r['actor']}" for r in done]
    overdue = maintenance_due(project_root, until)
    overdue_lines = [
        f"- {r['title']} · " + ("never done" if r["never_done"]
                                else f"{r['days_overdue']} days overdue")
        + f" · owner {r['owner_persona']}" for r in overdue]

    def pct(met: list, total: list) -> str:
        value = _pct(len(met), len(total))
        return "n/a" if value is None else f"{value}% ({len(met)} of {len(total)})"

    none = "_None._"
    return (
        f"# Support report\n\n"
        f"**Period:** {_iso(since)} to {_iso(until)}\n\n"
        f"## Volumes\n"
        f"- Tickets opened: {len(opened)}\n"
        f"- Tickets resolved: {len(resolved)}\n"
        f"- Open at period end: {len(still_open)}\n"
        f"- By severity (opened): "
        f"{', '.join(f'{k} {v}' for k, v in sorted(sevs.items())) or 'none'}\n\n"
        f"## Targets\n"
        f"- First response within target: {pct(respond_met, responded)}\n"
        f"- Resolution within target: {pct(resolve_met, resolved)}\n\n"
        f"## Missed targets\n{chr(10).join(sorted(breaches)) or none}\n\n"
        f"## Incidents\n"
        f"- Incidents opened: {len(period_inc)}\n"
        f"- Mean time to resolve: {'n/a' if mttr is None else f'{mttr} h'}\n\n"
        f"{chr(10).join(inc_lines) or none}\n\n"
        f"## Maintenance completed\n{chr(10).join(done_lines) or none}\n\n"
        f"## Maintenance overdue at period end\n{chr(10).join(overdue_lines) or none}\n\n"
        f"## Top categories\n"
        f"{chr(10).join(f'- {c}: {n}' for c, n in cats) or none}\n\n"
        f"## Recommendations\n"
        f"_To be completed by the Support Lead._\n"
    )
