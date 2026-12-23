"""Daemon ownership and failure supervision without MIDI hardware."""

import asyncio
from unittest.mock import AsyncMock, Mock

import pytest

from blocksd import daemon
from blocksd.config.presets import PresetStore
from blocksd.config.schema import DaemonConfig


@pytest.fixture
async def runtime(monkeypatch, tmp_path):
    manager = Mock()
    for name in (
        "on_device_added",
        "on_device_removed",
        "on_topology_changed",
        "on_touch_event",
        "on_button_event",
        "on_config_changed",
    ):
        setattr(manager, name, [])
    manager.run = AsyncMock()
    api = Mock(start=AsyncMock(), stop=AsyncMock())
    web = Mock(start=AsyncMock(), stop=AsyncMock())
    monkeypatch.setattr(daemon, "TopologyManager", Mock(return_value=manager))
    monkeypatch.setattr(daemon, "ApiServer", Mock(return_value=api))
    monkeypatch.setattr(daemon, "WebServer", Mock(return_value=web))
    monkeypatch.setattr(daemon, "PresetStore", lambda: PresetStore(tmp_path / "presets.json"))
    monkeypatch.setattr(daemon, "setup_logging", Mock())
    monkeypatch.setattr(daemon.sdnotify, "watchdog_usec", Mock(return_value=None))
    for name in ("ready", "status", "stopping"):
        monkeypatch.setattr(daemon.sdnotify, name, Mock())
    loop = asyncio.get_running_loop()
    monkeypatch.setattr(loop, "add_signal_handler", Mock())
    monkeypatch.setattr(loop, "remove_signal_handler", Mock())
    return manager, api, web, loop


async def test_partial_startup_unwinds_servers_and_signals(runtime):
    _, api, web, loop = runtime
    web.start.side_effect = OSError("address in use")
    with pytest.raises(OSError, match="address in use"):
        await daemon.run_daemon(DaemonConfig())
    api.stop.assert_awaited_once()
    web.stop.assert_awaited_once()
    assert loop.remove_signal_handler.call_count == 2


async def test_transports_share_preset_owner_and_cleanup_callbacks(runtime, monkeypatch):
    manager, api, web, _ = runtime
    api_factory = Mock(return_value=api)
    web_factory = Mock(return_value=web)
    monkeypatch.setattr(daemon, "ApiServer", api_factory)
    monkeypatch.setattr(daemon, "WebServer", web_factory)
    with pytest.raises(RuntimeError, match="stopped unexpectedly"):
        await daemon.run_daemon(
            DaemonConfig(web_port=9018, web_allowed_origins=["example-app://app"])
        )
    unix_options = api_factory.call_args.kwargs
    web_options = web_factory.call_args.kwargs
    assert unix_options["presets"] is web_options["presets"]
    assert unix_options["web_url"] == "http://127.0.0.1:9018"
    assert web_options["allowed_origins"] == ("example-app://app",)
    assert not manager.on_config_changed
    assert len(manager.on_device_removed) == 1  # Only the daemon logging callback remains.


async def test_configured_timing_reaches_the_topology_manager(runtime, monkeypatch):
    manager_factory = Mock(return_value=runtime[0])
    monkeypatch.setattr(daemon, "TopologyManager", manager_factory)
    config = DaemonConfig(scan_interval=0.7, ping_interval_master=1.1, ping_interval_dna=0.5)
    with pytest.raises(RuntimeError, match="stopped unexpectedly"):
        await daemon.run_daemon(config)
    manager_factory.assert_called_once_with(
        scan_interval=0.7, master_ping_interval=1.1, dna_ping_interval=0.5
    )


@pytest.mark.parametrize("problem", ["corrupt", "directory", "unreadable"])
async def test_bad_presets_do_not_stop_device_services(
    runtime, monkeypatch, tmp_path, caplog, problem
):
    manager, api, web, loop = runtime
    path = tmp_path / "presets.json"
    if problem == "directory":
        path.mkdir()
    else:
        path.write_text("broken")
    if problem == "unreadable":
        monkeypatch.setattr(daemon, "PresetStore", Mock(side_effect=PermissionError("unreadable")))
    monkeypatch.setattr(daemon, "presets_path", lambda: path)
    api_factory = Mock(return_value=api)
    web_factory = Mock(return_value=web)
    monkeypatch.setattr(daemon, "ApiServer", api_factory)
    monkeypatch.setattr(daemon, "WebServer", web_factory)
    manager.run.side_effect = asyncio.Event().wait
    monkeypatch.setattr(
        daemon.sdnotify,
        "ready",
        Mock(side_effect=lambda: loop.add_signal_handler.call_args.args[1]()),
    )
    async with asyncio.timeout(2):
        await daemon.run_daemon(DaemonConfig())
    manager.run.assert_awaited_once()
    api.start.assert_awaited_once()
    web.start.assert_awaited_once()
    assert api_factory.call_args.kwargs["presets"] is None
    assert web_factory.call_args.kwargs["presets"] is None
    assert "Presets disabled" in caplog.text and str(path) in caplog.text
    if problem == "directory":
        assert path.is_dir()
    else:
        assert path.read_text() == "broken"


async def test_shutdown_accepts_watchdog_completion(runtime, monkeypatch):
    manager, api, web, loop = runtime
    manager.run.side_effect = asyncio.Event().wait
    monkeypatch.setattr(daemon.sdnotify, "watchdog_usec", Mock(return_value=1_000_000))
    monkeypatch.setattr(daemon.sdnotify, "watchdog", Mock())
    # A signal before the first heartbeat lets both shutdown tasks complete together.
    monkeypatch.setattr(
        daemon.sdnotify,
        "ready",
        Mock(side_effect=lambda: loop.add_signal_handler.call_args.args[1]()),
    )
    async with asyncio.timeout(2):
        await daemon.run_daemon(DaemonConfig())
    api.stop.assert_awaited_once()
    web.stop.assert_awaited_once()


async def test_shutdown_does_not_hide_manager_failure(runtime, monkeypatch):
    manager, _, _, loop = runtime
    manager.run.side_effect = RuntimeError("scan failed")
    monkeypatch.setattr(
        daemon.sdnotify,
        "ready",
        Mock(side_effect=lambda: loop.add_signal_handler.call_args.args[1]()),
    )
    with pytest.raises(RuntimeError, match="scan failed"):
        await daemon.run_daemon(DaemonConfig())
    assert loop.remove_signal_handler.call_count == 2


@pytest.mark.parametrize("failure", [RuntimeError("scan failed"), None])
async def test_manager_exit_is_supervised(runtime, failure):
    manager, api, web, _ = runtime
    manager.run.side_effect = failure
    with pytest.raises(RuntimeError, match=r"scan failed|stopped unexpectedly"):
        async with asyncio.timeout(2):
            await daemon.run_daemon(DaemonConfig())
    api.stop.assert_awaited_once()
    web.stop.assert_awaited_once()


async def test_cancellation_joins_manager_and_releases_servers(runtime):
    manager, api, web, _ = runtime
    started = asyncio.Event()
    cleaned = asyncio.Event()

    async def run():
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            cleaned.set()

    manager.run.side_effect = run
    task = asyncio.create_task(daemon.run_daemon(DaemonConfig()))
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert cleaned.is_set()
    api.stop.assert_awaited_once()
    web.stop.assert_awaited_once()
