"""`console` — render the Build Console (one HTML page, no server needed)."""
import json
from pathlib import Path

import click

from build_platform import console
from build_platform.cli._common import resolve_root


@click.command("console")
@click.option("--root", type=click.Path(file_okay=False), default=None)
@click.option("--out", type=click.Path(dir_okay=False), default=None,
              help="Where to write the page (default: .brains-build/dashboards/console.html).")
@click.option("--portfolio", is_flag=True,
              help="One page covering every project in the portfolio registry.")
@click.option("--json", "as_json", is_flag=True, help="Print the data instead of writing HTML.")
def console_cmd(root, out, portfolio, as_json):
    """Write the Build Console: delivery, governance, support and team on one page."""
    out_path = Path(out).resolve() if out else None
    if portfolio:
        if as_json:
            click.echo(json.dumps(console.collect_portfolio()))
            return
        click.echo(str(console.render_portfolio_console(out=out_path)))
        return
    root_path = resolve_root(root)
    if as_json:
        click.echo(json.dumps(console.collect(root_path)))
        return
    click.echo(str(console.render_console(root_path, out_path)))


if __name__ == "__main__":
    console_cmd()
