"""Tests for the DeviceGroup state machine — uses a mock MIDI connection."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from blocksd.led.bitmap import BLUE, RED, LEDGrid
from blocksd.protocol.checksum import calculate_checksum
from blocksd.protocol.constants import (
    PROTOCOL_VERSION,
    ROLI_SYSEX_HEADER,
    SERIAL_DUMP_REQUEST,
    SERIAL_DUMP_RESPONSE_HEADER,
    TOPOLOGY_INDEX_BROADCAST,
    TOPOLOGY_INDEX_MASTER,
    BitSize,
    MessageFromDevice,
    MessageFromHost,
)
from blocksd.protocol.packing import Packed7BitReader, Packed7BitWriter
from blocksd.topology.device_group import (
    DeviceGroup,
    GroupState,
)

if TYPE_CHECKING:
    from blocksd.device.models import ButtonEvent

# ── Mock MIDI connection ──────────────────────────────────────────────────────


class MockMidiConnection:
    """Fake MidiConnection for testing — records sends, allows injecting responses."""

    def __init__(self) -> None:
        self.sent: list[bytes] = []
        self._inbox: list[bytes] = []
        self._closed = False
        self.name = "Mock BLOCK"

    def send(self, data: bytes | bytearray) -> bool:
        if self._closed:
            return False
        self.sent.append(bytes(data))
        return True

    def drain(self) -> list[bytes]:
        msgs = list(self._inbox)
        self._inbox.clear()
        return msgs

    async def recv(self, timeout: float | None = None) -> bytes | None:
        # Always return None in tests — we use inject() + drain()
        await asyncio.sleep(0.001)
        return None

    def inject(self, data: bytes) -> None:
        """Inject a message as if it arrived from the device."""
        self._inbox.append(data)

    def close(self) -> None:
        self._closed = True

    @property
    def is_open(self) -> bool:
        return not self._closed


# ── Test helpers ──────────────────────────────────────────────────────────────


def _build_serial_response(serial: str) -> bytes:
    """Build a fake serial dump response."""
    mac = b"48:B6:20:AA:BB:CC"
    return SERIAL_DUMP_RESPONSE_HEADER + mac + serial.encode("ascii") + bytes([0xF7])


def _build_topology_packet(
    serials: list[str],
    connections: list[tuple[int, int, int, int]] | None = None,
    packet_timestamp: int = 1000,
    battery_level: int = 20,
    indexes: list[int] | None = None,
) -> bytes:
    """Build a fake device→host topology packet."""
    w = Packed7BitWriter(1024)
    w.write_bits(packet_timestamp, BitSize.PACKET_TIMESTAMP)

    # Topology message
    w.write_bits(MessageFromDevice.DEVICE_TOPOLOGY, BitSize.MESSAGE_TYPE)
    w.write_bits(PROTOCOL_VERSION, BitSize.PROTOCOL_VERSION)
    w.write_bits(len(serials), BitSize.DEVICE_COUNT)
    w.write_bits(len(connections or []), BitSize.CONNECTION_COUNT)

    for idx, serial in zip(indexes or range(len(serials)), serials, strict=True):
        padded = serial.ljust(16, "\x00")
        for ch in padded:
            w.write_bits(ord(ch), BitSize.SERIAL_CHAR)
        w.write_bits(idx, BitSize.TOPOLOGY_INDEX)
        w.write_bits(battery_level, BitSize.BATTERY_LEVEL)
        w.write_bits(0, BitSize.BATTERY_CHARGING)

    for d1, p1, d2, p2 in connections or []:
        w.write_bits(d1, BitSize.TOPOLOGY_INDEX)
        w.write_bits(p1, BitSize.CONNECTOR_PORT)
        w.write_bits(d2, BitSize.TOPOLOGY_INDEX)
        w.write_bits(p2, BitSize.CONNECTOR_PORT)

    payload = w.get_data()
    checksum = calculate_checksum(payload)
    return ROLI_SYSEX_HEADER + bytes([0x40]) + payload + bytes([checksum, 0xF7])


def _build_ack_packet(device_index: int, counter: int = 1) -> bytes:
    """Build a fake packet ACK."""
    w = Packed7BitWriter(64)
    w.write_bits(0, BitSize.PACKET_TIMESTAMP)
    w.write_bits(MessageFromDevice.PACKET_ACK, BitSize.MESSAGE_TYPE)
    w.write_bits(counter, BitSize.PACKET_COUNTER)

    payload = w.get_data()
    checksum = calculate_checksum(payload)
    return ROLI_SYSEX_HEADER + bytes([device_index | 0x40]) + payload + bytes([checksum, 0xF7])


def _decode_packet_index(packet: bytes) -> int:
    """Extract the SharedDataChange packet index from a host packet."""
    payload = packet[6:-2]
    reader = Packed7BitReader(payload)
    reader.read_bits(BitSize.MESSAGE_TYPE)
    return reader.read_bits(BitSize.PACKET_INDEX)


def _build_button_packet(
    device_index: int, button_id: int, *, is_down: bool, packet_timestamp: int = 5000
) -> bytes:
    """Build a fake control button packet with a 3 ms timestamp offset."""
    w = Packed7BitWriter(64)
    w.write_bits(packet_timestamp, BitSize.PACKET_TIMESTAMP)
    message = (
        MessageFromDevice.CONTROL_BUTTON_DOWN if is_down else MessageFromDevice.CONTROL_BUTTON_UP
    )
    w.write_bits(message, BitSize.MESSAGE_TYPE)
    w.write_bits(3, BitSize.TIMESTAMP_OFFSET)
    w.write_bits(button_id, BitSize.CONTROL_BUTTON_ID)

    payload = w.get_data()
    checksum = calculate_checksum(payload)
    return ROLI_SYSEX_HEADER + bytes([device_index | 0x40]) + payload + bytes([checksum, 0xF7])


def _build_version_packet(sender: int, about: int, version: str) -> bytes:
    """Build a fake firmware version packet that one device sends about another."""
    w = Packed7BitWriter(64)
    w.write_bits(5000, BitSize.PACKET_TIMESTAMP)
    w.write_bits(MessageFromDevice.DEVICE_VERSION, BitSize.MESSAGE_TYPE)
    w.write_bits(about, BitSize.TOPOLOGY_INDEX)
    w.write_bits(len(version), 7)
    for ch in version:
        w.write_bits(ord(ch), 7)

    payload = w.get_data()
    checksum = calculate_checksum(payload)
    return ROLI_SYSEX_HEADER + bytes([sender | 0x40]) + payload + bytes([checksum, 0xF7])


def _build_touch_packet(device_index: int) -> bytes:
    """Build a fake touch start packet."""
    w = Packed7BitWriter(64)
    w.write_bits(5000, BitSize.PACKET_TIMESTAMP)
    w.write_bits(MessageFromDevice.TOUCH_START, BitSize.MESSAGE_TYPE)
    w.write_bits(0, BitSize.TIMESTAMP_OFFSET)
    w.write_bits(0, BitSize.TOUCH_INDEX)
    w.write_bits(2048, BitSize.TOUCH_X)
    w.write_bits(2048, BitSize.TOUCH_Y)
    w.write_bits(100, BitSize.TOUCH_Z)

    payload = w.get_data()
    checksum = calculate_checksum(payload)
    return ROLI_SYSEX_HEADER + bytes([device_index | 0x40]) + payload + bytes([checksum, 0xF7])


# ── Tests ─────────────────────────────────────────────────────────────────────


class TestDeviceGroupInit:
    def test_starts_in_requesting_serial_state(self) -> None:
        conn = MockMidiConnection()
        group = DeviceGroup(conn)
        assert group.state == GroupState.REQUESTING_SERIAL

    def test_sends_serial_request_on_run(self) -> None:
        conn = MockMidiConnection()
        group = DeviceGroup(conn)

        # Run one tick manually
        group._serial_start_time = __import__("time").monotonic()
        group._send_serial_request()

        assert any(msg == SERIAL_DUMP_REQUEST for msg in conn.sent)


class TestSerialHandling:
    def test_serial_response_updates_master(self) -> None:
        conn = MockMidiConnection()
        group = DeviceGroup(conn)
        group.state = GroupState.REQUESTING_SERIAL

        response = _build_serial_response("LPB12345678ABCDE")
        group._process_message(response)

        assert group.master_serial == "LPB12345678ABCDE"
        assert group.state == GroupState.REQUESTING_TOPOLOGY

    def test_uid_from_serial_is_deterministic(self) -> None:
        conn = MockMidiConnection()
        group = DeviceGroup(conn)

        uid = group._uid_from_serial("LPB12345678ABCDE")

        assert uid == 15_574_837_184_041_537_129
        assert uid == group._uid_from_serial("LPB12345678ABCDE")


class TestTopologyHandling:
    def test_topology_creates_devices(self) -> None:
        conn = MockMidiConnection()
        group = DeviceGroup(conn)
        group.state = GroupState.REQUESTING_TOPOLOGY

        topology_pkt = _build_topology_packet(["LPB0000000000000"])
        group._process_message(topology_pkt)

        assert len(group._devices) == 1
        dev = next(iter(group._devices.values()))
        assert dev.serial.startswith("LPB")
        assert group.state == GroupState.RUNNING

    def test_topology_with_two_devices(self) -> None:
        conn = MockMidiConnection()
        group = DeviceGroup(conn)
        group.state = GroupState.REQUESTING_TOPOLOGY

        topology_pkt = _build_topology_packet(
            ["LPB0000000000000", "SBB1111111111111"],
            connections=[(0, 2, 1, 0)],
        )
        group._process_message(topology_pkt)

        assert len(group._devices) == 2
        assert len(group.topology.connections) == 1

    def test_topology_sets_master_from_first_device(self) -> None:
        conn = MockMidiConnection()
        group = DeviceGroup(conn)
        group.state = GroupState.REQUESTING_TOPOLOGY

        topology_pkt = _build_topology_packet(["LPB0000000000000"])
        group._process_message(topology_pkt)

        assert group.master_serial == "LPB0000000000000"
        dev = next(iter(group._devices.values()))
        assert dev.is_master

    def test_battery_level_is_a_percentage(self) -> None:
        conn = MockMidiConnection()
        group = DeviceGroup(conn)
        group.state = GroupState.REQUESTING_TOPOLOGY

        group._process_message(_build_topology_packet(["LPB0000000000000"], battery_level=31))
        dev = next(iter(group._devices.values()))
        assert dev.battery_level == 100

        group._process_message(_build_topology_packet(["LPB0000000000000"], battery_level=20))
        assert dev.battery_level == 65

        group._process_message(_build_topology_packet(["LPB0000000000000"], battery_level=0))
        assert dev.battery_level == 0

    def test_firmware_version_keeps_text_and_ignores_binary(self) -> None:
        conn = MockMidiConnection()
        group = DeviceGroup(conn)
        group.state = GroupState.REQUESTING_TOPOLOGY
        group._process_message(_build_topology_packet(["LKB0000000000000"]))
        dev = next(iter(group._devices.values()))

        group.on_device_version(0, "1.3.9\x00\x00")
        assert dev.version == "1.3.9"

        # Observed from a Lightpad Block M over the version message.
        group.on_device_version(0, "\x02\x02\t \x14\x05\x042")
        assert dev.version == "1.3.9"

    def test_a_blank_version_from_a_joined_block_keeps_the_keyboard_lit(self) -> None:
        """A Lightpad that enters API mode lists the LUMI beside it with no version."""
        conn = MockMidiConnection()
        group = DeviceGroup(conn)
        serials = ["LKB0000000000000", "LPM0000000000000"]
        group._handle_serial_response(_build_serial_response(serials[0]))
        group._process_message(_build_topology_packet(serials, [(0, 0, 1, 0)]))
        group._process_message(_build_ack_packet(0, counter=0))
        lumi = group.topology.devices[0].uid
        group._process_message(_build_version_packet(0, 0, "1.3.9\x00"))
        assert group.set_key_led_data(lumi, bytes(48))

        group._process_message(_build_version_packet(1, 0, "\x00"))

        assert group.topology.devices[0].version == "1.3.9"
        assert group.set_key_led_data(lumi, bytes(48))


class TestACKHandling:
    def test_ack_creates_ping_entry(self) -> None:
        conn = MockMidiConnection()
        group = DeviceGroup(conn)
        group.state = GroupState.REQUESTING_TOPOLOGY

        # Set up topology first
        topology_pkt = _build_topology_packet(["LPB0000000000000"])
        group._process_message(topology_pkt)

        # Inject an ACK for device index 0
        ack_pkt = _build_ack_packet(0, counter=1)
        group._process_message(ack_pkt)

        assert len(group._pings) == 1

    def test_device_added_callback_on_first_ack(self) -> None:
        conn = MockMidiConnection()
        group = DeviceGroup(conn)
        group.state = GroupState.REQUESTING_TOPOLOGY

        added: list[object] = []
        group.on_device_added = [lambda dev: added.append(dev)]

        topology_pkt = _build_topology_packet(["LPB0000000000000"])
        group._process_message(topology_pkt)

        ack_pkt = _build_ack_packet(0)
        group._process_message(ack_pkt)

        assert len(added) == 1

    def test_set_led_data_flushes_immediately(self) -> None:
        conn = MockMidiConnection()
        group = DeviceGroup(conn)
        group.state = GroupState.REQUESTING_TOPOLOGY

        topology_pkt = _build_topology_packet(["LPB0000000000000"])
        group._process_message(topology_pkt)

        ack_pkt = _build_ack_packet(0)
        group._process_message(ack_pkt)

        grid = LEDGrid()
        grid.fill(RED)

        conn.sent.clear()
        assert group.set_led_data(next(iter(group._devices)), grid.heap_data)
        assert conn.sent, "expected LED data write to be sent immediately"

    def test_upload_skips_packet_zero_when_a_touch_arrives_before_the_first_ack(self) -> None:
        """A Lightpad M drops a packet numbered 0, and then its program never runs."""
        conn = MockMidiConnection()
        group = DeviceGroup(conn)
        group._handle_serial_response(_build_serial_response("LPM0000000000000"))
        group._process_message(_build_topology_packet(["LPM0000000000000"]))
        group._process_message(_build_touch_packet(0))
        assert group.topology.devices[0].ready

        grid = LEDGrid()
        grid.fill(RED)
        conn.sent.clear()
        assert group.set_led_data(next(iter(group._devices)), grid.heap_data)

        assert [_decode_packet_index(packet) for packet in conn.sent] == [1, 2]

    def test_set_led_data_rejects_lumi_bitmap_frames(self) -> None:
        conn = MockMidiConnection()
        group = DeviceGroup(conn)
        group.state = GroupState.REQUESTING_TOPOLOGY

        topology_pkt = _build_topology_packet(["LKB0000000000000"])
        group._process_message(topology_pkt)

        ack_pkt = _build_ack_packet(0)
        group._process_message(ack_pkt)

        grid = LEDGrid()
        grid.fill(RED)

        conn.sent.clear()
        assert not group.set_led_data(next(iter(group._devices)), grid.heap_data)
        assert conn.sent == []

    def test_ack_flushes_follow_up_heap_packets(self) -> None:
        conn = MockMidiConnection()
        group = DeviceGroup(conn)
        group.state = GroupState.REQUESTING_TOPOLOGY

        topology_pkt = _build_topology_packet(["LPB0000000000000"])
        group._process_message(topology_pkt)
        group._process_message(_build_ack_packet(0))

        grid = LEDGrid()
        for y in range(grid.rows):
            for x in range(grid.cols):
                grid.set_pixel(x, y, RED if (x + y) % 2 == 0 else BLUE)

        conn.sent.clear()
        uid = next(iter(group._devices))
        assert group.set_led_data(uid, grid.heap_data)
        # Program upload completes before the first pixel frame is released.
        for _ in range(20):
            reader = Packed7BitReader(conn.sent[-1][6:-2])
            if reader.read_bits(7) == MessageFromHost.PROGRAM_EVENT:
                break
            group._process_message(
                _build_ack_packet(0, counter=_decode_packet_index(conn.sent[-1]))
            )
        else:
            raise AssertionError("program upload never reached its readiness challenge")
        query = (reader.read_bits(32), reader.read_bits(32), reader.read_bits(32))
        conn.sent.clear()
        group.on_program_event(0, 0, query)
        first_burst = list(conn.sent)
        assert len(first_burst) > 1
        heap = group.get_heap(uid)
        assert heap is not None
        assert heap.is_dirty

        conn.sent.clear()
        group._process_message(_build_ack_packet(0, counter=_decode_packet_index(first_burst[0])))
        assert conn.sent, "expected ACK to trigger immediate follow-up heap flush"


class TestAPIActivation:
    def test_sends_api_mode_commands_for_unconnected(self) -> None:
        conn = MockMidiConnection()
        group = DeviceGroup(conn)
        group.state = GroupState.REQUESTING_TOPOLOGY

        topology_pkt = _build_topology_packet(["LPB0000000000000"])
        group._process_message(topology_pkt)

        conn.sent.clear()
        group._start_api_on_unconnected()

        # Should have sent endAPIMode + beginAPIMode
        assert len(conn.sent) == 2


class TestBroadcastIndexedMaster:
    """A lone USB keyboard can report index 63, which firmware treats as broadcast."""

    def _group(
        self, serials: list[str], indexes: list[int], connections: list[tuple[int, int, int, int]]
    ) -> tuple[DeviceGroup, MockMidiConnection]:
        conn = MockMidiConnection()
        group = DeviceGroup(conn)
        group._handle_serial_response(_build_serial_response(serials[0]))
        group._process_message(_build_topology_packet(serials, connections, indexes=indexes))
        conn.sent.clear()
        return group, conn

    def test_every_packet_reaches_the_master_alias(self) -> None:
        group, conn = self._group(["LKB0000000000001"], [TOPOLOGY_INDEX_BROADCAST], [])
        uid = group._uid_from_serial("LKB0000000000001")

        group._start_api_on_unconnected()
        group._process_message(_build_ack_packet(TOPOLOGY_INDEX_BROADCAST))
        assert group.get_heap(uid) is not None  # The reply was matched by its reported index.
        group._send_pings(group._pings[uid].last_ping_sent + 1)
        assert group.set_config(uid, 4, 0) is False  # No readback yet, so nothing is sent.
        group.on_config_update(TOPOLOGY_INDEX_BROADCAST, 4, 0, -4, 5)
        assert group.set_config(uid, 4, 1)
        group.on_device_version(TOPOLOGY_INDEX_BROADCAST, "1.3.9")
        assert group.set_key_led_data(uid, bytes(48))
        group.reset_program(uid)

        assert len(conn.sent) >= 9
        assert {packet[len(ROLI_SYSEX_HEADER)] for packet in conn.sent} == {TOPOLOGY_INDEX_MASTER}

    def test_renderer_becomes_ready(self) -> None:
        group, conn = self._group(["LKB0000000000001"], [TOPOLOGY_INDEX_BROADCAST], [])
        uid = group._uid_from_serial("LKB0000000000001")
        group._process_message(_build_ack_packet(TOPOLOGY_INDEX_BROADCAST))
        group.on_device_version(TOPOLOGY_INDEX_BROADCAST, "1.3.9")
        conn.sent.clear()
        assert group.set_key_led_data(uid, bytes(48))
        query = None
        for packet in conn.sent:  # ACKing appends follow-up packets while iterating.
            reader = Packed7BitReader(packet[6:-2])
            kind = reader.read_bits(BitSize.MESSAGE_TYPE)
            if kind == MessageFromHost.SHARED_DATA_CHANGE:
                index = reader.read_bits(BitSize.PACKET_INDEX)
                group._process_message(_build_ack_packet(TOPOLOGY_INDEX_BROADCAST, index))
            elif kind == MessageFromHost.PROGRAM_EVENT:
                assert packet[len(ROLI_SYSEX_HEADER)] == TOPOLOGY_INDEX_MASTER
                query = (reader.read_bits(32), reader.read_bits(32), reader.read_bits(32))
        assert query is not None
        group.on_program_event(TOPOLOGY_INDEX_BROADCAST, 0, query)
        assert group.program_status(uid).state == "ready"

    def test_other_indexes_are_used_as_reported(self) -> None:
        group, _ = self._group(["LKB0000000000001", "LPM0000000000002"], [22, 1], [(22, 0, 1, 0)])
        assert sorted(dev.address for dev in group._devices.values()) == [1, 22]


class TestButtonEvents:
    def _running_group(self, serials: list[str]) -> tuple[DeviceGroup, list[ButtonEvent]]:
        group = DeviceGroup(MockMidiConnection())
        group.state = GroupState.REQUESTING_TOPOLOGY
        group._process_message(_build_topology_packet(serials))
        events: list[ButtonEvent] = []
        group.on_button_event.append(events.append)
        return group, events

    def test_lumi_button_carries_sdk_function(self) -> None:
        group, events = self._running_group(["LKB0000000000000"])

        group._process_message(_build_button_packet(0, 2, is_down=True))
        group._process_message(_build_button_packet(0, 2, is_down=False))

        uid = next(iter(group._devices))
        assert [(e.uid, e.button_id, e.function, e.is_down) for e in events] == [
            (uid, 2, "up", True),
            (uid, 2, "up", False),
        ]
        assert events[0].timestamp == 5003

    def test_unmapped_button_keeps_raw_id(self) -> None:
        group, events = self._running_group(["LPM0000000000000"])

        group._process_message(_build_button_packet(0, 7, is_down=True))

        assert [(e.button_id, e.function) for e in events] == [(7, None)]
