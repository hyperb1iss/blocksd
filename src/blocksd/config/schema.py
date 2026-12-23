"""Pydantic config schema for blocksd."""

from __future__ import annotations

import sys
from typing import Annotated

from pydantic import BaseModel, Field

from blocksd.protocol.constants import (
    API_MODE_PING_TIMEOUT_MS,
    DEVICE_SCAN_INTERVAL_S,
    DNA_PING_INTERVAL_S,
    LIFECYCLE_TICK_S,
    MASTER_PING_INTERVAL_S,
)

_API_MODE_TIMEOUT_S = API_MODE_PING_TIMEOUT_MS / 1000
# One lost ping must not let a device leave API mode, so two have to fit in its
# timeout, each sent up to one lifecycle tick after it is due.
_MAX_PING_INTERVAL_S = _API_MODE_TIMEOUT_S / 2 - LIFECYCLE_TICK_S

_PingInterval = Annotated[float, Field(ge=LIFECYCLE_TICK_S, le=_MAX_PING_INTERVAL_S)]


class DaemonConfig(BaseModel):
    """Top-level daemon configuration."""

    # Blocks have batteries, so one whose cable was reseated is still in API mode.
    # A scan within the timeout finds it before that lapses.
    scan_interval: float = Field(
        default=DEVICE_SCAN_INTERVAL_S, ge=LIFECYCLE_TICK_S, le=_API_MODE_TIMEOUT_S
    )
    ping_interval_master: _PingInterval = MASTER_PING_INTERVAL_S
    ping_interval_dna: _PingInterval = DNA_PING_INTERVAL_S
    verbose: bool = False

    # Unix socket API; Windows commands use the web server's WebSocket endpoint.
    api_enabled: bool = Field(default_factory=lambda: sys.platform != "win32")
    api_socket: str = ""  # empty = platform-specific local socket path

    # Web UI settings
    web_enabled: bool = True
    web_host: str = "127.0.0.1"
    web_port: int = 9010
    web_allowed_origins: list[str] = Field(default_factory=list)
