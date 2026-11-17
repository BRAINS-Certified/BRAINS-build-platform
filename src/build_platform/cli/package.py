"""`/build-package` entry point — add a WP. Heavy lifting is done by the Dev Orchestrator
subagent in the Claude session; this CLI validates and writes."""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import click

from build_platform.paths import find_brains_build_root
from build_platform.schemas import Autonomy, WPState, WPTier
from build_platform.state import append_work_package_with_new_id, load_work_packages


@click.command("package")
@click.option("--root", type=click.Path(file_okay=False), default=None)
@click.option("--title", required=True)
@click.option("--workstream", required=True)
@click.option("--deliverable", "deliverable_id", required=True)
@click.option("--tier", type=click.Choice(["1", "2"]), required=True)
@click.option("--executor", "executor_persona", required=True)
@click.option("--spec", required=True)
@click.option("--file", "spec_files", multiple=True)
@click.option("--accept", "acceptance", multiple=True, required=True)
@click.option("--depends-on", "depends_on", multiple=True, default=())
@click.option("--consult", multiple=True, default=())
@click.option("--created-by", default="build-dev-orchestrator")
@click.option("--autonomy", type=click.Choice(["manual", "review-on-complete", "auto"]),
              default="manual", show_default=True)
@click.option("--risk", type=click.Choice(["low", "medium", "high"]), default="low",
              show_default=True, help="High risk needs a named person's approval to close.")
@click.option("--sensitive", multiple=True,
              help="Tag that adds gates: auth, data, pii, payments, deps, infra, secrets, ai, "
                   "ui, architecture (repeatable).")
@click.option("--phase", default="build", show_default=True)
@click.option("--gate", "extra_gates", multiple=True, help="Extra gate to require (repeatable).")
@click.option("--json", "as_json", is_flag=True)
def package_cmd(root, title, workstream, deliverable_id, tier, executor_persona,
                spec, spec_files, acceptance, depends_on, consult, created_by, autonomy,
                risk, sensitive, phase, extra_gates, as_json):
    root_path = Path(root).resolve() if root else find_brains_build_root()
    existing_wps = load_work_packages(root_path)
    existing_ids = {wp.id for wp in existing_wps}

    # Reject auto autonomy for tier-2 WPs (auto-dispatch is tier-1-only).
    if autonomy == "auto" and tier == "2":
        payload = {"error": "autonomy=auto is only allowed for tier-1 WPs; tier-2 always requires review."}
        click.echo(json.dumps(payload) if as_json else payload["error"], err=True)
        sys.exit(2)

    # Finding #1: reject orphan --depends-on IDs at WP-creation time, not at dispatch.
    orphans = [d for d in depends_on if d not in existing_ids]
    if orphans:
        payload = {
            "error": f"Unknown WP IDs in --depends-on: {orphans}. "
                     f"Use /build-status to see existing WPs."
        }
        click.echo(json.dumps(payload) if as_json else payload["error"], err=True)
        sys.exit(2)

    from build_platform import gates as _gates  # noqa: PLC0415
    bad_tags = [t for t in sensitive if t not in _gates.SENSITIVE_GATES]
    bad_gates = [g for g in extra_gates if g not in _gates.GATES]
    if bad_tags or bad_gates:
        payload = {"error": f"Unknown sensitive tag(s) {bad_tags} or gate(s) {bad_gates}. "
                            f"Tags: {sorted(_gates.SENSITIVE_GATES)}. Gates: {sorted(_gates.GATES)}."}
        click.echo(json.dumps(payload) if as_json else payload["error"], err=True)
        sys.exit(2)
    if autonomy == "auto" and (risk != "low" or sensitive):
        payload = {"error": "autonomy=auto is only allowed for low-risk work with no "
                            "sensitive tags."}
        click.echo(json.dumps(payload) if as_json else payload["error"], err=True)
        sys.exit(2)

    partial: dict = dict(
        title=title, workstream=workstream, deliverable_id=deliverable_id,
        tier=WPTier(int(tier)), executor_persona=executor_persona,
        spec=spec, spec_files=list(spec_files), acceptance=list(acceptance),
        depends_on=list(depends_on), consult=list(consult),
        state=WPState.DEFINED, created_by=created_by,
        created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        history=[],
        autonomy=Autonomy(autonomy),
        risk=risk, sensitive=list(sensitive), phase=phase, gates=list(extra_gates),
    )
    if WPTier(int(tier)) == WPTier.ONE:
        if len(partial["spec_files"]) > 3:
            payload = {"error": f"Tier-1 WP must touch <= 3 files; got {len(partial['spec_files'])}"}
            click.echo(json.dumps(payload) if as_json else payload["error"], err=True)
            sys.exit(2)
    wp = append_work_package_with_new_id(root_path, partial)
    payload = {"ok": True, "wp_id": wp.id}
    click.echo(json.dumps(payload) if as_json else f"Created {wp.id}: {title}")


if __name__ == "__main__":
    package_cmd()
