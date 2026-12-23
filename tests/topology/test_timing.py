"""Configured scan and ping cadences reach the MIDI traffic, on controlled clocks."""

from __future__ import annotations

import asyncio
import selectors
from collections import deque
from itertools import pairwise
from types import SimpleNamespace

import pytest

from blocksd.protocol.constants import (
    DEVICE_SCAN_INTERVAL_S,
    DNA_PING_INTERVAL_S,
    MASTER_PING_INTERVAL_S,
    SERIAL_DUMP_REQUEST,
    BitSize,
    DeviceCommand,
    MessageFromHost,
)
from blocksd.protocol.packing import Packed7BitReader
from blocksd.topology import device_group, manager as manager_module
from blocksd.topology.detector import MidiPortPair
from blocksd.topology.device_group import TICK_INTERVAL
from blocksd.topology.manager import TopologyManager
from tests.topology.test_device_group import (
    _build_ack_packet,
    _build_serial_response,
    _build_topology_packet,
)

KEYBOARD, LIGHTPAD = 0, 1  # topology indexes: the USB block and one on its DNA edge


class AnsweringTransport:
    """Two healthy blocks; waiting for a message moves the clock instead of sleeping."""

    name = "Clocked BLOCK"

    def __init__(self, clock: SimpleNamespace, duration: float) -> None:
        self.clock = clock
        self.end = clock.now + duration
        self.is_open = True
        self.replies: deque[bytes] = deque()
        self.pings: dict[int, list[float]] = {KEYBOARD: [], LIGHTPAD: []}

    def send(self, data: bytes) -> bool:
        if data == SERIAL_DUMP_REQUEST:
            self.replies.append(_build_serial_response("LKB0000000000001"))
            return True
        reader = Packed7BitReader(data[6:-2])
        if reader.read_bits(BitSize.MESSAGE_TYPE) == MessageFromHost.DEVICE_COMMAND:
            command, index = reader.read_bits(BitSize.DEVICE_COMMAND), data[5]
            if command == DeviceCommand.REQUEST_TOPOLOGY:
                serials = ["LKB0000000000001", "LPM0000000000002"]
                self.replies.append(_build_topology_packet(serials, [(0, 0, 1, 0)]))
            elif command == DeviceCommand.PING:
                self.pings[index].append(self.clock.now)
                self.replies.append(_build_ack_packet(index))
            elif command == DeviceCommand.BEGIN_API_MODE:
                self.replies.append(_build_ack_packet(index))
        return True

    async def recv(self, timeout: float | None = None) -> bytes | None:
        if self.replies:
            return self.replies.popleft()
        assert timeout is not None
        self.clock.now += timeout
        self.is_open = self.clock.now < self.end
        return None

    def close(self) -> None:
        self.is_open = False


@pytest.mark.parametrize(
    ("options", "master", "dna"),
    [
        ({}, MASTER_PING_INTERVAL_S, DNA_PING_INTERVAL_S),
        ({"master_ping_interval": 1.1, "dna_ping_interval": 0.5}, 1.1, 0.5),
    ],
)
async def test_each_block_is_pinged_at_its_own_interval(monkeypatch, options, master, dna):
    clock = SimpleNamespace(now=1000.0)
    monkeypatch.setattr(device_group, "time", SimpleNamespace(monotonic=lambda: clock.now))
    transport = AnsweringTransport(clock, duration=60)
    monkeypatch.setattr(manager_module, "open_connection", lambda *_args, **_kwargs: transport)
    manager = TopologyManager(**options)

    manager._add_group(MidiPortPair(0, 0, transport.name))
    await asyncio.gather(*manager._running_tasks)

    for index, interval in ((KEYBOARD, master), (LIGHTPAD, dna)):
        gaps = [later - earlier for earlier, later in pairwise(transport.pings[index])]
        assert len(gaps) >= 60 / (interval + TICK_INTERVAL) - 2
        # Pings go out on the first lifecycle tick after they are due.
        assert min(gaps) >= interval
        assert max(gaps) <= interval + TICK_INTERVAL + 1e-6


class JumpingSelector(selectors.SelectSelector):
    """Moves the clock to the next timer instead of waiting for it."""

    now = 0.0

    def select(self, timeout: float | None = None) -> list[tuple[selectors.SelectorKey, int]]:
        self.now += timeout or 0.0
        return super().select(0)


class VirtualTimeLoop(asyncio.SelectorEventLoop):
    def __init__(self) -> None:
        self.clock = JumpingSelector()
        super().__init__(self.clock)

    def time(self) -> float:
        return self.clock.now


@pytest.mark.parametrize(
    ("options", "interval"), [({}, DEVICE_SCAN_INTERVAL_S), ({"scan_interval": 0.7}, 0.7)]
)
def test_ports_are_scanned_at_the_configured_interval(monkeypatch, options, interval):
    scans: list[float] = []

    async def scan(_self: TopologyManager) -> None:
        scans.append(asyncio.get_running_loop().time())

    async def run_for_a_minute() -> None:
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(TopologyManager(**options).run(), 60)

    monkeypatch.setattr(TopologyManager, "_scan_cycle", scan)
    with asyncio.Runner(loop_factory=VirtualTimeLoop) as runner:
        runner.run(run_for_a_minute())

    assert scans[0] == 0
    assert [later - earlier for earlier, later in pairwise(scans)] == pytest.approx(
        [interval] * (len(scans) - 1)
    )
    assert len(scans) >= 60 // interval
