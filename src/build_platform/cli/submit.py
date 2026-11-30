"""`submit` — an executor hands finished work over for review.

Used after a subagent (tier-2 SME, or the tier-1 mechanic) has edited files.
Checks the change stayed inside the work package's declared files, optionally
runs the project's tests, moves the WP to `in_review`, and writes the audit
entry. Gate verdicts and `complete` follow.
"""
import json
import shlex
from fnmatch import fnmatch
import subprocess
import time
from datetime import datetime, timezone

import click

from build_platform.audit import AuditEntry, write_audit
from build_platform.cli._common import emit, fail, resolve_root
from build_platform.git_utils import changed_files, is_git_repo
from build_platform.paths import STATE_DIR_NAME
from build_platform.render_dashboard import render_dashboard
from build_platform.schemas import WPState
from build_platform.state import load_config, load_wp_state, update_wp_state


_GLOB_CHARS = set("*?[")


def in_scope(path: str, patterns: list[str]) -> bool:
    """True if `path` is covered by a WP's files: exact path, a directory
    (entry ending in `/`), or a glob (`docs/debt/*.md`)."""
    for pat in patterns:
        if path == pat:
            return True
        if pat.endswith("/") and path.startswith(pat):
            return True
        if _GLOB_CHARS & set(pat) and fnmatch(path, pat):
            return True
    return False


def _sha(path) -> str | None:
    import hashlib  # noqa: PLC0415
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
    except OSError:
        return None


_STARTED = {WPState.DISPATCHED, WPState.IN_REVIEW, WPState.BLOCKED, WPState.DONE}


def scope_check(root_path, wp, declared_changed: list[str],
                ignore: list[str] | None = None, others: list | None = None) -> dict:
    """Compare what changed with what the WP said it would touch.

    A file counts as changed by this WP if it is uncommitted and differs from
    its content when the WP was dispatched. Changes that sit inside another
    started WP's files are that package's business (several packages can run in
    one working tree); they are reported, not refused.
    """
    if is_git_repo(root_path):
        before: dict[str, str | None] = {}
        legacy_before: set[str] = set()
        baseline = root_path / STATE_DIR_NAME / "runs" / wp.id / "baseline.json"
        if baseline.exists():
            data = json.loads(baseline.read_text(encoding="utf-8"))
            before = data.get("hashes") or {}
            legacy_before = set(data.get("changed_before") or [])
        changed = []
        for f in changed_files(root_path):
            if f.startswith(STATE_DIR_NAME + "/") or f in legacy_before:
                continue
            if f in before and before[f] == _sha(root_path / f):
                continue
            changed.append(f)
        source = "git"
    else:
        changed = list(declared_changed)
        source = "declared"
    changed = [f for f in changed if not any(fnmatch(f, pat) for pat in (ignore or []))]
    allowed = list(wp.spec_files)
    mine, outside, elsewhere = [], [], {}
    for f in sorted(changed):
        if not allowed or in_scope(f, allowed):
            mine.append(f)
            continue
        owner = next((o.id for o in (others or [])
                      if o.id != wp.id and o.state in _STARTED and in_scope(f, o.spec_files)), None)
        if owner:
            elsewhere[f] = owner
        else:
            outside.append(f)
    return {"source": source, "changed": mine, "outside_scope": outside,
            "other_packages": elsewhere}


@click.command("submit")
@click.option("--root", type=click.Path(file_okay=False), default=None)
@click.option("--wp", "wp_id", required=True)
@click.option("--by", default=None, help="Persona that did the work (default: the WP's executor).")
@click.option("--model", default="", help="Model the executor ran on, for the audit entry.")
@click.option("--file", "files", multiple=True, help="File changed (repeatable; used outside git).")
@click.option("--notes", default="")
@click.option("--no-test", is_flag=True, help="Skip the project's test command.")
@click.option("--test-timeout", type=int, default=600, show_default=True)
@click.option("--allow-out-of-scope", is_flag=True,
              help="Accept changes outside the WP's files. Logged as an override.")
@click.option("--json", "as_json", is_flag=True)
def submit_cmd(root, wp_id, by, model, files, notes, no_test, test_timeout,
               allow_out_of_scope, as_json):
    """Hand a dispatched work package over for review."""
    root_path = resolve_root(root)
    config = load_config(root_path)
    wps = load_wp_state(root_path)
    if wp_id not in wps:
        fail(f"WP {wp_id} not found", as_json)
    wp = wps[wp_id]
    if wp.state != WPState.DISPATCHED:
        fail(f"WP {wp_id} is in state {wp.state.value}, expected 'dispatched'", as_json)
    by = by or wp.executor_persona
    start = time.monotonic()

    scope = scope_check(root_path, wp, list(files), config.project.scope_ignore,
                        others=list(wps.values()))
    if scope["outside_scope"]:
        if not allow_out_of_scope:
            fail(f"{wp_id} changed files outside its scope: {scope['outside_scope']}. "
                 "Revert them, add them to the WP with package-edit, or re-run with "
                 "--allow-out-of-scope (logged as an override).",
                 as_json, 4, outside_scope=scope["outside_scope"])
        from build_platform import gates  # noqa: PLC0415
        gates.record_override(root_path, wp_id, by=by,
                              reason=f"out-of-scope files accepted: {scope['outside_scope']}",
                              skipped=["scope"])

    tests_run: list[tuple[str, str]] = []
    if not no_test and config.project.test_command:
        try:
            proc = subprocess.run(shlex.split(config.project.test_command), cwd=root_path,
                                  capture_output=True, text=True, timeout=test_timeout)
            outcome = "pass" if proc.returncode == 0 else f"fail (exit {proc.returncode})"
            tail = (proc.stdout + proc.stderr)[-2000:]
        except subprocess.TimeoutExpired:
            outcome, tail = f"timeout after {test_timeout}s", ""
        except FileNotFoundError as exc:
            outcome, tail = f"could not run: {exc}", ""
        tests_run.append((config.project.test_command, outcome))
        if outcome != "pass":
            # A test run that fails or times out is a failed attempt and counts
            # toward Debug SME escalation; a test command that could not start
            # is environmental and does not.
            update_wp_state(root_path, wp_id, WPState.BLOCKED, by=by,
                            event=f"tests failed at submit: {outcome}",
                            failure=not outcome.startswith("could not run"))
            write_audit(root_path, AuditEntry(
                wp_id=wp.id, timestamp=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                persona=by, model=model or "unknown", tier=int(wp.tier.value),
                runtime_seconds=time.monotonic() - start, result="tests_failed",
                inputs_read=wp.spec_files, outputs_written=scope["changed"],
                tests_run=tests_run, notes=tail,
            ))
            render_dashboard(root_path)
            fail(f"Tests did not pass ({outcome}); {wp_id} is blocked.", as_json, 5,
                 test_output_tail=tail)

    update_wp_state(root_path, wp_id, WPState.IN_REVIEW, by=by,
                    event=f"submitted for review ({len(scope['changed'])} file(s) changed)")
    write_audit(root_path, AuditEntry(
        wp_id=wp.id, timestamp=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        persona=by, model=model or "unknown", tier=int(wp.tier.value),
        runtime_seconds=time.monotonic() - start, result="submitted",
        inputs_read=wp.spec_files, outputs_written=scope["changed"],
        tests_run=tests_run, notes=notes,
    ))
    from build_platform import gates  # noqa: PLC0415
    required = gates.required_gates(wp, config)
    render_dashboard(root_path)
    payload = {"ok": True, "wp_id": wp_id, "new_state": "in_review", "scope": scope,
               "tests": tests_run, "required_gates": required}
    emit(payload, as_json,
         f"{wp_id} submitted for review. Gates needed: {', '.join(required)}.")


if __name__ == "__main__":
    submit_cmd()
