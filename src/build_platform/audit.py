"""Append-only audit trail under .brains-build/audit/."""
import json
import os
from pathlib import Path
from importlib.resources import files
from typing import Literal

from jinja2 import Template, select_autoescape
from pydantic import BaseModel, Field

from build_platform import ledger
from build_platform.paths import state_dir


class AuditEntry(BaseModel):
    wp_id: str
    timestamp: str  # ISO-8601
    persona: str
    model: str
    tier: int
    runtime_seconds: float
    result: str  # done | blocked | requested_changes | rejected
    inputs_read: list[str] = Field(default_factory=list)
    outputs_written: list[str] = Field(default_factory=list)
    decisions_logged: list[str] = Field(default_factory=list)
    tests_run: list[tuple[str, str]] = Field(default_factory=list)
    notes: str = ""
    code_review_verdict: Literal["approve", "request-changes", "reject"] | None = None
    code_review_findings: list[str] = Field(default_factory=list)
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0


def _template() -> Template:
    src = files("build_platform.templates").joinpath("audit_entry.md.j2").read_text(encoding="utf-8")
    return Template(src, autoescape=select_autoescape(), keep_trailing_newline=True)


def _create_unique(directory: Path, stem: str, suffix: str) -> tuple[Path, int]:
    """Exclusively create ``stem+suffix``, or ``stem-2+suffix``, ``stem-3+suffix``, ...

    Two writers racing for the same name can both call this at once: each
    ``os.open`` with ``O_CREAT | O_EXCL`` either wins a name outright or fails
    with ``FileExistsError``, so no writer ever overwrites another's file, and
    the first writer still gets the plain, unsuffixed name old tooling expects.
    """
    n = 1
    while True:
        name = f"{stem}{suffix}" if n == 1 else f"{stem}-{n}{suffix}"
        candidate = directory / name
        try:
            fd = os.open(str(candidate), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
            return candidate, fd
        except FileExistsError:
            n += 1


def write_audit(project_root: Path, entry: AuditEntry) -> Path:
    audit_dir = state_dir(project_root) / "audit"
    audit_dir.mkdir(parents=True, exist_ok=True)
    safe_ts = entry.timestamp.replace(":", "").replace("-", "")
    stem = f"{entry.wp_id}-{safe_ts}"
    rendered = _template().render(**entry.model_dump())
    path, fd = _create_unique(audit_dir, stem, ".md")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(rendered)

    # Append compact JSON line to index (all fields except notes)
    index_path = audit_dir / "index.jsonl"
    record = {k: v for k, v in entry.model_dump().items() if k != "notes"}
    with index_path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, separators=(",", ":")) + "\n")

    # Vouch for the rendered file in the ledger: `govern verify` re-hashes it,
    # so an audit entry edited after the fact is detected.
    ledger.try_append(project_root, "audit", actor=entry.persona, wp_id=entry.wp_id, data={
        "file": f"audit/{path.name}", "file_sha256": ledger.sha256_file(path),
        "result": entry.result, "model": entry.model, "tier": entry.tier,
        "tokens_in": entry.tokens_in, "tokens_out": entry.tokens_out,
        "cost_usd": entry.cost_usd,
    })

    return path


def load_audit_index(project_root: Path) -> list[dict]:
    """Read the JSONL audit index. Returns [] if missing or empty."""
    index_path = state_dir(project_root) / "audit" / "index.jsonl"
    if not index_path.exists():
        return []
    rows = []
    for line in index_path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows
