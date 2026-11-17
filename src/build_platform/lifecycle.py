"""Lifecycle phases, team profiles, and the stage gates between phases.

A project moves Discover -> Define -> Design -> Build -> Launch -> Operate.
Each phase has an exit checklist. `advance` records which items were met and
who approved the move, so "why did this go live" has an answer on file.

Profiles size the team and the gates to the job: a small-business concept does
not need the roster a regulated SaaS product does.
"""
from __future__ import annotations

from importlib.resources import files
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML

from build_platform import ledger

PHASES = ["discover", "define", "design", "build", "launch", "operate"]


def load_profiles() -> dict[str, Any]:
    text = files("build_platform.data").joinpath("profiles.yml").read_text(encoding="utf-8")
    return YAML(typ="safe").load(text)


def profile(name: str) -> dict[str, Any]:
    spec = load_profiles()
    if name not in spec["profiles"]:
        raise KeyError(f"Unknown profile '{name}'. Choose from: {', '.join(spec['profiles'])}.")
    return spec["profiles"][name]


def phase_checklist(phase: str) -> list[dict[str, str]]:
    return load_profiles()["phases"][phase]["exit"]


def current_phase(project_root: Path) -> str:
    """Latest phase recorded in the ledger.

    A new project starts in the first phase. A project created before the
    ledger existed (no `project.initialized` record) was a build-only project,
    so it is treated as being in Build until someone sets it otherwise.
    """
    phase = "build"
    for rec in ledger.iter_records(project_root):
        if rec["kind"] == "project.initialized":
            phase = PHASES[0]
        elif rec["kind"] in ("phase.advanced", "phase.set"):
            phase = rec["data"]["to"]
    return phase


def phase_history(project_root: Path) -> list[dict[str, Any]]:
    return [
        {"seq": r["seq"], "at": r["at"], "by": r["actor"], "from": r["data"].get("from"),
         "to": r["data"]["to"], "met": r["data"].get("met", []),
         "waived": r["data"].get("waived", []), "notes": r["data"].get("notes", "")}
        for r in ledger.iter_records(project_root)
        if r["kind"] in ("phase.advanced", "phase.set")
    ]


class PhaseError(ValueError):
    pass


def advance(project_root: Path, *, by: str, met: list[str], waived: dict[str, str] | None = None,
            notes: str = "") -> dict[str, Any]:
    """Move to the next phase. Every exit item must be met or waived with a reason."""
    if not by.startswith("user:"):
        raise PhaseError("A phase change needs a named person: use --by user:<name>.")
    here = current_phase(project_root)
    idx = PHASES.index(here)
    if idx == len(PHASES) - 1:
        raise PhaseError(f"'{here}' is the last phase.")
    waived = waived or {}
    items = {i["id"] for i in phase_checklist(here)}
    unknown = (set(met) | set(waived)) - items
    if unknown:
        raise PhaseError(f"Not on the {here} exit checklist: {sorted(unknown)}.")
    missing = sorted(items - set(met) - set(waived))
    if missing:
        raise PhaseError(f"Exit items not met or waived: {missing}.")
    empty = sorted(k for k, v in waived.items() if not v.strip())
    if empty:
        raise PhaseError(f"Waived items need a reason: {empty}.")
    return ledger.append(project_root, "phase.advanced", actor=by, data={
        "from": here, "to": PHASES[idx + 1], "met": sorted(met),
        "waived": [{"id": k, "reason": v} for k, v in sorted(waived.items())], "notes": notes,
    })


def set_phase(project_root: Path, phase: str, *, by: str, reason: str) -> dict[str, Any]:
    """Place a project directly in a phase (adopting an existing product)."""
    if phase not in PHASES:
        raise PhaseError(f"Unknown phase '{phase}'. Phases: {', '.join(PHASES)}.")
    if not by.startswith("user:"):
        raise PhaseError("Setting the phase needs a named person: use --by user:<name>.")
    if not reason.strip():
        raise PhaseError("Setting the phase directly needs a reason.")
    return ledger.append(project_root, "phase.set", actor=by, data={
        "from": current_phase(project_root), "to": phase, "notes": reason,
    })
