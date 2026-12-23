"""Topology manager — top-level coordinator that scans for devices and manages groups."""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING

from blocksd.device.connection import open_connection
from blocksd.protocol.constants import (
    DEVICE_SCAN_INTERVAL_S,
    DNA_PING_INTERVAL_S,
    MASTER_PING_INTERVAL_S,
)
from blocksd.topology.detector import MidiPortPair, scan_for_blocks
from blocksd.topology.device_group import DeviceGroup, GroupState

if TYPE_CHECKING:
    from collections.abc import Callable

    from blocksd.device.models import (
        ButtonEvent,
        ConfigValue,
        DeviceConnection,
        DeviceInfo,
        Topology,
        TouchEvent,
    )

log = logging.getLogger(__name__)


class TopologyManager:
    """Scans for ROLI MIDI devices, creates DeviceGroups, manages lifecycle.

    This is the main entry point for the connection layer. Call `run()` as an
    asyncio task — it will continuously scan for devices and manage their
    lifecycle until cancelled.
    """

    def __init__(
        self,
        *,
        scan_interval: float = DEVICE_SCAN_INTERVAL_S,
        master_ping_interval: float = MASTER_PING_INTERVAL_S,
        dna_ping_interval: float = DNA_PING_INTERVAL_S,
    ) -> None:
        self._scan_interval = scan_interval
        self._master_ping_interval = master_ping_interval
        self._dna_ping_interval = dna_ping_interval
        self._groups: dict[str, _GroupEntry] = {}
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._running_tasks: set[asyncio.Task[None]] = set()
        self.on_device_added: list[Callable[[DeviceInfo], None]] = []
        self.on_device_removed: list[Callable[[DeviceInfo], None]] = []
        self.on_topology_changed: list[Callable[[Topology], None]] = []
        self.on_touch_event: list[Callable[[TouchEvent], None]] = []
        self.on_button_event: list[Callable[[ButtonEvent], None]] = []
        self.on_config_changed: list[Callable[[int, ConfigValue], None]] = []
        self.on_config_reset: list[Callable[[int], None]] = []
        self.on_config_complete: list[Callable[[int], None]] = []

    async def run(self) -> None:
        """Main scan loop — runs until cancelled."""
        log.info("Topology manager started")
        try:
            while True:
                await self._scan_cycle()
                await asyncio.sleep(self._scan_interval)
        finally:
            await self._shutdown()
            log.info("Topology manager stopped")

    @property
    def devices(self) -> list[DeviceInfo]:
        """All currently connected devices, each listed once.

        Two connections can list the same device: a Block with its own USB cable,
        or one that moved away from a connection that stopped answering. The
        record from a connection on which it answers wins.
        """
        listed: dict[int, DeviceInfo] = {}
        for group in self.groups:
            for device in group.topology.devices:
                if device.uid not in listed or (device.ready and not listed[device.uid].ready):
                    listed[device.uid] = device
        return list(listed.values())

    @property
    def connections(self) -> list[DeviceConnection]:
        """Links between devices, each from one connection.

        A connection that no longer hears from either end may remember a link
        whose devices have since moved, so it counts only while they answer
        nowhere else.
        """
        ready = {device.uid for device in self.devices if device.ready}
        links: list[DeviceConnection] = []
        seen: set[frozenset[int]] = set()
        for group in self.groups:
            joined: set[frozenset[int]] = set()
            for link in group.topology.connections:
                ends = frozenset((link.device1_uid, link.device2_uid))
                current = any(map(group.is_answering, ends)) or ends.isdisjoint(ready)
                if current and ends not in seen:
                    links.append(link)
                    joined.add(ends)
            seen |= joined  # two Blocks can be joined at two ports
        return links

    @property
    def groups(self) -> list[DeviceGroup]:
        return [entry.group for entry in self._groups.values()]

    def set_led_data(self, uid: int, pixel_data: bytes | bytearray) -> bool:
        """Write LED pixel data to a device across all groups.

        Returns True if the write was accepted by any group.
        """
        return any(entry.group.set_led_data(uid, pixel_data) for entry in self._groups.values())

    def find_device(self, uid: int) -> DeviceInfo | None:
        """Find a device by UID across all groups."""
        return next((device for device in self.devices if device.uid == uid), None)

    def set_key_led_data(self, uid: int, pixel_data: bytes | bytearray) -> bool:
        """Route an RGB565 key frame to its connected LUMI."""
        return any(entry.group.set_key_led_data(uid, pixel_data) for entry in self._groups.values())

    def led_colors(self, uid: int) -> bytes | None:
        """RGB565 colors on a device whose lighting program is running, else None."""
        for entry in self._groups.values():
            if (colors := entry.group.led_colors(uid)) is not None:
                return colors
        return None

    def get_config(self, uid: int) -> dict[int, ConfigValue]:
        """Get all known config values for a device."""
        group = self._answering_group(uid)
        return group.get_config(uid) if group else {}

    def config_complete(self, uid: int) -> bool:
        """Whether get_config returns the device's whole active settings list."""
        group = self._answering_group(uid)
        return group is not None and group.config_complete(uid)

    def set_config(self, uid: int, item: int, value: int) -> bool:
        """Set a config value on a device."""
        group = self._answering_group(uid)
        return group is not None and group.set_config(uid, item, value)

    def request_config_sync(self, uid: int) -> bool:
        """Request fresh settings through the group that owns the device."""
        group = self._answering_group(uid)
        return group is not None and group.request_config_sync(uid)

    def _answering_group(self, uid: int) -> DeviceGroup | None:
        """Choose the one connection that reads and writes a device's settings.

        A Block on its own USB cable can also be listed by the Block it is
        joined to, and each connection receives its own settings list.
        """
        return next((group for group in self.groups if group.is_answering(uid)), None)

    def program_group(self, uid: int) -> DeviceGroup:
        """Resolve the live owner of a program operation."""
        for group in self.groups:
            if group.get_heap(uid) is not None:
                return group
        raise ValueError("Device is not connected or is not ready")

    # ── Scan cycle ────────────────────────────────────────────────────────

    async def _scan_cycle(self) -> None:
        """One iteration of the scan/prune loop."""
        try:
            detected = await asyncio.get_event_loop().run_in_executor(None, scan_for_blocks)
        except Exception:
            log.exception("MIDI scan failed")
            return

        detected_keys = {pair.key for pair in detected}

        # Remove groups whose ports disappeared
        stale = [key for key in self._groups if key not in detected_keys]
        retiring = [self._tasks[key] for key in stale if key in self._tasks]
        for key in stale:
            self._remove_group(key)
        # Release disappeared endpoints before opening newly discovered devices.
        await asyncio.gather(*retiring, return_exceptions=True)

        # Open newly detected ports, and reopen those whose group gave up
        for pair in detected:
            if pair.key not in self._tasks:
                self._add_group(pair)

    def _add_group(self, pair: MidiPortPair) -> None:
        """Create a DeviceGroup for a detected MIDI port pair."""
        failed = self._groups.get(pair.key)
        loop = asyncio.get_event_loop()
        try:
            conn = open_connection(
                pair.input_port,
                pair.output_port,
                loop,
                name=pair.name,
                endpoint_ids=pair.endpoint_ids,
            )
        except Exception:
            log.log(
                logging.DEBUG if failed else logging.ERROR,
                "Failed to open MIDI ports for %s",
                pair.name,
                exc_info=True,
            )
            return

        group = DeviceGroup(
            conn,
            master_ping_interval=self._master_ping_interval,
            dna_ping_interval=self._dna_ping_interval,
            replaces=failed.group if failed else None,
        )
        group.on_device_added = self.on_device_added
        group.on_device_removed = self.on_device_removed
        group.on_topology_changed = self.on_topology_changed
        group.on_touch_event = self.on_touch_event
        group.on_button_event = self.on_button_event
        group.on_config_changed = self.on_config_changed
        group.on_config_reset = self.on_config_reset
        group.on_config_complete = self.on_config_complete

        task = asyncio.create_task(group.run(), name=f"group:{pair.name}")
        self._running_tasks.add(task)
        task.add_done_callback(lambda t, key=pair.key: self._on_group_done(key, t))

        self._groups[pair.key] = _GroupEntry(group, pair)
        self._tasks[pair.key] = task
        log.log(logging.DEBUG if failed else logging.INFO, "Created device group for %s", pair.name)

    def _remove_group(self, key: str) -> None:
        """Cancel and clean up a device group."""
        entry = self._groups.pop(key, None)
        if task := self._tasks.pop(key, None):
            task.cancel()
        if entry and entry.group.state is GroupState.FAILED:
            entry.group.remove_all_devices()
        log.info("Removed device group for %s", entry.pair.name if entry else key)

    def _on_group_done(self, key: str, task: asyncio.Task[None]) -> None:
        """Handle a group task completing (disconnection or failure)."""
        self._running_tasks.discard(task)
        # A disconnected port may already have a replacement group by this point.
        if self._tasks.get(key) is task:
            self._tasks.pop(key, None)
            entry = self._groups.get(key)
            # A group that gave up keeps its silent devices listed until the port
            # is reopened or disappears.
            if entry and entry.group.state is GroupState.FAILED:
                return
            self._groups.pop(key, None)
        if task.cancelled():
            return
        if error := task.exception():
            log.error("Device group %s failed: %s", key, error)
        else:
            log.info("Device group %s finished", key)

    async def _shutdown(self) -> None:
        """Join active and retiring groups before relinquishing MIDI ownership."""
        # Removed groups were cancelled when they left _tasks and may be cleaning
        # up. Task.cancelling() cannot tell them apart: a receive timeout that
        # expires in this same pass sets it on a group that then keeps running.
        for task in self._tasks.values():
            task.cancel()
        tasks = list(self._running_tasks)
        await asyncio.gather(*tasks, return_exceptions=True)
        for group in self.groups:
            group.remove_all_devices()  # only groups that gave up are still here
        self._groups.clear()
        self._tasks.clear()
        self._running_tasks.clear()


class _GroupEntry:
    __slots__ = ("group", "pair")

    def __init__(self, group: DeviceGroup, pair: MidiPortPair) -> None:
        self.group = group
        self.pair = pair
