"""Evidence pack: one folder an auditor can read without the platform.

Contains the ledger, its verification result, the control assessment with
framework references, the traceability matrix, the override register, the
decision log and (when support is on) the support registers. A manifest lists
every file with its SHA-256 so the pack itself can be checked.
"""
from __future__ import annotations

import csv
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from build_platform import controls, ledger, lifecycle
from build_platform.git_utils import head_commit
from build_platform.paths import state_dir
from build_platform.state import load_project

DISCLAIMER = (
    "Framework references are the platform's own mapping of its controls to "
    "published clauses. They help locate evidence; they are not a certification "
    "or an assessor's opinion."
)


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _summary_md(project, assessment: dict[str, Any], trace: list[dict[str, Any]],
                phase: str, generated: str, commit: str | None) -> str:
    v = assessment["ledger"]
    lines = [
        f"# Evidence pack: {project.name}",
        "",
        f"Generated {generated} · lifecycle phase: {phase}"
        + (f" · git commit {commit[:12]}" if commit else ""),
        "",
        f"> {DISCLAIMER}",
        "",
        "## Ledger integrity",
        "",
        f"- Records: {v['records']}",
        f"- Chain: {'intact' if v['ok'] else 'BROKEN'}",
        f"- Recorded files re-hashed: {v['files_checked']}",
        f"- Head hash: `{v['head']}`",
    ]
    for p in v["problems"]:
        lines.append(f"- PROBLEM at record {p['seq']}: {p['detail']}")
    lines += ["", "## Controls", "",
              f"Gate enforcement: {'on' if assessment['enforced'] else 'OFF (advisory only)'}", "",
              "| Control | Status | Finding |", "|---|---|---|"]
    for c in assessment["controls"]:
        lines.append(f"| {c['id']} {c['title']} | {c['status']} | {c['detail']} |")
    lines += ["", "## Framework references", ""]
    for fw in assessment["frameworks"].values():
        lines.append(f"### {fw['name']}")
        lines.append("")
        lines.append("| Clause | Evidenced by |")
        lines.append("|---|---|")
        for clause, ids in sorted(fw["clauses"].items()):
            lines.append(f"| {clause} | {', '.join(ids)} |")
        lines.append("")
    lines += ["## Overrides", ""]
    if assessment["overrides"]:
        lines += ["| When | Who | Work package | Gates skipped | Reason |", "|---|---|---|---|---|"]
        for o in assessment["overrides"]:
            lines.append(f"| {o['at']} | {o['by']} | {o['wp_id'] or ''} | "
                         f"{', '.join(o['skipped'])} | {o['reason']} |")
    else:
        lines.append("None.")
    done = [t for t in trace if t["state"] == "done"]
    lines += ["", "## Work packages", "",
              f"{len(trace)} total, {len(done)} done. Full matrix: `traceability.csv`.", ""]
    return "\n".join(lines) + "\n"


def build_pack(project_root: Path, out_dir: Path | None = None) -> dict[str, Any]:
    generated = datetime.now(timezone.utc).isoformat(timespec="seconds")
    sd = state_dir(project_root)
    stamp = generated.replace(":", "").replace("-", "")[:15]
    out = out_dir or (sd / "evidence" / stamp)
    out.mkdir(parents=True, exist_ok=True)

    project = load_project(project_root)
    assessment = controls.assess(project_root)
    trace = controls.traceability(project_root)
    phase = lifecycle.current_phase(project_root)
    commit = head_commit(project_root)

    _write(out / "README.md", _summary_md(project, assessment, trace, phase, generated, commit))
    _write(out / "controls.json", json.dumps(assessment, indent=2))
    _write(out / "traceability.json", json.dumps(trace, indent=2))
    with (out / "traceability.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["work_package", "title", "deliverable", "phase", "tier", "risk", "sensitive",
                    "autonomy", "executor", "models", "state", "gates", "overrides"])
        for t in trace:
            w.writerow([
                t["wp_id"], t["title"], t["deliverable"], t["phase"], t["tier"], t["risk"],
                " ".join(t["sensitive"]), t["autonomy"], t["executor"], " ".join(t["models"]),
                t["state"],
                "; ".join(f"{g['gate']}={g['verdict'] or 'none'} by {g['by'] or '-'}"
                          for g in t["gates"]),
                "; ".join(f"{o['by']}: {o['reason']}" for o in t["overrides"]),
            ])
    _write(out / "phases.json", json.dumps(lifecycle.phase_history(project_root), indent=2))

    for name in ("ledger.jsonl", "decisions.md", "deliverables.yml", "project.yml",
                 "work-packages.jsonl"):
        src = sd / name
        if src.exists():
            shutil.copy2(src, out / name)
    for folder in ("audit", "support"):
        src = sd / folder
        if src.is_dir():
            shutil.copytree(src, out / folder, dirs_exist_ok=True,
                            ignore=shutil.ignore_patterns("*.lock", "*.tmp"))

    manifest = []
    for path in sorted(p for p in out.rglob("*") if p.is_file() and p.name != "MANIFEST.json"):
        manifest.append({"file": str(path.relative_to(out)), "sha256": ledger.sha256_file(path),
                         "bytes": path.stat().st_size})
    _write(out / "MANIFEST.json", json.dumps({
        "project": project.name, "generated": generated, "git_commit": commit,
        "ledger_head": assessment["ledger"]["head"], "disclaimer": DISCLAIMER,
        "files": manifest,
    }, indent=2))

    rec = ledger.append(project_root, "evidence.exported", data={
        "path": str(out.relative_to(project_root)) if out.is_relative_to(project_root)
        else str(out),
        "files": len(manifest), "ledger_head": assessment["ledger"]["head"],
    })
    return {"path": str(out), "files": len(manifest), "ledger_ok": assessment["ledger"]["ok"],
            "counts": assessment["counts"], "ledger_seq": rec["seq"]}
