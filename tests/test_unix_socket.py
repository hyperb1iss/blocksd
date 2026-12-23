"""Ownership of the API socket path while daemons start and stop together."""

import asyncio
import contextlib
import errno
import json
import os
import socket
import tempfile
import threading
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from blocksd.api.server import ApiServer
from blocksd.api.unix_socket import UnixSocketClaim
from blocksd.topology.manager import TopologyManager


@pytest.fixture
def path():
    """Unix socket addresses must fit even when macOS TMPDIR is long."""
    with tempfile.TemporaryDirectory(prefix="blocksd-", dir="/tmp") as directory:
        yield Path(directory) / "api.sock"


class RivalDaemon:
    """A second daemon on its own event loop, started from inside a system call."""

    def __init__(self, path: Path) -> None:
        self._server = ApiServer(TopologyManager(), path, web_url="rival")
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever)
        self._thread.start()
        self.error: Exception | None = None
        self.started = False

    def start(self) -> None:
        try:
            asyncio.run_coroutine_threadsafe(self._server.start(), self._loop).result(5)
        except OSError as error:
            self.error = error
        else:
            self.started = True

    def close(self) -> None:
        asyncio.run_coroutine_threadsafe(self._server.stop(), self._loop).result(5)
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(5)
        self._loop.close()


@pytest.fixture
def rival(path):
    daemon = RivalDaemon(path)
    yield daemon
    daemon.close()


def run_before(monkeypatch, owner, name, action):
    """Run *action* once, immediately before the next call to ``owner.name``."""
    original = getattr(owner, name)
    pending = [action]

    def interleaved(*args, **kwargs):
        if pending:
            pending.pop()()
        return original(*args, **kwargs)

    monkeypatch.setattr(owner, name, interleaved)
    return pending


def leave_stale_socket(path):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as crashed:
        crashed.bind(str(path))


async def owner_of(path):
    """Return the name of the daemon answering on *path*."""
    reader, writer = await asyncio.open_unix_connection(str(path))
    try:
        writer.write(b'{"type":"ping"}\n')
        return json.loads(await asyncio.wait_for(reader.readline(), 2))["web_url"]
    finally:
        writer.close()
        await writer.wait_closed()


@pytest.mark.parametrize(
    ("stale", "owner", "call"),
    [
        (True, socket.socket, "connect"),
        (True, os, "unlink"),
        (True, socket.socket, "bind"),
        (False, socket.socket, "__init__"),
        (False, socket.socket, "bind"),
    ],
)
async def test_one_daemon_wins_a_concurrent_start(monkeypatch, path, rival, stale, owner, call):
    if stale:
        leave_stale_socket(path)
    server = ApiServer(TopologyManager(), path, web_url="first")
    pending = run_before(monkeypatch, owner, call, rival.start)
    error = None
    try:
        await server.start()
    except FileExistsError as exc:
        error = exc
    try:
        assert not pending
        assert (error is None) != rival.started
        assert isinstance(error or rival.error, FileExistsError)
        assert await owner_of(path) == ("rival" if rival.started else "first")
    finally:
        await server.stop()


async def test_socket_that_vanishes_before_the_probe_does_not_block_startup(monkeypatch, path):
    leave_stale_socket(path)
    server = ApiServer(TopologyManager(), path, web_url="first")
    pending = run_before(monkeypatch, socket.socket, "connect", path.unlink)
    await server.start()
    try:
        assert not pending
        assert await owner_of(path) == "first"
    finally:
        await server.stop()


async def test_shutdown_never_removes_a_successor(monkeypatch, path, rival):
    server = ApiServer(TopologyManager(), path)
    await server.start()
    pending = run_before(monkeypatch, os, "unlink", rival.start)
    await server.stop()
    assert not pending
    if not rival.started:
        assert isinstance(rival.error, FileExistsError)
        assert not path.exists()
        rival.start()
    assert await owner_of(path) == "rival"


async def test_shutdown_leaves_a_socket_bound_by_another_program(path):
    server = ApiServer(TopologyManager(), path)
    await server.start()
    path.unlink()
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as foreign:
        foreign.bind(str(path))
        foreign.listen()
        await server.stop()
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.connect(str(path))


async def test_a_daemon_that_takes_no_lock_keeps_its_socket(path):
    """Version 0.8.0 and older are recognized only by answering."""
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as older:
        older.bind(str(path))
        older.listen()
        inode = path.lstat().st_ino
        with pytest.raises(FileExistsError, match="already active"):
            await ApiServer(TopologyManager(), path).start()
        assert path.lstat().st_ino == inode


async def test_a_failed_start_can_be_retried(monkeypatch, path):
    server = ApiServer(TopologyManager(), path, web_url="first")
    with monkeypatch.context() as patch:
        patch.setattr(asyncio, "start_unix_server", AsyncMock(side_effect=OSError("no memory")))
        with pytest.raises(OSError, match="no memory"):
            await server.start()
    assert not path.exists()
    await server.start()
    try:
        assert await owner_of(path) == "first"
    finally:
        await server.stop()


def test_a_fifo_at_the_lock_path_does_not_block_startup(path):
    os.mkfifo(path.with_name(f"{path.name}.lock"))
    claim = UnixSocketClaim(path)

    def acquire():
        with contextlib.suppress(OSError):  # macOS cannot lock a FIFO and says so
            claim.acquire().close()

    starting = threading.Thread(target=acquire, daemon=True)
    starting.start()
    starting.join(5)
    assert not starting.is_alive()
    claim.release()


async def test_live_datagram_socket_is_not_reclaimed(path):
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as foreign:
        foreign.bind(str(path))
        with pytest.raises(OSError) as caught:
            await ApiServer(TopologyManager(), path).start()
        assert caught.value.errno == errno.EPROTOTYPE
        assert path.is_socket()


async def test_dangling_symlink_is_not_replaced(path):
    path.symlink_to(path.with_name("missing"))
    with pytest.raises(FileExistsError, match="not a socket"):
        await ApiServer(TopologyManager(), path).start()
    assert path.is_symlink()


@pytest.mark.skipif(os.geteuid() == 0, reason="root bypasses file permissions")
@pytest.mark.parametrize("denied", ["socket", "directory"])
async def test_permission_errors_stay_visible(path, denied):
    leave_stale_socket(path)
    target = path if denied == "socket" else path.parent
    target.chmod(0)
    try:
        with pytest.raises(PermissionError):
            await ApiServer(TopologyManager(), path).start()
    finally:
        target.chmod(0o700)
    assert path.is_socket()


async def test_socket_permissions_are_set_before_clients_can_connect(monkeypatch, path):
    modes = []
    run_before(
        monkeypatch, socket.socket, "listen", lambda: modes.append(path.stat().st_mode & 0o777)
    )
    server = ApiServer(TopologyManager(), path)
    await server.start()
    await server.stop()
    assert modes == [0o660]
