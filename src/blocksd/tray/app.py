"""Connect the daemon and its service to the desktop tray."""

from __future__ import annotations

import asyncio
import concurrent.futures
import functools
import logging
import os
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
from blocksd.tray.state import Action, Daemon, Device, State, headline, menu

if TYPE_CHECKING:
    from collections.abc import Callable, Coroutine, Generator

    from dbus_fast.aio import MessageBus

log = logging.getLogger(__name__)

_ICON = "blocksd"
_ICON_OFFLINE = "blocksd-offline"
_RECONNECT_SECONDS = 1.0


class AlreadyRunningError(Exception):
    """Another companion owns the tray item in this session."""


def watch_daemon(socket: Path | None, stopped: threading.Event) -> Generator[Daemon]:
    """Yield the daemon's state on every event, or on every retry while it is offline."""
    reported = ""
    while not stopped.is_set():
        try:
            with DaemonClient(socket) as client:
                client.request("subscribe", events=["device", "topology"])
                dashboard = client.request("ping").get("web_url")
                devices = _devices(client)
                reported = ""
                yield Daemon(True, dashboard, devices, _service())
                # An event describes one USB connection. Only the full list says
                # whether a Block that left it still answers on another.
                for _ in client.events():
                    yield Daemon(True, dashboard, _devices(client), _service())
        except ClientError as exc:
            if stopped.is_set():
                return
            if str(exc) != reported:
                reported = str(exc)
                log.warning("%s", reported)
            yield Daemon(service=_service())
        stopped.wait(_RECONNECT_SECONDS)


def _devices(client: DaemonClient) -> tuple[Device, ...]:
    try:
        records = client.request("discover")["devices"]
        return tuple(Device.from_wire(record) for record in records)
    except (AttributeError, KeyError, TypeError) as exc:
        raise ClientError(f"The daemon sent a device list this tray cannot read: {exc!r}") from exc


def _service() -> ServiceState:
    try:
        return service_state()
    except (OSError, RuntimeError) as exc:
        _warn_once(f"Cannot query the blocksd service: {exc}")
        return ServiceState.MISSING


@functools.cache
def _warn_once(message: str) -> None:
    """Log a condition that every retry would otherwise repeat."""
    log.warning("%s", message)


def _perform(action: Action) -> ServiceState:
    control_service(action)
    return _service()


def _in_thread[T](work: Callable[..., T], *args: object) -> asyncio.Future[T]:
    """Run blocking work without delaying exit, which asyncio.to_thread would."""
    result: concurrent.futures.Future[T] = concurrent.futures.Future()
    result.set_running_or_notify_cancel()

    def run() -> None:
        try:
            result.set_result(work(*args))
        except Exception as exc:  # noqa: BLE001 - raised again where it is awaited
            result.set_exception(exc)

    threading.Thread(target=run, name="blocksd-tray", daemon=True).start()
    return asyncio.wrap_future(result)


class Companion:
    """Own the state on the event loop and answer menu clicks."""

    def __init__(self, bus: MessageBus, icons: Path) -> None:
        self._bus = bus
        self._state = State()
        self._observed = asyncio.Event()
        self._tasks: set[asyncio.Task[None]] = set()
        self.menu = sni.Menu(self.act)
        self.item = sni.Item(icons, _ICON_OFFLINE, headline(self._state))
        self.menu.show(menu(self._state))

    def observe(self, daemon: Daemon) -> None:
        state = replace(self._state, daemon=daemon)
        wanted_online = state.failed is not Action.STOP
        if daemon.online != self._state.daemon.online and daemon.online is wanted_online:
            state = replace(state, failed=None)
        self._show(state)
        self._observed.set()

    def act(self, action: Action) -> None:
        if action is Action.QUIT:
            # The desktop still waits for a reply to this click.
            asyncio.get_running_loop().call_soon(self._bus.disconnect)
        elif action is Action.DASHBOARD:
            if url := self._state.daemon.dashboard:
                self._start(self._open(url))
        elif self._state.pending is None:
            self._show(replace(self._state, pending=action, failed=None))
            self._start(self._control(action))

    async def _open(self, url: str) -> None:
        if not await _in_thread(webbrowser.open, url):
            log.warning("No browser could open %s", url)

    async def _control(self, action: Action) -> None:
        failed = None
        try:
            service = await _in_thread(_perform, action)
        except (OSError, RuntimeError) as exc:
            log.warning("%s", exc)
            failed = action
        else:
            daemon = replace(self._state.daemon, service=service)
            self._show(replace(self._state, daemon=daemon))
            if action is not Action.STOP and not await self._comes_online():
                log.warning("The service started, but the daemon does not answer.")
                failed = action
        self._show(replace(self._state, pending=None, failed=failed))

    async def _comes_online(self) -> bool:
        """Whether the daemon answers now that systemd reports it ready."""
        # A check that was under way can predate the start, so the second decides.
        for _ in range(2):
            if self._state.daemon.online:
                break
            self._observed.clear()
            await self._observed.wait()
        return self._state.daemon.online

    def _start(self, work: Coroutine[Any, Any, None]) -> None:
        task = asyncio.create_task(work)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def _show(self, state: State) -> None:
        self._state = state
        self.menu.show(menu(state))
        self.item.show(_ICON if state.daemon.online else _ICON_OFFLINE, headline(state))


def _write_icons(directory: Path) -> None:
    """Derive the offline icon from the one shipped logo."""
    logo = resources.files("blocksd.tray").joinpath("blocksd.svg").read_text()
    (directory / f"{_ICON}.svg").write_text(logo)
    (directory / f"{_ICON_OFFLINE}.svg").write_text(logo.replace("<svg ", '<svg opacity="0.4" ', 1))


async def run(socket: Path | None = None) -> None:
    """Show the companion until the user quits it or the session ends."""
    loop = asyncio.get_running_loop()
    # Periodic cleaning of /tmp would take the icons from a long-running tray.
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    with tempfile.TemporaryDirectory(prefix="blocksd-tray-", dir=runtime) as directory:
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
                for daemon in watch_daemon(socket, stopped):
                    try:
                        loop.call_soon_threadsafe(companion.observe, daemon)
                    except RuntimeError:
                        if loop.is_closed():
                            return
                        raise

            reader = _in_thread(follow)
            registration = asyncio.create_task(sni.stay_registered(bus))
            session_end = asyncio.create_task(bus.wait_for_disconnect())
            try:
                # A reader that fails ends the companion; a frozen menu would lie.
                ended = {reader, session_end}
                done, _ = await asyncio.wait(ended, return_when=asyncio.FIRST_COMPLETED)
                for future in done:
                    future.result()
            finally:
                stopped.set()
                reader.cancel()
                registration.cancel()
