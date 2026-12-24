"""Connected device group — manages the full lifecycle for one USB connection.

Ported from roli_ConnectedDeviceGroup.cpp.
Handles: topology request → API mode activation → periodic ping → timeout.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import time
from dataclasses import dataclass
from enum import StrEnum, auto
from typing import TYPE_CHECKING

from blocksd.device.models import (
    ButtonEvent,
    ConfigValue,
    DeviceConnection,
    DeviceInfo,
    Topology,
    TouchEvent,
)
from blocksd.device.registry import (
    block_type_from_serial,
    button_function,
    heap_size_for_block,
    supports_bitmap_led_program,
    supports_key_led_program,
)
from blocksd.device.settings import validate_setting
from blocksd.led.buffered_program import BufferedLEDProgram
from blocksd.led.program import LEDProgram
from blocksd.littlefoot.keys import KEY_HEAP_SIZE, key_led_program
from blocksd.littlefoot.lifecycle import BITMAP_RENDERER, KEY_RENDERER
from blocksd.littlefoot.programs import bitmap_led_program
from blocksd.littlefoot.upload import ProgramStatus, ProgramUpload, validate_program
from blocksd.protocol.builder import (
    build_begin_api_mode,
    build_config_request,
    build_config_request_factory_sync,
    build_end_api_mode,
    build_ping,
    build_program_event,
    build_request_topology,
)
from blocksd.protocol.constants import (
    DNA_PING_INTERVAL_S,
    LIFECYCLE_TICK_S,
    MASTER_PING_INTERVAL_S,
    ROLI_SYSEX_HEADER,
    SERIAL_DUMP_REQUEST,
    TOPOLOGY_INDEX_MASTER,
    BitSize,
)
from blocksd.protocol.decoder import decode_packet
from blocksd.protocol.remote_heap import RemoteHeap
from blocksd.protocol.serial import is_serial_response, parse_serial_response

if TYPE_CHECKING:
    from collections.abc import Callable, Container

    from blocksd.device.connection import MidiTransport

log = logging.getLogger(__name__)

# ── Timing constants ──────────────────────────────────────────────────────────

TOPOLOGY_REQUEST_INTERVAL = 1.0  # seconds between topology requests
TOPOLOGY_TIMEOUT = 30.0  # give up after this long without topology
MAX_TOPOLOGY_REQUESTS = 4
API_PING_TIMEOUT = 6.0  # seconds before device considered disconnected (C++ pingTimeoutSeconds)
SERIAL_REQUEST_INTERVAL = 0.3  # 300ms between serial dump requests
SERIAL_TIMEOUT = 5.0  # give up serial after 5s
TICK_INTERVAL = LIFECYCLE_TICK_S  # matches C++ timerInterval


class GroupState(StrEnum):
    REQUESTING_SERIAL = auto()
    REQUESTING_TOPOLOGY = auto()
    RUNNING = auto()
    FAILED = auto()


@dataclass
class PingEntry:
    """Tracks API connection status for a single device."""

    uid: int
    last_ack: float
    last_ping_sent: float
    connected_at: float


class DeviceGroup:
    """Manages the full lifecycle for devices on a single MIDI connection.

    Implements the PacketHandler protocol to receive decoded device messages.
    """

    def __init__(
        self,
        conn: MidiTransport,
        *,
        master_ping_interval: float = MASTER_PING_INTERVAL_S,
        dna_ping_interval: float = DNA_PING_INTERVAL_S,
        replaces: DeviceGroup | None = None,
    ) -> None:
        """Take over a port, along with the silent devices a failed group left listed."""
        self.conn = conn
        self._master_ping_interval = master_ping_interval
        self._dna_ping_interval = dna_ping_interval
        self.state = GroupState.REQUESTING_SERIAL
        self.topology = replaces.topology if replaces else Topology()
        # A dead port fails again every few seconds, so only its first failure is news.
        self._failure_level = logging.DEBUG if replaces else logging.WARNING
        self.master_uid: int = 0
        self.master_serial: str = ""

        # Topology tracking
        self._incoming_devices: list[_IncomingDevice] = []
        self._incoming_connections: list[_IncomingConnection] = []
        self._devices: dict[int, DeviceInfo] = {}  # uid → DeviceInfo
        self._pings: dict[int, PingEntry] = {}  # uid → PingEntry
        self._listed_at: dict[int, float] = {}  # uid → when a topology first listed it
        self._silent: set[int] = set()  # UIDs already logged as not answering
        self._end_api_sent: set[int] = set()  # UIDs that received endAPIMode this session
        self._heaps: dict[int, RemoteHeap] = {}  # uid → RemoteHeap
        self._led_programs: dict[int, LEDProgram] = {}
        self._custom_programs: dict[int, ProgramUpload] = {}
        self._compiling: dict[int, tuple[str, RemoteHeap]] = {}
        self._config: dict[int, dict[int, ConfigValue]] = {}  # uid → {item → ConfigValue}
        self._config_complete: dict[int, bool] = {}  # uid → list ended; absent until one starts

        # Timing
        self._last_topology_request = 0.0
        self._last_topology_received = 0.0
        self._topology_requests_sent = 0
        self._last_serial_request = 0.0
        self._serial_start_time = 0.0

        # Callbacks (set by TopologyManager)
        self.on_device_added: list[Callable[[DeviceInfo], None]] = []
        self.on_device_removed: list[Callable[[DeviceInfo], None]] = []
        self.on_topology_changed: list[Callable[[Topology], None]] = []
        self.on_touch_event: list[Callable[[TouchEvent], None]] = []
        self.on_button_event: list[Callable[[ButtonEvent], None]] = []
        self.on_config_changed: list[Callable[[int, ConfigValue], None]] = []
        self.on_config_reset: list[Callable[[int], None]] = []
        self.on_config_complete: list[Callable[[int], None]] = []

    async def run(self) -> None:
        """Main lifecycle loop — runs until connection closes or failure."""
        self._serial_start_time = time.monotonic()
        self._send_serial_request()
        self._send_topology_request()

        next_tick = self._serial_start_time
        try:
            while self.state != GroupState.FAILED and self.conn.is_open:
                now = time.monotonic()
                if now >= next_tick:
                    self._lifecycle_timer(now)
                    # Advance the deadline, rather than adding work time to the
                    # cadence or replaying every missed lifecycle tick.
                    next_tick += (int((now - next_tick) / TICK_INTERVAL) + 1) * TICK_INTERVAL
                if self.state == GroupState.FAILED or not self.conn.is_open:
                    break
                message = await self.conn.recv(timeout=max(0.0, next_tick - time.monotonic()))
                if message is not None:
                    self._process_message(message)
                # A transport may return queued messages without suspending.
                # Yield cooperatively so bursts cannot monopolize the loop.
                await asyncio.sleep(0)
        except asyncio.CancelledError:
            pass
        finally:
            if self.state is not GroupState.FAILED:
                self.remove_all_devices()
            self.conn.close()

    # ── Packet processing ─────────────────────────────────────────────────

    def _process_message(self, data: bytes) -> None:
        """Route an incoming SysEx message."""
        if is_serial_response(data):
            self._handle_serial_response(data)
        elif not decode_packet(data, self) and data.startswith(ROLI_SYSEX_HEADER):
            self._abandon_open_lists()

    def _abandon_open_lists(self) -> None:
        """Stop counting on settings lists that a damaged packet interrupted.

        The packet may have held settings, so the end marker no longer proves
        that the list is whole. Its next reset starts a new one.
        """
        log.warning("Damaged packet from %s", self.conn.name)
        for uid in [uid for uid, complete in self._config_complete.items() if not complete]:
            del self._config_complete[uid]

    # ── Serial handling ───────────────────────────────────────────────────

    def _send_serial_request(self) -> None:
        self.conn.send(SERIAL_DUMP_REQUEST)
        self._last_serial_request = time.monotonic()

    def _handle_serial_response(self, data: bytes) -> None:
        serial = parse_serial_response(data)
        if serial and not self.master_serial:
            self.master_serial = serial
            log.info("Master serial: %s", serial)
            if self.state == GroupState.REQUESTING_SERIAL:
                self.state = GroupState.REQUESTING_TOPOLOGY

    # ── Lifecycle timer ───────────────────────────────────────────────────

    def _lifecycle_timer(self, now: float) -> None:
        match self.state:
            case GroupState.REQUESTING_SERIAL:
                self._tick_serial(now)
            case GroupState.REQUESTING_TOPOLOGY:
                self._keep_topology_current(now)
            case GroupState.RUNNING:
                self._tick_running(now)

    def _tick_serial(self, now: float) -> None:
        if now - self._serial_start_time > SERIAL_TIMEOUT:
            # Serial optional — proceed without it
            log.log(self._failure_level, "Serial timeout, proceeding without master serial")
            self.state = GroupState.REQUESTING_TOPOLOGY
            return
        if now - self._last_serial_request > SERIAL_REQUEST_INTERVAL:
            self._send_serial_request()

    def _keep_topology_current(self, now: float) -> None:
        """Request topology when it is due, and give up when nobody answers.

        _schedule_topology_request() clears _last_topology_received, so after a
        device timeout this asks again at once. If no request is answered, the
        group fails and the next scan opens the port afresh, as the C++ host does
        through failedToGetTopology. Unlike that host, it keeps a connection on
        which some device still answers, and goes on asking there.
        """
        if now - self._last_topology_request <= TOPOLOGY_REQUEST_INTERVAL:
            return
        unanswered = self._last_topology_received == 0.0
        if unanswered and self._topology_requests_sent >= MAX_TOPOLOGY_REQUESTS:
            if not self._pings:
                log.log(
                    self._failure_level,
                    "No reply from %s; reopening the port until it answers",
                    self.conn.name,
                )
                self.state = GroupState.FAILED
                return
            self._topology_requests_sent = 0
        if (
            now - self._last_topology_received > TOPOLOGY_TIMEOUT
            and self._topology_requests_sent < MAX_TOPOLOGY_REQUESTS
        ):
            self._send_topology_request()

    def _tick_running(self, now: float) -> None:
        self._keep_topology_current(now)
        if self.state is GroupState.FAILED:
            return
        self._check_api_timeouts(now)
        self._log_silent_devices(now)
        self._start_api_on_unconnected()
        self._send_pings(now)
        self._flush_heaps(now)

    def _send_topology_request(self) -> None:
        self._topology_requests_sent += 1
        self._last_topology_request = time.monotonic()
        self.conn.send(build_request_topology(TOPOLOGY_INDEX_MASTER))

    # ── API mode management ───────────────────────────────────────────────

    def _start_api_on_unconnected(self) -> None:
        """Send beginAPIMode to devices not yet API-connected.

        Repeats on every tick for as long as a device stays listed, as C++
        startApiModeOnConnectedBlocks does. The first reply is the only sign that
        a listed device can take commands, and nothing else would prompt one
        from a device that starts answering without leaving the topology.

        endAPIMode is sent exactly ONCE per device per group session to reset
        any stale state from a previous connection. It is never re-sent even
        if the device is removed and re-added (e.g. transient DNA topology
        glitch), because the device is likely still in API mode and endAPIMode
        would cause a visible LED reset.
        """
        for dev in self._devices.values():
            if dev.uid in self._pings:
                continue
            if dev.uid not in self._end_api_sent:
                log.debug(
                    "Activating API mode on %s (idx=%d)",
                    dev.serial,
                    dev.topology_index,
                )
                self.conn.send(build_end_api_mode(dev.address))
                self._end_api_sent.add(dev.uid)
            self.conn.send(build_begin_api_mode(dev.address))

    def _send_pings(self, now: float) -> None:
        """Send periodic pings to keep devices alive.

        Matches C++ BlockImplementation::handleTimerTick: ping interval is
        measured from last SEND time only (not ACK time). This keeps the
        cadence steady regardless of ACK latency — critical for DNA devices
        where the 5000ms device-side timeout is tight against the ping interval.
        """
        for uid, ping in self._pings.items():
            dev = self._devices.get(uid)
            if dev is None:
                continue
            interval = self._master_ping_interval if dev.is_master else self._dna_ping_interval
            if now - ping.last_ping_sent > interval:
                self.conn.send(build_ping(dev.address))
                ping.last_ping_sent = now

    def _check_api_timeouts(self, now: float) -> None:
        """Drop API connection for devices that haven't ACK'd within the timeout.

        Matches C++ checkApiTimeouts: removes the device fully and schedules
        a topology rediscovery so the device can be re-detected cleanly.
        """
        timed_out = [
            uid for uid, ping in self._pings.items() if now - ping.last_ack > API_PING_TIMEOUT
        ]
        for uid in timed_out:
            dev = self._devices.get(uid)
            log.warning("Ping timeout: device %s", dev.serial if dev else uid)
            self._drop_api_connection(uid)

    def _drop_api_connection(self, uid: int) -> None:
        """Forget a device that stopped answering and look for it again.

        The public topology keeps listing it, no longer ready, until the next
        topology packet says whether it is still attached.
        """
        self._remove_device(uid)
        self._schedule_topology_request()
        self._notify_topology_changed()

    def _log_silent_devices(self, now: float) -> None:
        """Log each listed device once when it goes unanswered past the ping timeout."""
        for uid, dev in self._devices.items():
            silent_for = now - self._listed_at[uid]
            if dev.ready or uid in self._silent or silent_for <= API_PING_TIMEOUT:
                continue
            self._silent.add(uid)
            log.warning(
                "Device %s is in the topology but has not answered for %.0f seconds; "
                "commands to it will fail until it answers",
                dev.serial,
                silent_for,
            )

    def _update_api_ping(self, uid: int) -> None:
        """Record an ACK from a device — marks it as API-connected."""
        now = time.monotonic()
        if uid in self._pings:
            self._pings[uid].last_ack = now
        else:
            log.info("Device API connected: %d", uid)
            self._pings[uid] = PingEntry(uid, last_ack=now, last_ping_sent=now, connected_at=now)
            dev = self._devices.get(uid)
            if dev:
                # Leave the factory program active until a lighting request arrives.
                if uid not in self._heaps:
                    self._heaps[uid] = RemoteHeap(heap_size_for_block(dev.block_type))
                dev.ready = True
                if uid in self._silent:
                    self._silent.remove(uid)
                    log.info(
                        "Device %s is answering after %.0f seconds of silence",
                        dev.serial,
                        now - self._listed_at[uid],
                    )
                if not self.request_config_sync(uid):
                    log.warning("Could not request settings from %s", dev.serial)
                for cb in self.on_device_added:
                    cb(dev)
                self._notify_topology_changed()

    def get_heap(self, uid: int) -> RemoteHeap | None:
        """Get the RemoteHeap for a device, or None if not API-connected."""
        return self._heaps.get(uid)

    def program_status(self, uid: int) -> ProgramStatus:
        if uid not in self._heaps:
            raise ValueError("Device is not ready")
        if pending := self._compiling.get(uid):
            return ProgramStatus("custom", pending[0], "compiling", "Compiling LittleFoot source.")
        if upload := self._custom_programs.get(uid):
            return upload.status()
        if renderer := self._led_programs.get(uid):
            return renderer.status()
        return ProgramStatus()

    def begin_program_load(self, uid: int, name: str) -> RemoteHeap:
        heap = self._heaps.get(uid)
        if heap is None:
            raise ValueError("Device is not ready")
        if uid in self._compiling:
            raise ValueError("A program is already being compiled for this device")
        self._compiling[uid] = (name, heap)
        return heap

    def cancel_program_load(self, uid: int, heap: RemoteHeap) -> None:
        if (pending := self._compiling.get(uid)) and pending[1] is heap:
            self._compiling.pop(uid)

    def load_program(self, uid: int, code: bytes, name: str) -> None:
        heap = self._heaps.get(uid)
        if heap is None:
            raise ValueError("Device is not ready")
        validate_program(code, heap.size)
        self._led_programs.pop(uid, None)
        heap.reset_device_state()
        self._custom_programs[uid] = ProgramUpload(heap, code, name)
        self._clear_program_settings(uid)
        self._flush_heap(uid, heap, time.monotonic())

    def reset_program(self, uid: int) -> None:
        """Restore the saved program using the SDK end/begin API sequence."""
        dev = self._devices.get(uid)
        heap = self._heaps.get(uid)
        if dev is None or heap is None:
            raise ValueError("Device is not ready")
        if uid in self._compiling:
            raise ValueError("Wait for compilation to finish before restoring the saved program")
        if not self.conn.send(build_end_api_mode(dev.address)):
            raise OSError("Could not request the saved program")
        # Once API mode ends, old packets must never overwrite the saved program.
        heap.reset()
        self._led_programs.pop(uid, None)
        self._custom_programs.pop(uid, None)
        self._clear_program_settings(uid)
        if not self.conn.send(build_begin_api_mode(dev.address)):
            self._drop_api_connection(uid)
            raise OSError(
                "Saved program requested, but API reconnection failed; reconnect the device"
            )
        self.request_config_sync(uid)

    def _clear_program_settings(self, uid: int) -> None:
        self._config.pop(uid, None)
        self._config_complete.pop(uid, None)
        for cb in self.on_config_reset:
            cb(uid)

    def set_led_data(self, uid: int, pixel_data: bytes | bytearray) -> bool:
        """Write RGB565 LED pixel data to a device's heap.

        The data is written at the BitmapLEDProgram offset (after the program
        bytecode). Returns True if the write was accepted, False if the device
        has no heap or doesn't expose the upstream bitmap LED grid surface.
        """
        dev = self._devices.get(uid)
        heap = self._heaps.get(uid)
        if dev is None or heap is None or not supports_bitmap_led_program(dev.block_type):
            return False
        if len(pixel_data) != 450:
            return False
        if uid in self._custom_programs or uid in self._compiling:
            return False
        if uid not in self._led_programs:
            self._led_programs[uid] = BufferedLEDProgram(
                heap, bitmap_led_program(), BITMAP_RENDERER, 450
            )
        self._led_programs[uid].set_frame(pixel_data)
        self._flush_heap(uid, heap, time.monotonic())
        return True

    def set_key_led_data(self, uid: int, pixel_data: bytes | bytearray) -> bool:
        """Queue a 24-key RGB565 frame while retaining firmware MIDI handling."""
        dev = self._devices.get(uid)
        heap = self._heaps.get(uid)
        if dev is None or heap is None or not supports_key_led_program(dev.block_type):
            return False
        try:
            version = tuple(int(part) for part in dev.version.rstrip("\x00").split("."))
        except ValueError:
            return False
        if len(version) != 3 or version < (1, 3, 0) or len(pixel_data) != KEY_HEAP_SIZE:
            return False
        if uid in self._custom_programs or uid in self._compiling:
            return False
        if uid not in self._led_programs:
            self._led_programs[uid] = LEDProgram(
                heap, key_led_program(), KEY_RENDERER, KEY_HEAP_SIZE
            )
        self._led_programs[uid].set_frame(pixel_data)
        self._flush_heap(uid, heap, time.monotonic())
        return True

    def led_colors(self, uid: int) -> bytes | None:
        """RGB565 colors on a device whose lighting program is running, else None."""
        program = self._led_programs.get(uid)
        return program.colors() if program else None

    def _flush_heaps(self, now: float) -> None:
        """Send pending heap changes and retransmit timed-out packets."""
        for uid, heap in self._heaps.items():
            self._flush_heap(uid, heap, now)

    def _flush_heap(self, uid: int, heap: RemoteHeap, now: float) -> None:
        """Flush one device heap immediately.

        send_changes() advances the optimistic state on each packet, so loop
        until the heap is clean or the in-flight budget blocks additional sends.
        """
        dev = self._devices.get(uid)
        if dev is None:
            return

        if upload := self._custom_programs.get(uid):
            upload.advance()

        if (program := self._led_programs.get(uid)) and (query := program.advance(now)):
            self.conn.send(build_program_event(dev.address, query))

        retransmit = heap.get_retransmit(now)
        if retransmit is not None:
            self.conn.send(retransmit)

        while True:
            packet = heap.send_changes(dev.address, now)
            if packet is None:
                break
            self.conn.send(packet)

        if (
            upload
            and not upload.config_requested
            and not heap.is_dirty
            and heap.in_flight_count == 0
        ):
            upload.config_requested = self.request_config_sync(uid)

    # ── Config management ────────────────────────────────────────────────

    def is_answering(self, uid: int) -> bool:
        """Whether commands sent on this connection can reach a device."""
        return uid in self._pings

    def get_config(self, uid: int) -> dict[int, ConfigValue]:
        """Get all known config values for a device."""
        return dict(self._config.get(uid, {}))

    def config_complete(self, uid: int) -> bool:
        """Whether the known settings are the device's whole active list.

        The device brackets each list with factorySyncReset and factorySyncEnd,
        and sends one unprompted when its program changes. Neither carries a
        count, so only a list seen from start to end is known to be whole. A
        device that never sends the end is never complete: silence cannot be
        told apart from a lost message.
        """
        return self._config_complete.get(uid, False)

    def set_config(self, uid: int, item: int, value: int) -> bool:
        """Send a config set command to a device."""
        dev = self._devices.get(uid)
        if dev is None or uid not in self._pings:
            return False
        try:
            validate_setting(self.get_config(uid), item, value)
        except ValueError:
            return False
        from blocksd.protocol.builder import build_config_set

        if not self.conn.send(build_config_set(dev.address, item, value)):
            return False
        return self.conn.send(build_config_request(dev.address, item))

    def request_config_sync(self, uid: int) -> bool:
        """Ask an API-connected device to report its active system settings."""
        dev = self._devices.get(uid)
        if dev is None or uid not in self._pings:
            return False
        return self.conn.send(build_config_request_factory_sync(dev.address))

    # ── Device management ─────────────────────────────────────────────────

    def _uid_from_serial(self, serial: str) -> int:
        """Generate a deterministic 64-bit UID from the device serial."""
        digest = hashlib.blake2b(
            serial.encode("utf-8"),
            digest_size=8,
            person=b"blocksd",
        ).digest()
        return int.from_bytes(digest, "little")

    def _uid_from_index(self, topology_index: int) -> int:
        """Look up device UID by topology index.

        Matches C++ getDeviceIDFromIndex: schedules a topology re-request
        when an unknown index is received while running, indicating a
        topology change we haven't seen yet.
        """
        for dev in self._devices.values():
            if dev.topology_index == topology_index:
                return dev.uid
        if self.state == GroupState.RUNNING and self._devices:
            self._schedule_topology_request()
        return 0

    def _remove_device(self, uid: int) -> None:
        """Remove a device from tracking (preserves _end_api_sent guard)."""
        dev = self._devices.pop(uid, None)
        self._pings.pop(uid, None)
        self._listed_at.pop(uid, None)
        self._silent.discard(uid)
        self._heaps.pop(uid, None)
        self._led_programs.pop(uid, None)
        self._custom_programs.pop(uid, None)
        self._compiling.pop(uid, None)
        self._config.pop(uid, None)
        self._config_complete.pop(uid, None)
        # NOTE: _end_api_sent is intentionally NOT cleared here.
        # If the device reappears (e.g. transient DNA glitch), we skip
        # endAPIMode since the device is likely still in API mode.
        if dev:
            dev.ready = False
            log.info("Device removed: %s", dev.serial)
            for cb in self.on_device_removed:
                cb(dev)

    def _announce_departures(self, listed: Container[str] = ()) -> None:
        """Report devices that stopped answering earlier and are now gone.

        They left _devices when they timed out, but the public topology kept
        listing them, so clients still show them.
        """
        for dev in self.topology.devices:
            if dev.uid not in self._devices and dev.serial not in listed:
                for cb in self.on_device_removed:
                    cb(dev)

    def remove_all_devices(self) -> None:
        """Report every listed device as removed, whether or not it was answering."""
        self._announce_departures()
        for uid in list(self._devices):
            self._remove_device(uid)
        self.topology = Topology()

    def _schedule_topology_request(self) -> None:
        self._topology_requests_sent = 0
        self._last_topology_received = 0.0

    def _rebuild_topology(self) -> None:
        """Rebuild the public Topology from current state."""
        self.topology = Topology(
            devices=list(self._devices.values()),
            connections=[
                DeviceConnection(
                    device1_uid=self._uid_from_index(c.dev1_idx),
                    device2_uid=self._uid_from_index(c.dev2_idx),
                    port1=c.port1,
                    port2=c.port2,
                )
                for c in self._incoming_connections
                if self._uid_from_index(c.dev1_idx) and self._uid_from_index(c.dev2_idx)
            ],
        )
        self._notify_topology_changed()

    def _notify_topology_changed(self) -> None:
        for cb in self.on_topology_changed:
            cb(self.topology)

    # ── PacketHandler implementation ──────────────────────────────────────

    def on_topology_begin(self, num_devices: int, num_connections: int) -> None:  # noqa: ARG002
        self._incoming_devices.clear()
        self._incoming_connections.clear()

    def on_topology_extend(self, num_devices: int, num_connections: int) -> None:
        pass  # incoming lists already accumulating

    def on_topology_device(
        self, topology_index: int, serial: str, battery_level: int, battery_charging: bool
    ) -> None:
        self._incoming_devices.append(
            _IncomingDevice(
                topology_index, serial, _battery_percent(battery_level), battery_charging
            )
        )

    def on_topology_connection(self, dev1_idx: int, port1: int, dev2_idx: int, port2: int) -> None:
        self._incoming_connections.append(_IncomingConnection(dev1_idx, port1, dev2_idx, port2))

    def on_topology_end(self) -> None:
        self._last_topology_received = time.monotonic()
        # NOTE: _topology_requests_sent is NOT reset here — matches C++ endTopology.
        # Only _schedule_topology_request() resets it (on timeout or unknown index).
        # This gives us 4 total requests (initial + 3 periodic at 30s intervals),
        # then stops. Without this, we'd re-request topology every 30s forever.

        # C++ endTopology validation: devices must be non-empty and fully connected
        num_devs = len(self._incoming_devices)
        num_conns = len(self._incoming_connections)
        if num_devs == 0 or num_conns < num_devs - 1:
            log.warning(
                "Invalid topology: %d devices, %d connections (need >= %d), re-requesting",
                num_devs,
                num_conns,
                max(num_devs - 1, 0),
            )
            self._schedule_topology_request()
            return

        first_topology = self.state != GroupState.RUNNING
        level = logging.INFO if first_topology else logging.DEBUG
        log.log(
            level,
            "Topology: %d devices, %d connections",
            len(self._incoming_devices),
            len(self._incoming_connections),
        )

        self._update_device_list()
        self._rebuild_topology()
        self._failure_level = logging.WARNING

        if first_topology:
            self.state = GroupState.RUNNING

    def on_device_version(self, topology_index: int, version: str) -> None:
        uid = self._uid_from_index(topology_index)
        version = version.partition("\x00")[0]
        if not version:
            return  # a joined Block lists its neighbors too, without their versions
        if not version.isprintable():
            log.debug(
                "Ignoring non-text firmware version from index %d: %r", topology_index, version
            )
            return
        if dev := self._devices.get(uid):
            dev.version = version

    def on_device_name(self, topology_index: int, name: str) -> None:
        uid = self._uid_from_index(topology_index)
        name = name.partition("\x00")[0]
        if name.strip() and name.isprintable() and (dev := self._devices.get(uid)):
            dev.name = name

    def on_packet_ack(self, device_index: int, counter: int) -> None:
        uid = self._uid_from_index(device_index)
        if uid:
            self._update_api_ping(uid)
            if heap := self._heaps.get(uid):
                heap.handle_ack(counter)
                self._flush_heap(uid, heap, time.monotonic())

    def on_firmware_update_ack(self, device_index: int, code: int, detail: int) -> None:  # noqa: ARG002
        uid = self._uid_from_index(device_index)
        if uid:
            self._update_api_ping(uid)

    def on_touch(
        self,
        device_index: int,
        timestamp: int,
        touch_index: int,
        x: int,
        y: int,
        z: int,
        vx: int,
        vy: int,
        vz: int,
        is_start: bool,
        is_end: bool,
    ) -> None:
        uid = self._uid_from_index(device_index)
        if uid:
            self._update_api_ping(uid)
            event = TouchEvent.from_raw(
                uid, timestamp, touch_index, x, y, z, vx, vy, vz, is_start, is_end
            )
            for cb in self.on_touch_event:
                cb(event)

    def on_button(self, device_index: int, timestamp: int, button_id: int, is_down: bool) -> None:
        uid = self._uid_from_index(device_index)
        if uid:
            self._update_api_ping(uid)
            dev = self._devices.get(uid)
            event = ButtonEvent(
                uid=uid,
                timestamp=timestamp,
                button_id=button_id,
                is_down=is_down,
                function=button_function(dev.block_type, button_id) if dev else None,
            )
            for cb in self.on_button_event:
                cb(event)

    def on_program_event(
        self, device_index: int, timestamp: int, data: tuple[int, int, int]
    ) -> None:
        uid = self._uid_from_index(device_index)
        if (program := self._led_programs.get(uid)) is not None:
            log.debug("Renderer event from %d at %d: %s", uid, timestamp, data)
            program.on_ready(data)
            self._flush_heap(uid, program.heap, time.monotonic())

    def on_config_update(
        self, device_index: int, item: int, value: int, min_val: int, max_val: int
    ) -> None:
        uid = self._uid_from_index(device_index)
        if uid:
            self._update_api_ping(uid)
            cv = ConfigValue(
                item=item, value=value, min_val=min_val, max_val=max_val, has_range=True
            )
            self._config.setdefault(uid, {})[item] = cv
            for cb in self.on_config_changed:
                cb(uid, cv)

    def on_config_set(self, device_index: int, item: int, value: int) -> None:
        uid = self._uid_from_index(device_index)
        if uid:
            self._update_api_ping(uid)
            previous = self._config.get(uid, {}).get(item)
            cv = ConfigValue(
                item=item,
                value=value,
                min_val=previous.min_val if previous else 0,
                max_val=previous.max_val if previous else 0,
                has_range=previous.has_range if previous else False,
            )
            self._config.setdefault(uid, {})[item] = cv
            for cb in self.on_config_changed:
                cb(uid, cv)

    def on_config_factory_sync_end(self, device_index: int) -> None:
        uid = self._uid_from_index(device_index)
        if uid in self._config_complete:
            self._config_complete[uid] = True
            for cb in self.on_config_complete:
                cb(uid)
            log.debug("Factory sync complete for device %d", uid)

    def on_config_factory_sync_reset(self, device_index: int) -> None:
        uid = self._uid_from_index(device_index)
        if uid:
            self._config.pop(uid, None)
            self._config_complete[uid] = False
            for cb in self.on_config_reset:
                cb(uid)
            log.debug("Factory sync reset for device %d", uid)

    def on_log_message(self, device_index: int, message: str) -> None:
        uid = self._uid_from_index(device_index)
        log.debug("Device %d log: %s", uid, message)

    # ── Internal topology update ──────────────────────────────────────────

    def _update_device_list(self) -> None:
        """Merge incoming topology with current device list."""
        incoming_serials = {d.serial for d in self._incoming_devices}

        # Remove devices no longer in topology
        self._announce_departures(incoming_serials)
        to_remove = [
            uid for uid, dev in self._devices.items() if dev.serial not in incoming_serials
        ]
        for uid in to_remove:
            self._remove_device(uid)

        # Determine master
        if not self.master_uid:
            if self.master_serial:
                self.master_uid = self._uid_from_serial(self.master_serial)
            elif self._incoming_devices:
                first = self._incoming_devices[0]
                self.master_uid = self._uid_from_serial(first.serial)
                self.master_serial = first.serial

        # Add or update devices
        for inc in self._incoming_devices:
            uid = self._uid_from_serial(inc.serial)
            if uid in self._devices:
                dev = self._devices[uid]
                dev.topology_index = inc.topology_index
                dev.battery_level = inc.battery_level
                dev.battery_charging = inc.battery_charging
            else:
                self._listed_at[uid] = time.monotonic()
                self._devices[uid] = DeviceInfo(
                    uid=uid,
                    topology_index=inc.topology_index,
                    serial=inc.serial,
                    block_type=block_type_from_serial(inc.serial),
                    battery_level=inc.battery_level,
                    battery_charging=inc.battery_charging,
                    is_master=(uid == self.master_uid),
                    master_uid=self.master_uid,
                )


_BATTERY_LEVEL_MAX = (1 << BitSize.BATTERY_LEVEL) - 1


def _battery_percent(level: int) -> int:
    """Scale the 5-bit topology battery level to a percentage, as the SDK does."""
    return round(level * 100 / _BATTERY_LEVEL_MAX)


# ── Private data containers ───────────────────────────────────────────────────


@dataclass(frozen=True)
class _IncomingDevice:
    topology_index: int
    serial: str
    battery_level: int
    battery_charging: bool


@dataclass(frozen=True)
class _IncomingConnection:
    dev1_idx: int
    port1: int
    dev2_idx: int
    port2: int
