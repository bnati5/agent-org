from __future__ import annotations

import os
from dataclasses import dataclass


def _positive_int(name: str, default: int) -> int:
    raw = os.getenv(name, "")
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return value if value > 0 else default


def _positive_float(name: str, default: float) -> float:
    raw = os.getenv(name, "")
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    return value if value > 0 else default


def _allowed_ports() -> tuple[int, ...]:
    raw = os.getenv("EGRESS_PROXY_ALLOWED_PORTS", "80,443")
    values: list[int] = []
    for item in raw.split(","):
        item = item.strip()
        if not item:
            continue
        try:
            port = int(item)
        except ValueError:
            continue
        if 0 < port <= 65535:
            values.append(port)
    return tuple(sorted(set(values))) or (80, 443)


@dataclass(frozen=True)
class Settings:
    host: str = "0.0.0.0"
    port: int = 8899
    allowed_ports: tuple[int, ...] = (80, 443)
    connect_timeout_seconds: float = 8.0
    idle_timeout_seconds: float = 30.0
    max_header_bytes: int = 16_384
    max_url_chars: int = 4_096

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            host=os.getenv("EGRESS_PROXY_HOST", "0.0.0.0"),
            port=_positive_int("EGRESS_PROXY_PORT", 8899),
            allowed_ports=_allowed_ports(),
            connect_timeout_seconds=_positive_float("EGRESS_PROXY_CONNECT_TIMEOUT_SECONDS", 8.0),
            idle_timeout_seconds=_positive_float("EGRESS_PROXY_IDLE_TIMEOUT_SECONDS", 30.0),
            max_header_bytes=_positive_int("EGRESS_PROXY_MAX_HEADER_BYTES", 16_384),
            max_url_chars=_positive_int("EGRESS_PROXY_MAX_URL_CHARS", 4_096),
        )
