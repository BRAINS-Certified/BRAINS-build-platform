"""`bbp` — one entry point for every Build Platform command.

Every command is also runnable as ``python -m build_platform.cli.<name>``;
this group exists so skills and people can type ``bbp dispatch --wp WP-0001``.
"""
import click

from build_platform import __version__
from build_platform.locking import LockTimeoutError
from build_platform.cli.complete import complete_cmd
from build_platform.cli.dashboard import dashboard_cmd
from build_platform.cli.decision import decision_cmd
from build_platform.cli.dispatch import dispatch_cmd
from build_platform.cli.dispatch_apply import apply_cmd
from build_platform.cli.dispatch_reject import reject_cmd
from build_platform.cli.gate import gate_group
from build_platform.cli.govern import govern_group
from build_platform.cli.init import init_cmd
from build_platform.cli.loop import loop_cmd
from build_platform.cli.package import package_cmd
from build_platform.cli.phase import phase_group
from build_platform.cli.scrum import scrum_cmd
from build_platform.cli.status import status_cmd
from build_platform.cli.submit import submit_cmd
from build_platform.cli.transition import transition_cmd


class _BbpGroup(click.Group):
    """Show a stuck lock as a plain error (no traceback) and exit 1."""

    def invoke(self, ctx):
        try:
            return super().invoke(ctx)
        except LockTimeoutError as exc:
            raise click.ClickException(str(exc)) from None


@click.group(cls=_BbpGroup, context_settings={"help_option_names": ["-h", "--help"]})
@click.version_option(__version__, prog_name="bbp")
def cli():
    """BRAINS Build Platform: governed, agent-run delivery and support."""


for _cmd in (init_cmd, package_cmd, dispatch_cmd, apply_cmd, reject_cmd, submit_cmd,
             complete_cmd, transition_cmd, status_cmd, dashboard_cmd, decision_cmd,
             scrum_cmd, loop_cmd, gate_group, govern_group, phase_group):
    cli.add_command(_cmd)


def _add_optional(module: str, attr: str) -> None:
    """Register a command whose module may be absent in a partial install."""
    try:
        mod = __import__(f"build_platform.cli.{module}", fromlist=[attr])
        cli.add_command(getattr(mod, attr))
    except (ImportError, AttributeError):
        pass


for _module, _attr in (
    ("support", "support_group"), ("console", "console_cmd"),
    ("portfolio", "portfolio_group"), ("persona", "persona_group"),
    ("mirror", "mirror_group"), ("timeline", "timeline_cmd"),
    ("triage", "triage_cmd"), ("package_edit", "edit_cmd"),
    ("schedule_scrum", "schedule_scrum_cmd"),
    ("dispatch_request_changes", "request_changes_cmd"),
    ("facts", "facts_group"), ("adopt", "adopt_cmd"),
):
    _add_optional(_module, _attr)


if __name__ == "__main__":
    cli()
