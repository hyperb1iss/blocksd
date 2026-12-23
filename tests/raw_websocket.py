"""A WebSocket client on a plain socket, able to send frames no library would."""

import asyncio
import os
import struct

CONTINUATION, TEXT, BINARY, CLOSE, PING, PONG = 0x0, 0x1, 0x2, 0x8, 0x9, 0xA


def client_frame(
    opcode: int,
    payload: bytes = b"",
    *,
    fin: bool = True,
    reserved: int = 0,
    masked: bool = True,
    declared_length: int | None = None,
) -> bytes:
    """Encode one frame; *declared_length* may disagree with the payload."""
    length = len(payload) if declared_length is None else declared_length
    mask_bit = 0x80 if masked else 0
    header = bytes([(0x80 if fin else 0) | reserved << 4 | opcode])
    if length < 126:
        header += bytes([mask_bit | length])
    elif length < 1 << 16:
        header += struct.pack("!BH", mask_bit | 126, length)
    else:
        header += struct.pack("!BQ", mask_bit | 127, length)
    if not masked:
        return header + payload
    key = os.urandom(4)
    return header + key + bytes(byte ^ key[i % 4] for i, byte in enumerate(payload))


async def read_server_frame(reader: asyncio.StreamReader) -> tuple[int, bytes] | None:
    """Read one unmasked server frame, or None once the server has disconnected."""
    try:
        first, length = await reader.readexactly(2)
    except (asyncio.IncompleteReadError, ConnectionResetError):
        return None
    assert first & 0x80, "the server never fragments its messages"
    assert not first & 0x70, "no extension was negotiated"
    assert not length & 0x80, "server frames must not be masked"
    if length == 126:
        (length,) = struct.unpack("!H", await reader.readexactly(2))
    elif length == 127:
        (length,) = struct.unpack("!Q", await reader.readexactly(8))
    return first & 0x0F, await reader.readexactly(length)


async def open_handshake(
    port: int, headers: dict[str, str | None] | None = None, *, target: str = "/ws"
) -> tuple[bytes, asyncio.StreamReader, asyncio.StreamWriter]:
    """Send an upgrade request and return the response head. A None header is omitted."""
    fields: dict[str, str | None] = {
        "Host": f"localhost:{port}",
        "Upgrade": "websocket",
        "Connection": "Upgrade",
        "Sec-WebSocket-Key": "dGhlIHNhbXBsZSBub25jZQ==",
        "Sec-WebSocket-Version": "13",
    }
    fields.update(headers or {})
    lines = [f"{name}: {value}" for name, value in fields.items() if value is not None]
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write("\r\n".join([f"GET {target} HTTP/1.1", *lines, "", ""]).encode())
    head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 5)
    return head, reader, writer
