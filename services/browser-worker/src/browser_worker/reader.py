from __future__ import annotations

import asyncio
import base64
import time
from contextlib import suppress
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

from playwright.async_api import (
    Browser,
    BrowserContext,
    Download,
    Error as PlaywrightError,
    Page,
    Route,
    TimeoutError as PlaywrightTimeoutError,
    WebSocketRoute,
    async_playwright,
)

from browser_worker.config import Settings
from browser_worker.models import (
    BrowserActionName,
    BrowserActionResponse,
    BrowserExtractResponse,
    BrowserReadResponse,
    BrowserSessionCloseResponse,
    BrowserSessionResponse,
    BrowserSessionScreenshotResponse,
    BrowserSessionStepsResponse,
    BrowserWorkflowResponse,
    BrowserWorkflowStep,
    BrowserWorkflowStepResult,
)
from browser_worker.security import UrlPolicy, UrlPolicyError

# Markers of an INTERACTIVE challenge the agent must hand to the owner: a visible reCAPTCHA or
# hCaptcha popup, a Cloudflare interstitial, or an explicit human-verification prompt. Invisible
# scoring (reCAPTCHA v3, an auto-passing Turnstile widget) deliberately does NOT match, so a real
# browser that simply passes is never falsely paused. The worker only detects and reports; it
# never solves or evades.
_CHALLENGE_SCRIPT = """
() => {
  const visible = (el) => !!(el && (el.offsetWidth || el.offsetHeight || el.getClientRects().length));
  const title = (document.title || '').trim().toLowerCase();
  if (title === 'just a moment...' || document.querySelector('#cf-challenge-running, #challenge-running, #challenge-stage')) {
    return 'cloudflare-interstitial';
  }
  if (visible(document.querySelector('iframe[src*="recaptcha"][src*="bframe"]'))) return 'recaptcha-challenge';
  if (visible(document.querySelector('iframe[src*="hcaptcha.com"][src*="challenge"], iframe[src*="newassets.hcaptcha.com/captcha"]'))) {
    return 'hcaptcha-challenge';
  }
  const body = ((document.body && document.body.innerText) || '').toLowerCase().slice(0, 4000);
  for (const phrase of ['verify you are human', 'are you a robot', 'complete the captcha', 'press and hold', 'i am not a robot']) {
    if (body.includes(phrase)) return 'verification-prompt';
  }
  return null;
}
"""

_READ_METHODS = {"GET", "HEAD"}
_WRITE_METHODS = {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"}
_EXTRACT_MARKDOWN_SCRIPT = """
() => {
  const root = document.querySelector("main, article, [role='main']") || document.body;
  const skip = new Set(["SCRIPT", "STYLE", "NOSCRIPT", "SVG", "CANVAS", "IFRAME", "NAV", "FOOTER", "HEADER", "FORM"]);
  const lines = [];
  const clean = (value) => (value || "").replace(/\\s+/g, " ").trim();

  function pushLine(value) {
    const text = clean(value);
    if (text) {
      lines.push(text);
    }
  }

  function walk(node) {
    if (!node) {
      return;
    }
    if (node.nodeType === Node.TEXT_NODE) {
      pushLine(node.textContent);
      return;
    }
    if (node.nodeType !== Node.ELEMENT_NODE) {
      return;
    }
    const element = node;
    if (skip.has(element.tagName) || element.hidden || element.getAttribute("aria-hidden") === "true") {
      return;
    }
    const tag = element.tagName;
    if (/^H[1-6]$/.test(tag)) {
      const level = Number(tag.slice(1));
      pushLine(`${"#".repeat(level)} ${element.innerText}`);
      return;
    }
    if (tag === "LI") {
      pushLine(`- ${element.innerText}`);
      return;
    }
    if (tag === "P" || tag === "BLOCKQUOTE") {
      pushLine(element.innerText);
      return;
    }
    for (const child of element.childNodes) {
      walk(child);
    }
  }

  walk(root);
  const text = clean(root ? root.innerText : "");
  const markdown = lines.join("\\n\\n").replace(/\\n{3,}/g, "\\n\\n").trim();
  const links = Array.from(document.querySelectorAll("a[href]")).map((anchor) => ({
    text: clean(anchor.innerText || anchor.getAttribute("aria-label") || anchor.getAttribute("title") || ""),
    url: anchor.href || "",
  }));
  const metadata = {};
  for (const meta of Array.from(document.querySelectorAll("meta[name], meta[property]"))) {
    const key = clean(meta.getAttribute("name") || meta.getAttribute("property") || "");
    const value = clean(meta.getAttribute("content") || "");
    if (key && value && !metadata[key]) {
      metadata[key] = value;
    }
  }
  return { text, markdown: markdown || text, links, metadata };
}
"""


class BrowserReadError(RuntimeError):
    """Raised when Chromium cannot complete a browser read."""


class BrowserReadTimeout(BrowserReadError):
    """Raised when a browser read exceeds the configured deadline."""


class BrowserSessionNotFound(BrowserReadError):
    """Raised when a persistent session id is unknown or has expired."""


@dataclass
class _Session:
    context: BrowserContext
    page: Page
    guard: "RequestGuard"
    deadline: float


class RequestGuard:
    def __init__(self, policy: UrlPolicy, max_requests: int) -> None:
        self._policy = policy
        self._max_requests = max_requests
        self._request_count = 0
        self._writes_allowed = False

    def allow_writes_for_action(self) -> None:
        """Open the write window for exactly one approved state-changing request."""
        self._writes_allowed = True

    async def handle(self, route: Route) -> None:
        request = route.request
        try:
            self._request_count += 1
            if self._request_count > self._max_requests:
                raise UrlPolicyError("browser request budget exceeded")
            method = request.method.upper()
            allowed_methods = _WRITE_METHODS if self._writes_allowed else _READ_METHODS
            if method not in allowed_methods:
                raise UrlPolicyError("browser writes require an approved action window")
            if self._writes_allowed and method not in _READ_METHODS:
                # Consume the single approved write. Every later request,
                # including any fired during the post-action settle and the
                # title, text, and screenshot reads, reverts to GET/HEAD only.
                self._writes_allowed = False
            await self._policy.validate(request.url)
        except UrlPolicyError:
            await route.abort("blockedbyclient")
            return

        await route.continue_()


async def block_websocket(web_socket: WebSocketRoute) -> None:
    await web_socket.close(code=1008, reason="WebSockets are disabled")


def _consume_task_error(task: asyncio.Task[None]) -> None:
    with suppress(asyncio.CancelledError, PlaywrightError):
        task.result()


def _truncate_text(value: str, limit: int) -> tuple[str, bool]:
    if len(value) <= limit:
        return value, False
    return value[:limit], True


class BrowserReader:
    def __init__(
        self,
        browser: Browser,
        settings: Settings,
        policy: UrlPolicy | None = None,
        clock: Any | None = None,
    ) -> None:
        self._browser = browser
        self._settings = settings
        self._policy = policy or UrlPolicy(max_url_chars=settings.max_url_chars)
        self._sessions: dict[str, _Session] = {}
        self._clock = clock or time.monotonic

    async def read(self, url: str, include_screenshot: bool = False) -> BrowserReadResponse:
        context: BrowserContext | None = None

        try:
            async with asyncio.timeout(self._settings.request_timeout_seconds):
                await self._policy.validate(url)
                context = await self._new_context()
                return await self._read_in_context(context, url, include_screenshot)
        except TimeoutError as exc:
            raise BrowserReadTimeout("browser read timed out") from exc
        except UrlPolicyError:
            raise
        except PlaywrightTimeoutError as exc:
            raise BrowserReadTimeout("browser read timed out") from exc
        except PlaywrightError as exc:
            raise BrowserReadError("browser navigation failed") from exc
        finally:
            if context is not None:
                with suppress(PlaywrightError, TimeoutError):
                    await asyncio.wait_for(
                        context.close(),
                        timeout=self._settings.close_timeout_seconds,
                    )

    async def extract(self, url: str, include_screenshot: bool = False) -> BrowserExtractResponse:
        context: BrowserContext | None = None

        try:
            async with asyncio.timeout(self._settings.extract_timeout_seconds):
                await self._policy.validate(url)
                context = await self._new_context()
                return await self._extract_in_context(context, url, include_screenshot)
        except TimeoutError as exc:
            raise BrowserReadTimeout("browser extract timed out") from exc
        except UrlPolicyError:
            raise
        except PlaywrightTimeoutError as exc:
            raise BrowserReadTimeout("browser extract timed out") from exc
        except PlaywrightError as exc:
            raise BrowserReadError("browser extraction failed") from exc
        finally:
            if context is not None:
                with suppress(PlaywrightError, TimeoutError):
                    await asyncio.wait_for(
                        context.close(),
                        timeout=self._settings.close_timeout_seconds,
                    )

    async def act(
        self,
        *,
        url: str,
        action: BrowserActionName,
        selector: str,
        text: str | None = None,
        value: str | None = None,
        include_screenshot: bool = False,
    ) -> BrowserActionResponse:
        context: BrowserContext | None = None

        try:
            async with asyncio.timeout(self._settings.request_timeout_seconds):
                await self._policy.validate(url)
                context = await self._new_context()
                return await self._act_in_context(
                    context=context,
                    url=url,
                    action=action,
                    selector=selector,
                    text=text,
                    value=value,
                    include_screenshot=include_screenshot,
                )
        except TimeoutError as exc:
            raise BrowserReadTimeout("browser action timed out") from exc
        except UrlPolicyError:
            raise
        except PlaywrightTimeoutError as exc:
            raise BrowserReadTimeout("browser action timed out") from exc
        except PlaywrightError as exc:
            raise BrowserReadError("browser action failed") from exc
        finally:
            if context is not None:
                with suppress(PlaywrightError, TimeoutError):
                    await asyncio.wait_for(
                        context.close(),
                        timeout=self._settings.close_timeout_seconds,
                    )

    async def workflow(
        self,
        *,
        url: str,
        steps: list[BrowserWorkflowStep],
        include_screenshot: bool = False,
    ) -> BrowserWorkflowResponse:
        context: BrowserContext | None = None

        try:
            async with asyncio.timeout(self._settings.request_timeout_seconds):
                await self._policy.validate(url)
                context = await self._new_context()
                return await self._workflow_in_context(
                    context=context,
                    url=url,
                    steps=steps,
                    include_screenshot=include_screenshot,
                )
        except TimeoutError as exc:
            raise BrowserReadTimeout("browser workflow timed out") from exc
        except UrlPolicyError:
            raise
        except PlaywrightTimeoutError as exc:
            raise BrowserReadTimeout("browser workflow timed out") from exc
        except PlaywrightError as exc:
            raise BrowserReadError("browser workflow failed") from exc
        finally:
            if context is not None:
                with suppress(PlaywrightError, TimeoutError):
                    await asyncio.wait_for(
                        context.close(),
                        timeout=self._settings.close_timeout_seconds,
                    )

    # --- Persistent supervised sessions (Slice 3F) -----------------------------------

    async def start_session(self, url: str) -> BrowserSessionResponse:
        """Open a persistent, GET/HEAD-only browser session and navigate to ``url``.

        The context stays open across later step, screenshot, and close calls so the agent can
        pause at a CAPTCHA while the owner solves it live. Every request still flows through the
        RequestGuard and the egress proxy; only the lifetime differs from a one-shot read.
        """

        context: BrowserContext | None = None
        try:
            async with asyncio.timeout(self._settings.request_timeout_seconds):
                await self._policy.validate(url)
                await self._evict_expired()
                if len(self._sessions) >= self._settings.max_sessions:
                    raise BrowserReadError("browser session limit reached")
                context = await self._new_context()
                guard = RequestGuard(self._policy, self._settings.session_max_requests)
                await context.route("**/*", guard.handle)
                await context.route_web_socket("**/*", block_websocket)
                context.on("page", self._configure_page)
                page = await context.new_page()
                self._configure_page(page)
                response = await page.goto(
                    url, wait_until="domcontentloaded", timeout=self._settings.navigation_timeout_ms
                )
                if response is None:
                    raise BrowserReadError("navigation did not return an HTTP response")
                await self._policy.validate(page.url)
                final_url = page.url
                title = await page.title()
                session_id = uuid4().hex
                self._sessions[session_id] = _Session(
                    context=context,
                    page=page,
                    guard=guard,
                    deadline=self._clock() + self._settings.session_idle_timeout_seconds,
                )
                context = None  # owned by the registry now; do not close in the handler below
                return BrowserSessionResponse(
                    session_id=session_id,
                    final_url=final_url[: self._settings.max_url_chars],
                    title=title[: self._settings.max_title_chars],
                    status_code=response.status,
                )
        except TimeoutError as exc:
            raise BrowserReadTimeout("browser session start timed out") from exc
        except UrlPolicyError:
            raise
        except PlaywrightTimeoutError as exc:
            raise BrowserReadTimeout("browser session start timed out") from exc
        except PlaywrightError as exc:
            raise BrowserReadError("browser session start failed") from exc
        finally:
            if context is not None:
                with suppress(PlaywrightError, TimeoutError):
                    await asyncio.wait_for(context.close(), timeout=self._settings.close_timeout_seconds)

    async def run_session_steps(
        self, session_id: str, steps: list[BrowserWorkflowStep]
    ) -> BrowserSessionStepsResponse:
        """Run form steps in an open session, reporting any interactive challenge it hits."""

        await self._evict_expired()
        session = self._get_session(session_id)
        try:
            async with asyncio.timeout(self._settings.session_steps_timeout_seconds):
                step_results: list[BrowserWorkflowStepResult] = []
                completed = 0
                challenge: str | None = None
                for index, step in enumerate(steps, start=1):
                    try:
                        locator = session.page.locator(step.selector)
                        session.guard.allow_writes_for_action()
                        await self._perform_action(
                            locator, action=step.action, text=step.text, value=step.value
                        )
                        with suppress(PlaywrightTimeoutError):
                            await session.page.wait_for_load_state(
                                "domcontentloaded", timeout=self._settings.post_action_wait_ms
                            )
                        await self._policy.validate(session.page.url)
                        completed += 1
                        step_results.append(
                            BrowserWorkflowStepResult(
                                index=index,
                                action=step.action,
                                selector=step.selector,
                                final_url=session.page.url[: self._settings.max_url_chars],
                                title=(await session.page.title())[: self._settings.max_title_chars],
                            )
                        )
                    except (PlaywrightError, PlaywrightTimeoutError):
                        # A step can fail because a challenge replaced the form; if so, pause
                        # (do not error). Otherwise it is a real failure and propagates.
                        challenge = await self._detect_challenge(session.page)
                        if challenge is None:
                            raise
                        break
                if challenge is None:
                    challenge = await self._detect_challenge(session.page)
                session.deadline = self._clock() + self._settings.session_idle_timeout_seconds
                final_url = session.page.url
                await self._policy.validate(final_url)
                title = await session.page.title()
                return BrowserSessionStepsResponse(
                    session_id=session_id,
                    final_url=final_url[: self._settings.max_url_chars],
                    title=title[: self._settings.max_title_chars],
                    steps=step_results,
                    completed_steps=completed,
                    challenge=challenge,
                    blocked=bool(challenge),
                )
        except TimeoutError as exc:
            raise BrowserReadTimeout("browser session steps timed out") from exc
        except UrlPolicyError:
            raise
        except PlaywrightTimeoutError as exc:
            raise BrowserReadTimeout("browser session steps timed out") from exc
        except PlaywrightError as exc:
            raise BrowserReadError("browser session steps failed") from exc

    async def session_screenshot(self, session_id: str) -> BrowserSessionScreenshotResponse:
        """Capture the current page of an open session so the owner can see what to solve."""

        await self._evict_expired()
        session = self._get_session(session_id)
        try:
            async with asyncio.timeout(self._settings.request_timeout_seconds):
                screenshot = await session.page.screenshot(
                    type="jpeg",
                    quality=65,
                    full_page=False,
                    timeout=self._settings.screenshot_timeout_ms,
                )
                if len(screenshot) > self._settings.max_screenshot_bytes:
                    screenshot = screenshot[: self._settings.max_screenshot_bytes]
                session.deadline = self._clock() + self._settings.session_idle_timeout_seconds
                return BrowserSessionScreenshotResponse(
                    session_id=session_id,
                    final_url=session.page.url[: self._settings.max_url_chars],
                    screenshot_base64=base64.b64encode(screenshot).decode("ascii"),
                    screenshot_mime="image/jpeg",
                )
        except TimeoutError as exc:
            raise BrowserReadTimeout("browser session screenshot timed out") from exc
        except PlaywrightTimeoutError as exc:
            raise BrowserReadTimeout("browser session screenshot timed out") from exc
        except PlaywrightError as exc:
            raise BrowserReadError("browser session screenshot failed") from exc

    async def close_session(self, session_id: str) -> BrowserSessionCloseResponse:
        session = self._sessions.pop(session_id, None)
        if session is None:
            return BrowserSessionCloseResponse(session_id=session_id, closed=False)
        with suppress(PlaywrightError, TimeoutError):
            await asyncio.wait_for(session.context.close(), timeout=self._settings.close_timeout_seconds)
        return BrowserSessionCloseResponse(session_id=session_id, closed=True)

    async def close_all_sessions(self) -> None:
        for session_id in list(self._sessions):
            await self.close_session(session_id)

    def _get_session(self, session_id: str) -> _Session:
        session = self._sessions.get(session_id)
        if session is None:
            raise BrowserSessionNotFound("browser session not found or expired")
        return session

    async def _evict_expired(self) -> None:
        now = self._clock()
        for session_id in [sid for sid, session in self._sessions.items() if session.deadline <= now]:
            session = self._sessions.pop(session_id, None)
            if session is not None:
                with suppress(PlaywrightError, TimeoutError):
                    await asyncio.wait_for(
                        session.context.close(), timeout=self._settings.close_timeout_seconds
                    )

    async def _detect_challenge(self, page: Page) -> str | None:
        try:
            result = await page.evaluate(_CHALLENGE_SCRIPT)
        except (PlaywrightError, PlaywrightTimeoutError):
            return None
        if isinstance(result, str) and result.strip():
            return result.strip()[:120]
        return None

    async def _read_in_context(self, context: BrowserContext, url: str, include_screenshot: bool) -> BrowserReadResponse:
        guard = RequestGuard(self._policy, self._settings.max_requests)
        await context.route("**/*", guard.handle)
        await context.route_web_socket("**/*", block_websocket)
        context.on("page", self._configure_page)

        page = await context.new_page()
        self._configure_page(page)
        response = await page.goto(
            url,
            wait_until="domcontentloaded",
            timeout=self._settings.navigation_timeout_ms,
        )
        if response is None:
            raise BrowserReadError("navigation did not return an HTTP response")

        final_url = page.url
        await self._policy.validate(final_url)
        title = await page.title()
        text = await page.locator("body").inner_text(timeout=self._settings.text_timeout_ms)
        screenshot_base64 = None
        screenshot_mime = None
        screenshot_truncated = False

        if include_screenshot:
            screenshot = await page.screenshot(
                type="jpeg",
                quality=65,
                full_page=False,
                timeout=self._settings.screenshot_timeout_ms,
            )
            if len(screenshot) > self._settings.max_screenshot_bytes:
                screenshot = screenshot[: self._settings.max_screenshot_bytes]
                screenshot_truncated = True
            screenshot_base64 = base64.b64encode(screenshot).decode("ascii")
            screenshot_mime = "image/jpeg"

        truncated = (
            len(title) > self._settings.max_title_chars
            or len(final_url) > self._settings.max_url_chars
            or len(text) > self._settings.max_text_chars
            or screenshot_truncated
        )

        return BrowserReadResponse(
            title=title[: self._settings.max_title_chars],
            final_url=final_url[: self._settings.max_url_chars],
            text=text[: self._settings.max_text_chars],
            status_code=response.status,
            truncated=truncated,
            screenshot_base64=screenshot_base64,
            screenshot_mime=screenshot_mime,
        )

    async def _extract_in_context(self, context: BrowserContext, url: str, include_screenshot: bool) -> BrowserExtractResponse:
        guard = RequestGuard(self._policy, self._settings.max_requests)
        await context.route("**/*", guard.handle)
        await context.route_web_socket("**/*", block_websocket)
        context.on("page", self._configure_page)

        page = await context.new_page()
        self._configure_page(page)
        response = await page.goto(
            url,
            wait_until="domcontentloaded",
            timeout=self._settings.navigation_timeout_ms,
        )
        if response is None:
            raise BrowserReadError("navigation did not return an HTTP response")

        await self._policy.validate(page.url)
        await self._settle_dynamic_content(page)

        final_url = page.url
        await self._policy.validate(final_url)
        title = await page.title()
        extracted = await page.evaluate(_EXTRACT_MARKDOWN_SCRIPT)
        if not isinstance(extracted, dict):
            raise BrowserReadError("browser extraction returned invalid data")
        text = str(extracted.get("text", ""))
        markdown = str(extracted.get("markdown", ""))
        raw_links = extracted.get("links")
        raw_metadata = extracted.get("metadata")
        links, links_truncated = self._bounded_links(raw_links if isinstance(raw_links, list) else [])
        metadata, metadata_truncated = self._bounded_metadata(raw_metadata if isinstance(raw_metadata, dict) else {})
        text, text_truncated = _truncate_text(text, self._settings.max_extract_text_chars)
        markdown, markdown_truncated = _truncate_text(markdown, self._settings.max_extract_markdown_chars)
        screenshot_base64 = None
        screenshot_mime = None
        screenshot_truncated = False

        if include_screenshot:
            screenshot = await page.screenshot(
                type="jpeg",
                quality=65,
                full_page=False,
                timeout=self._settings.screenshot_timeout_ms,
            )
            if len(screenshot) > self._settings.max_screenshot_bytes:
                screenshot = screenshot[: self._settings.max_screenshot_bytes]
                screenshot_truncated = True
            screenshot_base64 = base64.b64encode(screenshot).decode("ascii")
            screenshot_mime = "image/jpeg"

        truncated = (
            len(title) > self._settings.max_title_chars
            or len(final_url) > self._settings.max_url_chars
            or text_truncated
            or markdown_truncated
            or links_truncated
            or metadata_truncated
            or screenshot_truncated
        )

        return BrowserExtractResponse(
            title=title[: self._settings.max_title_chars],
            final_url=final_url[: self._settings.max_url_chars],
            markdown=markdown,
            text=text,
            links=links,
            metadata=metadata,
            status_code=response.status,
            truncated=truncated,
            screenshot_base64=screenshot_base64,
            screenshot_mime=screenshot_mime,
        )

    async def _act_in_context(
        self,
        *,
        context: BrowserContext,
        url: str,
        action: BrowserActionName,
        selector: str,
        text: str | None,
        value: str | None,
        include_screenshot: bool,
    ) -> BrowserActionResponse:
        guard = RequestGuard(self._policy, self._settings.max_requests)
        await context.route("**/*", guard.handle)
        await context.route_web_socket("**/*", block_websocket)
        context.on("page", self._configure_page)

        page = await context.new_page()
        self._configure_page(page)
        response = await page.goto(
            url,
            wait_until="domcontentloaded",
            timeout=self._settings.navigation_timeout_ms,
        )
        if response is None:
            raise BrowserReadError("navigation did not return an HTTP response")

        await self._policy.validate(page.url)
        locator = page.locator(selector)
        guard.allow_writes_for_action()
        await self._perform_action(locator, action=action, text=text, value=value)

        with suppress(PlaywrightTimeoutError):
            await page.wait_for_load_state("domcontentloaded", timeout=self._settings.post_action_wait_ms)

        final_url = page.url
        await self._policy.validate(final_url)
        title = await page.title()
        page_text = await page.locator("body").inner_text(timeout=self._settings.text_timeout_ms)
        screenshot_base64 = None
        screenshot_mime = None
        screenshot_truncated = False

        if include_screenshot:
            screenshot = await page.screenshot(
                type="jpeg",
                quality=65,
                full_page=False,
                timeout=self._settings.screenshot_timeout_ms,
            )
            if len(screenshot) > self._settings.max_screenshot_bytes:
                screenshot = screenshot[: self._settings.max_screenshot_bytes]
                screenshot_truncated = True
            screenshot_base64 = base64.b64encode(screenshot).decode("ascii")
            screenshot_mime = "image/jpeg"

        truncated = (
            len(title) > self._settings.max_title_chars
            or len(final_url) > self._settings.max_url_chars
            or len(page_text) > self._settings.max_text_chars
            or screenshot_truncated
        )

        return BrowserActionResponse(
            title=title[: self._settings.max_title_chars],
            final_url=final_url[: self._settings.max_url_chars],
            text=page_text[: self._settings.max_text_chars],
            status_code=response.status,
            action=action,
            selector=selector,
            truncated=truncated,
            screenshot_base64=screenshot_base64,
            screenshot_mime=screenshot_mime,
        )

    async def _workflow_in_context(
        self,
        *,
        context: BrowserContext,
        url: str,
        steps: list[BrowserWorkflowStep],
        include_screenshot: bool,
    ) -> BrowserWorkflowResponse:
        guard = RequestGuard(self._policy, self._settings.max_requests)
        await context.route("**/*", guard.handle)
        await context.route_web_socket("**/*", block_websocket)
        context.on("page", self._configure_page)

        page = await context.new_page()
        self._configure_page(page)
        response = await page.goto(
            url,
            wait_until="domcontentloaded",
            timeout=self._settings.navigation_timeout_ms,
        )
        if response is None:
            raise BrowserReadError("navigation did not return an HTTP response")

        await self._policy.validate(page.url)
        step_results: list[BrowserWorkflowStepResult] = []
        for index, step in enumerate(steps, start=1):
            locator = page.locator(step.selector)
            guard.allow_writes_for_action()
            await self._perform_action(locator, action=step.action, text=step.text, value=step.value)
            with suppress(PlaywrightTimeoutError):
                await page.wait_for_load_state("domcontentloaded", timeout=self._settings.post_action_wait_ms)
            await self._policy.validate(page.url)
            step_results.append(
                BrowserWorkflowStepResult(
                    index=index,
                    action=step.action,
                    selector=step.selector,
                    final_url=page.url[: self._settings.max_url_chars],
                    title=(await page.title())[: self._settings.max_title_chars],
                )
            )

        final_url = page.url
        await self._policy.validate(final_url)
        title = await page.title()
        page_text = await page.locator("body").inner_text(timeout=self._settings.text_timeout_ms)
        screenshot_base64 = None
        screenshot_mime = None
        screenshot_truncated = False

        if include_screenshot:
            screenshot = await page.screenshot(
                type="jpeg",
                quality=65,
                full_page=False,
                timeout=self._settings.screenshot_timeout_ms,
            )
            if len(screenshot) > self._settings.max_screenshot_bytes:
                screenshot = screenshot[: self._settings.max_screenshot_bytes]
                screenshot_truncated = True
            screenshot_base64 = base64.b64encode(screenshot).decode("ascii")
            screenshot_mime = "image/jpeg"

        truncated = (
            len(title) > self._settings.max_title_chars
            or len(final_url) > self._settings.max_url_chars
            or len(page_text) > self._settings.max_text_chars
            or screenshot_truncated
        )

        return BrowserWorkflowResponse(
            title=title[: self._settings.max_title_chars],
            final_url=final_url[: self._settings.max_url_chars],
            text=page_text[: self._settings.max_text_chars],
            status_code=response.status,
            steps=step_results,
            truncated=truncated,
            screenshot_base64=screenshot_base64,
            screenshot_mime=screenshot_mime,
        )

    async def _settle_dynamic_content(self, page: Page) -> None:
        """Let client-rendered pages finish loading, then scroll to trigger lazy content.

        Listing portals render their results from JavaScript after domcontentloaded and
        lazy-load more as the user scrolls; extracting before that yields a thin shell.
        Every request this provokes still flows through the RequestGuard, so it stays
        GET/HEAD-only and inside the per-page request budget. Failures here degrade to
        extracting whatever has rendered so far, never to an error.
        """

        if self._settings.extract_settle_ms > 0:
            with suppress(PlaywrightTimeoutError, PlaywrightError):
                await page.wait_for_load_state("networkidle", timeout=self._settings.extract_settle_ms)
        for _ in range(self._settings.extract_scroll_steps):
            with suppress(PlaywrightError):
                await page.evaluate("() => window.scrollBy(0, window.innerHeight)")
                await page.wait_for_timeout(self._settings.extract_scroll_wait_ms)
        if self._settings.extract_scroll_steps > 0:
            with suppress(PlaywrightError):
                await page.evaluate("() => window.scrollTo(0, 0)")

    async def _new_context(self) -> BrowserContext:
        options: dict[str, Any] = {
            "accept_downloads": False,
            "service_workers": "block",
        }
        if self._settings.egress_proxy_server:
            options["proxy"] = {"server": self._settings.egress_proxy_server}
        return await self._browser.new_context(**options)

    @staticmethod
    async def _perform_action(locator: Any, *, action: BrowserActionName, text: str | None, value: str | None) -> None:
        if action == "click":
            await locator.click()
            return
        if action == "submit":
            await locator.click()
            return
        if action == "type":
            if text is None:
                raise BrowserReadError("type action requires text")
            await locator.fill(text)
            return
        if action == "select":
            if value is None:
                raise BrowserReadError("select action requires value")
            await locator.select_option(value)
            return
        raise BrowserReadError("unsupported browser action")

    def _bounded_links(self, raw_links: list[Any]) -> tuple[list[dict[str, str]], bool]:
        links: list[dict[str, str]] = []
        truncated = False
        for raw_link in raw_links:
            if not isinstance(raw_link, dict):
                continue
            text = str(raw_link.get("text", "")).strip()
            url = str(raw_link.get("url", "")).strip()
            if not url:
                continue
            try:
                parsed_url = urlsplit(url)
            except ValueError:
                continue
            if parsed_url.scheme.lower() not in {"http", "https"}:
                continue
            if len(links) >= self._settings.max_extract_links:
                truncated = True
                break
            if len(text) > self._settings.max_title_chars:
                text = text[: self._settings.max_title_chars]
                truncated = True
            if len(url) > self._settings.max_url_chars:
                url = url[: self._settings.max_url_chars]
                truncated = True
            links.append({"text": text, "url": url})
        return links, truncated

    def _bounded_metadata(self, raw_metadata: dict[Any, Any]) -> tuple[dict[str, str], bool]:
        metadata: dict[str, str] = {}
        items = list(raw_metadata.items())
        truncated = len(items) > self._settings.max_extract_metadata_fields
        for key, value in items[: self._settings.max_extract_metadata_fields]:
            clean_key = str(key).strip()
            clean_value = str(value).strip()
            if not clean_key or not clean_value:
                continue
            if len(clean_key) > self._settings.max_title_chars:
                clean_key = clean_key[: self._settings.max_title_chars]
                truncated = True
            if len(clean_value) > self._settings.max_extract_metadata_value_chars:
                clean_value = clean_value[: self._settings.max_extract_metadata_value_chars]
                truncated = True
            metadata[clean_key] = clean_value
        return metadata, truncated

    @staticmethod
    def _configure_page(page: Page) -> None:
        page.on("download", BrowserReader._cancel_download)

    @staticmethod
    def _cancel_download(download: Download) -> None:
        task = asyncio.create_task(download.cancel())
        task.add_done_callback(_consume_task_error)


class ChromiumManager:
    def __init__(self) -> None:
        self._playwright: Any | None = None
        self._browser: Browser | None = None

    @property
    def browser(self) -> Browser:
        if self._browser is None:
            raise RuntimeError("Chromium has not been started")
        return self._browser

    async def start(self) -> None:
        self._playwright = await async_playwright().start()
        try:
            self._browser = await self._playwright.chromium.launch(headless=True)
        except Exception:
            await self._playwright.stop()
            self._playwright = None
            raise

    async def stop(self) -> None:
        if self._browser is not None:
            await self._browser.close()
            self._browser = None
        if self._playwright is not None:
            await self._playwright.stop()
            self._playwright = None
