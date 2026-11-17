"""`phase` — where the project is in its lifecycle, and the stage gate to the next phase."""
import click

from build_platform import lifecycle
from build_platform.cli._common import emit, fail, resolve_root
from build_platform.render_dashboard import render_dashboard
from build_platform.state import load_config


@click.group("phase")
def phase_group():
    """Lifecycle phases and stage gates."""


@phase_group.command("status")
@click.option("--root", type=click.Path(file_okay=False), default=None)
@click.option("--json", "as_json", is_flag=True)
def status_cmd(root, as_json):
    """Show the current phase and its exit checklist."""
    root_path = resolve_root(root)
    here = lifecycle.current_phase(root_path)
    spec = lifecycle.load_profiles()["phases"][here]
    config = load_config(root_path)
    payload = {"phase": here, "title": spec["title"], "purpose": spec["purpose"],
               "lead": spec["lead"], "exit": spec["exit"], "profile": config.profile,
               "phases": lifecycle.PHASES, "history": lifecycle.phase_history(root_path)}
    lines = [f"Phase: {spec['title']} ({here}) · profile: {config.profile} · lead: {spec['lead']}",
             f"  {spec['purpose']}", "  To move on, each of these must be met or waived:"]
    lines += [f"    [{i['id']}] {i['text']}" for i in spec["exit"]] or ["    (final phase)"]
    emit(payload, as_json, "\n".join(lines))


@phase_group.command("advance")
@click.option("--root", type=click.Path(file_okay=False), default=None)
@click.option("--by", required=True, help="user:<name> approving the move.")
@click.option("--met", multiple=True, help="Exit item id that is met (repeatable).")
@click.option("--waive", multiple=True, help="Exit item waived, as 'id:reason' (repeatable).")
@click.option("--notes", default="")
@click.option("--json", "as_json", is_flag=True)
def advance_cmd(root, by, met, waive, notes, as_json):
    """Move to the next phase once the exit checklist is met or waived."""
    root_path = resolve_root(root)
    waived = {}
    for raw in waive:
        key, _, reason = raw.partition(":")
        waived[key.strip()] = reason.strip()
    try:
        rec = lifecycle.advance(root_path, by=by, met=list(met), waived=waived, notes=notes)
    except lifecycle.PhaseError as exc:
        fail(str(exc), as_json, 2)
    render_dashboard(root_path)
    emit({"ok": True, "from": rec["data"]["from"], "to": rec["data"]["to"],
          "ledger_seq": rec["seq"]}, as_json,
         f"Phase {rec['data']['from']} -> {rec['data']['to']} approved by {by} "
         f"(ledger #{rec['seq']}).")


@phase_group.command("set")
@click.option("--root", type=click.Path(file_okay=False), default=None)
@click.option("--to", "target", required=True, type=click.Choice(lifecycle.PHASES))
@click.option("--by", required=True)
@click.option("--reason", required=True)
@click.option("--json", "as_json", is_flag=True)
def set_cmd(root, target, by, reason, as_json):
    """Place the project directly in a phase (for adopting existing work)."""
    root_path = resolve_root(root)
    try:
        rec = lifecycle.set_phase(root_path, target, by=by, reason=reason)
    except lifecycle.PhaseError as exc:
        fail(str(exc), as_json, 2)
    render_dashboard(root_path)
    emit({"ok": True, "to": target, "ledger_seq": rec["seq"]}, as_json,
         f"Phase set to {target} by {by} (ledger #{rec['seq']}).")


if __name__ == "__main__":
    phase_group()
