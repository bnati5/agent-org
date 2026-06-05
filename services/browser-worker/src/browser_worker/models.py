from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


BrowserActionName = Literal["click", "type", "select", "submit"]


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


class BrowserExtractRequest(BaseModel):
    url: str = Field(min_length=1, max_length=4_096)
    include_screenshot: bool = False


class BrowserExtractLink(BaseModel):
    text: str
    url: str


class BrowserExtractResponse(BaseModel):
    title: str
    final_url: str
    markdown: str
    text: str
    links: list[BrowserExtractLink] = Field(default_factory=list)
    metadata: dict[str, str] = Field(default_factory=dict)
    status_code: int
    truncated: bool = False
    screenshot_base64: str | None = None
    screenshot_mime: str | None = None


class BrowserActionRequest(BaseModel):
    url: str = Field(min_length=1, max_length=4_096)
    action: BrowserActionName
    selector: str = Field(min_length=1, max_length=512)
    text: str | None = Field(default=None, max_length=2_000)
    value: str | None = Field(default=None, max_length=512)
    include_screenshot: bool = False


class BrowserActionResponse(BaseModel):
    title: str
    final_url: str
    text: str
    status_code: int | None = None
    action: BrowserActionName
    selector: str
    truncated: bool = False
    screenshot_base64: str | None = None
    screenshot_mime: str | None = None
