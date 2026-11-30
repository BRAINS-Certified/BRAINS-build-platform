"""`/build-status` entry point — read-only status query."""
import json
import sys
from collections import Counter
from pathlib import Path

import click

from build_platform.termout import echo
from build_platform.paths import find_brains_build_root
from build_platform.state import load_project, load_work_packages


@click.command("status")
@click.option("--root", type=click.Path(file_okay=False), default=None)
@click.option("--wp", default=None, help="Show status for a specific WP id.")
@click.option("--next", "show_next", is_flag=True,
              help="List work packages ready to dispatch (defined, dependencies done).")
@click.option("--json", "as_json", is_flag=True)
def status_cmd(root, wp, show_next, as_json):
    root_path = Path(root).resolve() if root else find_brains_build_root()
    project = load_project(root_path)
    wps = load_work_packages(root_path)
    if show_next:
        done = {w.id for w in wps if w.state.value == "done"}
        ready = [w for w in wps if w.state.value == "defined"
                 and all(d in done for d in w.depends_on)]
        review = [w for w in wps if w.state.value == "in_review"]
        payload = {
            "ready": [{"id": w.id, "title": w.title, "tier": int(w.tier.value),
                       "executor": w.executor_persona, "autonomy": w.autonomy.value,
                       "risk": w.risk} for w in ready],
            "in_review": [{"id": w.id, "title": w.title} for w in review],
        }
        if as_json:
            click.echo(json.dumps(payload))
        else:
            click.echo("Ready to dispatch:" if ready else "Nothing ready to dispatch.")
            for w in ready:
                click.echo(f"  {w.id} (tier {w.tier.value}, {w.executor_persona}) {w.title}")
            for w in review:
                click.echo(f"  in review: {w.id} {w.title}")
        return
    if wp:
        match = next((w for w in wps if w.id == wp), None)
        if not match:
            echo(json.dumps({"error": f"WP {wp} not found"}) if as_json else f"WP {wp} not found", err=True)
            sys.exit(1)
        payload = match.model_dump(mode="json")
        if match.needs_debug_escalation():
            payload["escalation"] = match.debug_escalation_notice()
        echo(json.dumps(payload) if as_json else _human(match))
        return
    counts = Counter(w.state for w in wps)
    payload = {
        "project": project.name,
        "total_wps": len(wps),
        "by_state": {k.value: v for k, v in counts.items()},
    }
    # Phase, profile and deliverables: the picture even before any work is packaged.
    try:
        from build_platform import lifecycle  # noqa: PLC0415
        from build_platform.state import load_config, load_deliverables  # noqa: PLC0415
        config = load_config(root_path)
        rows = []
        for d in load_deliverables(root_path):
            mine = [w for w in wps if w.deliverable_id == d.id]
            rows.append({"id": d.id, "title": d.title, "state": d.state,
                         "work_packages": len(mine),
                         "done": sum(1 for w in mine if w.state.value == "done")})
        payload.update({
            "phase": lifecycle.current_phase(root_path), "profile": config.profile,
            "gates_enforced": config.governance.enforce_gates, "deliverables": rows,
        })
    except Exception:  # noqa: BLE001 - status must still answer on a damaged project
        pass
    if as_json:
        echo(json.dumps(payload))
    else:
        echo(f"Project: {project.name}")
        if "phase" in payload:
            echo(f"Phase: {payload['phase']} · profile: {payload['profile']} · gates "
                       f"{'enforced' if payload['gates_enforced'] else 'advisory'}")
            echo("Deliverables:")
            for d in payload["deliverables"]:
                echo(f"  {d['id']}  {d['done']}/{d['work_packages']} done  {d['title']}")
        echo(f"Total WPs: {len(wps)}")
        for state, n in counts.items():
            echo(f"  {state.value}: {n}")


def _human(wp) -> str:
    out = (
        f"{wp.id} · {wp.title}\n"
        f"  workstream: {wp.workstream} · deliverable: {wp.deliverable_id}\n"
        f"  tier: {wp.tier.value} · state: {wp.state.value} · persona: {wp.executor_persona}\n"
        f"  spec: {wp.spec}\n"
        f"  acceptance: {'; '.join(wp.acceptance)}\n"
        f"  history: {len(wp.history)} events · failures: {wp.failures}"
    )
    if wp.needs_debug_escalation():
        out += f"\n  ESCALATION: {wp.debug_escalation_notice()}"
    return out


if __name__ == "__main__":
    status_cmd()
