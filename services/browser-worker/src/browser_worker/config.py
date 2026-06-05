from __future__ import annotations

import os
from dataclasses import dataclass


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


@dataclass(frozen=True, slots=True)
class Settings:
    request_timeout_seconds: float = 15.0
    navigation_timeout_ms: int = 10_000
    text_timeout_ms: int = 3_000
    close_timeout_seconds: float = 2.0
    max_url_chars: int = 4_096
    max_title_chars: int = 512
    max_text_chars: int = 100_000
    max_requests: int = 100
    screenshot_timeout_ms: int = 3_000
    max_screenshot_bytes: int = 300_000
    post_action_wait_ms: int = 1_500

    @classmethod
    def from_env(cls) -> Settings:
        return cls(
            request_timeout_seconds=_positive_float("BROWSER_READ_TIMEOUT_SECONDS", 15.0),
            navigation_timeout_ms=_positive_int("BROWSER_NAVIGATION_TIMEOUT_MS", 10_000),
            text_timeout_ms=_positive_int("BROWSER_TEXT_TIMEOUT_MS", 3_000),
            close_timeout_seconds=_positive_float("BROWSER_CLOSE_TIMEOUT_SECONDS", 2.0),
            max_url_chars=_positive_int("BROWSER_MAX_URL_CHARS", 4_096),
            max_title_chars=_positive_int("BROWSER_MAX_TITLE_CHARS", 512),
            max_text_chars=_positive_int("BROWSER_MAX_TEXT_CHARS", 100_000),
            max_requests=_positive_int("BROWSER_MAX_REQUESTS", 100),
            screenshot_timeout_ms=_positive_int("BROWSER_SCREENSHOT_TIMEOUT_MS", 3_000),
            max_screenshot_bytes=_positive_int("BROWSER_MAX_SCREENSHOT_BYTES", 300_000),
            post_action_wait_ms=_positive_int("BROWSER_POST_ACTION_WAIT_MS", 1_500),
        )
