"""Quality gates: what a work package must pass before it can be `done`.

Policy is derived, not hand-picked: tier, risk, and sensitivity tags decide
which gates apply. Verdicts live in the ledger, so the question "who approved
this and when" always has a tamper-evident answer.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from build_platform import ledger
from build_platform.schemas import Config, WorkPackage, WPTier

# gate id -> (label, persona that normally gives the verdict)
GATES: dict[str, tuple[str, str]] = {
    "orchestrator-review": ("Dev Orchestrator diff review", "build-dev-orchestrator"),
    "code-review": ("Code review", "build-code-review-sme"),
    "qa": ("Acceptance tests", "build-qa-sme"),
    "security": ("Security review", "build-security-sme"),
    "privacy": ("Privacy review", "build-privacy-legal-sme"),
    "accessibility": ("Accessibility review", "build-ux-accessibility-sme"),
    "ai-safety": ("AI behaviour and evaluation review", "build-ai-sme"),  # fallback: security
    "architecture": ("Architecture review", "build-solution-architect"),
    "human-approval": ("Named human approval", "user:<name>"),
}

# sensitivity tag -> gates it switches on
SENSITIVE_GATES: dict[str, list[str]] = {
    "auth": ["security"],
    "data": ["security"],
    "secrets": ["security"],
    "deps": ["security"],
    "infra": ["security"],
    "payments": ["security", "privacy"],
    "pii": ["security", "privacy"],
    "ai": ["ai-safety"],
    "ui": ["accessibility"],
    "architecture": ["architecture"],
    # Outward-facing: public repos, anything sent or published outside the team.
    "public": ["human-approval"],
}

PASSING = {"pass", "advisory"}
VERDICTS = ("pass", "advisory", "fail")


class GateError(ValueError):
    """A verdict was refused (unknown gate, separation of duties, bad actor)."""


def required_gates(wp: WorkPackage, config: Config) -> list[str]:
    """Gates this WP needs, in the order they are normally run."""
    wanted: list[str] = []

    def add(gate: str) -> None:
        if gate not in wanted:
            wanted.append(gate)

    add("orchestrator-review" if wp.tier == WPTier.ONE else "code-review")
    add("qa")
    for tag in wp.sensitive:
        for gate in SENSITIVE_GATES.get(tag, []):
            add(gate)
    for gate in wp.gates:
        add(gate)
    if wp.risk in config.governance.human_approval_risks:
        add("human-approval")
    return wanted


def _cycle_start(records: list[dict[str, Any]]) -> int:
    """Seq of the latest move into `dispatched`; verdicts before it are stale.

    Rework re-dispatches the WP, and an old approval must not cover new code.
    """
    start = 0
    for rec in records:
        if rec["kind"] == "wp.state" and rec["data"].get("to") == "dispatched":
            start = rec["seq"]
    return start


def _history_floor(project_root: Path, wp_id: str) -> tuple[str | None, list[dict[str, Any]]]:
    """Time of the latest state change the ledger has no record of, and all such gaps.

    A state change whose ledger record failed (a stuck ledger lock) may be a new
    dispatch, which `_cycle_start` cannot see. Verdicts given before it are then
    treated as stale too. This can only make gates stricter, never looser.
    Edits do not start a cycle, so they are reported but do not move the floor.
    """
    gaps = [g for g in ledger.unrecorded_history(project_root) if g["wp_id"] == wp_id]
    states = [g["at"] for g in gaps if g["kind"] == "state" and g["at"]]
    return (max(states) if states else None), gaps


def rework_rounds(records: list[dict[str, Any]]) -> int:
    """How many times the WP has been sent back and dispatched again."""
    dispatches = sum(1 for r in records
                     if r["kind"] == "wp.state" and r["data"].get("to") == "dispatched")
    return max(0, dispatches - 1)


REWORK_WARN_AT = 3


def prior_findings(project_root: Path, wp_id: str) -> list[dict[str, Any]]:
    """Findings from every earlier failed or advisory verdict, oldest first.

    Goes into the next brief so the executor and the reviewers do not have to
    rediscover what earlier rounds already found.
    """
    out: list[dict[str, Any]] = []
    rnd = 0
    for rec in ledger.records_for_wp(project_root, wp_id):
        if rec["kind"] == "wp.state" and rec["data"].get("to") == "dispatched":
            rnd += 1
        elif rec["kind"] == "gate.verdict" and rec["data"].get("findings") \
                and rec["data"].get("verdict") in ("fail", "advisory"):
            out.append({"round": rnd, "gate": rec["data"]["gate"],
                        "verdict": rec["data"]["verdict"], "by": rec["actor"],
                        "findings": rec["data"]["findings"]})
    return out


def pre_approval(project_root: Path, wp_id: str) -> dict[str, Any] | None:
    """Latest recorded go-ahead to start the WP, if any."""
    found = None
    for rec in ledger.records_for_wp(project_root, wp_id):
        if rec["kind"] == "approval.start":
            found = rec
    return found


def record_pre_approval(project_root: Path, wp_id: str, *, by: str, notes: str = "") -> dict[str, Any]:
    if not by.startswith("user:"):
        raise GateError("Approval to start must come from a person: use --by user:<name>.")
    return ledger.append(project_root, "approval.start", actor=by, wp_id=wp_id,
                         data={"notes": notes})


def gate_status(project_root: Path, wp: WorkPackage, config: Config) -> dict[str, Any]:
    """Current verdict per required gate, plus what is still outstanding."""
    records = ledger.records_for_wp(project_root, wp.id)
    start = _cycle_start(records)
    floor, gaps = _history_floor(project_root, wp.id)
    latest: dict[str, dict[str, Any]] = {}
    overrides: list[dict[str, Any]] = []
    for rec in records:
        if rec["seq"] <= start or (floor and rec["at"] <= floor):
            continue
        if rec["kind"] == "gate.verdict":
            latest[rec["data"]["gate"]] = rec
        elif rec["kind"] == "override":
            overrides.append(rec)

    required = required_gates(wp, config)
    rows = []
    for gate in required:
        rec = latest.get(gate)
        rows.append({
            "gate": gate,
            "label": GATES.get(gate, (gate, ""))[0],
            "verdict": rec["data"]["verdict"] if rec else None,
            "by": rec["actor"] if rec else None,
            "at": rec["at"] if rec else None,
            "seq": rec["seq"] if rec else None,
            "findings": rec["data"].get("findings", []) if rec else [],
        })
    missing = [r["gate"] for r in rows if r["verdict"] is None]
    failed = [r["gate"] for r in rows if r["verdict"] == "fail"]
    return {
        "wp_id": wp.id,
        "required": required,
        "gates": rows,
        "missing": missing,
        "failed": failed,
        "satisfied": not missing and not failed,
        "rework_rounds": rework_rounds(records),
        "ledger_gaps": gaps,
        "overrides": [{"seq": o["seq"], "by": o["actor"], "at": o["at"],
                       "reason": o["data"].get("reason")} for o in overrides],
    }


def record_verdict(
    project_root: Path,
    wp: WorkPackage,
    config: Config,
    *,
    gate: str,
    verdict: str,
    by: str,
    findings: list[str] | None = None,
    evidence: list[str] | None = None,
    notes: str = "",
) -> dict[str, Any]:
    """Write a gate verdict to the ledger after checking it is admissible."""
    if gate not in GATES:
        raise GateError(f"Unknown gate '{gate}'. Known gates: {', '.join(GATES)}.")
    if verdict not in VERDICTS:
        raise GateError(f"Verdict must be one of {', '.join(VERDICTS)}.")
    if gate == "human-approval" and not by.startswith("user:"):
        raise GateError("human-approval must be given by a person: use --by user:<name>.")
    if config.governance.separation_of_duties and by == wp.executor_persona:
        raise GateError(
            f"Separation of duties: {by} did the work on {wp.id} and cannot also "
            f"give the {gate} verdict."
        )
    return ledger.append(project_root, "gate.verdict", actor=by, wp_id=wp.id, data={
        "gate": gate, "verdict": verdict, "findings": findings or [],
        "evidence": evidence or [], "notes": notes,
    })


def record_override(project_root: Path, wp_id: str, *, by: str, reason: str,
                    skipped: list[str]) -> dict[str, Any]:
    """Log that gates were bypassed. Overrides are allowed but never silent."""
    return ledger.append(project_root, "override", actor=by, wp_id=wp_id, data={
        "reason": reason, "skipped_gates": skipped,
    })
