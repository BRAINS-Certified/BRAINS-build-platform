"""Tamper-evident ledger: one hash-chained JSONL file per project.

Every change that matters for governance (work-package state, gate verdicts,
approvals, overrides, decisions, support events) appends one record to
``.brains-build/ledger.jsonl``. Each record carries the SHA-256 of the record
before it, so editing or deleting any earlier line breaks the chain and
``verify`` reports where.

The chain proves the file was not altered *after the fact*. It does not stop
someone with write access from rewriting the whole file; commit the ledger to
git (or run ``govern anchor``) so the head hash is also held somewhere else.
"""
from __future__ import annotations

import getpass
import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

import filelock

from build_platform.locking import file_lock
from build_platform.paths import state_dir

LEDGER_NAME = "ledger.jsonl"
GENESIS = "0" * 64


def ledger_path(project_root: Path) -> Path:
    return state_dir(project_root) / LEDGER_NAME


def _lock(project_root: Path) -> filelock.FileLock:
    return file_lock(str(ledger_path(project_root)) + ".lock")


def _canonical(record: dict[str, Any]) -> bytes:
    body = {k: v for k, v in record.items() if k != "hash"}
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def record_hash(record: dict[str, Any]) -> str:
    return hashlib.sha256(_canonical(record)).hexdigest()


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def current_actor() -> str:
    """Who is acting, for records that have no explicit ``by``.

    ``BBP_ACTOR`` wins (set it in CI or by an orchestrating session); otherwise
    the operating-system user.
    """
    explicit = os.environ.get("BBP_ACTOR")
    if explicit:
        return explicit
    try:
        return f"user:{getpass.getuser()}"
    except Exception:  # noqa: BLE001 - no login name in some containers
        return "user:unknown"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def iter_records(project_root: Path) -> Iterator[dict[str, Any]]:
    path = ledger_path(project_root)
    if not path.exists():
        return
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                yield json.loads(line)


def load_records(project_root: Path) -> list[dict[str, Any]]:
    return list(iter_records(project_root))


def _tail(path: Path) -> dict[str, Any] | None:
    """Last record, read from the end of the file so appends stay cheap."""
    if not path.exists() or path.stat().st_size == 0:
        return None
    with path.open("rb") as f:
        f.seek(0, os.SEEK_END)
        pos = f.tell()
        chunk = b""
        while pos > 0:
            step = min(4096, pos)
            pos -= step
            f.seek(pos)
            chunk = f.read(step) + chunk
            lines = [ln for ln in chunk.split(b"\n") if ln.strip()]
            if len(lines) > 1 or (pos == 0 and lines):
                return json.loads(lines[-1])
    return None


def append(
    project_root: Path,
    kind: str,
    *,
    actor: str | None = None,
    wp_id: str | None = None,
    data: dict[str, Any] | None = None,
    at: str | None = None,
) -> dict[str, Any]:
    """Append one record and return it (including its ``seq`` and ``hash``)."""
    path = ledger_path(project_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    with _lock(project_root):
        last = _tail(path)
        record: dict[str, Any] = {
            "seq": (last["seq"] + 1) if last else 1,
            "at": at or _now(),
            "actor": actor or current_actor(),
            "kind": kind,
            "wp_id": wp_id,
            "data": data or {},
            "prev": last["hash"] if last else GENESIS,
        }
        record["hash"] = record_hash(record)
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, separators=(",", ":"), ensure_ascii=False) + "\n")
    return record


def try_append(project_root: Path, kind: str, **kwargs: Any) -> dict[str, Any] | None:
    """``append`` for call sites where the ledger must never block the work.

    State writes call this: a full disk or a locked file should not lose a
    work-package update. The failure is reported on stderr, and ``verify``
    reports the work-package history event that has no ledger record.
    """
    try:
        return append(project_root, kind, **kwargs)
    except Exception as exc:  # noqa: BLE001
        import sys

        reason = str(exc)
        # "Free the lock" is only the right next step for an actual lock
        # timeout. Any other failure (a full disk, a permission error, ...)
        # is not fixed by freeing a lock, and telling someone to do that is
        # misleading (WP-0081 rework 2, R7).
        if isinstance(exc, filelock.Timeout):
            reason = (f"the ledger lock {exc.lock_file} stayed held for the whole wait "
                      f"(a stuck bbp command is probably holding it)")
            next_step = "Free the lock, then run"
        else:
            next_step = "Fix the problem above, then run"
        print(f"[build-platform] The change was saved, but its ledger record ({kind}) was NOT "
              f"written: {reason}. Do not run the command again: the change itself is already "
              f"saved, and running it again would repeat it. {next_step} "
              f"`bbp govern verify` to see what has no ledger record.", file=sys.stderr)
        return None


def head(project_root: Path) -> dict[str, Any] | None:
    return _tail(ledger_path(project_root))


def unrecorded_history(project_root: Path) -> list[dict[str, Any]]:
    """Work-package history events that have no ledger record.

    Every state change and edit appends one history event to the package and
    one record (``wp.state`` or ``wp.edited``) to the ledger, with the same
    time, actor and event text. An event with no matching record means the
    ledger write failed (for example a stuck lock) after the package was saved.
    Each item has ``wp_id``, ``at``, ``by``, ``event``, ``kind``
    (``"edit"`` for edits, ``"state"`` for everything else), ``to`` (the
    state a state-change gap moved the WP to, or ``None`` for an edit or for
    history written before WP-0081 rework 2) and ``seq_hint`` (the ledger's
    own head seq when the event was written, or ``None`` for the same reason).

    The package file is read first, then the ledger, because the ledger record
    is written after the package: a command running at this moment can only
    make this report shorter, never invent a gap.
    """
    wp_path = state_dir(project_root) / "work-packages.jsonl"
    if not wp_path.exists():
        return []
    packages: list[dict[str, Any]] = []
    for line in wp_path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            packages.append(json.loads(line))
    recorded: dict[tuple[Any, Any, Any, Any], int] = {}
    for rec in iter_records(project_root):
        if rec.get("kind") in ("wp.state", "wp.edited"):
            key = (rec.get("wp_id"), rec.get("at"), rec.get("actor"),
                   (rec.get("data") or {}).get("event"))
            recorded[key] = recorded.get(key, 0) + 1
    missing: list[dict[str, Any]] = []
    for wp in packages:
        for ev in wp.get("history") or []:
            key = (wp.get("id"), ev.get("at"), ev.get("by"), ev.get("event"))
            if recorded.get(key, 0) > 0:
                recorded[key] -= 1
                continue
            text = ev.get("event") or ""
            missing.append({"wp_id": wp.get("id"), "at": ev.get("at"), "by": ev.get("by"),
                            "event": text,
                            "kind": "edit" if text.startswith("edit:") else "state",
                            "to": ev.get("to"), "seq_hint": ev.get("seq_hint")})
    return missing


def acknowledged_gap_keys(project_root: Path) -> set[tuple[Any, Any, Any]]:
    """``(wp_id, at, event)`` of every gap a person has acknowledged."""
    keys: set[tuple[Any, Any, Any]] = set()
    for rec in iter_records(project_root):
        if rec.get("kind") == "gap.acknowledged":
            data = rec.get("data") or {}
            keys.add((rec.get("wp_id"), data.get("at"), data.get("event")))
    return keys


def acknowledge_gap(
    project_root: Path, *, wp_id: str, at: str, event: str, by: str, reason: str
) -> dict[str, Any]:
    """Record that a named person has seen and accepted one specific gap.

    This never removes or rewrites anything and never restores a dropped
    verdict: it only adds a ``gap.acknowledged`` record naming the missing
    event, so `govern verify` and `govern status` can stop treating it as a
    new, unexplained problem while still listing it as an acknowledged gap.
    Raises ``ValueError`` if no current gap matches, or if ``by`` is not a
    named person.
    """
    if not by.startswith("user:"):
        raise ValueError("Acknowledging a gap needs a named person: use --by user:<name>.")
    match = next(
        (g for g in unrecorded_history(project_root)
         if g["wp_id"] == wp_id and g["at"] == at and g["event"] == event),
        None,
    )
    if match is None:
        raise ValueError(
            f"No unrecorded history event for {wp_id} at {at} with that exact text. "
            "Run `bbp govern verify` to see the gaps as they are right now."
        )
    return append(project_root, "gap.acknowledged", actor=by, wp_id=wp_id, data={
        "at": at, "event": event, "original_by": match["by"], "reason": reason,
    })


def verify(project_root: Path) -> dict[str, Any]:
    """Walk the chain and re-hash every file the ledger vouches for.

    Returns ``{"ok", "records", "head", "problems": [...]}``. A problem is a
    dict with ``seq``, ``type`` and ``detail``.
    """
    problems: list[dict[str, Any]] = []
    prev = GENESIS
    expected_seq = 1
    count = 0
    last_hash: str | None = None
    file_hashes: dict[str, tuple[int, str]] = {}

    path = ledger_path(project_root)
    if path.exists():
        with path.open("r", encoding="utf-8") as f:
            for lineno, line in enumerate(f, start=1):
                if not line.strip():
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError as exc:
                    problems.append({"seq": None, "type": "unreadable",
                                     "detail": f"line {lineno}: {exc.msg}"})
                    break
                count += 1
                seq = rec.get("seq")
                if seq != expected_seq:
                    problems.append({"seq": seq, "type": "sequence",
                                     "detail": f"expected seq {expected_seq}, found {seq}"})
                if rec.get("prev") != prev:
                    problems.append({"seq": seq, "type": "chain",
                                     "detail": "previous-hash does not match the record before it"})
                if record_hash(rec) != rec.get("hash"):
                    problems.append({"seq": seq, "type": "content",
                                     "detail": "record content does not match its hash"})
                prev = rec.get("hash", "")
                last_hash = prev
                expected_seq = (seq or expected_seq) + 1
                fh = (rec.get("data") or {}).get("file_sha256")
                fp = (rec.get("data") or {}).get("file")
                if fh and fp:
                    file_hashes[fp] = (seq, fh)

    sd = state_dir(project_root)
    for rel, (seq, digest) in file_hashes.items():
        target = sd / rel
        if not target.exists():
            problems.append({"seq": seq, "type": "file-missing",
                             "detail": f"{rel} is recorded in the ledger but no longer exists"})
        elif sha256_file(target) != digest:
            problems.append({"seq": seq, "type": "file-changed",
                             "detail": f"{rel} was changed after it was recorded"})

    unrecorded = unrecorded_history(project_root)
    acked = acknowledged_gap_keys(project_root)
    unrecorded_out: list[dict[str, Any]] = []
    for item in unrecorded:
        is_acked = (item["wp_id"], item["at"], item["event"]) in acked
        unrecorded_out.append({**item, "acknowledged": is_acked})
        if not is_acked:
            problems.append({"seq": None, "type": "unrecorded", "detail": (
                f"{item['wp_id']} history event at {item['at']} by {item['by']} "
                f"({item['event'][:80]!r}) has no ledger record")})

    return {"ok": not problems, "records": count, "head": last_hash,
            "files_checked": len(file_hashes), "problems": problems,
            "unrecorded": unrecorded_out}


def records_for_wp(project_root: Path, wp_id: str) -> list[dict[str, Any]]:
    return [r for r in iter_records(project_root) if r.get("wp_id") == wp_id]
