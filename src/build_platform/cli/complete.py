"""`complete` — close a work package once every required gate has passed."""
import time
from datetime import datetime, timezone

import click

from build_platform import gates
from build_platform.audit import AuditEntry, write_audit
from build_platform.cli._common import emit, fail, resolve_root
from build_platform.render_dashboard import render_dashboard
from build_platform.schemas import WPState
from build_platform.state import load_config, load_wp_state, update_wp_state


@click.command("complete")
@click.option("--root", type=click.Path(file_okay=False), default=None)
@click.option("--wp", "wp_id", required=True)
@click.option("--by", default="build-pmo-lead", show_default=True)
@click.option("--override", is_flag=True,
              help="Close even though gates are missing or failed. Needs --reason and a "
                   "person as --by; written to the ledger and shown on the dashboard.")
@click.option("--reason", default="")
@click.option("--json", "as_json", is_flag=True)
def complete_cmd(root, wp_id, by, override, reason, as_json):
    """Mark a work package done. Refused until its gates have passed."""
    root_path = resolve_root(root)
    config = load_config(root_path)
    wps = load_wp_state(root_path)
    if wp_id not in wps:
        fail(f"WP {wp_id} not found", as_json)
    wp = wps[wp_id]
    if wp.state == WPState.DONE:
        fail(f"WP {wp_id} is already done", as_json)
    if wp.state not in (WPState.IN_REVIEW, WPState.DISPATCHED):
        fail(f"WP {wp_id} is in state {wp.state.value}; submit it for review first", as_json)

    status = gates.gate_status(root_path, wp, config)
    outstanding = status["missing"] + status["failed"]
    start = time.monotonic()
    if outstanding and config.governance.enforce_gates:
        if not override:
            fail(f"{wp_id} cannot be completed: gates outstanding: {', '.join(outstanding)}.",
                 as_json, 6, missing=status["missing"], failed=status["failed"])
        if not reason:
            fail("--override needs --reason", as_json, 2)
        if not by.startswith("user:"):
            fail("Only a person can override gates: use --by user:<name>.", as_json, 2)
        gates.record_override(root_path, wp_id, by=by, reason=reason, skipped=outstanding)

    passed = [g["gate"] for g in status["gates"] if g["verdict"] in gates.PASSING]
    event = (f"completed; gates passed: {', '.join(passed) or 'none'}"
             + (f"; OVERRIDE of {', '.join(outstanding)}: {reason}"
                if outstanding and override else ""))
    update_wp_state(root_path, wp_id, WPState.DONE, by=by, event=event)
    write_audit(root_path, AuditEntry(
        wp_id=wp.id, timestamp=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        persona=by, model="n/a", tier=int(wp.tier.value),
        runtime_seconds=time.monotonic() - start,
        result="done_with_override" if (outstanding and override) else "done",
        notes=event,
    ))
    render_dashboard(root_path)
    payload = {"ok": True, "wp_id": wp_id, "new_state": "done", "gates_passed": passed,
               "overridden": outstanding if override else []}
    emit(payload, as_json, f"{wp_id} done. Gates passed: {', '.join(passed) or 'none'}.")


if __name__ == "__main__":
    complete_cmd()
