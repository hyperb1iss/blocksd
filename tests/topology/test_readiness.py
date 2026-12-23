"""A listed device that cannot take commands says so, to clients and in the log."""

from __future__ import annotations

import asyncio
import json
import logging
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock

import pytest

from blocksd.api.server import ApiServer
from blocksd.protocol.constants import BitSize, DeviceCommand, MessageFromHost
from blocksd.protocol.packing import Packed7BitReader
from blocksd.topology import device_group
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
        rig.group._remove_all_devices()
        assert rig.request("discover") == {}

    removed = [event["uid"] for event in rig.drain("device")]
    assert removed.count(lightpad) == 1
