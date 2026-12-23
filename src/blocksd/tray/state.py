"""What the tray shows, independent of the desktop that draws it."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Self

from blocksd.cli.install import ServiceState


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
    ready: bool = True

    @classmethod
    def from_wire(cls, record: dict[str, Any]) -> Self:
        return cls(
            uid=record["uid"],
            name=record["name"],
            battery=record["battery_level"],
            charging=record["battery_charging"],
            # A daemon still running from before an upgrade does not report it.
            ready=record.get("ready", True),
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
    match state.daemon.service:
        case ServiceState.RUNNING:
            rows += [Row("restart service", Action.RESTART), Row("stop service", Action.STOP)]
        # A daemon that is online without the service was started by hand.
        case ServiceState.STOPPED if not state.daemon.online:
            rows.append(Row("start service", Action.START))
        case ServiceState.MISSING if not state.daemon.online:
            rows.append(Row("service not installed"))
    return rows


def _describe(device: Device) -> str:
    if not device.ready:
        return f"{device.name}  not answering"
    return f"{device.name}  {device.battery}%{' charging' if device.charging else ''}"
