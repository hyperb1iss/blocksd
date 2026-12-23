"""Start the optional desktop tray companion."""

from __future__ import annotations

import asyncio
import sys
from importlib.util import find_spec

import typer

from blocksd.cli.app import app


@app.command()
def tray(ctx: typer.Context) -> None:
    """Show blocksd in the Linux system tray."""
    if sys.platform != "linux":
        typer.echo("Error: The tray supports Linux only.", err=True)
        raise typer.Exit(1)
    if find_spec("dbus_fast") is None:
        typer.echo(
            "Error: The tray is an optional extra. Install it with: uv tool install 'blocksd[tray]'",
            err=True,
        )
        raise typer.Exit(1)

    from dbus_fast.errors import AuthError, InvalidAddressError

    from blocksd.tray.app import AlreadyRunningError, run

    try:
        asyncio.run(run(ctx.find_root().obj))
    except AlreadyRunningError:
        typer.echo("The blocksd tray is already running.")
    except (AuthError, InvalidAddressError, OSError) as exc:
        typer.echo(f"Error: Cannot reach the desktop session: {exc}", err=True)
        raise typer.Exit(1) from exc
