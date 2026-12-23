"""Daemon settings are honored or refused, never accepted and ignored."""

import pytest
from typer.testing import CliRunner

from blocksd import daemon
from blocksd.cli.app import app
from blocksd.config.loader import load_config
from blocksd.config.schema import DaemonConfig
from blocksd.protocol.constants import API_MODE_PING_TIMEOUT_MS
from blocksd.topology.device_group import TICK_INTERVAL

TIMEOUT = API_MODE_PING_TIMEOUT_MS / 1000
PINGS = ("ping_interval_master", "ping_interval_dna")


def write(tmp_path, body):
    path = tmp_path / "config.toml"
    path.write_text(f"[daemon]\n{body}\n")
    return path


@pytest.mark.parametrize("name", PINGS)
def test_longest_ping_interval_survives_one_lost_ping(name):
    longest = 2.3
    assert getattr(DaemonConfig.model_validate({name: longest}), name) == longest
    assert 2 * (longest + TICK_INTERVAL) <= TIMEOUT
    with pytest.raises(ValueError, match=name):
        DaemonConfig.model_validate({name: longest + 0.01})


@pytest.mark.parametrize("name", ["scan_interval", *PINGS])
@pytest.mark.parametrize("value", ["0", "-1.0", "0.1", "5.1", "nan", "inf", '"fast"'])
def test_unusable_interval_is_refused_with_its_file_and_name(tmp_path, name, value):
    path = write(tmp_path, f"{name} = {value}")
    with pytest.raises(ValueError, match=name) as refused:
        load_config(path)
    assert str(path) in str(refused.value)


def test_run_reports_a_refused_setting_without_starting(tmp_path, monkeypatch):
    def start(_config):
        raise AssertionError("daemon must not start with a refused setting")

    monkeypatch.setattr(daemon, "start", start)
    path = write(tmp_path, "ping_interval_dna = 5.0")
    result = CliRunner().invoke(app, ["run", "--config", str(path)])
    assert result.exit_code == 1
    assert "ping_interval_dna: Input should be less than or equal to 2.3" in result.output


def test_files_with_the_removed_timeout_still_load(tmp_path):
    path = write(tmp_path, "api_ping_timeout = 6.0\nscan_interval = 2.0")
    config = load_config(path)
    assert config.scan_interval == 2.0
    assert not hasattr(config, "api_ping_timeout")


@pytest.mark.parametrize(
    "text", ["[daemon]\nscan_interval = ", "[daemon]\nscan_interval = 99.0", "daemon = 5"]
)
def test_device_commands_name_an_unusable_config_file(tmp_path, monkeypatch, text):
    path = tmp_path / "config.toml"
    path.write_text(text)
    monkeypatch.setattr("blocksd.config.loader.config_paths", lambda: [path])
    result = CliRunner().invoke(app, ["--socket", str(tmp_path / "none.sock"), "status"])
    assert result.exit_code == 1
    assert isinstance(result.exception, SystemExit)
    assert result.output.startswith("Error: ")
    assert str(path) in result.output
