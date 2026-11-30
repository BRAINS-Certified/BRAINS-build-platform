"""`package` — add work packages. The Dev Orchestrator subagent decides the
breakdown in the Claude session; this CLI validates and writes.

One package: flags. Many packages: `--from-file plan.yml`, which checks every
entry before writing any of them and lets entries depend on each other by `key`.
"""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import click
from ruamel.yaml import YAML

from build_platform import gates as _gates
from build_platform import lifecycle
from build_platform.termout import echo
from build_platform.paths import find_brains_build_root
from build_platform.schemas import Autonomy, Workstream, WPState, WPTier
from build_platform.state import (
    append_work_package_with_new_id,
    load_config,
    load_deliverables,
    load_work_packages,
    load_workstreams,
    save_workstreams,
)

_FILE_KEYS = {"key", "title", "workstream", "deliverable", "tier", "executor", "spec", "files",
              "accept", "depends_on", "consult", "autonomy", "risk", "sensitive", "phase",
              "gates", "approve_before_start", "created_by"}


class PackageError(ValueError):
    """A package definition was refused."""


def build_partial(root_path: Path, f: dict, *, known_ids: set[str]) -> tuple[dict, list[str]]:
    """Validate one package definition. Returns (fields for WorkPackage, warnings)."""
    warnings: list[str] = []
    for req in ("title", "workstream", "deliverable", "tier", "executor", "spec"):
        if not f.get(req) and f.get(req) != 0:
            raise PackageError(f"Missing '{req}'.")
    accept = list(f.get("accept") or [])
    if not accept:
        raise PackageError("At least one acceptance criterion is needed.")
    tier = str(f["tier"])
    if tier not in ("1", "2"):
        raise PackageError("tier must be 1 or 2.")
    autonomy = f.get("autonomy") or "manual"
    risk = f.get("risk") or "low"
    if risk not in ("low", "medium", "high"):
        raise PackageError("risk must be low, medium or high.")
    sensitive = list(f.get("sensitive") or [])
    extra_gates = list(f.get("gates") or [])
    files = list(f.get("files") or [])
    depends_on = list(f.get("depends_on") or [])

    if autonomy == "auto" and tier == "2":
        raise PackageError("autonomy=auto is only allowed for tier-1 WPs; tier-2 always "
                           "requires review.")
    orphans = [d for d in depends_on if d not in known_ids]
    if orphans:
        raise PackageError(f"Unknown WP IDs in --depends-on: {orphans}. "
                           "Use /build-status to see existing WPs.")
    bad_tags = [t for t in sensitive if t not in _gates.SENSITIVE_GATES]
    bad_gates = [g for g in extra_gates if g not in _gates.GATES]
    if bad_tags or bad_gates:
        raise PackageError(f"Unknown sensitive tag(s) {bad_tags} or gate(s) {bad_gates}. "
                           f"Tags: {sorted(_gates.SENSITIVE_GATES)}. Gates: {sorted(_gates.GATES)}.")
    if autonomy == "auto" and (risk != "low" or sensitive):
        raise PackageError("autonomy=auto is only allowed for low-risk work with no "
                           "sensitive tags.")
    if tier == "1" and len(files) > 3:
        raise PackageError(f"Tier-1 WP must touch <= 3 files; got {len(files)}")

    deliverables = [d.id for d in load_deliverables(root_path)]
    if deliverables and f["deliverable"] not in deliverables:
        raise PackageError(f"Unknown deliverable '{f['deliverable']}'. "
                           f"Deliverables: {', '.join(deliverables)}.")
    phase = f.get("phase") or lifecycle.current_phase(root_path)
    if phase not in lifecycle.PHASES:
        raise PackageError(f"Unknown phase '{phase}'. Phases: {', '.join(lifecycle.PHASES)}.")

    try:
        prof = lifecycle.profile(load_config(root_path).profile)
    except Exception:  # noqa: BLE001 - a custom or damaged profile must not block packaging
        prof = {"personas": [], "workstreams": []}
    if prof["personas"] and f["executor"] not in prof["personas"]:
        warnings.append(f"Executor '{f['executor']}' is not in this project's profile. "
                        "It will be used as named; check the agent exists.")
    if _gates.GATES["qa"][1] == f["executor"]:
        warnings.append("The executor is the usual QA reviewer; another persona must give "
                        "the qa verdict (separation of duties).")

    partial = dict(
        title=f["title"], workstream=f["workstream"], deliverable_id=f["deliverable"],
        tier=WPTier(int(tier)), executor_persona=f["executor"], spec=f["spec"],
        spec_files=files, acceptance=accept, depends_on=depends_on,
        consult=list(f.get("consult") or []), state=WPState.DEFINED,
        created_by=f.get("created_by") or "build-dev-orchestrator",
        created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        history=[], autonomy=Autonomy(autonomy), risk=risk, sensitive=sensitive,
        phase=phase, gates=extra_gates,
        approve_before_start=bool(f.get("approve_before_start")),
    )
    return partial, warnings


def ensure_workstream(root_path: Path, workstream: str, executor: str) -> str | None:
    """Declare a workstream the first time a package uses it, so it shows on the
    dashboard. Returns a note if one was added."""
    current = load_workstreams(root_path)
    if any(w.id == workstream for w in current):
        return None
    current.append(Workstream(id=workstream, owner_persona=executor,
                              review_persona="build-dev-orchestrator",
                              description=f"{workstream} (added when first used)"))
    save_workstreams(root_path, current)
    return f"Workstream '{workstream}' was not declared; added it."


def _fail(msg: str, as_json: bool, **extra) -> None:
    click.echo(json.dumps({"error": msg, **extra}) if as_json else msg, err=True)
    sys.exit(2)


def _from_file(root_path: Path, path: Path, dry_run: bool, as_json: bool) -> None:
    raw = YAML(typ="safe").load(path.read_text(encoding="utf-8")) or []
    entries = raw.get("packages") if isinstance(raw, dict) else raw
    if not isinstance(entries, list) or not entries:
        _fail("The file must hold a list of packages (or `packages: [...]`).", as_json)
    existing = {wp.id for wp in load_work_packages(root_path)}
    keys = [e.get("key") for e in entries if isinstance(e, dict)]
    dupes = sorted({k for k in keys if k and keys.count(k) > 1})
    if dupes:
        _fail(f"Duplicate keys in the file: {dupes}", as_json)

    checked: list[tuple[dict, dict, list[str]]] = []
    errors: list[str] = []
    seen_keys: set[str] = set()
    for i, entry in enumerate(entries, start=1):
        label = (isinstance(entry, dict) and entry.get("key")) or f"entry {i}"
        if not isinstance(entry, dict):
            errors.append(f"{label}: not a mapping")
            continue
        unknown = sorted(set(entry) - _FILE_KEYS)
        if unknown:
            errors.append(f"{label}: unknown field(s) {unknown}")
            continue
        deps = list(entry.get("depends_on") or [])
        forward = [d for d in deps if d not in existing and d not in seen_keys]
        if forward:
            errors.append(f"{label}: depends on {forward}, which is neither an existing WP "
                          "nor an earlier key in this file")
            continue
        try:
            # Keys are resolved to real IDs at write time; validate them as known here.
            partial, warnings = build_partial(root_path, entry, known_ids=existing | seen_keys)
        except PackageError as exc:
            errors.append(f"{label}: {exc}")
            continue
        checked.append((entry, partial, warnings))
        if entry.get("key"):
            seen_keys.add(entry["key"])
    if errors:
        _fail(f"Nothing was created: {len(errors)} problem(s).", as_json, problems=errors) \
            if as_json else _fail("Nothing was created:\n  " + "\n  ".join(errors), as_json)
    if dry_run:
        payload = {"ok": True, "dry_run": True, "would_create": len(checked),
                   "warnings": [w for _, _, ws in checked for w in ws]}
        click.echo(json.dumps(payload) if as_json
                   else f"File is valid: {len(checked)} package(s) would be created.")
        return

    key_to_id: dict[str, str] = {}
    created, notes = [], []
    for entry, partial, warnings in checked:
        partial["depends_on"] = [key_to_id.get(d, d) for d in partial["depends_on"]]
        note = ensure_workstream(root_path, partial["workstream"], partial["executor_persona"])
        wp = append_work_package_with_new_id(root_path, partial)
        if entry.get("key"):
            key_to_id[entry["key"]] = wp.id
        created.append({"key": entry.get("key"), "wp_id": wp.id, "title": wp.title,
                        "depends_on": wp.depends_on})
        notes += [f"{wp.id}: {w}" for w in ([note] if note else []) + warnings]
    payload = {"ok": True, "created": created, "warnings": notes}
    if as_json:
        click.echo(json.dumps(payload))
    else:
        for c in created:
            click.echo(f"Created {c['wp_id']}: {c['title']}")
        for n in notes:
            click.echo(f"  note: {n}")


@click.command("package")
@click.option("--root", type=click.Path(file_okay=False), default=None)
@click.option("--from-file", "from_file", type=click.Path(exists=True, dir_okay=False),
              default=None, help="YAML list of packages; all are checked before any is written.")
@click.option("--dry-run", is_flag=True, help="With --from-file: check only.")
@click.option("--title", default=None)
@click.option("--workstream", default=None)
@click.option("--deliverable", "deliverable_id", default=None)
@click.option("--tier", type=click.Choice(["1", "2"]), default=None)
@click.option("--executor", "executor_persona", default=None)
@click.option("--spec", default=None)
@click.option("--file", "spec_files", multiple=True,
              help="File in scope (repeatable). `dir/` covers a folder; globs are allowed.")
@click.option("--accept", "acceptance", multiple=True)
@click.option("--depends-on", "depends_on", multiple=True, default=())
@click.option("--consult", multiple=True, default=())
@click.option("--created-by", default="build-dev-orchestrator")
@click.option("--autonomy", type=click.Choice(["manual", "review-on-complete", "auto"]),
              default="manual", show_default=True)
@click.option("--risk", type=click.Choice(["low", "medium", "high"]), default="low",
              show_default=True, help="High risk needs a named person's approval to close.")
@click.option("--sensitive", multiple=True,
              help="Tag that adds gates: auth, data, pii, payments, deps, infra, secrets, ai, "
                   "ui, architecture, public (repeatable).")
@click.option("--phase", default=None, help="Lifecycle phase (default: the project's current phase).")
@click.option("--gate", "extra_gates", multiple=True, help="Extra gate to require (repeatable).")
@click.option("--approve-before-start", is_flag=True,
              help="A named person must record a go-ahead before this can be dispatched.")
@click.option("--json", "as_json", is_flag=True)
def package_cmd(root, from_file, dry_run, title, workstream, deliverable_id, tier,
                executor_persona, spec, spec_files, acceptance, depends_on, consult, created_by,
                autonomy, risk, sensitive, phase, extra_gates, approve_before_start, as_json):
    root_path = Path(root).resolve() if root else find_brains_build_root()
    if from_file:
        _from_file(root_path, Path(from_file), dry_run, as_json)
        return
    fields = dict(title=title, workstream=workstream, deliverable=deliverable_id, tier=tier,
                  executor=executor_persona, spec=spec, files=list(spec_files),
                  accept=list(acceptance), depends_on=list(depends_on), consult=list(consult),
                  created_by=created_by, autonomy=autonomy, risk=risk,
                  sensitive=list(sensitive), phase=phase, gates=list(extra_gates),
                  approve_before_start=approve_before_start)
    existing_ids = {wp.id for wp in load_work_packages(root_path)}
    try:
        partial, warnings = build_partial(root_path, fields, known_ids=existing_ids)
    except PackageError as exc:
        _fail(str(exc), as_json)
    note = ensure_workstream(root_path, partial["workstream"], partial["executor_persona"])
    if note:
        warnings.insert(0, note)
    wp = append_work_package_with_new_id(root_path, partial)
    payload = {"ok": True, "wp_id": wp.id, "phase": wp.phase, "warnings": warnings}
    if as_json:
        echo(json.dumps(payload))
    else:
        echo(f"Created {wp.id}: {title}")
        for w in warnings:
            echo(f"  note: {w}")


if __name__ == "__main__":
    package_cmd()
