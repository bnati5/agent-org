from __future__ import annotations

from pydantic import BaseModel, Field


class BrowserReadRequest(BaseModel):
    url: str = Field(min_length=1, max_length=4_096)
    include_screenshot: bool = False


class BrowserReadResponse(BaseModel):
    title: str
    final_url: str
    text: str
    status_code: int
    truncated: bool = False
    screenshot_base64: str | None = None
    screenshot_mime: str | None = None
