"""Persistent supervised sessions (Slice 3F): pause-at-CAPTCHA, resume, lifecycle.

These exercise the BrowserReader session methods with async fakes (the same approach as
test_reader.py): a session keeps its context open across calls, a real browser silently passes
invisible CAPTCHAs (no challenge reported), an interactive challenge is detected and reported
(never solved), idle sessions are evicted, and the concurrent-session cap holds.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from browser_worker.config import Settings
from browser_worker.models import BrowserWorkflowStep
from browser_worker.reader import BrowserReader, BrowserSessionNotFound
from browser_worker.security import UrlPolicy, UrlPolicyError

PUBLIC_IP = "93.184.216.34"


async def resolver(hostname: str, port: int) -> list[str]:
    if hostname == "private.example":
        return ["10.0.0.8"]
    return [PUBLIC_IP]


class FakeResponse:
    def __init__(self, status: int = 200) -> None:
        self.status = status


class FakeLocator:
    def __init__(self, page: "FakeSessionPage", selector: str) -> None:
        self._page = page
        self._selector = selector

    def _maybe_fail(self) -> None:
        from playwright.async_api import Error as PlaywrightError

        if self._selector == self._page.fail_selector:
            raise PlaywrightError("element not found")

    async def click(self) -> None:
        self._maybe_fail()
        self._page.actions.append(("click", self._selector))

    async def fill(self, text: str) -> None:
        self._maybe_fail()
        self._page.actions.append(("fill", text))

    async def select_option(self, value: str) -> None:
        self._maybe_fail()
        self._page.actions.append(("select", value))


class FakeSessionPage:
    def __init__(self, url: str = "https://public.example/signup", challenge: Any = None, fail_selector: str | None = None) -> None:
        self.url = url
        self.challenge = challenge
        self.fail_selector = fail_selector
        self.actions: list[tuple[str, str]] = []
        self.events: dict[str, Any] = {}

    def on(self, event: str, handler: Any) -> None:
        self.events[event] = handler

    async def goto(self, url: str, wait_until: str, timeout: int) -> FakeResponse:
        return FakeResponse(200)

    async def title(self) -> str:
        return "Signup"

    def locator(self, selector: str) -> FakeLocator:
        return FakeLocator(self, selector)

    async def wait_for_load_state(self, state: str, timeout: int) -> None:
        return None

    async def evaluate(self, script: str) -> Any:
        return self.challenge

    async def screenshot(self, **kwargs: Any) -> bytes:
        return b"jpeg-bytes"


class FakeContext:
    def __init__(self, page: FakeSessionPage) -> None:
        self._page = page
        self.closed = False
        self.route_handler: Any = None

    async def route(self, pattern: str, handler: Any) -> None:
        self.route_handler = handler

    async def route_web_socket(self, pattern: str, handler: Any) -> None:
        return None

    def on(self, event: str, handler: Any) -> None:
        return None

    async def new_page(self) -> FakeSessionPage:
        return self._page

    async def close(self) -> None:
        self.closed = True


class FakeBrowser:
    def __init__(self, pages: list[FakeSessionPage]) -> None:
        self._pages = list(pages)
        self.contexts: list[FakeContext] = []

    async def new_context(self, **kwargs: Any) -> FakeContext:
        page = self._pages.pop(0)
        context = FakeContext(page)
        self.contexts.append(context)
        return context


def _reader(pages: list[FakeSessionPage], clock: Any | None = None, **settings_kwargs: Any) -> tuple[BrowserReader, FakeBrowser]:
    browser = FakeBrowser(pages)
    reader = BrowserReader(browser, Settings(**settings_kwargs), policy=UrlPolicy(resolver=resolver), clock=clock)
    return reader, browser


def test_start_session_registers_and_returns_id() -> None:
    async def run() -> None:
        reader, browser = _reader([FakeSessionPage()])
        result = await reader.start_session("https://public.example/signup")
        assert result.session_id
        assert result.final_url == "https://public.example/signup"
        assert len(browser.contexts) == 1
        assert browser.contexts[0].closed is False  # stays open across calls

    asyncio.run(run())


def test_run_steps_completes_when_no_challenge_is_present() -> None:
    async def run() -> None:
        page = FakeSessionPage(challenge=None)
        reader, _ = _reader([page])
        started = await reader.start_session("https://public.example/signup")
        result = await reader.run_session_steps(
            started.session_id,
            [
                BrowserWorkflowStep(action="type", selector="#email", text="me@example.com"),
                BrowserWorkflowStep(action="submit", selector="#create"),
            ],
        )
        assert result.completed_steps == 2
        assert result.blocked is False
        assert result.challenge is None
        assert ("fill", "me@example.com") in page.actions

    asyncio.run(run())


def test_run_steps_reports_an_interactive_challenge_without_solving_it() -> None:
    async def run() -> None:
        page = FakeSessionPage(challenge="recaptcha-challenge")
        reader, _ = _reader([page])
        started = await reader.start_session("https://public.example/signup")
        result = await reader.run_session_steps(
            started.session_id, [BrowserWorkflowStep(action="submit", selector="#create")]
        )
        assert result.blocked is True
        assert result.challenge == "recaptcha-challenge"

    asyncio.run(run())


def test_step_failure_with_a_challenge_pauses_instead_of_erroring() -> None:
    async def run() -> None:
        # The submit selector fails (the form was replaced by a CAPTCHA); a challenge is present,
        # so this pauses (blocked) rather than raising.
        page = FakeSessionPage(challenge="hcaptcha-challenge", fail_selector="#create")
        reader, _ = _reader([page])
        started = await reader.start_session("https://public.example/signup")
        result = await reader.run_session_steps(
            started.session_id,
            [
                BrowserWorkflowStep(action="type", selector="#email", text="me@example.com"),
                BrowserWorkflowStep(action="submit", selector="#create"),
            ],
        )
        assert result.blocked is True
        assert result.challenge == "hcaptcha-challenge"
        assert result.completed_steps == 1  # only the email step ran before the challenge

    asyncio.run(run())


def test_step_failure_without_a_challenge_is_a_real_error() -> None:
    async def run() -> None:
        from browser_worker.reader import BrowserReadError

        page = FakeSessionPage(challenge=None, fail_selector="#create")
        reader, _ = _reader([page])
        started = await reader.start_session("https://public.example/signup")
        with pytest.raises(BrowserReadError):
            await reader.run_session_steps(
                started.session_id, [BrowserWorkflowStep(action="submit", selector="#create")]
            )

    asyncio.run(run())


def test_session_screenshot_returns_a_bounded_image() -> None:
    async def run() -> None:
        reader, _ = _reader([FakeSessionPage()])
        started = await reader.start_session("https://public.example/signup")
        shot = await reader.session_screenshot(started.session_id)
        assert shot.screenshot_mime == "image/jpeg"
        assert shot.screenshot_base64 == "anBlZy1ieXRlcw=="

    asyncio.run(run())


def test_close_session_closes_the_context_and_unknown_is_a_no_op() -> None:
    async def run() -> None:
        reader, browser = _reader([FakeSessionPage()])
        started = await reader.start_session("https://public.example/signup")
        closed = await reader.close_session(started.session_id)
        assert closed.closed is True
        assert browser.contexts[0].closed is True
        # The session is gone now.
        missing = await reader.close_session(started.session_id)
        assert missing.closed is False
        with pytest.raises(BrowserSessionNotFound):
            await reader.session_screenshot(started.session_id)

    asyncio.run(run())


def test_concurrent_session_cap_is_enforced() -> None:
    async def run() -> None:
        from browser_worker.reader import BrowserReadError

        reader, browser = _reader([FakeSessionPage(), FakeSessionPage()], max_sessions=1)
        await reader.start_session("https://public.example/one")
        with pytest.raises(BrowserReadError):
            await reader.start_session("https://public.example/two")
        # The second session never created a context.
        assert len(browser.contexts) == 1

    asyncio.run(run())


def test_idle_session_is_evicted_and_then_not_found() -> None:
    async def run() -> None:
        now = {"t": 1_000.0}
        reader, browser = _reader(
            [FakeSessionPage()], clock=lambda: now["t"], session_idle_timeout_seconds=180.0
        )
        started = await reader.start_session("https://public.example/signup")
        now["t"] += 200.0  # past the idle timeout
        with pytest.raises(BrowserSessionNotFound):
            await reader.run_session_steps(
                started.session_id, [BrowserWorkflowStep(action="click", selector="#go")]
            )
        assert browser.contexts[0].closed is True

    asyncio.run(run())


def test_start_session_rejects_unsafe_url_before_creating_a_context() -> None:
    async def run() -> None:
        reader, browser = _reader([FakeSessionPage()])
        with pytest.raises(UrlPolicyError):
            await reader.start_session("http://127.0.0.1/private")
        assert browser.contexts == []

    asyncio.run(run())
