"""A listed device that cannot take commands says so, to clients and in the log."""

from __future__ import annotations

import asyncio
import json
import logging
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any
from unittest.mock import Mock

import pytest

from blocksd.api.server import ApiServer
from blocksd.config.presets import PresetService, PresetStore
from blocksd.protocol.constants import BitSize, DeviceCommand, MessageFromHost
from blocksd.protocol.packing import Packed7BitReader
from blocksd.topology import device_group, manager as manager_module
from blocksd.topology.detector import MidiPortPair
from blocksd.topology.device_group import (
    API_PING_TIMEOUT,
    MAX_TOPOLOGY_REQUESTS,
    TICK_INTERVAL,
    DeviceGroup,
    GroupState,
)
from blocksd.topology.manager import TopologyManager
from tests.topology.test_device_group import (
    MockMidiConnection,
    _build_ack_packet,
    _build_serial_response,
    _build_topology_packet,
)
from tests.topology.test_timing import AnsweringTransport

if TYPE_CHECKING:
    from pathlib import Path

KEYBOARD = "LKB0000000000001"
LIGHTPAD = "LPM0000000000002"
SERIALS = [KEYBOARD, LIGHTPAD]


class Rig:
    """A USB keyboard with a Lightpad on its DNA edge, driven by a controlled clock."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.now = 1000.0
        monkeypatch.setattr(device_group, "time", SimpleNamespace(monotonic=lambda: self.now))
        self.answering = {KEYBOARD, LIGHTPAD}
        self.topology_answers = True
        self.commands: list[tuple[str, int]] = []
        self.connection = MockMidiConnection()
        self.group = DeviceGroup(self.connection)
        self.manager = TopologyManager()
        for name in ("device_added", "device_removed", "topology_changed"):
            setattr(self.group, f"on_{name}", getattr(self.manager, f"on_{name}"))
        self.manager._groups["usb"] = Mock(group=self.group)
        self.server = ApiServer(self.manager)
        self.server._attach_events()
        self.events: dict[str, asyncio.Queue[dict[str, Any]]] = {}
        for category in ("device", "topology"):
            self.events[category] = asyncio.Queue()
            self.server._broadcaster.subscribe(self.events[category], {category})
        self.group._handle_serial_response(_build_serial_response(KEYBOARD))
        self.group._send_topology_request()
        self._answer()

    def _answer(self) -> None:
        sent, self.connection.sent[:] = list(self.connection.sent), []
        for packet in sent:
            reader = Packed7BitReader(packet[6:-2])
            if reader.read_bits(BitSize.MESSAGE_TYPE) != MessageFromHost.DEVICE_COMMAND:
                continue
            command = reader.read_bits(BitSize.DEVICE_COMMAND)
            serial = SERIALS[packet[5]]
            self.commands.append((serial, command))
            if command == DeviceCommand.REQUEST_TOPOLOGY:
                if self.topology_answers:
                    self.group._process_message(_build_topology_packet(SERIALS, [(0, 0, 1, 0)]))
            elif command != DeviceCommand.END_API_MODE and serial in self.answering:
                self.group._process_message(_build_ack_packet(packet[5]))

    def advance(self, seconds: float) -> None:
        for _ in range(round(seconds / TICK_INTERVAL)):
            self.now += TICK_INTERVAL
            self.group._lifecycle_timer(self.now)
            self._answer()

    def request(self, kind: str) -> dict[str, bool]:
        response, _ = self.server._handle_json(
            json.dumps({"type": kind}).encode(), asyncio.Queue(), None
        )
        assert response is not None
        return _readiness(response)

    def drain(self, category: str) -> list[dict[str, Any]]:
        queue = self.events[category]
        return [queue.get_nowait() for _ in range(queue.qsize())]


def _readiness(message: dict[str, Any]) -> dict[str, bool]:
    return {device["serial"]: device["ready"] for device in message["devices"]}


@pytest.fixture
def rig(monkeypatch: pytest.MonkeyPatch) -> Rig:
    return Rig(monkeypatch)


def _lines_about_answering(caplog: pytest.LogCaptureFixture) -> list[tuple[int, str]]:
    return [(r.levelno, r.getMessage()) for r in caplog.records if "answer" in r.getMessage()]


def test_clients_see_a_device_become_ready(rig: Rig) -> None:
    assert rig.request("discover") == {KEYBOARD: False, LIGHTPAD: False}
    assert [_readiness(event) for event in rig.drain("topology")] == [
        {KEYBOARD: False, LIGHTPAD: False}
    ]
    assert rig.drain("device") == []

    rig.advance(TICK_INTERVAL)

    assert rig.request("discover") == rig.request("topology") == {KEYBOARD: True, LIGHTPAD: True}
    assert [_readiness(event) for event in rig.drain("topology")] == [
        {KEYBOARD: True, LIGHTPAD: False},
        {KEYBOARD: True, LIGHTPAD: True},
    ]
    assert [(event["type"], event["device"]["ready"]) for event in rig.drain("device")] == [
        ("device_added", True),
        ("device_added", True),
    ]


def test_hung_device_is_listed_as_not_ready_until_it_answers(
    rig: Rig, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    rig.advance(5)
    uid = next(d.uid for d in rig.manager.devices if d.serial == LIGHTPAD)
    assert rig.manager.set_led_data(uid, bytes(450))
    assert _lines_about_answering(caplog) == []
    rig.drain("device")
    rig.drain("topology")

    rig.answering.remove(LIGHTPAD)
    rig.advance(120)

    assert rig.request("discover") == rig.request("topology") == {KEYBOARD: True, LIGHTPAD: False}
    assert not rig.manager.set_led_data(uid, bytes(450))
    assert [event["type"] for event in rig.drain("device")] == ["device_removed"]
    states = [_readiness(event) for event in rig.drain("topology")]
    assert states and all(state == {KEYBOARD: True, LIGHTPAD: False} for state in states)
    [(level, line)] = _lines_about_answering(caplog)
    assert level == logging.WARNING and LIGHTPAD in line
    # The device gets a chance to answer on every tick, however long it is silent.
    rig.commands.clear()
    rig.advance(1)
    assert rig.commands.count((LIGHTPAD, DeviceCommand.BEGIN_API_MODE)) == 5

    caplog.clear()
    rig.answering.add(LIGHTPAD)
    rig.advance(30)

    assert rig.request("discover") == {KEYBOARD: True, LIGHTPAD: True}
    assert rig.manager.set_led_data(uid, bytes(450))
    [added] = rig.drain("device")
    assert added["type"] == "device_added" and added["device"]["ready"]
    assert _readiness(rig.drain("topology")[0]) == {KEYBOARD: True, LIGHTPAD: True}
    [(level, line)] = _lines_about_answering(caplog)
    assert level == logging.INFO and LIGHTPAD in line


def test_readiness_is_lost_even_when_no_new_topology_arrives(rig: Rig) -> None:
    rig.advance(5)
    rig.drain("topology")
    rig.answering.clear()
    rig.topology_answers = False

    rig.advance(API_PING_TIMEOUT + 1)

    assert rig.request("discover") == {KEYBOARD: False, LIGHTPAD: False}
    assert _readiness(rig.drain("topology")[-1]) == {KEYBOARD: False, LIGHTPAD: False}


def test_silence_is_logged_again_for_a_new_connection(
    rig: Rig, caplog: pytest.LogCaptureFixture
) -> None:
    rig.answering.remove(LIGHTPAD)
    rig.advance(10)
    assert len(_lines_about_answering(caplog)) == 1
    caplog.clear()

    # Unplugged from the keyboard, then attached again and still silent.
    rig.group._process_message(_build_topology_packet([KEYBOARD]))
    assert rig.request("discover") == {KEYBOARD: True}
    rig.group._process_message(_build_topology_packet(SERIALS, [(0, 0, 1, 0)]))
    rig.advance(5)
    assert _lines_about_answering(caplog) == []
    rig.advance(5)
    assert len(_lines_about_answering(caplog)) == 1


def test_a_connection_that_answers_nothing_is_given_up(rig: Rig) -> None:
    rig.advance(200)
    assert rig.group.state is GroupState.RUNNING, "a rig that answers is left alone"

    rig.answering.clear()
    rig.topology_answers = False
    rig.commands.clear()
    rig.advance(API_PING_TIMEOUT + MAX_TOPOLOGY_REQUESTS + 2)

    # The next scan then opens the port again instead of leaving the Block dead.
    assert rig.group.state is GroupState.FAILED
    requests = rig.commands.count((KEYBOARD, DeviceCommand.REQUEST_TOPOLOGY))
    assert requests >= MAX_TOPOLOGY_REQUESTS


def test_a_late_answer_to_the_last_topology_request_keeps_the_connection(rig: Rig) -> None:
    rig.advance(5)
    rig.answering.clear()
    rig.topology_answers = False
    rig.commands.clear()
    while rig.commands.count((KEYBOARD, DeviceCommand.REQUEST_TOPOLOGY)) < MAX_TOPOLOGY_REQUESTS:
        rig.advance(TICK_INTERVAL)

    rig.advance(0.6)
    rig.group._process_message(_build_topology_packet(SERIALS, [(0, 0, 1, 0)]))
    rig.advance(30)
    assert rig.group.state is GroupState.RUNNING


@pytest.mark.parametrize("unplugged", ["from the keyboard", "with the keyboard"])
def test_a_silent_device_is_reported_removed_when_it_leaves(rig: Rig, unplugged: str) -> None:
    rig.advance(5)
    rig.answering.remove(LIGHTPAD)
    rig.topology_answers = False
    rig.advance(API_PING_TIMEOUT + 1)
    assert rig.request("discover")[LIGHTPAD] is False
    lightpad = rig.group._uid_from_serial(LIGHTPAD)
    rig.drain("device")

    if unplugged == "from the keyboard":
        rig.group._process_message(_build_topology_packet([KEYBOARD]))
        assert rig.request("discover") == {KEYBOARD: True}
    else:
        rig.group.remove_all_devices()
        assert rig.request("discover") == {}

    removed = [event["uid"] for event in rig.drain("device")]
    assert removed.count(lightpad) == 1


def test_a_block_that_still_answers_keeps_its_connection(rig: Rig) -> None:
    rig.advance(5)
    rig.answering.remove(LIGHTPAD)
    rig.topology_answers = False
    rig.advance(API_PING_TIMEOUT + 60)

    assert rig.group.state is GroupState.RUNNING
    assert rig.request("discover") == {KEYBOARD: True, LIGHTPAD: False}
    rig.commands.clear()
    rig.advance(1)
    assert (KEYBOARD, DeviceCommand.PING) in rig.commands

    # It keeps asking, so the group learns what is attached once somebody answers.
    rig.topology_answers = True
    rig.answering.add(LIGHTPAD)
    rig.advance(3)
    assert rig.request("discover") == {KEYBOARD: True, LIGHTPAD: True}


class SilencedTransport(AnsweringTransport):
    """Two healthy Blocks until the clock reaches *silent_from*, then nothing."""

    def __init__(self, clock: SimpleNamespace, silent_from: float, duration: float = 600) -> None:
        super().__init__(clock, duration)
        self.silent_from = silent_from

    def send(self, data: bytes) -> bool:
        return True if self.clock.now >= self.silent_from else super().send(data)


async def test_a_dead_port_is_reopened_quietly_and_its_blocks_stay_listed(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    clock = SimpleNamespace(now=1000.0)
    monkeypatch.setattr(device_group, "time", SimpleNamespace(monotonic=lambda: clock.now))
    ports = [MidiPortPair(0, 0, "Clocked BLOCK")]
    opened: list[SilencedTransport] = []
    silent_from = 1010.0

    def open_port(*_args: Any, **_kwargs: Any) -> SilencedTransport:
        opened.append(SilencedTransport(clock, silent_from))
        return opened[-1]

    monkeypatch.setattr(manager_module, "open_connection", open_port)
    monkeypatch.setattr(manager_module, "scan_for_blocks", lambda: ports)
    manager = TopologyManager()
    events: list[tuple[str, str]] = []
    manager.on_device_added.append(lambda dev: events.append(("added", dev.serial)))
    manager.on_device_removed.append(lambda dev: events.append(("removed", dev.serial)))

    async def scan_until_the_group_ends() -> None:
        await manager._scan_cycle()
        await asyncio.gather(*manager._running_tasks)
        await asyncio.sleep(0)

    def reports_of_a_dead_port() -> int:
        return caplog.text.count("No reply from Clocked BLOCK")

    def listed() -> dict[str, bool]:
        return {device.serial: device.ready for device in manager.devices}

    await scan_until_the_group_ends()
    assert sorted(events) == [(kind, s) for kind in ("added", "removed") for s in SERIALS]
    assert reports_of_a_dead_port() == 1

    caplog.clear()
    events.clear()
    for _ in range(5):
        await scan_until_the_group_ends()
        assert listed() == dict.fromkeys(SERIALS, False)
    assert len(opened) == 6 and not any(transport.is_open for transport in opened)
    assert caplog.records == [] and events == []

    # It answers for ten seconds, and going silent again is news again.
    silent_from = clock.now + 10
    await scan_until_the_group_ends()
    assert sorted(events) == [(kind, s) for kind in ("added", "removed") for s in SERIALS]
    assert reports_of_a_dead_port() == 1

    events.clear()
    ports.clear()
    await manager._scan_cycle()
    assert listed() == {}
    assert sorted(events) == [("removed", serial) for serial in SERIALS]


async def test_shutdown_reports_the_blocks_of_a_dead_port(rig: Rig) -> None:
    rig.advance(5)
    rig.answering.clear()
    rig.topology_answers = False
    rig.advance(API_PING_TIMEOUT + MAX_TOPOLOGY_REQUESTS + 2)
    assert rig.group.state is GroupState.FAILED
    rig.drain("device")

    await rig.manager._shutdown()
    assert len(rig.drain("device")) == len(SERIALS)


async def test_a_port_that_leaves_as_its_group_gives_up_reports_its_blocks_once(rig: Rig) -> None:
    """The group's task has ended, but its callback has not run yet."""
    rig.advance(5)
    rig.answering.clear()
    rig.topology_answers = False
    rig.advance(API_PING_TIMEOUT + MAX_TOPOLOGY_REQUESTS + 2)
    rig.drain("device")
    task = asyncio.create_task(asyncio.sleep(0))
    await task
    rig.manager._tasks["usb"] = task

    rig.manager._remove_group("usb")
    assert len(rig.drain("device")) == len(SERIALS)


def test_a_block_moved_off_a_dead_port_is_listed_once(rig: Rig, tmp_path: Path) -> None:
    rig.advance(5)
    lightpad = rig.group._uid_from_serial(LIGHTPAD)
    presets = PresetService(rig.manager, PresetStore(tmp_path / "presets.json"))
    presets.start()
    rig.answering.clear()
    rig.topology_answers = False
    rig.advance(API_PING_TIMEOUT + MAX_TOPOLOGY_REQUESTS + 2)
    assert rig.group.state is GroupState.FAILED
    assert len(rig.manager.connections) == 1

    cable = MockMidiConnection()
    moved = DeviceGroup(cable)
    moved.on_config_changed = rig.manager.on_config_changed
    moved.state = GroupState.REQUESTING_TOPOLOGY
    moved._process_message(_build_topology_packet([LIGHTPAD]))
    moved._process_message(_build_ack_packet(0))
    rig.manager._groups["lightpad"] = Mock(group=moved)

    assert rig.request("discover") == {KEYBOARD: False, LIGHTPAD: True}
    assert len(rig.manager.devices) == len(SERIALS)
    assert rig.manager.connections == []
    found = rig.manager.find_device(lightpad)
    assert found is not None and found.ready

    # A preset that applies on connect must not undo later edits, even though the
    # dead port's group is replaced every few seconds.
    moved.on_config_factory_sync_reset(0)
    moved.on_config_update(0, 2, 1, 0, 5)
    moved.on_config_factory_sync_end(0)
    presets.save(lightpad, "mine", auto_restore=True)
    rig.manager._groups["usb"] = Mock(group=DeviceGroup(MockMidiConnection(), replaces=rig.group))
    cable.sent.clear()
    moved.on_config_update(0, 2, 4, 0, 5)
    assert cable.sent == []
    assert rig.manager.get_config(lightpad)[2].value == 4


def _listed_by(manager: TopologyManager, serials: list[str], answering: list[str]) -> DeviceGroup:
    """Another connection that lists *serials*, joined at two ports as real Blocks can be."""
    group = DeviceGroup(MockMidiConnection())
    group.on_config_changed = manager.on_config_changed
    group.state = GroupState.REQUESTING_TOPOLOGY
    group._process_message(_build_topology_packet(serials, [(0, 0, 1, 0), (0, 1, 1, 1)]))
    for serial in answering:
        group._process_message(_build_ack_packet(serials.index(serial)))
    return group


@pytest.mark.parametrize("both_answer_everywhere", [True, False])
def test_joined_blocks_on_two_cables_keep_their_links(both_answer_everywhere: bool) -> None:
    manager = TopologyManager()
    for name, serials in (("keyboard", SERIALS), ("lightpad", SERIALS[::-1])):
        answering = serials if both_answer_everywhere else serials[:1]
        manager._groups[name] = Mock(group=_listed_by(manager, serials, answering))

    assert {device.serial: device.ready for device in manager.devices} == {
        KEYBOARD: True,
        LIGHTPAD: True,
    }
    assert len(manager.connections) == 2


def test_a_second_cable_that_comes_and_goes_does_not_restore_a_preset(tmp_path: Path) -> None:
    manager = TopologyManager()
    keyboard = _listed_by(manager, SERIALS, SERIALS)
    lightpad = _listed_by(manager, SERIALS[::-1], SERIALS[::-1])
    manager._groups |= {"keyboard": Mock(group=keyboard), "lightpad": Mock(group=lightpad)}
    presets = PresetService(manager, PresetStore(tmp_path / "presets.json"))
    presets.apply = Mock()  # type: ignore[method-assign]
    presets.start()
    uid = lightpad._uid_from_serial(LIGHTPAD)

    def report(group: DeviceGroup, value: int) -> None:
        index = next(d.topology_index for d in group.topology.devices if d.uid == uid)
        group.on_config_update(index, 2, value, 0, 5)

    keyboard.on_config_factory_sync_reset(1)
    report(keyboard, 1)
    keyboard.on_config_factory_sync_end(1)
    presets.save(uid, "mine", auto_restore=True)

    keyboard._remove_device(uid)
    report(lightpad, 4)
    reopened = _listed_by(manager, SERIALS, SERIALS)
    manager._groups["keyboard"] = Mock(group=reopened)
    report(reopened, 4)
    del manager._groups["lightpad"]
    report(reopened, 4)
    presets.apply.assert_not_called()

    # Moved to another cable while the old one still lists it: a new connection.
    reopened._remove_device(uid)
    moved = _listed_by(manager, [LIGHTPAD, KEYBOARD], [LIGHTPAD])
    manager._groups["lightpad"] = Mock(group=moved)
    report(moved, 4)
    report(moved, 4)
    presets.apply.assert_called_once()
