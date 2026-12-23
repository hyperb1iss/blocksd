"""Menu contents and device tracking, without a desktop or a daemon."""

import pytest

from blocksd.cli.install import ServiceState
from blocksd.tray.state import Action, Daemon, Device, State, menu

LUMI = Device(1, "LUMI Keys Block", 92, True)
PAD = Device(2, "Lightpad Block M", 64, False)
URL = "http://127.0.0.1:9140"


def wire(device: Device) -> dict:
    return {
        "uid": device.uid,
        "name": device.name,
        "battery_level": device.battery,
        "battery_charging": device.charging,
        "ready": device.ready,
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
    ("service", "expected"),
    [
        (ServiceState.MISSING, [("service not installed", None)]),
        (ServiceState.STOPPED, [("start service", Action.START)]),
        # Starting a service that already runs does nothing, so it is not offered.
        (
            ServiceState.RUNNING,
            [("restart service", Action.RESTART), ("stop service", Action.STOP)],
        ),
    ],
)
def test_offline_menu_offers_what_the_service_state_allows(service, expected):
    assert rows(State(Daemon(service=service))) == [
        [("blocksd offline", None)],
        expected,
        [("quit tray", Action.QUIT)],
    ]


def test_service_action_in_progress_replaces_the_controls_and_failure_keeps_them():
    daemon = Daemon(service=ServiceState.STOPPED)
    assert rows(State(daemon, pending=Action.START))[1] == [("starting service", None)]
    assert rows(State(daemon, failed=Action.START))[1] == [
        ("start failed", None),
        ("start service", Action.START),
    ]


def test_silent_block_says_so_instead_of_showing_a_battery_level():
    silent = Device(1, "LUMI Keys Block", 92, True, ready=False)
    daemon = Daemon(True, URL, (silent, PAD), ServiceState.RUNNING)
    assert rows(State(daemon))[1] == [
        ("LUMI Keys Block  not answering", Action.DASHBOARD),
        ("Lightpad Block M  64%", Action.DASHBOARD),
    ]


def test_daemon_without_readiness_reports_is_not_shown_as_silent():
    record = wire(PAD)
    del record["ready"]
    assert Device.from_wire(record) == PAD
