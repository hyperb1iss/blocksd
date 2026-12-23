"""Config file discovery and loading."""

from __future__ import annotations

import logging
import tomllib
from typing import TYPE_CHECKING

from pydantic import ValidationError

from blocksd.config.schema import DaemonConfig
from blocksd.paths import config_paths

if TYPE_CHECKING:
    from pathlib import Path

log = logging.getLogger(__name__)


def load_config(path: Path | None = None) -> DaemonConfig:
    """Load config from file, falling back to defaults.

    An explicit path takes priority over platform-specific defaults.
    """
    if path and path.exists():
        return _parse_config(path)

    for candidate in config_paths():
        if candidate.exists():
            return _parse_config(candidate)

    log.debug("No config file found, using defaults")
    return DaemonConfig()


def _parse_config(path: Path) -> DaemonConfig:
    """Parse a TOML config file into DaemonConfig."""
    log.info("Loading config from %s", path)
    try:
        with path.open("rb") as f:
            data = tomllib.load(f)
    except ValueError as error:
        raise ValueError(f"Cannot read {path}: {error}") from error
    try:
        return DaemonConfig.model_validate(data.get("daemon", data))
    except ValidationError as error:
        problems = "; ".join(
            f"{'.'.join(map(str, problem['loc'])) or 'daemon'}: {problem['msg']}"
            for problem in error.errors()
        )
        raise ValueError(f"Invalid settings in {path}: {problems}") from error
