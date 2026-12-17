"""`govern` — integrity, control status and evidence for a project."""
import json
import subprocess
import sys

import click

from build_platform import controls, evidence, ledger, lifecycle
from build_platform.cli._common import emit, fail, resolve_root
from build_platform.git_utils import is_git_repo
from build_platform.paths import STATE_DIR_NAME
from build_platform.state import load_config, save_config


@click.group("govern")
def govern_group():
    """Governance: ledger integrity, controls, evidence."""


@govern_group.command("verify")
@click.option("--root", type=click.Path(file_okay=False), default=None)
@click.option("--json", "as_json", is_flag=True)
def verify_cmd(root, as_json):
    """Check the ledger chain and every file it vouches for. Exit 1 on any problem."""
    root_path = resolve_root(root)
    result = ledger.verify(root_path)
    if as_json:
        click.echo(json.dumps(result))
    elif result["ok"]:
        click.echo(f"Ledger intact: {result['records']} records, "
                   f"{result['files_checked']} recorded files unchanged.")
        acked = [u for u in result.get("unrecorded", []) if u.get("acknowledged")]
        if acked:
            click.echo(f"{len(acked)} acknowledged gap(s) (a person recorded a reason; no "
                       "verdict was restored):")
            for item in acked:
                click.echo(f"  {item['wp_id']} at {item['at']}: {item['event'][:80]!r}")
    else:
        click.echo(f"Ledger has {len(result['problems'])} problem(s):", err=True)
        for p in result["problems"]:
            where = f"record {p['seq']}" if p["seq"] is not None else "ledger"
            click.echo(f"  {where}: {p['type']}: {p['detail']}", err=True)
        unacked = [u for u in result.get("unrecorded", []) if not u.get("acknowledged")]
        if unacked:
            click.echo(f"{len(unacked)} change(s) to work packages have no ledger "
                       "record (a ledger write failed, for example on a stuck lock). Verdicts "
                       "given before such a state change are not counted by `gate status` or "
                       "`complete`. Acknowledge a gap you understand with "
                       "`bbp govern acknowledge-gap`.", err=True)
    sys.exit(0 if result["ok"] else 1)


@govern_group.command("acknowledge-gap")
@click.option("--root", type=click.Path(file_okay=False), default=None)
@click.option("--wp", "wp_id", required=True, help="WP id the gap belongs to.")
@click.option("--at", required=True, help="The gap's `at` timestamp, exactly as `govern verify` shows it.")
@click.option("--event", required=True, help="The gap's event text, exactly as `govern verify` shows it.")
@click.option("--by", required=True, help="The person acknowledging it: user:<name>.")
@click.option("--reason", required=True, help="Why this gap is accepted. Recorded, never hidden.")
@click.option("--json", "as_json", is_flag=True)
def acknowledge_gap_cmd(root, wp_id, at, event, by, reason, as_json):
    """Record that a named person has seen and accepted one specific ledger gap.

    This never removes or rewrites anything and never restores a dropped
    verdict — the gap still shows up everywhere it did before, just marked as
    acknowledged. Gate status is unaffected: an acknowledged gap still moves
    the floor exactly as before.
    """
    root_path = resolve_root(root)
    try:
        rec = ledger.acknowledge_gap(root_path, wp_id=wp_id, at=at, event=event, by=by, reason=reason)
    except ValueError as exc:
        fail(str(exc), as_json, 2)
    emit({"ok": True, "ledger_seq": rec["seq"]}, as_json,
         f"Acknowledged (ledger #{rec['seq']}): {wp_id} at {at}. Still listed by `govern verify` "
         "and `govern status` as an acknowledged gap; no verdict is restored.")


@govern_group.command("status")
@click.option("--root", type=click.Path(file_okay=False), default=None)
@click.option("--json", "as_json", is_flag=True)
def status_cmd(root, as_json):
    """Measure each control against this project's records."""
    root_path = resolve_root(root)
    result = controls.assess(root_path)
    result["phase"] = lifecycle.current_phase(root_path)
    lines = [f"Phase: {result['phase']} · gate enforcement: "
             f"{'on' if result['enforced'] else 'OFF'} · ledger: "
             f"{'intact' if result['ledger']['ok'] else 'PROBLEMS'} "
             f"({result['ledger']['records']} records)"]
    for c in result["controls"]:
        lines.append(f"  {c['status']:8} {c['id']} {c['title']}: {c['detail']}")
    for item in result["ledger"].get("unrecorded", []):
        tag = "ACKNOWLEDGED GAP" if item.get("acknowledged") else "NO LEDGER RECORD"
        lines.append(f"  {tag}: {item['wp_id']} at {item['at']} by {item['by']}: "
                     f"{item['event'][:80]}")
    if result["overrides"]:
        lines.append(f"Overrides: {len(result['overrides'])}")
    emit(result, as_json, "\n".join(lines))


@govern_group.command("enable")
@click.option("--root", type=click.Path(file_okay=False), default=None)
@click.option("--by", required=True, help="user:<name> turning enforcement on.")
@click.option("--off", is_flag=True, help="Turn enforcement off instead (logged).")
@click.option("--json", "as_json", is_flag=True)
def enable_cmd(root, by, off, as_json):
    """Turn gate enforcement on (or off) for this project."""
    root_path = resolve_root(root)
    if not by.startswith("user:"):
        fail("Changing enforcement needs a named person: use --by user:<name>.", as_json, 2)
    config = load_config(root_path)
    config.governance.enforce_gates = not off
    save_config(root_path, config)
    rec = ledger.append(root_path, "governance.enforcement", actor=by,
                        data={"enforce_gates": not off})
    emit({"ok": True, "enforce_gates": not off, "ledger_seq": rec["seq"]}, as_json,
         f"Gate enforcement {'off' if off else 'on'} (ledger #{rec['seq']}).")


@govern_group.command("evidence")
@click.option("--root", type=click.Path(file_okay=False), default=None)
@click.option("--out", type=click.Path(file_okay=False), default=None,
              help="Folder to write the pack to (default: .brains-build/evidence/<timestamp>).")
@click.option("--json", "as_json", is_flag=True)
def evidence_cmd(root, out, as_json):
    """Export an evidence pack an auditor can read without the platform."""
    from pathlib import Path  # noqa: PLC0415
    root_path = resolve_root(root)
    result = evidence.build_pack(root_path, Path(out).resolve() if out else None)
    emit({"ok": True, **result}, as_json,
         f"Evidence pack written to {result['path']} ({result['files']} files). "
         f"Ledger {'intact' if result['ledger_ok'] else 'HAS PROBLEMS'}.")


@govern_group.command("anchor")
@click.option("--root", type=click.Path(file_okay=False), default=None)
@click.option("--json", "as_json", is_flag=True)
def anchor_cmd(root, as_json):
    """Commit the ledger to git so its head hash is held outside the file."""
    root_path = resolve_root(root)
    if not is_git_repo(root_path):
        fail("Not a git repository: nothing to anchor to.", as_json, 2)
    head = ledger.head(root_path)
    if not head:
        fail("Ledger is empty.", as_json, 2)
    rel = f"{STATE_DIR_NAME}/{ledger.LEDGER_NAME}"
    add = subprocess.run(["git", "add", "-f", rel], cwd=root_path, capture_output=True, text=True)
    if add.returncode != 0:
        fail(f"git add failed: {add.stderr.strip()}", as_json, 2)
    msg = f"chore(ledger): anchor at #{head['seq']} {head['hash'][:16]}"
    commit = subprocess.run(["git", "commit", "-m", msg, "--", rel], cwd=root_path,
                            capture_output=True, text=True)
    if commit.returncode != 0:
        fail(f"Nothing committed: {(commit.stdout + commit.stderr).strip()[:300]}", as_json, 2)
    emit({"ok": True, "seq": head["seq"], "hash": head["hash"]}, as_json,
         f"Anchored ledger #{head['seq']} in git.")


if __name__ == "__main__":
    govern_group()
