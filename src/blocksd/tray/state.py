"""What the tray shows, independent of the desktop that draws it."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, Any, Self

from blocksd.cli.install import ServiceState

if TYPE_CHECKING:
    from collections.abc import Iterable


class Action(StrEnum):
    """Everything a menu row can do. Service actions match systemctl verbs."""

    DASHBOARD = "dashboard"
    START = "start"
    STOP = "stop"
    RESTART = "restart"
    QUIT = "quit"


_IN_PROGRESS = {
    Action.START: "starting service",
    Action.STOP: "stopping service",
    Action.RESTART: "restarting service",
}


@dataclass(frozen=True)
class Device:
    uid: int
    name: str
    battery: int
    charging: bool

    @classmethod
    def from_wire(cls, record: dict[str, Any]) -> Self:
        return cls(
            uid=record["uid"],
            name=record["name"],
            battery=record["battery_level"],
            charging=record["battery_charging"],
        )


@dataclass(frozen=True)
class Daemon:
    """One observation of the daemon and the service that runs it."""

    online: bool = False
    dashboard: str | None = None
    devices: tuple[Device, ...] = ()
    service: ServiceState = ServiceState.MISSING


@dataclass(frozen=True)
class State:
    daemon: Daemon = field(default_factory=Daemon)
    pending: Action | None = None
    failed: Action | None = None


@dataclass(frozen=True)
class Row:
    """A menu line. Without an action it is information only."""

    label: str
    action: Action | None = None


def apply_event(devices: tuple[Device, ...], event: dict[str, Any]) -> tuple[Device, ...]:
    """Fold a daemon event into the connected devices.

    A topology event covers one USB group, so it adds and updates but never
    removes. The daemon reports every departure as device_removed.
    """
    match event.get("type"):
        case "device_added":
            return _merge(devices, [event["device"]])
        case "topology_changed":
            return _merge(devices, event["devices"])
        case "device_removed":
            return tuple(device for device in devices if device.uid != event["uid"])
    return devices


def _merge(devices: tuple[Device, ...], records: Iterable[dict[str, Any]]) -> tuple[Device, ...]:
    merged = {device.uid: device for device in devices}
    merged |= {record["uid"]: Device.from_wire(record) for record in records}
    return tuple(merged.values())


def headline(state: State) -> str:
    return "blocksd online" if state.daemon.online else "blocksd offline"


def menu(state: State) -> list[list[Row]]:
    """Return the menu as sections, which hosts divide with separators."""
    daemon = state.daemon
    sections = [[Row(headline(state))]]
    if daemon.online:
        dashboard = Action.DASHBOARD if daemon.dashboard else None
        # Hosts grey out rows without an action, which reads as disconnected.
        sections.append(
            [Row(_describe(device), dashboard) for device in daemon.devices]
            or [Row("no devices connected")]
        )
        if dashboard:
            sections.append([Row("open dashboard", dashboard)])
    sections.append(_service_rows(state))
    sections.append([Row("quit tray", Action.QUIT)])
    return [section for section in sections if section]


def _service_rows(state: State) -> list[Row]:
    if state.pending:
        return [Row(_IN_PROGRESS[state.pending])]
    rows = [Row(f"{state.failed} failed")] if state.failed else []
    if state.daemon.online:
        # A daemon started by hand is not the service's to stop.
        if state.daemon.service is ServiceState.RUNNING:
            rows += [Row("restart service", Action.RESTART), Row("stop service", Action.STOP)]
    elif state.daemon.service is ServiceState.MISSING:
        rows.append(Row("service not installed"))
    else:
        rows.append(Row("start service", Action.START))
    return rows


def _describe(device: Device) -> str:
    return f"{device.name}  {device.battery}%{' charging' if device.charging else ''}"
