"""The companion against a private session bus, a tray host and the real API server.

No test reaches the desktop, the user's service manager or MIDI hardware.
"""

import asyncio
import contextlib
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from unittest.mock import Mock
from xml.etree import ElementTree

import pytest

if sys.platform != "linux":
    pytest.skip("the tray supports Linux only", allow_module_level=True)

from dbus_fast import Message, MessageType, Variant
from dbus_fast.aio import MessageBus
from dbus_fast.annotations import DBusStr
from dbus_fast.service import ServiceInterface, dbus_method

from blocksd.api.server import ApiServer
from blocksd.cli.install import ServiceState
from blocksd.device.models import BlockType, DeviceInfo, Topology
from blocksd.topology.manager import TopologyManager
from blocksd.tray import app, sni
from blocksd.tray.state import Action, Row

URL = "http://127.0.0.1:9140"
BUS_CONFIG = """<busconfig>
  <type>session</type>
  <listen>unix:tmpdir=/tmp</listen>
  <policy context="default">
    <allow send_destination="*"/>
    <allow receive_sender="*"/>
    <allow own="*"/>
  </policy>
</busconfig>"""


class Manager(TopologyManager):
    """Connected devices without MIDI ports."""

    def __init__(self) -> None:
        super().__init__()
        self.connected = [
            DeviceInfo(1, 0, "LKB1", BlockType.LUMI_KEYS, battery_level=92, battery_charging=True)
        ]

    @property
    def devices(self) -> list[DeviceInfo]:
        return self.connected


class Watcher(ServiceInterface):
    """The registration half of a tray host."""

    def __init__(self) -> None:
        super().__init__(sni.WATCHER)
        self.items: asyncio.Queue[str] = asyncio.Queue()

    @dbus_method("RegisterStatusNotifierItem")
    def register(self, service: DBusStr) -> None:
        self.items.put_nowait(service)


class Host:
    """Read and click the menu the way a desktop does."""

    def __init__(self, bus: MessageBus) -> None:
        self.bus = bus
        self.watcher = Watcher()
        bus.export("/StatusNotifierWatcher", self.watcher)

    async def appear(self) -> None:
        await self.bus.request_name(sni.WATCHER)

    async def vanish(self) -> None:
        await self.bus.release_name(sni.WATCHER)

    async def registered(self) -> str:
        async with asyncio.timeout(5):
            return await self.watcher.items.get()

    async def call(self, path: str, interface: str, member: str, signature: str, *body) -> list:
        reply = await self.bus.call(
            Message(
                destination=sni.BUS_NAME,
                path=path,
                interface=interface,
                member=member,
                signature=signature,
                body=list(body),
            )
        )
        assert reply.message_type is MessageType.METHOD_RETURN, reply.body
        return reply.body

    async def menu(self) -> dict[str, int]:
        body = await self.call(
            sni.MENU_PATH, "com.canonical.dbusmenu", "GetLayout", "iias", 0, -1, []
        )
        children = [child.value for child in body[1][2]]
        return {props["label"].value: row for row, props, _ in children if "label" in props}

    async def shows(self, *labels: str) -> dict[str, int]:
        """Wait until every label is in the menu."""
        async with asyncio.timeout(5):
            while not set(labels) <= set(rows := await self.menu()):  # noqa: ASYNC110
                await asyncio.sleep(0.01)
        return rows

    async def click(self, label: str) -> None:
        row = (await self.shows(label))[label]
        await self.call(
            sni.MENU_PATH,
            "com.canonical.dbusmenu",
            "Event",
            "isvu",
            row,
            "clicked",
            Variant("i", 0),
            0,
        )

    async def item(self) -> dict[str, Variant]:
        body = await self.call(
            sni.ITEM_PATH,
            "org.freedesktop.DBus.Properties",
            "GetAll",
            "s",
            "org.kde.StatusNotifierItem",
        )
        return body[0]


@pytest.fixture
def session_bus(monkeypatch, tmp_path):
    executable = shutil.which("dbus-daemon")
    if executable is None:
        pytest.skip("dbus-daemon is not installed")
    config = tmp_path / "bus.conf"
    config.write_text(BUS_CONFIG)
    read, write = os.pipe()
    command = [executable, f"--config-file={config}", "--nofork", f"--print-address={write}"]
    with subprocess.Popen(command, pass_fds=[write]) as process:  # noqa: S603
        os.close(write)
        with open(read) as address:
            monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", address.readline().strip())
        yield process
        process.terminate()


@pytest.fixture
def service(monkeypatch):
    """Replace the service manager and the browser for every companion."""
    fake = Mock(state=ServiceState.STOPPED)
    monkeypatch.setattr(app, "service_state", lambda: fake.state)
    monkeypatch.setattr(app, "control_service", fake.control)
    monkeypatch.setattr(app.webbrowser, "open", fake.browse)
    monkeypatch.setattr(app, "_RECONNECT_SECONDS", 0.01)
    return fake


@pytest.fixture
def socket_path():
    with tempfile.TemporaryDirectory(prefix="blocksd-tray-test-", dir="/tmp") as directory:
        yield Path(directory) / "api.sock"


@pytest.fixture
async def host(session_bus):
    host = Host(await MessageBus().connect())
    await host.appear()
    yield host
    host.bus.disconnect()
    with contextlib.suppress(EOFError):
        await host.bus.wait_for_disconnect()


@pytest.fixture
async def companion(host, service, socket_path):
    task = asyncio.create_task(app.run(socket_path))
    assert await host.registered() == sni.BUS_NAME
    yield task
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task
    # A follower that outlived this test would query the real service manager.
    for thread in threading.enumerate():
        if thread.name == "tray-daemon":
            await asyncio.to_thread(thread.join, 5)
            assert not thread.is_alive()


@contextlib.asynccontextmanager
async def daemon(manager, socket_path):
    server = ApiServer(manager, socket_path, web_url=URL)
    await server.start()
    try:
        yield server
    finally:
        await server.stop()


async def test_menu_follows_the_daemon_and_its_devices(companion, host, service, socket_path):
    await host.shows("blocksd offline", "start service")
    assert (await host.item())["IconName"].value == "blocksd-offline"

    manager = Manager()
    service.state = ServiceState.RUNNING
    async with daemon(manager, socket_path):
        await host.shows("blocksd online", "LUMI Keys Block  92% charging", "stop service")
        item = await host.item()
        assert item["IconName"].value == "blocksd"
        icon = Path(item["IconThemePath"].value) / "blocksd.svg"
        assert icon.read_text().startswith("<svg")

        lumi = manager.connected.pop()
        for callback in manager.on_device_removed:
            callback(lumi)
        await host.shows("no devices connected")
        lumi.battery_level, lumi.battery_charging = 41, False
        manager.connected.append(lumi)
        for callback in manager.on_topology_changed:
            callback(Topology([lumi], []))
        await host.shows("LUMI Keys Block  41%")

    service.state = ServiceState.STOPPED
    await host.shows("blocksd offline", "start service")

    service.state = ServiceState.RUNNING
    async with daemon(manager, socket_path):
        await host.shows("blocksd online", "LUMI Keys Block  41%", "restart service")


async def test_quitting_leaves_the_daemon_serving(companion, host, service, socket_path):
    async with daemon(Manager(), socket_path):
        await host.shows("blocksd online")
        await host.click("quit tray")
        async with asyncio.timeout(5):
            await companion
        reader, writer = await asyncio.open_unix_connection(str(socket_path))
        writer.write(b'{"type":"ping"}\n')
        assert b'"pong"' in await reader.readline()
        writer.close()
        await writer.wait_closed()
    service.control.assert_not_called()


async def test_opening_the_dashboard_uses_the_address_the_daemon_reports(
    companion, host, service, socket_path
):
    async with daemon(Manager(), socket_path):
        await host.click("open dashboard")
        async with asyncio.timeout(5):
            while not service.browse.called:  # noqa: ASYNC110
                await asyncio.sleep(0.01)
    service.browse.assert_called_once_with(URL)
    service.control.assert_not_called()


async def test_service_action_shows_progress_and_failure(companion, host, service):
    release = threading.Event()

    def control(_verb):
        release.wait(5)
        raise RuntimeError("Job for blocksd.service failed.")

    service.control.side_effect = control
    row = (await host.shows("start service"))["start service"]
    click = [row, "clicked", Variant("i", 0), 0]
    await host.call(
        sni.MENU_PATH, "com.canonical.dbusmenu", "EventGroup", "a(isvu)", [click, click]
    )
    assert "start service" not in await host.shows("starting service")
    release.set()
    await host.shows("start failed", "start service")
    service.control.assert_called_once_with("start")


async def test_second_companion_does_not_replace_the_first(companion, host, socket_path):
    with pytest.raises(app.AlreadyRunningError):
        await app.run(socket_path)
    await host.shows("blocksd offline")


async def test_item_registers_again_when_the_tray_returns(companion, host):
    await host.vanish()
    await host.appear()
    assert await host.registered() == sni.BUS_NAME


async def test_companion_ends_with_the_session(companion, session_bus):
    session_bus.terminate()
    async with asyncio.timeout(5):
        await companion


def test_click_on_a_menu_that_just_changed_keeps_its_meaning():
    act = Mock()
    menu = sni.Menu(act)
    stop, start = Row("stop service", Action.STOP), Row("start service", Action.START)
    menu.show([[stop]])
    (old,) = menu._layout
    menu.show([[start]])
    (new,) = menu._layout
    assert old != new
    menu._handle(old, "clicked")
    act.assert_called_once_with(Action.STOP)


def test_offline_icon_is_the_shipped_logo_dimmed(tmp_path):
    app._write_icons(tmp_path)
    logo = ElementTree.parse(tmp_path / "blocksd.svg").getroot()  # noqa: S314
    offline = ElementTree.parse(tmp_path / "blocksd-offline.svg").getroot()  # noqa: S314
    assert "opacity" not in logo.attrib
    assert offline.attrib.pop("opacity") == "0.4"
    assert ElementTree.tostring(offline) == ElementTree.tostring(logo)


def test_underscores_in_device_names_are_not_access_keys():
    menu = sni.Menu(Mock())
    menu.show([[Row("my_block  50%")]])
    (row,) = menu._layout
    assert menu._properties(row, ["label"]) == {"label": Variant("s", "my__block  50%")}
