"""`gate` — record and inspect quality-gate verdicts for a work package."""
from pathlib import Path

import click

from build_platform import gates
from build_platform.cli._common import emit, fail, resolve_root
from build_platform.render_dashboard import render_dashboard
from build_platform.state import load_config, load_wp_state


@click.group("gate")
def gate_group():
    """Quality gates: the verdicts a work package needs before it is done."""


@gate_group.command("record")
@click.option("--root", type=click.Path(file_okay=False), default=None)
@click.option("--wp", "wp_id", required=True)
@click.option("--gate", "gate", required=True, type=click.Choice(list(gates.GATES)))
@click.option("--verdict", required=True, type=click.Choice(list(gates.VERDICTS)))
@click.option("--by", required=True, help="Persona id, or user:<name> for a person.")
@click.option("--finding", "findings", multiple=True, help="One finding (repeatable).")
@click.option("--findings-file", type=click.Path(dir_okay=False), default=None,
              help="Text file with one finding per line.")
@click.option("--evidence", multiple=True, help="Path or link that backs the verdict (repeatable).")
@click.option("--notes", default="")
@click.option("--json", "as_json", is_flag=True)
def record_cmd(root, wp_id, gate, verdict, by, findings, findings_file, evidence, notes, as_json):
    """Record one gate verdict in the ledger."""
    root_path = resolve_root(root)
    config = load_config(root_path)
    wps = load_wp_state(root_path)
    if wp_id not in wps:
        fail(f"WP {wp_id} not found", as_json)
    wp = wps[wp_id]
    all_findings = list(findings)
    if findings_file:
        all_findings += [ln.strip() for ln in
                         Path(findings_file).read_text(encoding="utf-8").splitlines() if ln.strip()]
    try:
        rec = gates.record_verdict(root_path, wp, config, gate=gate, verdict=verdict, by=by,
                                   findings=all_findings, evidence=list(evidence), notes=notes)
    except gates.GateError as exc:
        fail(str(exc), as_json, 2)
    status = gates.gate_status(root_path, wp, config)
    render_dashboard(root_path)
    payload = {"ok": True, "wp_id": wp_id, "gate": gate, "verdict": verdict,
               "ledger_seq": rec["seq"], "missing": status["missing"],
               "failed": status["failed"], "satisfied": status["satisfied"]}
    human = (f"{wp_id}: {gate} = {verdict} (ledger #{rec['seq']}). "
             + ("All gates passed: run `complete`." if status["satisfied"]
                else f"Still needed: {', '.join(status['missing'] + status['failed']) or 'none'}."))
    emit(payload, as_json, human)


@gate_group.command("status")
@click.option("--root", type=click.Path(file_okay=False), default=None)
@click.option("--wp", "wp_id", required=True)
@click.option("--json", "as_json", is_flag=True)
def status_cmd(root, wp_id, as_json):
    """Show which gates a work package needs and where each stands."""
    root_path = resolve_root(root)
    config = load_config(root_path)
    wps = load_wp_state(root_path)
    if wp_id not in wps:
        fail(f"WP {wp_id} not found", as_json)
    status = gates.gate_status(root_path, wps[wp_id], config)
    lines = [f"{wp_id} gates ({'enforced' if config.governance.enforce_gates else 'advisory'}):"]
    for row in status["gates"]:
        mark = {"pass": "PASS", "advisory": "PASS*", "fail": "FAIL", None: "----"}[row["verdict"]]
        who = f" by {row['by']} at {row['at']}" if row["by"] else ""
        lines.append(f"  {mark:5} {row['gate']}{who}")
    emit(status, as_json, "\n".join(lines))


if __name__ == "__main__":
    gate_group()
