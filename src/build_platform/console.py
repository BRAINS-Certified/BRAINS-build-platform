"""Build Console: one self-contained HTML page per project (or portfolio).

`collect` gathers everything the page shows into a plain dict; `render_console`
writes `.brains-build/dashboards/console.html`. The page makes no network
requests and reads fine with JavaScript off (scripts only add tabs and filters).
"""
from __future__ import annotations

from datetime import datetime, timezone
from importlib.resources import files
from pathlib import Path
from typing import Any

from jinja2 import Environment, select_autoescape

from build_platform import controls, gates, ledger, lifecycle
from build_platform.audit import load_audit_index
from build_platform.evidence import DISCLAIMER
from build_platform.paths import state_dir
from build_platform.schemas import WPState
from build_platform.state import (
    load_config,
    load_deliverables,
    load_project,
    load_work_packages,
)

_STATE_ORDER = {"blocked": 0, "in_review": 1, "dispatched": 2, "defined": 3, "done": 4}

# persona id fragment -> lifecycle area shown on the Team tab
_AREAS: list[tuple[str, tuple[str, ...]]] = [
    ("Lead", ("pmo-lead", "product-owner", "dev-orchestrator", "solution-architect",
              "governance-lead")),
    ("Business", ("business-analyst", "growth", "privacy-legal")),
    ("Operate", ("support", "sre", "maintenance")),
    ("Assure", ("qa", "code-review", "security", "accessibility")),
]


def _area(persona: str) -> str:
    for area, fragments in _AREAS:
        if any(f in persona for f in fragments):
            return area
    return "Build"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _support(project_root: Path) -> dict[str, Any]:
    try:
        from build_platform.support import support_summary  # noqa: PLC0415
        return support_summary(project_root)
    except Exception:  # noqa: BLE001 - support module optional / not initialised
        return {"enabled": False}


def _describe(rec: dict[str, Any]) -> str:
    """One readable line for a ledger record."""
    data = rec.get("data") or {}
    kind = rec["kind"]
    if kind == "wp.state":
        return f"{data.get('from')} → {data.get('to')}"
    if kind == "gate.verdict":
        return f"{data.get('gate')} = {data.get('verdict')}"
    if kind == "override":
        return f"skipped {', '.join(data.get('skipped_gates', []))}: {data.get('reason')}"
    if kind in ("phase.advanced", "phase.set"):
        return f"{data.get('from')} → {data.get('to')}"
    if kind == "audit":
        return f"{data.get('result')} ({data.get('model')})"
    for key in ("title", "event", "notes", "name", "path"):
        if data.get(key):
            return str(data[key])
    return ""


def _attention(wp_rows, assessment, support) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []

    def add(level: str, text: str, tab: str) -> None:
        items.append({"level": level, "text": text, "tab": tab})

    v = assessment["ledger"]
    if not v["ok"]:
        add("critical", f"Ledger has {len(v['problems'])} integrity problem(s): "
                        f"{v['problems'][0]['detail']}", "governance")
    for o in assessment["overrides"]:
        add("warning", f"Override on {o['wp_id'] or 'project'} by {o['by']}: {o['reason']}",
            "governance")
    for w in wp_rows:
        if w["state"] == "blocked":
            add("critical", f"{w['id']} is blocked: {w['title']}", "delivery")
        failed = [g["gate"] for g in w["gates"] if g["verdict"] == "fail"]
        if failed and w["state"] != "done":
            add("critical", f"{w['id']} failed {', '.join(failed)}", "delivery")
        if w["state"] == "in_review" and any(
                g["gate"] == "human-approval" and g["verdict"] is None for g in w["gates"]):
            add("warning", f"{w['id']} is waiting on a named person's approval", "delivery")
    if support.get("enabled"):
        t, i, m = support["tickets"], support["incidents"], support["maintenance"]
        if i["open"]:
            add("critical", f"{i['open']} incident(s) open", "support")
        breaches = t["respond_breached"] + t["resolve_breached"]
        if breaches:
            add("critical", f"{breaches} support target breach(es) on open tickets", "support")
        if t["untriaged"]:
            add("warning", f"{t['untriaged']} ticket(s) not yet triaged", "support")
        if m["overdue"]:
            add("warning", f"{m['overdue']} maintenance task(s) overdue", "support")
        if i["awaiting_review"]:
            add("warning", f"{i['awaiting_review']} resolved incident(s) need a written review",
                "support")
    items.sort(key=lambda x: 0 if x["level"] == "critical" else 1)
    return items


def collect(project_root: Path) -> dict[str, Any]:
    """Everything the console shows for one project, JSON-serialisable."""
    project_root = Path(project_root)
    project = load_project(project_root)
    config = load_config(project_root)
    deliverables = load_deliverables(project_root)
    wps = load_work_packages(project_root)
    assessment = controls.assess(project_root)
    support = _support(project_root)
    phase = lifecycle.current_phase(project_root)
    spec = lifecycle.load_profiles()

    wp_rows = []
    for wp in wps:
        status = gates.gate_status(project_root, wp, config)
        wp_rows.append({
            "id": wp.id, "title": wp.title, "deliverable": wp.deliverable_id,
            "phase": wp.phase, "tier": int(wp.tier.value), "executor": wp.executor_persona,
            "risk": wp.risk, "sensitive": list(wp.sensitive), "autonomy": wp.autonomy.value,
            "state": wp.state.value,
            "gates": [{"gate": g["gate"], "label": g["label"], "verdict": g["verdict"],
                       "by": g["by"], "at": g["at"]} for g in status["gates"]],
            "overridden": bool(status["overrides"]),
        })
    wp_rows.sort(key=lambda r: (_STATE_ORDER.get(r["state"], 9), r["id"]))

    by_state = {s.value: 0 for s in WPState}
    for w in wp_rows:
        by_state[w["state"]] += 1

    deliv_rows = []
    for d in sorted(deliverables, key=lambda d: d.sequence):
        mine = [w for w in wp_rows if w["deliverable"] == d.id]
        done = sum(1 for w in mine if w["state"] == "done")
        # deliverables.yml is only updated at acceptance, so show progress from the work.
        shown = d.state
        if d.state == "not_started" and mine:
            started = any(w["state"] != "defined" for w in mine)
            shown = "work complete" if done == len(mine) else (
                "in progress" if started else "not started")
        deliv_rows.append({
            "id": d.id, "title": d.title, "why": d.why, "state": d.state,
            "shown_state": shown.replace("_", " "),
            "wps_total": len(mine), "wps_done": done,
            "pct": int(done * 100 / len(mine)) if mine else (100 if d.state == "done" else 0),
        })

    usage: dict[tuple[str, str], dict[str, Any]] = {}
    for row in load_audit_index(project_root):
        key = (row.get("persona", ""), row.get("model", ""))
        u = usage.setdefault(key, {"persona": key[0], "model": key[1], "entries": 0,
                                   "tokens_in": 0, "tokens_out": 0, "cost_usd": 0.0})
        u["entries"] += 1
        u["tokens_in"] += row.get("tokens_in", 0) or 0
        u["tokens_out"] += row.get("tokens_out", 0) or 0
        u["cost_usd"] = round(u["cost_usd"] + (row.get("cost_usd", 0.0) or 0.0), 6)

    records = ledger.load_records(project_root)
    activity = [{"seq": r["seq"], "at": r["at"], "actor": r["actor"], "kind": r["kind"],
                 "wp_id": r.get("wp_id"), "what": _describe(r)} for r in records[-30:][::-1]]

    try:
        prof = lifecycle.profile(config.profile)
    except KeyError:
        prof = {"title": config.profile, "for": "", "personas": []}
    personas = prof["personas"]
    executed: dict[str, int] = {}
    for w in wp_rows:
        executed[w["executor"]] = executed.get(w["executor"], 0) + 1
    if personas == "all":
        names: set[str] = set(executed)
        for p in spec["profiles"].values():
            if isinstance(p["personas"], list):
                names.update(p["personas"])
        personas = sorted(names)
    else:
        personas = list(personas) + sorted(set(executed) - set(personas))
    team: dict[str, list[dict[str, Any]]] = {}
    for name in personas:
        team.setdefault(_area(name), []).append(
            {"persona": name, "wps": executed.get(name, 0),
             "in_profile": prof["personas"] == "all" or name in prof["personas"]})
    area_order = ["Lead", "Business", "Build", "Assure", "Operate"]

    phase_spec = spec["phases"][phase]
    return {
        "generated": _now(),
        "root": str(project_root),
        "project": {"name": project.name, "mission": project.mission,
                    "stack": list(project.stack), "constraints": list(project.constraints)},
        "profile": {"id": config.profile, "title": prof.get("title", config.profile),
                    "for": prof.get("for", "")},
        "phase": {
            "current": phase, "title": phase_spec["title"], "purpose": phase_spec["purpose"],
            "lead": phase_spec["lead"], "exit": phase_spec["exit"],
            "track": [{"id": p, "title": spec["phases"][p]["title"],
                       "status": ("current" if p == phase else
                                  "done" if lifecycle.PHASES.index(p)
                                  < lifecycle.PHASES.index(phase) else "ahead")}
                      for p in lifecycle.PHASES],
            "history": lifecycle.phase_history(project_root),
        },
        "ledger": {"ok": assessment["ledger"]["ok"], "records": assessment["ledger"]["records"],
                   "files_checked": assessment["ledger"]["files_checked"],
                   "head": assessment["ledger"]["head"],
                   "problems": assessment["ledger"]["problems"]},
        "enforced": assessment["enforced"],
        "attention": _attention(wp_rows, assessment, support),
        "tiles": {
            "wps_total": len(wp_rows), "wps_by_state": by_state,
            "deliverables_done": sum(1 for d in deliverables if d.state == "done"),
            "deliverables_total": len(deliverables),
            "tickets_open": support["tickets"]["open"] if support.get("enabled") else None,
            "incidents_open": support["incidents"]["open"] if support.get("enabled") else None,
        },
        "deliverables": deliv_rows,
        "work_packages": wp_rows,
        "governance": {
            "controls": [{"id": c["id"], "title": c["title"], "status": c["status"],
                          "detail": c["detail"], "how": c["how"]}
                         for c in assessment["controls"]],
            "counts": assessment["counts"],
            "frameworks": assessment["frameworks"],
            "overrides": assessment["overrides"],
            "activity": activity,
            "usage": sorted(usage.values(), key=lambda u: (-u["cost_usd"], -u["entries"])),
            "disclaimer": DISCLAIMER,
        },
        "support": support,
        "team": [{"area": a, "personas": team[a]} for a in area_order if a in team],
    }


def _env() -> Environment:
    env = Environment(autoescape=select_autoescape(default=True, default_for_string=True),
                      trim_blocks=True, lstrip_blocks=True)
    env.filters["when"] = lambda v: (str(v)[:16].replace("T", " ") if v else "")
    env.filters["hours"] = _hours
    return env


def _hours(value: Any) -> str:
    if value is None:
        return ""
    value = float(value)
    return f"{value / 24:.1f} d" if value >= 48 else f"{value:.1f} h"


def _render(projects: list[dict[str, Any]], *, title: str, errors: list[dict[str, str]]) -> str:
    src = files("build_platform.templates").joinpath("console.html.j2").read_text(encoding="utf-8")
    return _env().from_string(src).render(projects=projects, title=title, errors=errors,
                                          generated=_now())


def render_console(project_root: Path, out: Path | None = None) -> Path:
    """Write the console for one project and return its path."""
    project_root = Path(project_root)
    data = collect(project_root)
    out = out or (state_dir(project_root) / "dashboards" / "console.html")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(_render([data], title=data["project"]["name"], errors=[]), encoding="utf-8")
    return out


def collect_portfolio(home: Path | None = None) -> dict[str, Any]:
    """`collect` for every registered project; unreadable ones become error rows."""
    from build_platform.portfolio import is_brains_project, load_portfolio  # noqa: PLC0415
    projects, errors = [], []
    for raw in load_portfolio(home).projects:
        path = Path(raw)
        if not is_brains_project(path):
            errors.append({"path": raw, "error": "not a build project"})
            continue
        try:
            projects.append(collect(path))
        except Exception as exc:  # noqa: BLE001 - one bad project must not hide the rest
            errors.append({"path": raw, "error": f"load failed: {exc}"})
    return {"generated": _now(), "projects": projects, "errors": errors}


def render_portfolio_console(home: Path | None = None, out: Path | None = None) -> Path:
    """Write one page covering every registered project, with a switcher."""
    data = collect_portfolio(home)
    out = out or ((home or Path.home()) / ".brains-build-console.html")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(_render(data["projects"], title="Portfolio", errors=data["errors"]),
                   encoding="utf-8")
    return out
