"""RFC 6455 behavior of the dashboard endpoint, checked without a WebSocket library."""

import asyncio
import json
import struct
from unittest.mock import Mock

import pytest

from blocksd.api.server import WebServer
from blocksd.topology.manager import TopologyManager
from tests.raw_websocket import (
    BINARY,
    CLOSE,
    CONTINUATION,
    PING,
    PONG,
    TEXT,
    client_frame,
    open_handshake,
    read_server_frame,
)

NORMAL, PROTOCOL_ERROR, INVALID_DATA, TOO_BIG = 1000, 1002, 1007, 1009
LED_FRAME = struct.pack("<BBQ", 0xBD, 0x01, 7) + bytes([255, 0, 0]) * 225


def request(request_id: str) -> bytes:
    return json.dumps({"type": "ping", "id": request_id}, ensure_ascii=False).encode()


def close_payload(code: int, reason: bytes = b"") -> bytes:
    return struct.pack("!H", code) + reason


class Client:
    def __init__(self, port, reader, writer):
        self.port = port
        self.reader = reader
        self.writer = writer

    async def send(self, *frames: bytes) -> None:
        self.writer.write(b"".join(frames))
        await self.writer.drain()

    async def receive(self) -> tuple[int, bytes] | None:
        return await asyncio.wait_for(read_server_frame(self.reader), 2)

    async def expect_pong_message(self, request_id: str) -> None:
        frame = await self.receive()
        assert frame is not None
        assert frame[0] == TEXT
        response = json.loads(frame[1])
        assert (response["type"], response["id"]) == ("pong", request_id)

    async def expect_failure(self, code: int) -> None:
        frame = await self.receive()
        assert frame is not None, "disconnected without a close frame"
        assert (frame[0], frame[1][:2]) == (CLOSE, struct.pack("!H", code))
        assert await self.receive() is None


@pytest.fixture
def led_writes(monkeypatch):
    writes = Mock(return_value=True)
    monkeypatch.setattr(TopologyManager, "find_device", Mock())
    monkeypatch.setattr(TopologyManager, "set_led_data", writes)
    return writes


@pytest.fixture
async def port():
    server = WebServer(TopologyManager(), port=0)
    await server.start()
    assert server._server is not None
    yield server._server.sockets[0].getsockname()[1]
    await server.stop()


@pytest.fixture
async def client(port):
    head, reader, writer = await open_handshake(port)
    assert head.startswith(b"HTTP/1.1 101 ")
    yield Client(port, reader, writer)
    writer.close()


@pytest.mark.parametrize("sizes", [(1,), (5, 9), (0, 4, 0)])
async def test_fragmented_text_is_one_message(client, sizes):
    message = request("fragmented")
    frames, opcode = [], TEXT
    for size in sizes:
        frames.append(client_frame(opcode, message[:size], fin=False))
        message, opcode = message[size:], CONTINUATION
    await client.send(*frames, client_frame(CONTINUATION, message))
    await client.expect_pong_message("fragmented")


async def test_utf8_character_may_span_fragments(client):
    message = request("piano 🎹")
    split = message.index("🎹".encode()) + 2
    await client.send(
        client_frame(TEXT, message[:split], fin=False),
        client_frame(CONTINUATION, message[split:]),
    )
    await client.expect_pong_message("piano 🎹")


async def test_control_frames_may_interrupt_a_fragmented_message(client):
    message = request("interrupted")
    await client.send(
        client_frame(TEXT, message[:4], fin=False),
        client_frame(PING, b"between"),
        client_frame(PONG, b"unsolicited"),
        client_frame(CONTINUATION, message[4:]),
    )
    assert await client.receive() == (PONG, b"between")
    await client.expect_pong_message("interrupted")


async def test_fragmented_led_frame_is_written_once(client, led_writes):
    await client.send(
        client_frame(BINARY, LED_FRAME[:3], fin=False),
        client_frame(CONTINUATION, LED_FRAME[3:400], fin=False),
        client_frame(CONTINUATION, LED_FRAME[400:]),
        client_frame(TEXT, request("after")),
    )
    await client.expect_pong_message("after")
    led_writes.assert_called_once()
    uid, pixels = led_writes.call_args.args
    assert uid == 7
    assert pixels == bytes.fromhex("1f00") * 225


@pytest.mark.parametrize(
    "payload",
    [b"", LED_FRAME[:-1], LED_FRAME + b"\0", b"\0" + LED_FRAME[1:]],
    ids=["empty", "short", "long", "magic"],
)
async def test_malformed_led_frame_is_ignored(client, led_writes, payload):
    await client.send(client_frame(BINARY, payload), client_frame(TEXT, request("after")))
    await client.expect_pong_message("after")
    led_writes.assert_not_called()


async def test_led_frames_get_no_reply(client, led_writes):
    await client.send(client_frame(BINARY, LED_FRAME), client_frame(TEXT, request("after")))
    await client.expect_pong_message("after")
    led_writes.assert_called_once()


async def test_frames_arriving_one_byte_at_a_time(client):
    for byte in client_frame(TEXT, request("slow")):
        await client.send(bytes([byte]))
        await asyncio.sleep(0)
    await client.expect_pong_message("slow")


async def test_largest_control_payload_is_echoed(client):
    await client.send(client_frame(PING, b"x" * 125))
    assert await client.receive() == (PONG, b"x" * 125)


@pytest.mark.parametrize(
    ("payload", "reply"),
    [
        (b"", b""),
        (close_payload(NORMAL), close_payload(NORMAL)),
        (close_payload(NORMAL, b"done"), close_payload(NORMAL, b"done")),
        (close_payload(4000), close_payload(4000)),
    ],
)
async def test_close_is_echoed_then_disconnected(client, payload, reply):
    await client.send(client_frame(CLOSE, payload))
    assert await client.receive() == (CLOSE, reply)
    assert await client.receive() is None


@pytest.mark.parametrize(
    ("frames", "code"),
    [
        pytest.param([client_frame(TEXT, b"{}", masked=False)], PROTOCOL_ERROR, id="unmasked"),
        pytest.param([client_frame(TEXT, b"{}", reserved=4)], PROTOCOL_ERROR, id="rsv1"),
        pytest.param([client_frame(TEXT, b"{}", reserved=1)], PROTOCOL_ERROR, id="rsv3"),
        pytest.param([client_frame(0x3)], PROTOCOL_ERROR, id="reserved data opcode"),
        pytest.param([client_frame(0xB)], PROTOCOL_ERROR, id="reserved control opcode"),
        pytest.param([client_frame(PING, fin=False)], PROTOCOL_ERROR, id="fragmented ping"),
        pytest.param([client_frame(PING, b"x" * 126)], PROTOCOL_ERROR, id="long ping"),
        pytest.param([client_frame(CONTINUATION, b"x")], PROTOCOL_ERROR, id="stray continuation"),
        pytest.param(
            [client_frame(TEXT, b"{", fin=False), client_frame(TEXT, b"}")],
            PROTOCOL_ERROR,
            id="message inside a message",
        ),
        pytest.param([client_frame(CLOSE, b"\x03")], PROTOCOL_ERROR, id="one-byte close"),
        pytest.param([client_frame(CLOSE, close_payload(999))], PROTOCOL_ERROR, id="close 999"),
        pytest.param([client_frame(CLOSE, close_payload(1005))], PROTOCOL_ERROR, id="close 1005"),
        pytest.param(
            [client_frame(CLOSE, close_payload(NORMAL, b"\xff"))],
            INVALID_DATA,
            id="close reason not UTF-8",
        ),
        pytest.param([client_frame(TEXT, b'"\xff"')], INVALID_DATA, id="text not UTF-8"),
        pytest.param(
            [client_frame(TEXT, b'"\xf0\x9f', fin=False), client_frame(CONTINUATION, b'"')],
            INVALID_DATA,
            id="fragmented text not UTF-8",
        ),
        pytest.param(
            [client_frame(BINARY, declared_length=2 * 1024 * 1024 + 1)], TOO_BIG, id="too long"
        ),
        pytest.param(
            [
                client_frame(BINARY, bytes(1024 * 1024), fin=False),
                client_frame(CONTINUATION, declared_length=1024 * 1024 + 1),
            ],
            TOO_BIG,
            id="fragments too long together",
        ),
    ],
)
async def test_invalid_frames_fail_the_connection(client, frames, code):
    await client.send(*frames)
    await client.expect_failure(code)
    # One broken client must not disturb the next one.
    _, reader, writer = await open_handshake(client.port)
    healthy = Client(client.port, reader, writer)
    await healthy.send(client_frame(TEXT, request("next")))
    await healthy.expect_pong_message("next")
    writer.close()


async def test_message_at_the_size_limit_is_accepted(client):
    message = request("large").ljust(2 * 1024 * 1024)
    await client.send(client_frame(TEXT, message))
    await client.expect_pong_message("large")


@pytest.mark.parametrize(
    "headers",
    [
        {"Sec-WebSocket-Key": None},
        {"Sec-WebSocket-Key": "c2hvcnQ="},
        {"Sec-WebSocket-Version": None},
        {"Sec-WebSocket-Version": "8"},
        {"Connection": "keep-alive"},
    ],
    ids=["no key", "short key", "no version", "old version", "no upgrade"],
)
async def test_invalid_handshake_is_refused(port, headers):
    head, _, writer = await open_handshake(port, headers)
    writer.close()
    assert head.startswith(b"HTTP/1.1 4")


async def test_compression_is_not_negotiated(port):
    head, _, writer = await open_handshake(
        port, {"Sec-WebSocket-Extensions": "permessage-deflate; client_max_window_bits"}
    )
    writer.close()
    assert head.startswith(b"HTTP/1.1 101 ")
    assert b"sec-websocket-extensions" not in head.lower()


async def test_only_the_api_path_upgrades(port):
    head, _, writer = await open_handshake(port, target="/other")
    writer.close()
    assert head.startswith(b"HTTP/1.1 200 ")


async def test_two_origin_headers_are_refused(port):
    head, _, writer = await open_handshake(
        port, {"Origin": "https://untrusted.example", "origin": f"http://localhost:{port}"}
    )
    writer.close()
    assert head.startswith(b"HTTP/1.1 4")
