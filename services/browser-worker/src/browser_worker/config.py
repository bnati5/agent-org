from __future__ import annotations

import os
from dataclasses import dataclass
from urllib.parse import urlsplit


def _positive_float(name: str, default: float) -> float:
    value = float(os.getenv(name, str(default)))
    if value <= 0:
        raise ValueError(f"{name} must be positive")
    return value


def _positive_int(name: str, default: int) -> int:
    value = int(os.getenv(name, str(default)))
    if value <= 0:
        raise ValueError(f"{name} must be positive")
    return value


def _non_negative_int(name: str, default: int) -> int:
    value = int(os.getenv(name, str(default)))
    if value < 0:
        raise ValueError(f"{name} must be zero or positive")
    return value


def _optional_http_proxy(name: str) -> str | None:
    value = os.getenv(name, "").strip()
    if not value:
        return None
    parsed = urlsplit(value)
    if parsed.scheme.lower() != "http" or not parsed.netloc or parsed.username is not None or parsed.password is not None:
        raise ValueError(f"{name} must be an http proxy URL without credentials")
    if parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
        raise ValueError(f"{name} must not include path, query, or fragment")
    return value


@dataclass(frozen=True, slots=True)
class Settings:
    request_timeout_seconds: float = 15.0
    # Extract gets its own, larger deadline: it settles client-rendered pages and scrolls
    # for lazy-loaded results, which read/act/workflow do not need.
    extract_timeout_seconds: float = 30.0
    extract_settle_ms: int = 2_500
    extract_scroll_steps: int = 8
    extract_scroll_wait_ms: int = 350
    navigation_timeout_ms: int = 10_000
    text_timeout_ms: int = 3_000
    close_timeout_seconds: float = 2.0
    max_url_chars: int = 4_096
    max_title_chars: int = 512
    max_text_chars: int = 100_000
    max_extract_text_chars: int = 45_000
    max_extract_markdown_chars: int = 45_000
    max_extract_links: int = 50
    max_extract_metadata_fields: int = 20
    max_extract_metadata_value_chars: int = 512
    max_requests: int = 100
    screenshot_timeout_ms: int = 3_000
    max_screenshot_bytes: int = 300_000
    post_action_wait_ms: int = 1_500
    egress_proxy_server: str | None = None
    # Persistent supervised sessions (Slice 3F): a signup the agent does as the owner can
    # pause at a CAPTCHA while the owner solves it live. The context stays open up to the idle
    # timeout, the number of concurrent sessions is capped, and a session gets a larger but
    # still-bounded request budget than a one-shot read.
    session_idle_timeout_seconds: float = 180.0
    session_steps_timeout_seconds: float = 30.0
    session_max_requests: int = 400
    max_sessions: int = 4

    @classmethod
    def from_env(cls) -> Settings:
        return cls(
            request_timeout_seconds=_positive_float("BROWSER_READ_TIMEOUT_SECONDS", 15.0),
            extract_timeout_seconds=_positive_float("BROWSER_EXTRACT_TIMEOUT_SECONDS", 30.0),
            extract_settle_ms=_non_negative_int("BROWSER_EXTRACT_SETTLE_MS", 2_500),
            extract_scroll_steps=_non_negative_int("BROWSER_EXTRACT_SCROLL_STEPS", 8),
            extract_scroll_wait_ms=_positive_int("BROWSER_EXTRACT_SCROLL_WAIT_MS", 350),
            navigation_timeout_ms=_positive_int("BROWSER_NAVIGATION_TIMEOUT_MS", 10_000),
            text_timeout_ms=_positive_int("BROWSER_TEXT_TIMEOUT_MS", 3_000),
            close_timeout_seconds=_positive_float("BROWSER_CLOSE_TIMEOUT_SECONDS", 2.0),
            max_url_chars=_positive_int("BROWSER_MAX_URL_CHARS", 4_096),
            max_title_chars=_positive_int("BROWSER_MAX_TITLE_CHARS", 512),
            max_text_chars=_positive_int("BROWSER_MAX_TEXT_CHARS", 100_000),
            max_extract_text_chars=_positive_int("BROWSER_MAX_EXTRACT_TEXT_CHARS", 45_000),
            max_extract_markdown_chars=_positive_int("BROWSER_MAX_EXTRACT_MARKDOWN_CHARS", 45_000),
            max_extract_links=_positive_int("BROWSER_MAX_EXTRACT_LINKS", 50),
            max_extract_metadata_fields=_positive_int("BROWSER_MAX_EXTRACT_METADATA_FIELDS", 20),
            max_extract_metadata_value_chars=_positive_int("BROWSER_MAX_EXTRACT_METADATA_VALUE_CHARS", 512),
            max_requests=_positive_int("BROWSER_MAX_REQUESTS", 100),
            screenshot_timeout_ms=_positive_int("BROWSER_SCREENSHOT_TIMEOUT_MS", 3_000),
            max_screenshot_bytes=_positive_int("BROWSER_MAX_SCREENSHOT_BYTES", 300_000),
            post_action_wait_ms=_positive_int("BROWSER_POST_ACTION_WAIT_MS", 1_500),
            egress_proxy_server=_optional_http_proxy("BROWSER_EGRESS_PROXY_SERVER"),
            session_idle_timeout_seconds=_positive_float("BROWSER_SESSION_IDLE_TIMEOUT_SECONDS", 180.0),
            session_steps_timeout_seconds=_positive_float("BROWSER_SESSION_STEPS_TIMEOUT_SECONDS", 30.0),
            session_max_requests=_positive_int("BROWSER_SESSION_MAX_REQUESTS", 400),
            max_sessions=_positive_int("BROWSER_MAX_SESSIONS", 4),
        )
