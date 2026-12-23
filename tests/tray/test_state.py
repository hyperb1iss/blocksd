"""Menu contents and device tracking, without a desktop or a daemon."""

import pytest

from blocksd.cli.install import ServiceState
from blocksd.tray.state import Action, Daemon, Device, State, apply_event, menu

LUMI = Device(1, "LUMI Keys Block", 92, True)
PAD = Device(2, "Lightpad Block M", 64, False)
URL = "http://127.0.0.1:9140"


def wire(device: Device, **changes) -> dict:
    return {
        "uid": device.uid,
        "name": device.name,
        "battery_level": device.battery,
        "battery_charging": device.charging,
        **changes,
    }


def rows(state: State) -> list[list[tuple[str, Action | None]]]:
    return [[(row.label, row.action) for row in section] for section in menu(state)]


def test_online_menu_shows_devices_dashboard_and_service_controls():
    daemon = Daemon(True, URL, (LUMI, PAD), ServiceState.RUNNING)
    assert rows(State(daemon)) == [
        [("blocksd online", None)],
        [
            ("LUMI Keys Block  92% charging", Action.DASHBOARD),
            ("Lightpad Block M  64%", Action.DASHBOARD),
        ],
        [("open dashboard", Action.DASHBOARD)],
        [("restart service", Action.RESTART), ("stop service", Action.STOP)],
        [("quit tray", Action.QUIT)],
    ]


def test_daemon_started_by_hand_offers_no_service_controls_or_missing_dashboard():
    daemon = Daemon(True, None, (), ServiceState.STOPPED)
    assert rows(State(daemon)) == [
        [("blocksd online", None)],
        [("no devices connected", None)],
        [("quit tray", Action.QUIT)],
    ]


@pytest.mark.parametrize(
    ("service", "row"),
    [
        (ServiceState.MISSING, ("service not installed", None)),
        (ServiceState.STOPPED, ("start service", Action.START)),
        # The service can still be shutting down when its socket closes.
        (ServiceState.RUNNING, ("start service", Action.START)),
    ],
)
def test_offline_menu_only_offers_to_start_an_installed_service(service, row):
    assert rows(State(Daemon(service=service))) == [
        [("blocksd offline", None)],
        [row],
        [("quit tray", Action.QUIT)],
    ]


def test_service_action_in_progress_replaces_the_controls_and_failure_keeps_them():
    daemon = Daemon(service=ServiceState.STOPPED)
    assert rows(State(daemon, pending=Action.START))[1] == [("starting service", None)]
    assert rows(State(daemon, failed=Action.START))[1] == [
        ("start failed", None),
        ("start service", Action.START),
    ]


def test_topology_event_updates_its_group_and_keeps_devices_on_other_cables():
    event = {"type": "topology_changed", "devices": [wire(PAD, battery_level=40)]}
    updated = apply_event((LUMI, PAD), event)
    assert updated == (LUMI, Device(2, "Lightpad Block M", 40, False))


def test_devices_leave_and_return_by_identity():
    remaining = apply_event((LUMI, PAD), {"type": "device_removed", "uid": LUMI.uid})
    assert remaining == (PAD,)
    again = apply_event(remaining, {"type": "device_added", "device": wire(LUMI)})
    assert again == (PAD, LUMI)
    assert apply_event(again, {"type": "device_added", "device": wire(LUMI)}) == again
    assert apply_event(again, {"type": "error", "message": "queue overflowed"}) == again
