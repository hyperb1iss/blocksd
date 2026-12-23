"""API servers for blocksd — Unix socket (Hypercolor) and TCP/WebSocket (web UI).

Two server classes share the same TopologyManager:
- **ApiServer** — Unix domain socket, NDJSON + binary frame protocol
- **WebServer** — HTTP static files + WebSocket, same NDJSON message set
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import sys
import time
from typing import TYPE_CHECKING, Any

from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosed
from websockets.frames import CloseCode

from blocksd.api.commands import ApiCommands
from blocksd.api.events import EVENT_OVERFLOW_MESSAGE
from blocksd.api.http import http_response, serve_static, websocket_origin_allowed
from blocksd.api.protocol import (
    BINARY_FRAME_SIZE,
    BINARY_MAGIC,
    MAX_MESSAGE_SIZE,
    encode_json,
)
from blocksd.api.unix_socket import UnixSocketClaim
from blocksd.paths import default_socket_path
from blocksd.web import resolve_static_dir

if TYPE_CHECKING:
    from pathlib import Path

    from websockets.asyncio.server import Server, ServerConnection
    from websockets.http11 import Request, Response

    from blocksd.config.presets import PresetService
    from blocksd.device.models import ConfigValue
    from blocksd.topology.manager import TopologyManager

log = logging.getLogger(__name__)

_OVERFLOW_ERROR = {"type": "error", "message": EVENT_OVERFLOW_MESSAGE}
# How long shutdown waits for WebSocket clients to answer its close frame.
_CLOSE_GRACE_SECONDS = 1.0


class _ApiTransport(ApiCommands):
    """Own client handler tasks and topology subscriptions."""

    def __init__(
        self,
        manager: TopologyManager,
        *,
        presets: PresetService | None = None,
        web_url: str | None = None,
    ) -> None:
        super().__init__(manager, presets=presets, web_url=web_url)
        self._clients: set[asyncio.Task[None]] = set()
        self._events_attached = False

    async def _cancel_clients(self) -> None:
        clients = list(self._clients)
        for task in clients:
            task.cancel()
        await asyncio.gather(*clients, return_exceptions=True)

    def _attach_events(self) -> None:
        self._manager.on_device_added.append(self._broadcaster.broadcast_device_added)
        self._manager.on_device_removed.append(self._broadcaster.broadcast_device_removed)
        self._manager.on_touch_event.append(self._broadcaster.broadcast_touch)
        self._manager.on_button_event.append(self._broadcaster.broadcast_button)
        self._manager.on_topology_changed.append(self._broadcaster.broadcast_topology_changed)
        self._manager.on_config_changed.append(self._on_config_changed)
        self._manager.on_config_reset.append(self._on_config_reset)
        self._manager.on_config_complete.append(self._on_config_complete)
        self._events_attached = True

    def _on_config_changed(self, uid: int, config: ConfigValue) -> None:
        device = self._manager.find_device(uid)
        self._broadcaster.broadcast_config_changed(
            uid, config, serial=device.serial if device else None
        )

    def _on_config_reset(self, uid: int) -> None:
        device = self._manager.find_device(uid)
        self._broadcaster.broadcast_config_reset(uid, serial=device.serial if device else None)

    def _on_config_complete(self, uid: int) -> None:
        device = self._manager.find_device(uid)
        self._broadcaster.broadcast_config_complete(uid, serial=device.serial if device else None)

    def _detach_events(self) -> None:
        if not self._events_attached:
            return
        self._manager.on_device_added.remove(self._broadcaster.broadcast_device_added)
        self._manager.on_device_removed.remove(self._broadcaster.broadcast_device_removed)
        self._manager.on_touch_event.remove(self._broadcaster.broadcast_touch)
        self._manager.on_button_event.remove(self._broadcaster.broadcast_button)
        self._manager.on_topology_changed.remove(self._broadcaster.broadcast_topology_changed)
        self._manager.on_config_changed.remove(self._on_config_changed)
        self._manager.on_config_reset.remove(self._on_config_reset)
        self._manager.on_config_complete.remove(self._on_config_complete)
        self._events_attached = False


class ApiServer(_ApiTransport):
    """Unix socket API server for external integration.

    Wires into the TopologyManager's callbacks to broadcast device/touch/button
    events to subscribed clients.
    """

    def __init__(
        self,
        manager: TopologyManager,
        socket_path: Path | None = None,
        *,
        presets: PresetService | None = None,
        web_url: str | None = None,
    ) -> None:
        super().__init__(manager, presets=presets, web_url=web_url)
        self._socket_path = socket_path or default_socket_path()
        self._claim = UnixSocketClaim(
            self._socket_path,
            private_directory=socket_path is None and sys.platform == "darwin",
        )
        self._server: asyncio.Server | None = None
        self._start_time = time.monotonic()
        self._client_count = 0

    async def start(self) -> None:
        """Bind the socket and start accepting connections."""
        if self._server is not None:
            return
        listener = self._claim.acquire()
        assert sys.platform != "win32"  # the claim refuses there
        try:
            self._server = await asyncio.start_unix_server(
                self._accept,
                sock=listener,
                limit=MAX_MESSAGE_SIZE,
                cleanup_socket=False,
            )
        except OSError:
            self._claim.release()
            listener.close()
            raise

        # Wire up event broadcasting
        self._attach_events()

        self._start_time = time.monotonic()
        log.info("API server listening on %s", self._socket_path)

    async def stop(self) -> None:
        """Remove the socket, join all clients, and release callback ownership."""
        try:
            self._claim.release()
        finally:
            if self._server is not None:
                self._server.close()
                # Closing would wait for clients that no longer read their events.
                self._server.abort_clients()
                await self._cancel_clients()
                await self._server.wait_closed()
                self._server = None
            self._detach_events()

        log.info("API server stopped")

    def _accept(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if self._server is None or not self._server.is_serving():
            writer.close()
            return
        task = asyncio.create_task(self._handle_client(reader, writer))
        self._clients.add(task)
        task.add_done_callback(self._clients.discard)
        task.add_done_callback(lambda _: writer.close())

    async def _handle_client(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        """Handle a single client connection."""
        self._client_count += 1
        client_id = self._client_count
        log.info("Client %d connected", client_id)

        # Event queue for this client's subscriptions
        event_queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=1024)
        sub_id: int | None = None

        # Start event writer task
        event_task = asyncio.create_task(
            self._event_writer(writer, event_queue),
            name=f"api-events:{client_id}",
        )

        try:
            while True:
                # Peek at first byte to determine message type
                first_byte = await reader.read(1)
                if not first_byte:
                    break  # EOF

                if first_byte[0] == BINARY_MAGIC:
                    # Binary frame — read remaining bytes
                    remaining = await reader.readexactly(BINARY_FRAME_SIZE - 1)
                    data = first_byte + remaining
                    accepted = self._handle_binary_frame(data)
                    writer.write(b"\x01" if accepted else b"\x00")
                    await writer.drain()
                else:
                    # JSON — read until newline
                    rest = await reader.readline()
                    if not rest:
                        break
                    line = first_byte + rest
                    response, new_sub_id = await self._handle_json_async(line, event_queue, sub_id)
                    if new_sub_id is not None:
                        sub_id = new_sub_id
                    if response:
                        writer.write(encode_json(response))
                        await writer.drain()

        except (asyncio.IncompleteReadError, ConnectionResetError, BrokenPipeError):
            pass
        except Exception:
            log.exception("Client %d error", client_id)
        finally:
            event_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await event_task
            if sub_id is not None:
                self._broadcaster.unsubscribe(sub_id)
            writer.close()
            with contextlib.suppress(Exception):
                await writer.wait_closed()
            log.info("Client %d disconnected", client_id)

    @staticmethod
    async def _event_writer(
        writer: asyncio.StreamWriter,
        queue: asyncio.Queue[dict[str, Any]],
    ) -> None:
        """Drain event queue and write to client."""
        try:
            while True:
                event = await queue.get()
                writer.write(encode_json(event))
                await writer.drain()
        except asyncio.QueueShutDown:
            writer.write(encode_json(_OVERFLOW_ERROR))
            writer.close()
        except (ConnectionResetError, BrokenPipeError, asyncio.CancelledError):
            pass


# ── WebServer (HTTP + WebSocket) ─────────────────────────────────────────────


class WebServer(_ApiTransport):
    """HTTP static file server + WebSocket API for the web UI.

    Serves the built SPA from a static directory and upgrades ``/ws`` to a
    WebSocket connection using the same NDJSON protocol as the Unix socket API.
    """

    def __init__(
        self,
        manager: TopologyManager,
        host: str = "127.0.0.1",
        port: int = 9010,
        static_dir: Path | None = None,
        *,
        presets: PresetService | None = None,
        web_url: str | None = None,
        allowed_origins: tuple[str, ...] = (),
    ) -> None:
        super().__init__(manager, presets=presets, web_url=web_url)
        self._host = host
        self._port = port
        self._allowed_origins = allowed_origins
        self._static_dir = static_dir or resolve_static_dir()
        self._start_time = time.monotonic()
        self._server: Server | None = None

    async def start(self) -> None:
        """Start the TCP server and wire event broadcasting."""
        if self._server is not None:
            return
        self._server = await serve(
            self._handle_websocket,
            self._host,
            self._port,
            process_request=self._process_request,
            max_size=MAX_MESSAGE_SIZE,
            open_timeout=30,
            # LED frames and events are small and frequent.
            compression=None,
            # A subscriber that vanishes is noticed when its events back up.
            ping_interval=None,
            server_header=None,
        )

        self._attach_events()

        self._start_time = time.monotonic()
        log.info("Web UI at http://%s:%d", self._host, self._port)

    async def stop(self) -> None:
        """Close WebSockets, join all clients, and release callback ownership."""
        if self._server is not None:
            open_connections = self._server.connections
            # The library stops listening in a later loop turn. A connection
            # accepted until then would escape abort_clients() below.
            self._server.server.close()
            self._server.close()
            with contextlib.suppress(TimeoutError):
                async with asyncio.timeout(_CLOSE_GRACE_SECONDS):
                    for connection in open_connections:
                        await connection.wait_closed()
            # The rest stopped reading or never completed a request.
            self._server.server.abort_clients()
            await self._cancel_clients()
            await self._server.wait_closed()
            self._server = None
        self._detach_events()

    def _process_request(self, _connection: ServerConnection, request: Request) -> Response | None:
        """Answer HTTP requests; return None to let a WebSocket handshake proceed."""
        path = request.path.split("?", 1)[0]
        if path == "/ws" and "Upgrade" in request.headers:
            if websocket_origin_allowed(request.headers, self._host, self._allowed_origins):
                return None
            return http_response(403, b"Open the dashboard on this server to control devices.")
        if request.method == "GET":
            return serve_static(path, self._static_dir)
        if request.method == "OPTIONS":
            return http_response(204, b"")
        return http_response(405, b"Method Not Allowed")

    async def _handle_websocket(self, websocket: ServerConnection) -> None:
        """WebSocket message loop with the same commands as the Unix socket API."""
        task = asyncio.current_task()
        assert task is not None
        self._clients.add(task)
        task.add_done_callback(self._clients.discard)
        log.info("WebSocket client connected")

        event_queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=1024)
        sub_id: int | None = None
        event_task = asyncio.create_task(self._ws_event_writer(websocket, event_queue))

        try:
            async for message in websocket:
                if isinstance(message, bytes):
                    self._handle_binary_frame(message)
                    continue
                response, new_sub_id = await self._handle_json_async(
                    message.encode(), event_queue, sub_id
                )
                if new_sub_id is not None:
                    sub_id = new_sub_id
                if response:
                    await self._ws_send(websocket, response)
        except ConnectionClosed:
            pass
        finally:
            event_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await event_task
            if sub_id is not None:
                self._broadcaster.unsubscribe(sub_id)
            log.info("WebSocket client disconnected")

    async def _ws_send(self, websocket: ServerConnection, msg: dict[str, Any]) -> None:
        await websocket.send(json.dumps(msg, separators=(",", ":")))

    async def _ws_event_writer(
        self,
        websocket: ServerConnection,
        queue: asyncio.Queue[dict[str, Any]],
    ) -> None:
        """Drain event queue and send as WebSocket text messages."""
        try:
            while True:
                await self._ws_send(websocket, await queue.get())
        except asyncio.QueueShutDown:
            with contextlib.suppress(ConnectionClosed):
                await self._ws_send(websocket, _OVERFLOW_ERROR)
                await websocket.close(CloseCode.POLICY_VIOLATION, "event queue overflowed")
        except ConnectionClosed:
            pass
