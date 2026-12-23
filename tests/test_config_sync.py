"""System-setting sync requests reach hardware without changing its values."""

import asyncio
import json
from unittest.mock import Mock

import pytest

from blocksd.api.server import ApiServer, WebServer
from blocksd.config.presets import PresetService, PresetStore
from blocksd.protocol.builder import build_config_request_factory_sync
from blocksd.topology.detector import MidiPortPair
from blocksd.topology.device_group import DeviceGroup, GroupState
from blocksd.topology.manager import TopologyManager
from tests.topology.test_device_group import (
    MockMidiConnection,
    _build_ack_packet,
    _build_topology_packet,
)

# SDK addRequestFactorySyncMessage: message 0x10, command 0x02, checksum 0x44.
FACTORY_SYNC = bytes.fromhex("f00021107700100244f7")


@pytest.fixture
def connected():
    connection = MockMidiConnection()
    group = DeviceGroup(connection)
    group.state = GroupState.REQUESTING_TOPOLOGY
    group._process_message(_build_topology_packet(["LKB0000000000000"]))
    device = group.topology.devices[0]
    group.on_packet_ack(device.topology_index, 0)
    manager = TopologyManager()
    manager._groups["keyboard"] = Mock(group=group)
    return manager, group, connection, device


def test_factory_sync_matches_sdk_wire_format():
    assert build_config_request_factory_sync(0) == FACTORY_SYNC
    assert build_config_request_factory_sync(22) == bytes.fromhex("f00021107716100244f7")


def test_api_connection_requests_factory_settings_once(connected):
    _manager, group, connection, device = connected
    assert connection.sent == [FACTORY_SYNC]
    group.on_packet_ack(device.topology_index, 1)
    assert connection.sent == [FACTORY_SYNC]
    assert group.get_config(device.uid) == {}


@pytest.mark.parametrize("server_class", [ApiServer, WebServer])
@pytest.mark.parametrize("target", ["serial", "uid"])
def test_refresh_routes_request_and_returns_only_observed_values(connected, server_class, target):
    manager, group, connection, device = connected
    group.on_config_update(device.topology_index, 4, -1, -4, 6)
    other_connection = MockMidiConnection()
    manager._groups = {"other": Mock(group=DeviceGroup(other_connection)), **manager._groups}
    server = server_class(manager)
    request = {"type": "config_get", target: getattr(device, target), "refresh": True, "id": "read"}
    response, _ = server._handle_json(json.dumps(request).encode(), asyncio.Queue(), None)
    assert response is not None
    assert response["type"] == "config_values"
    assert response["id"] == "read"
    assert response["values"] == [{"item": 4, "value": -1, "min": -4, "max": 6, "writable": True}]
    assert connection.sent == [FACTORY_SYNC, FACTORY_SYNC]
    assert other_connection.sent == []
    assert group.get_config(device.uid)[4].value == -1


@pytest.mark.parametrize("refresh", [None, False])
def test_cached_get_does_not_send_a_hardware_request(connected, refresh):
    manager, _group, connection, device = connected
    request = {"type": "config_get", "uid": device.uid}
    if refresh is not None:
        request["refresh"] = refresh
    response, _ = ApiServer(manager)._handle_json(
        json.dumps(request).encode(), asyncio.Queue(), None
    )
    assert response is not None
    assert response["values"] == []
    assert connection.sent == [FACTORY_SYNC]


@pytest.mark.parametrize("refresh", [None, 0, 1, "true", []])
def test_refresh_requires_boolean(connected, refresh):
    manager, _group, connection, device = connected
    response, _ = ApiServer(manager)._handle_json(
        json.dumps({"type": "config_get", "uid": device.uid, "refresh": refresh}).encode(),
        asyncio.Queue(),
        None,
    )
    assert response is not None
    assert response["type"] == "error"
    assert response["message"] == "refresh must be a boolean"
    assert connection.sent == [FACTORY_SYNC]


@pytest.mark.parametrize("failure", ["disconnected", "not_ready", "send_failed"])
def test_refresh_reports_device_or_send_failure(connected, failure):
    manager, group, connection, device = connected
    if failure == "disconnected":
        group._remove_device(device.uid)
    elif failure == "not_ready":
        group._pings.clear()
    else:
        connection.close()
    response, _ = ApiServer(manager)._handle_json(
        json.dumps(
            {"type": "config_get", "uid": device.uid, "refresh": True, "id": "read"}
        ).encode(),
        asyncio.Queue(),
        None,
    )
    assert response is not None
    assert response["type"] == "error"
    assert response["id"] == "read"
    assert (
        "not connected" in response["message"]
        or "not ready or MIDI send failed" in response["message"]
    )
    assert connection.sent == [FACTORY_SYNC]


def test_device_strings_stop_at_nul_and_blank_names_keep_existing_name(connected):
    _manager, group, _connection, device = connected
    group.on_device_name(device.topology_index, "studio keys\x00trailing")
    group.on_device_version(device.topology_index, "1.3.9\x00trailing")
    assert device.name == "studio keys"
    assert device.version == "1.3.9"
    group.on_device_name(device.topology_index, "\x00")
    group.on_device_name(device.topology_index, "   ")
    assert device.name == "studio keys"


@pytest.mark.parametrize("name", ["\x02bP\x07\x00", "\x00"])
def test_invalid_hardware_names_preserve_model_fallback(connected, name):
    _manager, group, _connection, device = connected
    assert device.name == ""
    group.on_device_name(device.topology_index, name)
    assert device.name == ""


@pytest.mark.parametrize("server_class", [ApiServer, WebServer])
async def test_config_reset_invalidates_cache_and_precedes_fresh_events(monkeypatch, server_class):
    from blocksd.topology import manager as module

    async def run_group(_self):
        await asyncio.Event().wait()

    monkeypatch.setattr(module, "open_connection", lambda *_args, **_kwargs: MockMidiConnection())
    monkeypatch.setattr(DeviceGroup, "run", run_group)
    manager = TopologyManager()
    server = server_class(manager)
    server._attach_events()
    queue = asyncio.Queue()
    server._broadcaster.subscribe(queue, {"config"})
    unrelated = asyncio.Queue()
    server._broadcaster.subscribe(unrelated, {"device"})
    try:
        manager._add_group(MidiPortPair(0, 0, "keyboard"))
        group = manager.groups[0]
        group.state = GroupState.REQUESTING_TOPOLOGY
        group._process_message(_build_topology_packet(["LKB0000000000000"]))
        device = group.topology.devices[0]
        group.on_packet_ack(device.topology_index, 0)
        while not unrelated.empty():
            unrelated.get_nowait()

        group.on_config_update(device.topology_index, 4, -1, -4, 6)
        assert queue.get_nowait()["type"] == "config_changed"
        group.on_config_factory_sync_reset(device.topology_index)
        assert manager.get_config(device.uid) == {}
        group.on_config_update(device.topology_index, 5, 2, -11, 11)
        assert queue.get_nowait() == {
            "type": "config_reset",
            "uid": device.uid,
            "serial": device.serial,
        }
        fresh = queue.get_nowait()
        assert fresh["type"] == "config_changed"
        assert fresh["item"] == 5
        assert set(manager.get_config(device.uid)) == {5}
        assert unrelated.empty()

        group.on_config_factory_sync_reset(device.topology_index)
        group.on_config_factory_sync_end(device.topology_index)
        assert queue.get_nowait()["type"] == "config_reset"
        assert queue.get_nowait() == {
            "type": "config_complete",
            "uid": device.uid,
            "serial": device.serial,
        }
        assert queue.empty()
        assert manager.get_config(device.uid) == {}
        await server.stop()
        assert manager.on_config_reset == manager.on_config_complete == []
        group.on_config_factory_sync_reset(device.topology_index)
        assert queue.empty()
    finally:
        await server.stop()
        await manager._shutdown()


# One LUMI 1.3.9 list as captured over USB: a reset, settings in several packets
# spread over 650 ms with another block's empty list in between, then the end.
LUMI_LIST = [
    (2, 1, 0, 2),
    (3, 48, 0, 96),
    (4, 0, -4, 5),
    (5, 0, -11, 11),
    (34, -9227359, -(2**31), 2**31 - 1),
    (100, 1, 0, 4),
]


@pytest.fixture
def presets(connected, tmp_path):
    manager, *_ = connected
    return PresetService(manager, PresetStore(tmp_path / "presets.json"))


def _ask(server, **request):
    response, _ = server._handle_json(json.dumps(request).encode(), asyncio.Queue(), None)
    assert response is not None
    return response


def test_preset_save_waits_for_the_streamed_list_to_end(connected, presets):
    manager, group, _connection, device = connected
    index = device.topology_index
    server = ApiServer(manager, presets=presets)

    def refused():
        response = _ask(server, type="preset_save", serial=device.serial, name="keys")
        assert _ask(server, type="config_get", serial=device.serial)["complete"] is False
        assert presets.store.list_presets() == []
        return response["type"] == "error" and "not finished reporting" in response["message"]

    assert refused()
    group.on_config_factory_sync_reset(index)
    assert refused()
    for setting in LUMI_LIST:
        group.on_config_update(index, *setting)
        assert refused()
    group.on_config_factory_sync_end(index)

    assert _ask(server, type="config_get", serial=device.serial)["complete"] is True
    saved = _ask(server, type="preset_save", serial=device.serial, name="keys")
    assert saved["type"] == "preset_saved"
    assert {value["item"] for value in saved["preset"]["values"]} == {s[0] for s in LUMI_LIST}

    # A refresh starts the list over, so the next snapshot waits for it too.
    group.on_config_factory_sync_reset(index)
    group.on_config_update(index, *LUMI_LIST[0])
    response = _ask(server, type="preset_save", serial=device.serial, name="partial")
    assert response["type"] == "error"
    assert [preset.name for preset in presets.store.list_presets()] == ["keys"]


def test_list_is_complete_only_when_seen_from_its_start(connected, presets):
    manager, group, _connection, device = connected
    index = device.topology_index
    group.on_config_factory_sync_reset(index)
    group.on_config_update(index, *LUMI_LIST[0])
    # Loading a program discards the settings already received in this list.
    group._clear_program_settings(device.uid)
    group.on_config_update(index, *LUMI_LIST[1])
    group.on_config_factory_sync_end(index)

    assert set(manager.get_config(device.uid)) == {LUMI_LIST[1][0]}
    assert not manager.config_complete(device.uid)
    with pytest.raises(ValueError, match="not finished reporting"):
        presets.save(device.uid, "tail only")


def test_device_that_never_ends_its_list_stays_incomplete(connected, presets):
    manager, group, _connection, device = connected
    completed = []
    group.on_config_complete.append(completed.append)
    group.on_config_factory_sync_reset(device.topology_index)
    for setting in LUMI_LIST:
        group.on_config_update(device.topology_index, *setting)

    assert not manager.config_complete(device.uid)
    assert completed == []
    # Settings already reported stay readable and writable.
    assert group.set_config(device.uid, 3, 50)
    with pytest.raises(ValueError, match="refresh the settings"):
        presets.save(device.uid, "never")


def test_empty_list_is_complete_and_has_nothing_to_save(connected, presets):
    manager, group, _connection, device = connected
    group.on_config_factory_sync_reset(device.topology_index)
    group.on_config_factory_sync_end(device.topology_index)
    assert manager.config_complete(device.uid)
    with pytest.raises(ValueError, match="No device-reported settings"):
        presets.save(device.uid, "empty")


def test_completion_belongs_to_one_device_and_ends_with_its_connection():
    group = DeviceGroup(MockMidiConnection())
    group.state = GroupState.REQUESTING_TOPOLOGY
    serials = ["LKB0000000000001", "LPM0000000000002"]
    group._process_message(_build_topology_packet(serials, [(0, 0, 1, 0)]))
    keyboard, lightpad = group.topology.devices
    for index in (0, 1):
        group.on_packet_ack(index, 0)

    group.on_config_factory_sync_reset(0)
    group.on_config_update(0, *LUMI_LIST[0])
    group.on_config_factory_sync_reset(1)
    group.on_config_factory_sync_end(1)
    assert not group.config_complete(keyboard.uid)
    assert group.config_complete(lightpad.uid)

    group.on_config_factory_sync_end(0)
    assert group.config_complete(keyboard.uid)
    group._remove_device(keyboard.uid)
    assert not group.config_complete(keyboard.uid)


def test_a_damaged_packet_keeps_its_list_from_counting_as_complete(connected, presets):
    manager, group, _connection, device = connected
    index = device.topology_index
    damaged = bytearray(_build_ack_packet(index))
    damaged[-2] ^= 1

    group.on_config_factory_sync_reset(index)
    group.on_config_update(index, *LUMI_LIST[0])
    group._process_message(bytes(damaged))
    group.on_config_factory_sync_end(index)
    assert not manager.config_complete(device.uid)
    with pytest.raises(ValueError, match="not finished reporting"):
        presets.save(device.uid, "damaged")

    group.on_config_factory_sync_reset(index)
    group.on_config_update(index, *LUMI_LIST[0])
    group.on_config_factory_sync_end(index)
    assert manager.config_complete(device.uid)
    group._process_message(bytes(damaged))
    assert manager.config_complete(device.uid), "a finished list is not affected"


def test_one_connection_reads_and_writes_a_devices_settings(connected, presets):
    """A Block on USB can also be listed by the Block it is joined to."""
    manager, first, _connection, device = connected
    other_connection = MockMidiConnection()
    second = DeviceGroup(other_connection)
    second.state = GroupState.REQUESTING_TOPOLOGY
    second._process_message(
        _build_topology_packet(["LPM0000000000002", device.serial], [(0, 0, 1, 0)])
    )
    second.on_packet_ack(1, 0)
    manager._groups["lightpad"] = Mock(group=second)

    def report(group, index, settings):
        group.on_config_factory_sync_reset(index)
        for setting in settings:
            group.on_config_update(index, *setting)

    report(first, device.topology_index, LUMI_LIST[:1])
    report(second, 1, LUMI_LIST)
    second.on_config_factory_sync_end(1)
    assert not manager.config_complete(device.uid), "the other connection's list may be old"
    with pytest.raises(ValueError, match="not finished reporting"):
        presets.save(device.uid, "partial")

    other_connection.sent.clear()
    item, _value, low, _high = LUMI_LIST[0]
    assert manager.set_config(device.uid, item, low)
    assert manager.request_config_sync(device.uid)
    assert other_connection.sent == []

    report(first, device.topology_index, LUMI_LIST)
    first.on_config_factory_sync_end(device.topology_index)
    saved = presets.save(device.uid, "whole").values
    assert {value.item for value in saved} == {setting[0] for setting in LUMI_LIST}
