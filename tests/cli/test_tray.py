"""Starting the tray where it cannot run explains what to do."""

import subprocess
import sys

import pytest
from typer.testing import CliRunner

from blocksd.cli import tray
from blocksd.cli.app import app


def test_missing_extra_names_the_install_command(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tray.sys, "platform", "linux")
    monkeypatch.setattr(tray, "find_spec", lambda _name: None)
    result = CliRunner().invoke(app, ["tray"])
    assert result.exit_code == 1
    assert "uv tool install 'blocksd[tray]'" in result.output


def test_other_platforms_are_told_the_tray_is_linux_only(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tray.sys, "platform", "darwin")
    result = CliRunner().invoke(app, ["tray"])
    assert result.exit_code == 1
    assert "Linux only" in result.output


@pytest.mark.skipif(sys.platform != "linux", reason="the tray supports Linux only")
def test_missing_desktop_session_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/nonexistent/bus")
    result = CliRunner().invoke(app, ["tray"])
    assert result.exit_code == 1
    assert "Cannot reach the desktop session" in result.output


def test_other_commands_do_not_load_the_tray() -> None:
    code = (
        "import sys, blocksd.cli.app; "
        "sys.exit(any(name.partition('.')[0] == 'dbus_fast' or name.startswith('blocksd.tray') "
        "for name in sys.modules))"
    )
    subprocess.run([sys.executable, "-c", code], check=True)  # noqa: S603
