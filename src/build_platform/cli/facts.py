"""`facts` — standing facts every brief in the project includes.

Things the packager knows that each executor and reviewer also needs: which
repos are live, which are public, naming rules, what "latest run" means here.
Kept in `.brains-build/facts.md`; every change is recorded in the ledger.
"""
from pathlib import Path

import click

from build_platform import ledger
from build_platform.cli._common import emit, fail, resolve_root
from build_platform.paths import state_dir


def facts_path(root_path: Path) -> Path:
    return state_dir(root_path) / "facts.md"


def _record(root_path: Path, by: str | None, action: str) -> dict:
    path = facts_path(root_path)
    return ledger.append(root_path, "facts.updated", actor=by, data={
        "action": action, "file": "facts.md", "file_sha256": ledger.sha256_file(path)})


@click.group("facts")
def facts_group():
    """Standing facts included in every work-package brief."""


@facts_group.command("add")
@click.argument("text")
@click.option("--root", type=click.Path(file_okay=False), default=None)
@click.option("--by", default=None, help="Who is adding it (default: BBP_ACTOR or the OS user).")
@click.option("--json", "as_json", is_flag=True)
def add_cmd(text, root, by, as_json):
    """Add one fact."""
    root_path = resolve_root(root)
    if not text.strip():
        fail("The fact is empty.", as_json, 2)
    path = facts_path(root_path)
    current = path.read_text(encoding="utf-8") if path.exists() else ""
    path.write_text(current.rstrip("\n") + ("\n" if current.strip() else "")
                    + f"- {text.strip()}\n", encoding="utf-8")
    rec = _record(root_path, by, "add")
    emit({"ok": True, "ledger_seq": rec["seq"]}, as_json, f"Fact added (ledger #{rec['seq']}).")


@facts_group.command("set")
@click.option("--file", "source", required=True, type=click.Path(exists=True, dir_okay=False),
              help="Markdown file whose content replaces the standing facts.")
@click.option("--root", type=click.Path(file_okay=False), default=None)
@click.option("--by", default=None)
@click.option("--json", "as_json", is_flag=True)
def set_cmd(source, root, by, as_json):
    """Replace the standing facts with the content of a file."""
    root_path = resolve_root(root)
    facts_path(root_path).write_text(
        Path(source).read_text(encoding="utf-8").strip() + "\n", encoding="utf-8")
    rec = _record(root_path, by, "set")
    emit({"ok": True, "ledger_seq": rec["seq"]}, as_json,
         f"Standing facts replaced (ledger #{rec['seq']}).")


@facts_group.command("show")
@click.option("--root", type=click.Path(file_okay=False), default=None)
@click.option("--json", "as_json", is_flag=True)
def show_cmd(root, as_json):
    """Print the standing facts."""
    path = facts_path(resolve_root(root))
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    emit({"ok": True, "facts": text}, as_json, text or "No standing facts yet.")
