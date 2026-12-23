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

from blocksd.api import commands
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
            DeviceInfo(
                1,
                0,
                "LKB1",
                BlockType.LUMI_KEYS,
                battery_level=92,
                battery_charging=True,
                ready=True,
            )
        ]

    @property
    def devices(self) -> list[DeviceInfo]:
        return self.connected

    def announce_topology(self) -> None:
        for callback in self.on_topology_changed:
            callback(Topology(self.connected, []))

    def announce_removed(self, device: DeviceInfo) -> None:
        for callback in self.on_device_removed:
            callback(device)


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
def service(monkeypatch, tmp_path):
    """Replace the service manager, browser and runtime directory for every companion."""
    fake = Mock(state=ServiceState.STOPPED)
    monkeypatch.setattr(app, "service_state", lambda: fake.state)
    monkeypatch.setattr(app, "control_service", fake.control)
    monkeypatch.setattr(app.webbrowser, "open", fake.browse)
    monkeypatch.setattr(app, "_RECONNECT_SECONDS", 0.01)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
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
    await asyncio.wait({task})
    # A reader that outlived this test would query the real service manager.
    for thread in threading.enumerate():
        if thread.name == "blocksd-tray":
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


async def test_menu_follows_the_daemon_and_its_devices(
    companion, host, service, socket_path, tmp_path
):
    await host.shows("blocksd offline", "start service")
    assert (await host.item())["IconName"].value == "blocksd-offline"

    manager = Manager()
    (lumi,) = manager.connected
    service.state = ServiceState.RUNNING
    async with daemon(manager, socket_path):
        await host.shows("blocksd online", "LUMI Keys Block  92% charging", "stop service")
        item = await host.item()
        assert item["IconName"].value == "blocksd"
        icons = Path(item["IconThemePath"].value)
        # Periodic cleaning of /tmp must not reach the icons of a running tray.
        assert icons.parent == tmp_path
        assert (icons / "blocksd.svg").read_text().startswith("<svg")

        lumi.ready = False
        manager.announce_removed(lumi)
        manager.announce_topology()
        await host.shows("LUMI Keys Block  not answering")
        manager.connected = []
        manager.announce_removed(lumi)
        await host.shows("no devices connected")
        lumi.battery_level, lumi.battery_charging, lumi.ready = 41, False, True
        manager.connected = [lumi]
        manager.announce_topology()
        await host.shows("LUMI Keys Block  41%")

    service.state = ServiceState.STOPPED
    await host.shows("blocksd offline", "start service")

    service.state = ServiceState.RUNNING
    async with daemon(manager, socket_path):
        await host.shows("blocksd online", "LUMI Keys Block  41%", "restart service")


async def test_block_that_leaves_one_connection_but_not_another_stays_listed(
    companion, host, service, socket_path
):
    manager = Manager()
    (lumi,) = manager.connected
    async with daemon(manager, socket_path):
        await host.shows("LUMI Keys Block  92% charging")
        lumi.battery_level = 50
        manager.announce_removed(lumi)
        await host.shows("LUMI Keys Block  50% charging")


async def test_offline_menu_follows_installing_and_removing_the_service(companion, host, service):
    await host.shows("start service")
    service.state = ServiceState.MISSING
    await host.shows("service not installed")
    service.state = ServiceState.STOPPED
    await host.shows("start service")


async def test_system_without_systemd_is_reported_once(companion, host, monkeypatch, caplog):
    query = Mock(side_effect=FileNotFoundError("systemctl"))
    monkeypatch.setattr(app, "service_state", query)
    await host.shows("service not installed")
    async with asyncio.timeout(5):
        while query.call_count < 5:  # noqa: ASYNC110
            await asyncio.sleep(0.01)
    reports = [record for record in caplog.records if "Cannot query" in record.getMessage()]
    assert len(reports) == 1


async def test_unreadable_device_record_is_a_lost_connection_not_a_frozen_menu(
    companion, host, service, socket_path, monkeypatch
):
    manager = Manager()
    async with daemon(manager, socket_path):
        await host.shows("blocksd online")
        with monkeypatch.context() as patch:
            patch.setattr(commands, "_device_to_dict", lambda _device: {"uid": 1})
            manager.announce_topology()
            await host.shows("blocksd offline")
        await host.shows("blocksd online", "LUMI Keys Block  92% charging")


async def test_reader_failure_ends_the_companion_instead_of_freezing_it(
    companion, host, service, monkeypatch
):
    monkeypatch.setattr(app, "service_state", Mock(side_effect=ZeroDivisionError))
    with pytest.raises(ZeroDivisionError):
        async with asyncio.timeout(5):
            await companion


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


async def test_start_shows_progress_until_the_daemon_is_online(
    companion, host, service, socket_path, monkeypatch
):
    await host.shows("start service")
    shown = []
    show = sni.Menu.show

    def record(menu, sections):
        shown.append({row.label for section in sections for row in section})
        show(menu, sections)

    monkeypatch.setattr(sni.Menu, "show", record)
    # Long enough that the daemon is ready well before the next connection attempt.
    monkeypatch.setattr(app, "_RECONNECT_SECONDS", 0.3)
    release = threading.Event()
    service.control.side_effect = lambda _verb: release.wait(5)
    await host.click("start service")
    await host.shows("starting service")
    async with daemon(Manager(), socket_path):
        service.state = ServiceState.RUNNING
        release.set()
        await host.shows("blocksd online", "stop service")
    begun = next(i for i, labels in enumerate(shown) if "starting service" in labels)
    online = next(
        i for i, labels in enumerate(shown) if {"blocksd online", "stop service"} <= labels
    )
    assert all("starting service" in labels for labels in shown[begun:online])


async def test_service_that_starts_without_answering_is_a_failed_start(companion, host, service):
    def control(_verb):
        service.state = ServiceState.RUNNING

    service.control.side_effect = control
    await host.click("start service")
    await host.shows("start failed", "restart service", "stop service")


QUIT_DURING_ACTION = """
import asyncio, sys, time
from pathlib import Path
from blocksd.cli.install import ServiceState
from blocksd.tray import app
app.service_state = lambda: ServiceState.STOPPED
app.control_service = lambda _verb: time.sleep(60)
asyncio.run(app.run(Path(sys.argv[1])))
"""


@pytest.mark.parametrize("end", ["quit tray", "sigterm"])
async def test_ending_during_a_service_action_is_immediate(host, socket_path, end):
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-c", QUIT_DURING_ACTION, str(socket_path)
    )
    try:
        assert await host.registered() == sni.BUS_NAME
        await host.click("start service")
        await host.shows("starting service")
        if end == "sigterm":
            process.terminate()
        else:
            await host.click(end)
        async with asyncio.timeout(5):
            assert await process.wait() == 0
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()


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
