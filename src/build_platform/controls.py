"""Platform controls: what each one maps to, and whether this project meets it.

`load_controls` reads the framework mapping (data/controls.yml). `assess`
measures each control against the project's own records and returns a status
an auditor can check against the evidence pack.
"""
from __future__ import annotations

from importlib.resources import files
from pathlib import Path
from typing import Any, Callable

from ruamel.yaml import YAML

from build_platform import gates, ledger
from build_platform.schemas import Config, WorkPackage, WPState
from build_platform.state import load_config, load_work_packages

Status = dict[str, Any]  # {"status": met|partial|not-met|n/a, "detail": str, "figures": {...}}


def load_controls() -> dict[str, Any]:
    text = files("build_platform.data").joinpath("controls.yml").read_text(encoding="utf-8")
    return YAML(typ="safe").load(text)


class _Ctx:
    """Everything the measures need, loaded once."""

    def __init__(self, root: Path):
        self.root = root
        self.config: Config = load_config(root)
        self.wps: list[WorkPackage] = load_work_packages(root)
        self.done = [w for w in self.wps if w.state == WPState.DONE]
        self.records = ledger.load_records(root)
        self.verify = ledger.verify(root)
        self.by_wp: dict[str, list[dict[str, Any]]] = {}
        for rec in self.records:
            if rec.get("wp_id"):
                self.by_wp.setdefault(rec["wp_id"], []).append(rec)
        try:
            from build_platform.support import support_summary  # noqa: PLC0415
            self.support = support_summary(root)
        except Exception:  # noqa: BLE001 - support module optional / not initialised
            self.support = {"enabled": False}

    def passed(self, wp_id: str, gate: str) -> bool:
        """True if the WP's latest verdict for `gate` is a pass."""
        latest = None
        for rec in self.by_wp.get(wp_id, []):
            if rec["kind"] == "gate.verdict" and rec["data"].get("gate") == gate:
                latest = rec
        return bool(latest and latest["data"]["verdict"] in gates.PASSING)

    def overridden(self, wp_id: str) -> bool:
        return any(r["kind"] == "override" for r in self.by_wp.get(wp_id, []))

    def in_ledger(self, wp_id: str) -> bool:
        """WPs closed before the ledger existed have no records to judge."""
        return wp_id in self.by_wp


def _ratio(label: str, hits: int, total: int, *, none_text: str) -> Status:
    if total == 0:
        return {"status": "n/a", "detail": none_text, "figures": {"covered": 0, "of": 0}}
    status = "met" if hits == total else ("partial" if hits else "not-met")
    return {"status": status, "detail": f"{hits} of {total} {label}",
            "figures": {"covered": hits, "of": total}}


def _gate_coverage(ctx: _Ctx, gate: str, label: str) -> Status:
    scope = [w for w in ctx.done if ctx.in_ledger(w.id)
             and gate in gates.required_gates(w, ctx.config)]
    hits = sum(1 for w in scope if ctx.passed(w.id, gate))
    return _ratio(f"completed work packages have a passing {label}", hits, len(scope),
                  none_text=f"No completed work packages needed {label} yet")


def m_ledger_intact(ctx: _Ctx) -> Status:
    v = ctx.verify
    if v["records"] == 0:
        return {"status": "not-met", "detail": "Ledger is empty", "figures": v}
    if v["ok"]:
        return {"status": "met", "figures": {"records": v["records"]},
                "detail": f"{v['records']} records, chain intact, "
                          f"{v['files_checked']} recorded files unchanged"}
    return {"status": "not-met", "figures": {"problems": len(v["problems"])},
            "detail": f"{len(v['problems'])} integrity problem(s), first: "
                      f"{v['problems'][0]['detail']}"}


def m_traceability(ctx: _Ctx) -> Status:
    hits = sum(1 for w in ctx.wps if w.deliverable_id and w.acceptance)
    return _ratio("work packages name a deliverable and acceptance criteria", hits, len(ctx.wps),
                  none_text="No work packages yet")


def m_review_coverage(ctx: _Ctx) -> Status:
    scope = [w for w in ctx.done if ctx.in_ledger(w.id)]
    hits = sum(1 for w in scope
               if ctx.passed(w.id, "code-review") or ctx.passed(w.id, "orchestrator-review"))
    return _ratio("completed work packages have a passing independent review", hits, len(scope),
                  none_text="No work packages completed under the ledger yet")


def m_qa_coverage(ctx: _Ctx) -> Status:
    return _gate_coverage(ctx, "qa", "acceptance-test verdict")


def m_security_coverage(ctx: _Ctx) -> Status:
    return _gate_coverage(ctx, "security", "security review")


def m_privacy_coverage(ctx: _Ctx) -> Status:
    return _gate_coverage(ctx, "privacy", "privacy review")


def m_human_approval_coverage(ctx: _Ctx) -> Status:
    return _gate_coverage(ctx, "human-approval", "named human approval")


def m_overrides_attributed(ctx: _Ctx) -> Status:
    overrides = [r for r in ctx.records if r["kind"] == "override"]
    bad = [r for r in overrides if not r["data"].get("reason")]
    if bad:
        return {"status": "not-met", "figures": {"overrides": len(overrides)},
                "detail": f"{len(bad)} override(s) have no reason"}
    return {"status": "met", "figures": {"overrides": len(overrides)},
            "detail": f"{len(overrides)} override(s), each with a named actor and a reason"}


def m_decisions_logged(ctx: _Ctx) -> Status:
    n = sum(1 for r in ctx.records if r["kind"] == "decision")
    if n:
        return {"status": "met", "detail": f"{n} decision(s) recorded", "figures": {"decisions": n}}
    return {"status": "partial", "figures": {"decisions": 0},
            "detail": "No decisions recorded in the ledger yet"}


def m_ai_attribution(ctx: _Ctx) -> Status:
    audits = [r for r in ctx.records if r["kind"] == "audit"]
    named = [r for r in audits if r["data"].get("model") not in (None, "", "unknown")]
    return _ratio("audit entries name the model that did the work", len(named), len(audits),
                  none_text="No dispatches recorded yet")


def m_phase_gates(ctx: _Ctx) -> Status:
    moves = [r for r in ctx.records if r["kind"] == "phase.advanced"]
    if not moves:
        return {"status": "n/a", "detail": "No phase changes yet", "figures": {"moves": 0}}
    approved = [r for r in moves if str(r["actor"]).startswith("user:")]
    return _ratio("phase changes were approved by a named person", len(approved), len(moves),
                  none_text="")


def m_support_sla(ctx: _Ctx) -> Status:
    s = ctx.support
    if not s.get("enabled"):
        return {"status": "n/a", "detail": "Support is not switched on for this project",
                "figures": {}}
    t = s["tickets"]
    breaches = t["respond_breached"] + t["resolve_breached"]
    figures = {"open": t["open"], "untriaged": t["untriaged"], "breaches": breaches}
    if breaches or t["untriaged"]:
        return {"status": "partial", "figures": figures,
                "detail": f"{breaches} open target breach(es), {t['untriaged']} untriaged"}
    return {"status": "met", "figures": figures,
            "detail": f"{t['open']} open ticket(s), none past target"}


def m_incident_reviews(ctx: _Ctx) -> Status:
    s = ctx.support
    if not s.get("enabled"):
        return {"status": "n/a", "detail": "Support is not switched on for this project",
                "figures": {}}
    waiting = s["incidents"]["awaiting_review"]
    figures = {"open": s["incidents"]["open"], "awaiting_review": waiting}
    if waiting:
        return {"status": "partial", "figures": figures,
                "detail": f"{waiting} resolved incident(s) still need a written review"}
    return {"status": "met", "figures": figures, "detail": "Every resolved incident has a review"}


def m_maintenance_current(ctx: _Ctx) -> Status:
    s = ctx.support
    if not s.get("enabled"):
        return {"status": "n/a", "detail": "Support is not switched on for this project",
                "figures": {}}
    m = s["maintenance"]
    figures = {"tasks": m["total"], "overdue": m["overdue"]}
    if m["overdue"]:
        return {"status": "partial", "figures": figures,
                "detail": f"{m['overdue']} of {m['total']} maintenance task(s) overdue"}
    return {"status": "met", "figures": figures,
            "detail": f"All {m['total']} maintenance task(s) in date"}


MEASURES: dict[str, Callable[[_Ctx], Status]] = {
    "ledger_intact": m_ledger_intact,
    "traceability": m_traceability,
    "review_coverage": m_review_coverage,
    "qa_coverage": m_qa_coverage,
    "security_coverage": m_security_coverage,
    "privacy_coverage": m_privacy_coverage,
    "human_approval_coverage": m_human_approval_coverage,
    "overrides_attributed": m_overrides_attributed,
    "decisions_logged": m_decisions_logged,
    "ai_attribution": m_ai_attribution,
    "phase_gates": m_phase_gates,
    "support_sla": m_support_sla,
    "incident_reviews": m_incident_reviews,
    "maintenance_current": m_maintenance_current,
}


def assess(project_root: Path) -> dict[str, Any]:
    """Measure every control. Returns rows plus per-framework clause coverage."""
    spec = load_controls()
    ctx = _Ctx(project_root)
    wanted = set(ctx.config.governance.frameworks)
    rows = []
    for control in spec["controls"]:
        measure = MEASURES[control["measure"]]
        result = measure(ctx)
        rows.append({
            "id": control["id"], "title": control["title"], "how": control["how"],
            "evidence": control["evidence"],
            "maps": {fw: refs for fw, refs in control["maps"].items() if fw in wanted},
            **result,
        })
    frameworks = {}
    for fw, name in spec["frameworks"].items():
        if fw not in wanted:
            continue
        clauses: dict[str, list[str]] = {}
        for row in rows:
            for ref in row["maps"].get(fw, []):
                clauses.setdefault(ref, []).append(row["id"])
        frameworks[fw] = {"name": name, "clauses": clauses}
    counts: dict[str, int] = {}
    for row in rows:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    return {
        "enforced": ctx.config.governance.enforce_gates,
        "ledger": ctx.verify,
        "controls": rows,
        "frameworks": frameworks,
        "counts": counts,
        "overrides": [
            {"seq": r["seq"], "at": r["at"], "by": r["actor"], "wp_id": r.get("wp_id"),
             "reason": r["data"].get("reason"), "skipped": r["data"].get("skipped_gates", [])}
            for r in ctx.records if r["kind"] == "override"
        ],
    }


def traceability(project_root: Path) -> list[dict[str, Any]]:
    """One row per work package: requirement, change, reviews, approval."""
    ctx = _Ctx(project_root)
    rows = []
    for wp in ctx.wps:
        status = gates.gate_status(project_root, wp, ctx.config)
        audits = [r for r in ctx.by_wp.get(wp.id, []) if r["kind"] == "audit"]
        rows.append({
            "wp_id": wp.id, "title": wp.title, "deliverable": wp.deliverable_id,
            "phase": wp.phase, "tier": int(wp.tier.value), "risk": wp.risk,
            "sensitive": wp.sensitive, "autonomy": wp.autonomy.value,
            "executor": wp.executor_persona, "state": wp.state.value,
            "acceptance": wp.acceptance, "files": wp.spec_files,
            "models": sorted({a["data"].get("model", "") for a in audits} - {""}),
            "gates": [{"gate": g["gate"], "verdict": g["verdict"], "by": g["by"], "at": g["at"]}
                      for g in status["gates"]],
            "overrides": status["overrides"],
            "pre_ledger": not ctx.in_ledger(wp.id),
        })
    return rows
