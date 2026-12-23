"""Clients can read the light on a Block, but only while blocksd is lighting it."""

import asyncio
import base64
import json

import pytest

from blocksd.api.server import ApiServer
from blocksd.device.models import BlockType, DeviceInfo, Topology
from blocksd.littlefoot.bitmap_lifecycle import PRESENTED_BASE
from blocksd.protocol.remote_heap import RemoteHeap
from blocksd.topology.detector import MidiPortPair
from blocksd.topology.device_group import DeviceGroup
from blocksd.topology.manager import TopologyManager, _GroupEntry
from tests.led.test_program import finish_upload
from tests.topology.test_device_group import MockMidiConnection

RED = bytes([255, 0, 0])


@pytest.fixture(
    params=[(BlockType.LIGHTPAD_M, 225, "frame"), (BlockType.LUMI_KEYS, 24, "key_frame")]
)
def rig(request):
    block_type, count, frame_type = request.param
    device = DeviceInfo(
        uid=7, topology_index=1, serial="SIM7", block_type=block_type, version="1.3.9", ready=True
    )
    group = DeviceGroup(MockMidiConnection())
    group._devices[7] = device
    group.topology = Topology([device], [])
    group._heaps[7] = RemoteHeap(7200)
    manager = TopologyManager()
    manager._groups["sim"] = _GroupEntry(group, MidiPortPair(0, 0, "sim"))
    return ApiServer(manager), group, count, frame_type


def ask(server, **message):
    response, _ = server._handle_json(json.dumps(message).encode(), asyncio.Queue(), None)
    return response


def colors(server):
    pixels = ask(server, type="led_get", uid=7)["pixels"]
    return None if pixels is None else base64.b64decode(pixels)


def start(group):
    """Acknowledge the upload and answer the renderer's challenge."""
    program = group._led_programs[7]
    finish_upload(group._heaps[7])
    program.on_ready(program.advance(1e9))
    return program


def write(server, count, frame_type):
    pixels = base64.b64encode(RED * count).decode()
    assert ask(server, type=frame_type, uid=7, pixels=pixels)["accepted"]


def test_colors_are_absent_until_the_renderer_runs(rig):
    server, group, count, frame_type = rig
    assert colors(server) is None
    write(server, count, frame_type)
    assert colors(server) is None
    start(group)
    assert colors(server) is not None


def test_colors_match_the_written_frame(rig):
    server, group, count, frame_type = rig
    write(server, count, frame_type)
    program = start(group)
    if frame_type == "frame":
        assert colors(server) == bytes(count * 3), "an unconfirmed Lightpad frame is not shown yet"
        finish_upload(group._heaps[7])
        request = program.advance(2e9)
        program.on_ready((PRESENTED_BASE | (request[0] & 1), request[1], request[2]))
    assert colors(server) == bytes([248, 0, 0]) * count


def test_colors_end_with_the_lighting_program(rig):
    server, group, count, frame_type = rig
    write(server, count, frame_type)
    start(group)
    group.reset_program(7)
    assert colors(server) is None


def test_request_id_is_returned(rig):
    server, *_ = rig
    assert ask(server, type="led_get", uid=7, id="a") == {
        "type": "led_colors",
        "uid": 7,
        "pixels": None,
        "id": "a",
    }
