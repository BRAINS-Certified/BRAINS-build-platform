"""Small helpers shared by the CLI commands."""
import json
import sys
from pathlib import Path

import click

from build_platform.paths import find_brains_build_root


def resolve_root(root: str | None) -> Path:
    return Path(root).resolve() if root else find_brains_build_root()


def fail(msg: str, as_json: bool, code: int = 1, **extra) -> None:
    payload = {"error": msg, **extra}
    click.echo(json.dumps(payload) if as_json else f"Error: {msg}", err=True)
    sys.exit(code)


def emit(payload: dict, as_json: bool, human: str) -> None:
    click.echo(json.dumps(payload) if as_json else human)
