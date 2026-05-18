from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8124
APP_DIR_NAME = "TableStatsTool"


@dataclass(frozen=True)
class RuntimeConfig:
    host: str
    preferred_port: int
    data_dir: Path


def resolve_runtime_config() -> RuntimeConfig:
    host = os.getenv("TABLE_STATS_HOST", DEFAULT_HOST).strip() or DEFAULT_HOST
    preferred_port = _read_port(os.getenv("TABLE_STATS_PORT"), DEFAULT_PORT)
    data_dir = _resolve_data_dir()
    return RuntimeConfig(host=host, preferred_port=preferred_port, data_dir=data_dir)


def _resolve_data_dir() -> Path:
    explicit_data_dir = os.getenv("TABLE_STATS_DATA_DIR", "").strip()
    if explicit_data_dir:
        return Path(explicit_data_dir).expanduser()

    local_app_data = os.getenv("LOCALAPPDATA", "").strip()
    if local_app_data:
        return Path(local_app_data) / APP_DIR_NAME / "data"

    return Path("data")


def _read_port(value: str | None, default: int) -> int:
    if not value:
        return default
    try:
        port = int(value)
    except ValueError:
        return default
    if 1 <= port <= 65535:
        return port
    return default
