"""Event subscription manager — broadcasts device/touch/button events to clients."""

from __future__ import annotations

import asyncio
import logging
import weakref
from typing import TYPE_CHECKING, Any

from blocksd.device.registry import bitmap_grid_dimensions, key_count_for_block
from blocksd.device.settings import config_value_dict, setting_schema

if TYPE_CHECKING:
    from blocksd.device.models import (
        ButtonEvent,
        ConfigValue,
        DeviceConnection,
        DeviceInfo,
        Topology,
        TouchEvent,
    )

log = logging.getLogger(__name__)

# Supported event categories
VALID_EVENTS = frozenset({"device", "touch", "button", "config", "topology"})

EVENT_OVERFLOW_MESSAGE = "event queue overflowed; reconnect and subscribe again"


class EventBroadcaster:
    """Manages client subscriptions and broadcasts events."""

    def __init__(self) -> None:
        self._subscribers: dict[int, _Subscriber] = {}
        self._next_id = 0
        # Queues shut down after overflow. Their connections are closing and
        # must not subscribe again.
        self._closed: weakref.WeakSet[asyncio.Queue[dict[str, Any]]] = weakref.WeakSet()

    def is_closed(self, queue: asyncio.Queue[dict[str, Any]]) -> bool:
        """Whether this queue was shut down after overflowing."""
        return queue in self._closed

    def subscribe(self, queue: asyncio.Queue[dict[str, Any]], events: set[str]) -> int:
        """Register a client for event types. Returns subscription ID."""
        valid = events & VALID_EVENTS
        sub_id = self._next_id
        self._next_id += 1
        self._subscribers[sub_id] = _Subscriber(queue=queue, events=valid)
        log.debug("Client %d subscribed to %s", sub_id, valid)
        return sub_id

    def unsubscribe(self, sub_id: int) -> None:
        """Remove a client subscription."""
        self._subscribers.pop(sub_id, None)

    def broadcast_device_added(self, dev: DeviceInfo) -> None:
        """Broadcast a device_added event."""
        msg = {
            "type": "device_added",
            "device": _device_to_dict(dev),
        }
        self._broadcast("device", msg)

    def broadcast_device_removed(self, dev: DeviceInfo) -> None:
        """Broadcast a device_removed event."""
        msg = {
            "type": "device_removed",
            "uid": dev.uid,
            "reason": "disconnected",
        }
        self._broadcast("device", msg)

    def broadcast_touch(self, event: TouchEvent) -> None:
        """Broadcast a touch event."""
        if event.is_start:
            action = "start"
        elif event.is_end:
            action = "end"
        else:
            action = "move"

        msg = {
            "type": "touch",
            "uid": event.uid,
            "action": action,
            "index": event.touch_index,
            "timestamp": event.timestamp,
            "x": round(event.x, 4),
            "y": round(event.y, 4),
            "z": round(event.z, 4),
            "vx": round(event.vx, 4),
            "vy": round(event.vy, 4),
            "vz": round(event.vz, 4),
        }
        self._broadcast("touch", msg)

    def broadcast_button(self, event: ButtonEvent) -> None:
        """Broadcast a button event."""
        msg = {
            "type": "button",
            "uid": event.uid,
            "action": "press" if event.is_down else "release",
            "button_id": event.button_id,
            "button": event.function,
            "timestamp": event.timestamp,
        }
        self._broadcast("button", msg)

    def broadcast_topology_changed(self, topo: Topology) -> None:
        """Broadcast a topology change event."""
        msg: dict[str, Any] = {
            "type": "topology_changed",
            "devices": [_device_to_dict(d) for d in topo.devices],
            "connections": [_connection_to_dict(c) for c in topo.connections],
        }
        self._broadcast("topology", msg)

    def broadcast_config_changed(
        self, uid: int, config: ConfigValue, *, serial: str | None = None
    ) -> None:
        """Broadcast a config change event."""
        msg: dict[str, Any] = {
            "type": "config_changed",
            "uid": uid,
            "serial": serial,
            "schema": setting_schema([config.item])[0],
            **config_value_dict(config),
        }
        self._broadcast("config", msg)

    def broadcast_config_reset(self, uid: int, *, serial: str | None = None) -> None:
        """Invalidate settings when a device starts a new active configuration list."""
        self._broadcast("config", {"type": "config_reset", "uid": uid, "serial": serial})

    def broadcast_config_complete(self, uid: int, *, serial: str | None = None) -> None:
        """Announce that a device has reported its whole active configuration list."""
        self._broadcast("config", {"type": "config_complete", "uid": uid, "serial": serial})

    def _broadcast(self, category: str, msg: dict[str, Any]) -> None:
        """Send message to all subscribers of the given category.

        A subscriber whose queue is full has already lost events, so its
        queue is shut down. The transport's event writer then closes that
        connection, which tells the client to reconnect and resynchronize
        instead of silently receiving nothing.
        """
        dead: list[int] = []
        for sub_id, sub in self._subscribers.items():
            if category in sub.events:
                try:
                    sub.queue.put_nowait(msg)
                except (asyncio.QueueFull, asyncio.QueueShutDown):
                    dead.append(sub_id)
                    log.warning("Event subscriber %d fell behind; closing its connection", sub_id)

        for sub_id in dead:
            if sub := self._subscribers.pop(sub_id, None):
                self._closed.add(sub.queue)
                sub.queue.shutdown(immediate=True)

    @property
    def subscriber_count(self) -> int:
        return len(self._subscribers)


class _Subscriber:
    __slots__ = ("events", "queue")

    def __init__(self, queue: asyncio.Queue[dict[str, Any]], events: set[str]) -> None:
        self.queue = queue
        self.events = events


def _device_to_dict(dev: DeviceInfo) -> dict[str, Any]:
    """Serialize DeviceInfo to the API wire format."""
    grid_width, grid_height = bitmap_grid_dimensions(dev.block_type)
    return {
        "uid": dev.uid,
        "serial": dev.serial,
        "block_type": _block_type_to_api(dev.block_type),
        "name": dev.name or dev.block_type.value,
        "battery_level": dev.battery_level,
        "battery_charging": dev.battery_charging,
        "grid_width": grid_width,
        "grid_height": grid_height,
        "key_count": key_count_for_block(dev.block_type),
        "firmware_version": dev.version or None,
        "ready": dev.ready,
    }


def _connection_to_dict(conn: DeviceConnection) -> dict[str, Any]:
    """Serialize DeviceConnection to the API wire format."""
    return {
        "device1_uid": conn.device1_uid,
        "device2_uid": conn.device2_uid,
        "port1": conn.port1,
        "port2": conn.port2,
    }


def _block_type_to_api(block_type: Any) -> str:
    """Convert BlockType enum to API string."""
    from blocksd.device.models import BlockType

    mapping = {
        BlockType.LIGHTPAD: "lightpad",
        BlockType.LIGHTPAD_M: "lightpad_m",
        BlockType.SEABOARD: "seaboard",
        BlockType.LUMI_KEYS: "lumi_keys",
        BlockType.LIVE: "live",
        BlockType.LOOP: "loop",
        BlockType.TOUCH: "touch",
        BlockType.DEV_CTRL: "developer",
        BlockType.UNKNOWN: "unknown",
    }
    return mapping.get(block_type, "unknown")
