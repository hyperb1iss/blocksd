"""Connect the daemon and its service to the desktop tray."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import signal
import tempfile
import threading
import webbrowser
from dataclasses import replace
from importlib import resources
from pathlib import Path
from typing import TYPE_CHECKING, Any

from blocksd.cli.client import ClientError, DaemonClient
from blocksd.cli.install import ServiceState, control_service, service_state
from blocksd.tray import sni
from blocksd.tray.state import Action, Daemon, Device, State, apply_event, headline, menu

if TYPE_CHECKING:
    from collections.abc import Coroutine, Generator

    from dbus_fast.aio import MessageBus

log = logging.getLogger(__name__)

_ICON = "blocksd"
_ICON_OFFLINE = "blocksd-offline"
_RECONNECT_SECONDS = 1.0


class AlreadyRunningError(Exception):
    """Another companion owns the tray item in this session."""


def watch_daemon(socket: Path | None, stopped: threading.Event) -> Generator[Daemon]:
    """Yield the daemon's state on every change, across restarts, until stopped."""
    reported = ""
    while not stopped.is_set():
        try:
            with DaemonClient(socket) as client:
                client.request("subscribe", events=["device", "topology"])
                dashboard = client.request("ping").get("web_url")
                records = client.request("discover")["devices"]
                devices = tuple(Device.from_wire(record) for record in records)
                daemon = Daemon(True, dashboard, devices, _service())
                reported = ""
                yield daemon
                for event in client.events():
                    daemon = replace(daemon, devices=apply_event(daemon.devices, event))
                    yield daemon
        # A config file that cannot be read stops the daemon as well.
        except (ClientError, OSError, ValueError) as exc:
            if stopped.is_set():
                return
            if str(exc) != reported:
                reported = str(exc)
                log.warning("%s", reported)
                yield Daemon(service=_service())
        stopped.wait(_RECONNECT_SECONDS)


def _service() -> ServiceState:
    try:
        return service_state()
    except (OSError, RuntimeError) as exc:
        log.warning("Cannot query the blocksd service: %s", exc)
        return ServiceState.MISSING


class Companion:
    """Own the state on the event loop and answer menu clicks."""

    def __init__(self, bus: MessageBus, icons: Path) -> None:
        self._bus = bus
        self._state = State()
        self._tasks: set[asyncio.Task[None]] = set()
        self.menu = sni.Menu(self.act)
        self.item = sni.Item(icons, _ICON_OFFLINE, headline(self._state))
        self.menu.show(menu(self._state))

    def observe(self, daemon: Daemon) -> None:
        state = replace(self._state, daemon=daemon)
        if daemon.online != self._state.daemon.online:
            state = replace(state, failed=None)
        self._show(state)

    def act(self, action: Action) -> None:
        if action is Action.QUIT:
            # The desktop still waits for a reply to this click.
            asyncio.get_running_loop().call_soon(self._bus.disconnect)
        elif action is Action.DASHBOARD:
            if url := self._state.daemon.dashboard:
                self._start(asyncio.to_thread(_open, url))
        elif self._state.pending is None:
            self._show(replace(self._state, pending=action, failed=None))
            self._start(self._control(action))

    async def _control(self, action: Action) -> None:
        failed = None
        try:
            await asyncio.to_thread(control_service, action)
        except (OSError, RuntimeError) as exc:
            log.warning("%s", exc)
            failed = action
        self._show(replace(self._state, pending=None, failed=failed))

    def _start(self, work: Coroutine[Any, Any, None]) -> None:
        task = asyncio.create_task(work)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def _show(self, state: State) -> None:
        self._state = state
        self.menu.show(menu(state))
        self.item.show(_ICON if state.daemon.online else _ICON_OFFLINE, headline(state))


def _open(url: str) -> None:
    if not webbrowser.open(url):
        log.warning("No browser could open %s", url)


def _write_icons(directory: Path) -> None:
    """Derive the offline icon from the one shipped logo."""
    logo = resources.files("blocksd.tray").joinpath("blocksd.svg").read_text()
    (directory / f"{_ICON}.svg").write_text(logo)
    (directory / f"{_ICON_OFFLINE}.svg").write_text(logo.replace("<svg ", '<svg opacity="0.4" ', 1))


async def run(socket: Path | None = None) -> None:
    """Show the companion until the user quits it or the session ends."""
    loop = asyncio.get_running_loop()
    with tempfile.TemporaryDirectory(prefix="blocksd-tray-") as directory:
        icons = Path(directory)
        _write_icons(icons)
        async with sni.session() as bus:
            companion = Companion(bus, icons)
            if not await sni.claim(bus, companion.item, companion.menu):
                raise AlreadyRunningError
            for sig in (signal.SIGINT, signal.SIGTERM):
                loop.add_signal_handler(sig, bus.disconnect)
            stopped = threading.Event()

            def follow() -> None:
                # The loop closes underneath this thread when the user quits.
                with contextlib.suppress(RuntimeError):
                    for daemon in watch_daemon(socket, stopped):
                        loop.call_soon_threadsafe(companion.observe, daemon)

            threading.Thread(target=follow, name="tray-daemon", daemon=True).start()
            registration = asyncio.create_task(sni.stay_registered(bus))
            try:
                await bus.wait_for_disconnect()
            finally:
                stopped.set()
                registration.cancel()
