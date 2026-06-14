from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


BrowserActionName = Literal["click", "type", "select", "submit"]
MAX_WORKFLOW_STEPS = 8
MAX_SESSION_STEPS = 16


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


class BrowserWorkflowStep(BaseModel):
    action: BrowserActionName
    selector: str = Field(min_length=1, max_length=512)
    text: str | None = Field(default=None, max_length=2_000)
    value: str | None = Field(default=None, max_length=512)
    note: str = Field(default="", max_length=240)


class BrowserWorkflowRequest(BaseModel):
    url: str = Field(min_length=1, max_length=4_096)
    steps: list[BrowserWorkflowStep] = Field(min_length=1, max_length=MAX_WORKFLOW_STEPS)
    include_screenshot: bool = False


class BrowserWorkflowStepResult(BaseModel):
    index: int
    action: BrowserActionName
    selector: str
    final_url: str
    title: str
    status: str = "completed"


class BrowserWorkflowResponse(BaseModel):
    title: str
    final_url: str
    text: str
    status_code: int | None = None
    steps: list[BrowserWorkflowStepResult]
    truncated: bool = False
    screenshot_base64: str | None = None
    screenshot_mime: str | None = None


# --- Persistent supervised sessions (Slice 3F) -----------------------------------------


class BrowserSessionStartRequest(BaseModel):
    url: str = Field(min_length=1, max_length=4_096)


class BrowserSessionRef(BaseModel):
    session_id: str = Field(min_length=1, max_length=128)


class BrowserSessionStepsRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=128)
    steps: list[BrowserWorkflowStep] = Field(min_length=1, max_length=MAX_SESSION_STEPS)


class BrowserSessionResponse(BaseModel):
    session_id: str
    final_url: str
    title: str
    status_code: int | None = None


class BrowserSessionStepsResponse(BaseModel):
    session_id: str
    final_url: str
    title: str
    steps: list[BrowserWorkflowStepResult] = Field(default_factory=list)
    completed_steps: int = 0
    # When the worker detects an interactive challenge (a visible CAPTCHA or a bot-check
    # interstitial), it reports it so org-control can pause and queue the owner. It never
    # tries to solve or evade it.
    challenge: str | None = None
    blocked: bool = False
    truncated: bool = False


class BrowserSessionScreenshotResponse(BaseModel):
    session_id: str
    final_url: str
    screenshot_base64: str | None = None
    screenshot_mime: str | None = None


class BrowserSessionCloseResponse(BaseModel):
    session_id: str
    closed: bool = False
