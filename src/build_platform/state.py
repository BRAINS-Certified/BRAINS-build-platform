"""Read/write state files under .brains-build/."""
import json
import sys
from pathlib import Path
from typing import Callable, Iterable

import filelock
from ruamel.yaml import YAML

from build_platform import ledger
from build_platform.locking import file_lock
from build_platform.paths import state_dir
from build_platform.schemas import (
    Config,
    Deliverable,
    Project,
    Workstream,
    WorkPackage,
    WPHistoryEvent,
    WPState,
)

_yaml = YAML(typ="safe")
_yaml.default_flow_style = False


class StateNotInitializedError(RuntimeError):
    """Raised when expected state file is missing."""


def _wp_lock(project_root: Path) -> filelock.FileLock:
    return file_lock(state_dir(project_root) / "work-packages.jsonl.lock")


def _atomic_write(path: Path, text: str) -> None:
    """Write via a temp file and rename, so a crash never leaves half a file."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def init_state_tree(project_root: Path) -> None:
    sd = state_dir(project_root)
    for sub in ("", "sprints", "audit", "dashboards", "runs"):
        (sd / sub).mkdir(parents=True, exist_ok=True)
    wp_log = sd / "work-packages.jsonl"
    if not wp_log.exists():
        wp_log.write_text("", encoding="utf-8")
    decisions = sd / "decisions.md"
    if not decisions.exists():
        decisions.write_text("# Decisions\n\n", encoding="utf-8")


def _require(path: Path) -> Path:
    if not path.exists():
        raise StateNotInitializedError(
            f"Missing {path}. Run /build-init to set up the project."
        )
    return path


def save_project(project_root: Path, project: Project) -> None:
    path = state_dir(project_root) / "project.yml"
    with path.open("w", encoding="utf-8") as f:
        _yaml.dump(project.model_dump(mode="json"), f)


def load_project(project_root: Path) -> Project:
    path = _require(state_dir(project_root) / "project.yml")
    with path.open("r", encoding="utf-8") as f:
        return Project.model_validate(_yaml.load(f))


def save_deliverables(project_root: Path, deliverables: Iterable[Deliverable]) -> None:
    path = state_dir(project_root) / "deliverables.yml"
    payload = {"deliverables": [d.model_dump(mode="json") for d in deliverables]}
    with path.open("w", encoding="utf-8") as f:
        _yaml.dump(payload, f)


def load_deliverables(project_root: Path) -> list[Deliverable]:
    path = _require(state_dir(project_root) / "deliverables.yml")
    with path.open("r", encoding="utf-8") as f:
        data = _yaml.load(f)
    return [Deliverable.model_validate(d) for d in data.get("deliverables", [])]


def save_workstreams(project_root: Path, workstreams: Iterable[Workstream]) -> None:
    path = state_dir(project_root) / "workstreams.yml"
    payload = {"workstreams": [w.model_dump(mode="json") for w in workstreams]}
    with path.open("w", encoding="utf-8") as f:
        _yaml.dump(payload, f)


def declare_workstream(project_root: Path, workstream: Workstream) -> bool:
    """Add a workstream if no workstream has its id; True if it was added.

    The read and the write happen under one lock, so two packages that name
    different new workstreams at the same moment both get declared.
    """
    with file_lock(state_dir(project_root) / "workstreams.yml.lock"):
        current = load_workstreams(project_root)
        if any(w.id == workstream.id for w in current):
            return False
        save_workstreams(project_root, [*current, workstream])
    return True


def load_workstreams(project_root: Path) -> list[Workstream]:
    path = _require(state_dir(project_root) / "workstreams.yml")
    with path.open("r", encoding="utf-8") as f:
        data = _yaml.load(f)
    return [Workstream.model_validate(w) for w in data.get("workstreams", [])]


def append_work_package(project_root: Path, wp: WorkPackage) -> None:
    path = state_dir(project_root) / "work-packages.jsonl"
    line = json.dumps(wp.model_dump(mode="json"), separators=(",", ":"))
    with _wp_lock(project_root):
        with path.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    _ledger_created(project_root, wp)


def _ledger_created(project_root: Path, wp: WorkPackage) -> None:
    ledger.try_append(project_root, "wp.created", actor=wp.created_by, wp_id=wp.id, data={
        "title": wp.title, "tier": int(wp.tier.value), "executor": wp.executor_persona,
        "deliverable": wp.deliverable_id, "autonomy": wp.autonomy.value,
        "risk": wp.risk, "sensitive": wp.sensitive, "phase": wp.phase,
    })


def load_work_packages(project_root: Path) -> list[WorkPackage]:
    path = state_dir(project_root) / "work-packages.jsonl"
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            out.append(WorkPackage.model_validate_json(line))
    return out


def next_wp_id(project_root: Path) -> str:
    existing = load_work_packages(project_root)
    if not existing:
        return "WP-0001"
    max_n = max(int(wp.id.split("-")[1]) for wp in existing)
    return f"WP-{max_n + 1:04d}"


def append_work_package_with_new_id(
    project_root: Path,
    wp_partial: dict,
) -> WorkPackage:
    """Allocate a new sequential WP id and append atomically.

    Accepts every WorkPackage field *except* ``id``; the id is assigned inside
    a lock (``locking.file_lock``, 60 second timeout) on ``work-packages.jsonl.lock`` so that parallel
    CLI invocations never collide.

    Returns the fully-constructed :class:`WorkPackage` (including its new id).
    """
    jsonl_path = state_dir(project_root) / "work-packages.jsonl"
    lock_path = jsonl_path.with_suffix(".jsonl.lock")
    with file_lock(lock_path):
        wp_id = next_wp_id(project_root)
        wp = WorkPackage(id=wp_id, **wp_partial)
        line = json.dumps(wp.model_dump(mode="json"), separators=(",", ":"))
        with jsonl_path.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    _ledger_created(project_root, wp)
    return wp


def update_wp_state(
    project_root: Path,
    wp_id: str,
    new_state: WPState,
    *,
    by: str,
    event: str,
    at: str | None = None,
    failure: bool = False,
) -> WorkPackage:
    """Mutate a WP's state by appending a history event; rewrite the JSONL line.

    Set ``failure=True`` when the transition records a failed execution attempt
    (dispatch error, code-review reject, failed apply, failed tests, QA fail).
    It increments ``wp.failures``, which drives Debug SME escalation. Pass it
    only for genuine attempt failures — inflating the count escalates work that
    was never actually tried.

    Returns the updated WorkPackage.
    """
    from datetime import datetime, timezone

    explicit_at = at
    path = state_dir(project_root) / "work-packages.jsonl"
    with _wp_lock(project_root):
        # `at` (when the caller did not pin one) and `seq_hint` are both taken
        # here, inside the lock, right before the write — not before it was
        # requested. A command that waited for this lock must not stamp an
        # earlier time than events that landed in the ledger while it waited
        # (WP-0081 rework 2, R2). `seq_hint` is the ledger's own head seq at
        # this moment: a plain integer, so a stepped-back clock or a verdict
        # recorded in the same second cannot make a stale approval look fresh
        # again. It is independent of `at`, including when a caller pins `at`
        # for a backfill or migration.
        at = explicit_at or datetime.now(timezone.utc).isoformat(timespec="seconds")
        head = ledger.head(project_root)
        seq_hint = head["seq"] if head else 0
        lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
        out_lines: list[str] = []
        updated: WorkPackage | None = None
        from_state: str | None = None
        for raw in lines:
            if not raw.strip():
                continue
            wp = WorkPackage.model_validate_json(raw)
            if wp.id == wp_id:
                from_state = wp.state.value
                wp = wp.model_copy(update={
                    "state": new_state,
                    "history": [*wp.history, WPHistoryEvent(
                        at=at, by=by, event=event, to=new_state.value, seq_hint=seq_hint)],
                    "failures": wp.failures + 1 if failure else wp.failures,
                })
                updated = wp
            out_lines.append(json.dumps(wp.model_dump(mode="json"), separators=(",", ":")))
        if updated is None:
            raise KeyError(f"WP {wp_id} not found")
        _atomic_write(path, "\n".join(out_lines) + "\n")
    ledger.try_append(project_root, "wp.state", actor=by, wp_id=wp_id, at=at, data={
        "from": from_state, "to": new_state.value, "event": event, "failure": failure,
    })

    # Auto-mirror hook (WP-0017): push to GitHub after every state change if
    # the project opts in. Mirror failures must NOT propagate — log and continue.
    try:
        config = load_config(project_root)
        if config.github.enabled and config.github.auto_push_on_state_change:
            import build_platform.github_mirror as _mirror  # noqa: PLC0415
            _mirror.push_all(project_root, dry_run=False)
    except Exception as exc:  # noqa: BLE001
        print(f"[build-platform] auto-mirror push failed (non-fatal): {exc}",
              file=sys.stderr)

    return updated


def load_wp_state(project_root: Path) -> dict[str, WorkPackage]:
    """Derived view: current state of every WP."""
    return {wp.id: wp for wp in load_work_packages(project_root)}


# Fields safe to edit post-creation. Excludes id, created_by, created_at,
# state, history — those have their own transition paths.
_EDITABLE_FIELDS = {
    "title", "workstream", "deliverable_id", "tier", "executor_persona",
    "spec", "spec_files", "acceptance", "depends_on", "consult", "autonomy",
    "risk", "sensitive", "phase", "gates", "approve_before_start",
}


def update_work_package_fields(
    project_root: Path,
    wp_id: str,
    updates: dict,
    *,
    by: str,
    event: str,
    at: str | None = None,
) -> WorkPackage:
    """Edit one or more editable fields of an existing WP.

    Appends a single history event describing the edit. Returns the updated WP.
    Raises ValueError for non-editable keys, KeyError if wp_id is not found.
    The values in ``updates`` are fixed before the lock is taken; an edit that
    builds its new value from the current package (append to the spec, add to
    a list) must use :func:`edit_work_package` instead.
    """
    disallowed = set(updates) - _EDITABLE_FIELDS
    if disallowed:
        raise ValueError(
            f"Cannot edit fields: {sorted(disallowed)}. "
            f"Editable fields: {sorted(_EDITABLE_FIELDS)}."
        )
    return edit_work_package(project_root, wp_id, lambda _wp: (updates, event), by=by, at=at)


def edit_work_package(
    project_root: Path,
    wp_id: str,
    plan: Callable[[WorkPackage], tuple[dict, str]],
    *,
    by: str,
    at: str | None = None,
) -> WorkPackage:
    """Read the package, build the edit from it and write it, all under one lock.

    ``plan(current_wp)`` returns ``(updates, history_event_text)``. It runs with
    the work-package lock held and sees the package as it is right now, so two
    parallel edits that each add to the same field both land. ``plan`` may
    raise; nothing is written then. It must not take the work-package lock.
    """
    from datetime import datetime, timezone

    at = at or datetime.now(timezone.utc).isoformat(timespec="seconds")
    path = state_dir(project_root) / "work-packages.jsonl"
    with _wp_lock(project_root):
        lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
        out_lines: list[str] = []
        updated: WorkPackage | None = None
        fields: list[str] = []
        event = ""
        for raw in lines:
            if not raw.strip():
                continue
            wp = WorkPackage.model_validate_json(raw)
            if wp.id == wp_id:
                updates, event = plan(wp)
                disallowed = set(updates) - _EDITABLE_FIELDS
                if disallowed:
                    raise ValueError(
                        f"Cannot edit fields: {sorted(disallowed)}. "
                        f"Editable fields: {sorted(_EDITABLE_FIELDS)}."
                    )
                fields = sorted(updates)
                payload = dict(updates)
                payload["history"] = [*wp.history, WPHistoryEvent(at=at, by=by, event=event)]
                wp = wp.model_copy(update=payload)
                updated = wp
            out_lines.append(json.dumps(wp.model_dump(mode="json"), separators=(",", ":")))
        if updated is None:
            raise KeyError(f"WP {wp_id} not found")
        _atomic_write(path, "\n".join(out_lines) + "\n")
    ledger.try_append(project_root, "wp.edited", actor=by, wp_id=wp_id, at=at, data={
        "fields": fields, "event": event,
    })
    return updated


def save_config(project_root: Path, config: Config) -> None:
    path = state_dir(project_root) / "config.yml"
    with path.open("w", encoding="utf-8") as f:
        _yaml.dump(config.model_dump(mode="json"), f)


def load_config(project_root: Path) -> Config:
    path = _require(state_dir(project_root) / "config.yml")
    with path.open("r", encoding="utf-8") as f:
        return Config.model_validate(_yaml.load(f))
