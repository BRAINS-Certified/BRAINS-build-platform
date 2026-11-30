"""`/build-init` entry point — scaffolds a project."""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import click

from build_platform import ledger, lifecycle
from build_platform.termout import echo
from build_platform.schemas import (
    Config,
    Deliverable,
    GovernanceConfig,
    Project,
    ProjectConfig,
    Tier1Config,
    Workstream,
)
from build_platform.state import (
    init_state_tree,
    save_config,
    save_deliverables,
    save_project,
    save_workstreams,
)

WORKSTREAM_OWNERS = {
    "product": "build-product-owner", "growth": "build-growth-sme", "data": "build-data-sme",
    "ai": "build-ai-sme", "reliability": "build-sre-sme", "privacy": "build-privacy-legal-sme",
    "governance": "build-governance-lead", "docs": "build-docs-sme",
    "support": "build-support-lead",
}

DEFAULT_WORKSTREAMS = [
    Workstream(id="backend", owner_persona="build-backend-sme",
               review_persona="build-dev-orchestrator",
               description="Server-side code, data layer, APIs"),
    Workstream(id="frontend", owner_persona="build-frontend-sme",
               review_persona="build-dev-orchestrator",
               description="UI, components, styling"),
    Workstream(id="qa", owner_persona="build-qa-sme",
               review_persona="build-pmo-lead",
               description="Tests, regression matrices, acceptance verification"),
    Workstream(id="debug", owner_persona="build-debug-sme",
               review_persona="build-dev-orchestrator",
               description="Fault isolation: reproduce, bisect, prove the root cause, fix minimally"),
    Workstream(id="security", owner_persona="build-security-sme",
               review_persona="build-dev-orchestrator",
               description="Threat modeling, dependency audit, OWASP review"),
    Workstream(id="devops", owner_persona="build-devops-sme",
               review_persona="build-dev-orchestrator",
               description="CI/CD, build, deploy, environment management"),
]


def _emit(payload: dict, *, as_json: bool, exit_code: int = 0) -> None:
    if as_json:
        echo(json.dumps(payload))
    else:
        if "error" in payload:
            echo(f"Error: {payload['error']}", err=True)
        else:
            echo(payload.get("message", ""))
    sys.exit(exit_code)


@click.command("init")
@click.option("--root", type=click.Path(file_okay=False), default=".",
              help="Project root directory.")
@click.option("--name", required=True, help="Project name.")
@click.option("--mission", required=True, help="One-sentence mission.")
@click.option("--stack", "stack", multiple=True, required=True,
              help="Stack element (repeatable).")
@click.option("--constraint", "constraints", multiple=True, default=(),
              help="Constraint (repeatable).")
@click.option("--deliverable", "deliverables", multiple=True, required=True,
              help="Deliverable as 'id:title:why:acceptance' (repeatable). "
                   "Use ';' to separate multiple acceptance criteria.")
@click.option("--profile", type=click.Choice(["starter", "standard", "saas", "regulated"]),
              default="standard", show_default=True,
              help="Team size and gate strictness for this project.")
@click.option("--tier1-engine", type=click.Choice(["subagent", "local"]), default="subagent",
              show_default=True,
              help="Who does mechanical work: a small Claude subagent, or a local model.")
@click.option("--test-command", default="pytest", show_default=True)
@click.option("--phase", "start_phase", type=click.Choice(lifecycle.PHASES), default="discover",
              show_default=True, help="Lifecycle phase the project starts in.")
@click.option("--json", "as_json", is_flag=True, help="Emit JSON output.")
def init_cmd(root, name, mission, stack, constraints, deliverables, profile, tier1_engine,
             test_command, start_phase, as_json):
    """Initialize a new build project."""
    root_path = Path(root).resolve()
    if (root_path / ".brains-build").exists():
        _emit({"error": f".brains-build/ already exists at {root_path}. Use /build-status."},
              as_json=as_json, exit_code=1)

    parsed_deliverables = []
    for i, raw in enumerate(deliverables, start=1):
        parts = raw.split(":", 3)
        if len(parts) != 4:
            _emit({"error": f"Invalid deliverable format: {raw!r}"}, as_json=as_json, exit_code=2)
        d_id, title, why, accept = parts
        acceptance = [a.strip() for a in accept.split(";") if a.strip()]
        parsed_deliverables.append(Deliverable(
            id=d_id, title=title, why=why, acceptance=acceptance,
            sequence=i, state="not_started",
        ))

    init_state_tree(root_path)
    project = Project(
        name=name, mission=mission, stack=list(stack), constraints=list(constraints),
        ground_truth="local",
        created=datetime.now(timezone.utc).isoformat(timespec="seconds"),
    )
    save_project(root_path, project)
    save_deliverables(root_path, parsed_deliverables)
    prof = lifecycle.profile(profile)
    known = {w.id: w for w in DEFAULT_WORKSTREAMS}
    save_workstreams(root_path, [
        known.get(ws) or Workstream(
            id=ws, owner_persona=WORKSTREAM_OWNERS.get(ws, "build-dev-orchestrator"),
            review_persona="build-dev-orchestrator", description=ws.capitalize())
        for ws in (prof.get("workstreams") or list(known))
    ])
    save_config(root_path, Config(
        project=ProjectConfig(test_command=test_command),
        profile=profile,
        tier1=Tier1Config(engine=tier1_engine),
        governance=GovernanceConfig(human_approval_risks=list(prof["human_approval_risks"])),
    ))
    ledger.append(root_path, "project.initialized", data={
        "name": name, "profile": profile, "tier1_engine": tier1_engine,
        "deliverables": [d.id for d in parsed_deliverables],
    })
    if start_phase != lifecycle.PHASES[0]:
        ledger.append(root_path, "phase.set", data={
            "from": lifecycle.PHASES[0], "to": start_phase, "notes": "set at project init"})

    decisions = root_path / ".brains-build" / "decisions.md"
    decisions.write_text(
        f"# Decisions\n\n"
        f"## {datetime.now(timezone.utc).date().isoformat()} — Project initialized\n"
        f"**Owner:** user\n"
        f"**Decision:** Initialized BRAINS Build Platform for project '{name}'.\n"
        f"**Why:** {mission}\n",
        encoding="utf-8",
    )

    next_steps = (
        f"Initialized at {root_path}\n"
        f"Next:\n"
        f"  Profile: {profile} ({prof['for']})\n"
        f"  Phase: {start_phase} · gates enforced · mechanical work: {tier1_engine}\n"
        f"  1. Run /build-phase to see what this phase needs.\n"
        f"  2. Run /build-package to break a deliverable into work packages."
        + ("\n  3. Local engine: start your Ollama-compatible server and pull the models "
           "named in .brains-build/config.yml." if tier1_engine == "local" else "")
    )
    _emit({"ok": True, "message": next_steps, "root": str(root_path), "profile": profile,
           "phase": start_phase, "personas": prof["personas"]}, as_json=as_json)


if __name__ == "__main__":
    init_cmd()
