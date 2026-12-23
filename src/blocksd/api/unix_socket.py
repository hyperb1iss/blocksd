"""Exclusive ownership of the API's Unix socket path."""

from __future__ import annotations

import errno
import os
import socket
import stat
import sys
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path


class UnixSocketClaim:
    """Own a socket path from before it is bound until it is removed.

    An advisory lock on ``<path>.lock`` decides ownership. Probing the socket
    alone cannot: two daemons may both find it stale, and the slower one would
    remove the socket its rival has just bound. The kernel drops the lock when
    its holder exits, however that happens. The lock file itself stays, because
    deleting it would let two daemons lock two different files.
    """

    def __init__(self, path: Path, *, private_directory: bool = False) -> None:
        self._path = path
        self._private_directory = private_directory
        self._lock: int | None = None
        self._identity: tuple[int, int] | None = None

    def acquire(self) -> socket.socket:
        """Return a socket bound to the path but not yet listening.

        Raises FileExistsError if the path is in use or is not a socket. Other
        OSErrors, including permission errors, leave the path untouched.
        """
        if sys.platform == "win32":
            raise OSError("The Unix socket API is unavailable on Windows; use the WebSocket API.")
        import fcntl

        self._prepare_directory()
        self._lock = os.open(
            self._path.with_name(f"{self._path.name}.lock"),
            # Without O_NONBLOCK, opening a FIFO left at this path never returns.
            os.O_RDONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK,
            0o600,
        )
        try:
            fcntl.flock(self._lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self._remove_stale_socket()
            return self._bind()
        except OSError as exc:
            self.release()
            if exc.errno in {errno.EWOULDBLOCK, errno.EADDRINUSE}:
                raise self._already_active() from None
            raise

    def release(self) -> None:
        """Remove the socket if it is still ours, then give up the path.

        Call this before closing the listener. An open listener pins its inode,
        so a socket bound by someone else cannot be mistaken for this one.
        """
        identity, self._identity = self._identity, None
        lock, self._lock = self._lock, None
        try:
            if identity is not None:
                info = self._path.lstat()
                if (info.st_dev, info.st_ino) == identity:
                    self._path.unlink()
        except FileNotFoundError:
            pass
        finally:
            if lock is not None:
                os.close(lock)

    def _prepare_directory(self) -> None:
        assert sys.platform != "win32"
        parent = self._path.parent
        parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if self._private_directory:
            directory = parent.lstat()
            if (
                not stat.S_ISDIR(directory.st_mode)
                or directory.st_uid != os.getuid()
                or stat.S_IMODE(directory.st_mode) & 0o077
            ):
                raise PermissionError(
                    f"Socket directory must be private and owned by this user: {parent}"
                )

    def _remove_stale_socket(self) -> None:
        """Remove a socket nobody listens on; refuse to touch anything else."""
        assert sys.platform != "win32"
        try:
            mode = self._path.lstat().st_mode
        except FileNotFoundError:
            return
        if not stat.S_ISSOCK(mode):
            raise FileExistsError(f"API socket path is not a socket: {self._path}")
        # The lock only excludes daemons that take it. Older versions and other
        # programs are recognized by answering.
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as probe:
            probe.setblocking(False)
            try:
                probe.connect(str(self._path))
            except ConnectionRefusedError:
                self._path.unlink(missing_ok=True)
                return
            except FileNotFoundError:
                return
            except BlockingIOError:
                pass  # A listener with a full backlog is still alive.
        raise self._already_active()

    def _bind(self) -> socket.socket:
        assert sys.platform != "win32"
        listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            listener.bind(str(self._path))
            info = self._path.lstat()
            self._identity = (info.st_dev, info.st_ino)
            self._path.chmod(0o660)
        except OSError:
            listener.close()
            raise
        return listener

    def _already_active(self) -> FileExistsError:
        return FileExistsError(f"API socket is already active: {self._path}")
