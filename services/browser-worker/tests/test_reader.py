from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any

import pytest

from browser_worker.config import Settings
from browser_worker.models import BrowserWorkflowStep
from browser_worker.reader import BrowserReadTimeout, BrowserReader
from browser_worker.security import UrlPolicy, UrlPolicyError

PUBLIC_IP = "93.184.216.34"


async def resolver(hostname: str, port: int) -> list[str]:
    if hostname == "private.example":
        return ["10.0.0.8"]
    return [PUBLIC_IP]


@dataclass
class FakeRequest:
    url: str
    method: str = "GET"


class FakeRoute:
    def __init__(self, request: FakeRequest) -> None:
        self.request = request
        self.action: tuple[str, str | None] | None = None

    async def abort(self, error_code: str) -> None:
        self.action = ("abort", error_code)

    async def continue_(self) -> None:
        self.action = ("continue", None)


class FakeDownload:
    def __init__(self) -> None:
        self.cancelled = False

    async def cancel(self) -> None:
        self.cancelled = True


class FakeWebSocket:
    def __init__(self) -> None:
        self.closed: tuple[int, str] | None = None

    async def close(self, code: int, reason: str) -> None:
        self.closed = (code, reason)


class FakeLocator:
    def __init__(self, text: str, context: FakeContext | None = None, selector: str = "body") -> None:
        self.text = text
        self.context = context
        self.selector = selector
        self.clicked = False
        self.filled_text: str | None = None
        self.selected_value: str | None = None

    async def inner_text(self, timeout: int) -> str:
        return self.text

    async def click(self) -> None:
        self.clicked = True
        if self.context is not None:
            route = FakeRoute(FakeRequest("https://public.example/action", method="POST"))
            await self.context.route_handler(route)
            self.context.action_routes.append(route)

    async def fill(self, text: str) -> None:
        self.filled_text = text
        if self.context is not None:
            route = FakeRoute(FakeRequest("https://public.example/type", method="POST"))
            await self.context.route_handler(route)
            self.context.action_routes.append(route)

    async def select_option(self, value: str) -> None:
        self.selected_value = value
        if self.context is not None:
            route = FakeRoute(FakeRequest("https://public.example/select", method="POST"))
            await self.context.route_handler(route)
            self.context.action_routes.append(route)


class FakeResponse:
    status = 206


class FakePage:
    def __init__(
        self,
        context: FakeContext,
        final_url: str = "https://public.example/final",
        delay_seconds: float = 0,
        emit_post_during_settle: bool = False,
    ) -> None:
        self.context = context
        self.url = final_url
        self.delay_seconds = delay_seconds
        self.emit_post_during_settle = emit_post_during_settle
        self.events: dict[str, Any] = {}
        self.routes: list[FakeRoute] = []
        self.scroll_scripts: list[str] = []
        self.waited_ms: list[int] = []
        self.load_states: list[str] = []

    def on(self, event: str, handler: Any) -> None:
        self.events[event] = handler

    async def goto(self, url: str, wait_until: str, timeout: int) -> FakeResponse:
        if self.delay_seconds:
            await asyncio.sleep(self.delay_seconds)
        for request in (
            FakeRequest(url),
            FakeRequest("https://public.example/script.js"),
            FakeRequest("http://private.example/metadata"),
            FakeRequest("https://public.example/beacon", method="POST"),
        ):
            route = FakeRoute(request)
            await self.context.route_handler(route)
            self.routes.append(route)
        return FakeResponse()

    async def title(self) -> str:
        return "Long page title"

    async def evaluate(self, script: str) -> Any:
        if "scrollBy" in script or "scrollTo" in script:
            self.scroll_scripts.append(script)
            return None
        assert "querySelector" in script
        return {
            "markdown": "# Long page title\n\nVisible text that is intentionally long",
            "text": "Visible text that is intentionally long",
            "links": [
                {"text": "Docs", "url": "https://public.example/docs"},
                {"text": "Ignored", "url": "javascript:alert(1)"},
                {"text": "Long " * 40, "url": "https://public.example/long"},
            ],
            "metadata": {
                "description": "Useful page description",
                "oversized": "m" * 32,
                "ignored-extra": "extra",
            },
        }

    def locator(self, selector: str) -> FakeLocator:
        if selector == "body":
            return FakeLocator("Visible text that is intentionally long")
        return FakeLocator("", self.context, selector)

    async def wait_for_load_state(self, state: str, timeout: int) -> None:
        self.load_states.append(state)
        if self.emit_post_during_settle:
            route = FakeRoute(FakeRequest("https://public.example/settle", method="POST"))
            await self.context.route_handler(route)
            self.context.post_action_routes.append(route)
        return None

    async def wait_for_timeout(self, ms: int) -> None:
        self.waited_ms.append(ms)

    async def screenshot(self, **kwargs: Any) -> bytes:
        return b"jpeg-bytes"


class FakeContext:
    def __init__(self, page_delay_seconds: float = 0, emit_post_during_settle: bool = False) -> None:
        self.page_delay_seconds = page_delay_seconds
        self.emit_post_during_settle = emit_post_during_settle
        self.page: FakePage | None = None
        self.route_handler: Any = None
        self.websocket_handler: Any = None
        self.page_handler: Any = None
        self.action_routes: list[FakeRoute] = []
        self.post_action_routes: list[FakeRoute] = []
        self.closed = False

    async def route(self, pattern: str, handler: Any) -> None:
        assert pattern == "**/*"
        self.route_handler = handler

    async def route_web_socket(self, pattern: str, handler: Any) -> None:
        assert pattern == "**/*"
        self.websocket_handler = handler

    def on(self, event: str, handler: Any) -> None:
        assert event == "page"
        self.page_handler = handler

    async def new_page(self) -> FakePage:
        self.page = FakePage(
            self,
            delay_seconds=self.page_delay_seconds,
            emit_post_during_settle=self.emit_post_during_settle,
        )
        return self.page

    async def close(self) -> None:
        self.closed = True


class FakeBrowser:
    def __init__(self, page_delay_seconds: float = 0, emit_post_during_settle: bool = False) -> None:
        self.page_delay_seconds = page_delay_seconds
        self.emit_post_during_settle = emit_post_during_settle
        self.contexts: list[FakeContext] = []
        self.context_kwargs: list[dict[str, Any]] = []

    async def new_context(self, **kwargs: Any) -> FakeContext:
        self.context_kwargs.append(kwargs)
        context = FakeContext(
            page_delay_seconds=self.page_delay_seconds,
            emit_post_during_settle=self.emit_post_during_settle,
        )
        self.contexts.append(context)
        return context


def test_read_isolates_context_blocks_unsafe_requests_and_bounds_output() -> None:
    async def run() -> None:
        browser = FakeBrowser()
        settings = Settings(max_title_chars=4, max_url_chars=4_096, max_text_chars=12)
        reader = BrowserReader(browser, settings, policy=UrlPolicy(resolver=resolver))

        result = await reader.read("https://public.example/start")
        context = browser.contexts[0]
        assert context.page is not None

        assert browser.context_kwargs == [{"accept_downloads": False, "service_workers": "block"}]
        assert [route.action for route in context.page.routes] == [
            ("continue", None),
            ("continue", None),
            ("abort", "blockedbyclient"),
            ("abort", "blockedbyclient"),
        ]
        assert result.title == "Long"
        assert result.text == "Visible text"
        assert result.final_url == "https://public.example/final"
        assert result.status_code == 206
        assert result.truncated is True
        assert context.closed is True

        websocket = FakeWebSocket()
        await context.websocket_handler(websocket)
        assert websocket.closed == (1008, "WebSockets are disabled")

        download = FakeDownload()
        context.page.events["download"](download)
        await asyncio.sleep(0)
        assert download.cancelled is True

    asyncio.run(run())


def test_reader_context_uses_configured_egress_proxy_for_all_modes() -> None:
    async def run() -> None:
        browser = FakeBrowser()
        settings = Settings(egress_proxy_server="http://egress-proxy:8899")
        reader = BrowserReader(browser, settings, policy=UrlPolicy(resolver=resolver))

        await reader.read("https://public.example/read")
        await reader.extract("https://public.example/extract")
        await reader.act(url="https://public.example/form", action="click", selector="#submit")

        expected = {
            "accept_downloads": False,
            "service_workers": "block",
            "proxy": {"server": "http://egress-proxy:8899"},
        }
        assert browser.context_kwargs == [expected, expected, expected]

    asyncio.run(run())


def test_read_can_return_bounded_screenshot() -> None:
    async def run() -> None:
        browser = FakeBrowser()
        reader = BrowserReader(browser, Settings(), policy=UrlPolicy(resolver=resolver))

        result = await reader.read("https://public.example/screenshot", include_screenshot=True)

        assert result.screenshot_mime == "image/jpeg"
        assert result.screenshot_base64 == "anBlZy1ieXRlcw=="

    asyncio.run(run())


def test_extract_is_read_only_and_bounds_markdown() -> None:
    async def run() -> None:
        browser = FakeBrowser()
        settings = Settings(
            max_title_chars=8,
            max_url_chars=4_096,
            max_text_chars=18,
            max_extract_text_chars=18,
            max_extract_markdown_chars=18,
            max_extract_links=2,
            max_extract_metadata_fields=2,
            max_extract_metadata_value_chars=12,
        )
        reader = BrowserReader(browser, settings, policy=UrlPolicy(resolver=resolver))

        result = await reader.extract("https://public.example/article", include_screenshot=True)
        context = browser.contexts[0]
        assert context.page is not None

        assert [route.action for route in context.page.routes] == [
            ("continue", None),
            ("continue", None),
            ("abort", "blockedbyclient"),
            ("abort", "blockedbyclient"),
        ]
        assert result.title == "Long pag"
        assert result.markdown == "# Long page title\n"
        assert result.text == "Visible text that "
        assert [link.model_dump() for link in result.links] == [
            {"text": "Docs", "url": "https://public.example/docs"},
            {"text": "Long Lon", "url": "https://public.example/long"},
        ]
        assert result.metadata == {
            "descript": "Useful page ",
            "oversize": "mmmmmmmmmmmm",
        }
        assert result.final_url == "https://public.example/final"
        assert result.status_code == 206
        assert result.truncated is True
        assert result.screenshot_mime == "image/jpeg"
        assert result.screenshot_base64 == "anBlZy1ieXRlcw=="
        assert context.closed is True

    asyncio.run(run())


def test_extract_settles_and_scrolls_for_lazy_loaded_content() -> None:
    async def run() -> None:
        browser = FakeBrowser()
        settings = Settings(extract_settle_ms=1_000, extract_scroll_steps=3, extract_scroll_wait_ms=200)
        reader = BrowserReader(browser, settings, policy=UrlPolicy(resolver=resolver))

        await reader.extract("https://public.example/listings")
        page = browser.contexts[0].page
        assert page is not None

        assert "networkidle" in page.load_states
        scroll_by = [script for script in page.scroll_scripts if "scrollBy" in script]
        scroll_top = [script for script in page.scroll_scripts if "scrollTo" in script]
        assert len(scroll_by) == 3
        assert len(scroll_top) == 1
        assert page.waited_ms == [200, 200, 200]

    asyncio.run(run())


def test_extract_skips_settle_and_scroll_when_disabled() -> None:
    async def run() -> None:
        browser = FakeBrowser()
        settings = Settings(extract_settle_ms=0, extract_scroll_steps=0)
        reader = BrowserReader(browser, settings, policy=UrlPolicy(resolver=resolver))

        await reader.extract("https://public.example/article")
        page = browser.contexts[0].page
        assert page is not None

        assert "networkidle" not in page.load_states
        assert page.scroll_scripts == []
        assert page.waited_ms == []

    asyncio.run(run())


def test_extract_uses_its_own_larger_deadline() -> None:
    async def run() -> None:
        browser = FakeBrowser(page_delay_seconds=0.2)
        settings = Settings(extract_timeout_seconds=0.05, request_timeout_seconds=10.0)
        reader = BrowserReader(browser, settings, policy=UrlPolicy(resolver=resolver))

        with pytest.raises(BrowserReadTimeout):
            await reader.extract("https://public.example/slow")

    asyncio.run(run())


def test_action_blocks_background_post_then_allows_approved_action_post() -> None:
    async def run() -> None:
        browser = FakeBrowser()
        reader = BrowserReader(browser, Settings(), policy=UrlPolicy(resolver=resolver))

        result = await reader.act(
            url="https://public.example/form",
            action="click",
            selector="#submit",
        )
        context = browser.contexts[0]
        assert context.page is not None

        assert [route.action for route in context.page.routes] == [
            ("continue", None),
            ("continue", None),
            ("abort", "blockedbyclient"),
            ("abort", "blockedbyclient"),
        ]
        assert [route.action for route in context.action_routes] == [("continue", None)]
        assert result.action == "click"
        assert result.selector == "#submit"
        assert result.status_code == 206
        assert context.closed is True

    asyncio.run(run())


def test_action_window_consumes_exactly_one_write_then_reverts_to_read_only() -> None:
    async def run() -> None:
        browser = FakeBrowser(emit_post_during_settle=True)
        reader = BrowserReader(browser, Settings(), policy=UrlPolicy(resolver=resolver))

        await reader.act(
            url="https://public.example/form",
            action="click",
            selector="#submit",
        )
        context = browser.contexts[0]

        # The one approved action POST continues, but a POST fired after the
        # action (during the post-action settle) is blocked because the write
        # window is consumed after a single write.
        assert [route.action for route in context.action_routes] == [("continue", None)]
        assert [route.action for route in context.post_action_routes] == [("abort", "blockedbyclient")]

    asyncio.run(run())


def test_workflow_runs_multiple_steps_in_one_context_with_one_write_per_step() -> None:
    async def run() -> None:
        browser = FakeBrowser()
        reader = BrowserReader(browser, Settings(), policy=UrlPolicy(resolver=resolver))

        result = await reader.workflow(
            url="https://public.example/form",
            steps=[
                BrowserWorkflowStep(action="type", selector="#name", text="Nathy"),
                BrowserWorkflowStep(action="click", selector="#submit"),
            ],
        )
        context = browser.contexts[0]

        assert len(browser.contexts) == 1
        assert context.closed is True
        assert [route.action for route in context.action_routes] == [("continue", None), ("continue", None)]
        assert [step.model_dump() for step in result.steps] == [
            {
                "index": 1,
                "action": "type",
                "selector": "#name",
                "final_url": "https://public.example/final",
                "title": "Long page title",
                "status": "completed",
            },
            {
                "index": 2,
                "action": "click",
                "selector": "#submit",
                "final_url": "https://public.example/final",
                "title": "Long page title",
                "status": "completed",
            },
        ]
        assert result.text == "Visible text that is intentionally long"

    asyncio.run(run())


def test_workflow_write_window_consumes_each_step_then_blocks_post_action_writes() -> None:
    async def run() -> None:
        browser = FakeBrowser(emit_post_during_settle=True)
        reader = BrowserReader(browser, Settings(), policy=UrlPolicy(resolver=resolver))

        await reader.workflow(
            url="https://public.example/form",
            steps=[
                BrowserWorkflowStep(action="type", selector="#name", text="Nathy"),
                BrowserWorkflowStep(action="select", selector="#country", value="CA"),
            ],
        )
        context = browser.contexts[0]

        assert [route.action for route in context.action_routes] == [("continue", None), ("continue", None)]
        assert [route.action for route in context.post_action_routes] == [
            ("abort", "blockedbyclient"),
            ("abort", "blockedbyclient"),
        ]

    asyncio.run(run())


def test_workflow_rejects_unsafe_input_before_creating_context() -> None:
    async def run() -> None:
        browser = FakeBrowser()
        reader = BrowserReader(browser, Settings(), policy=UrlPolicy(resolver=resolver))

        with pytest.raises(UrlPolicyError):
            await reader.workflow(
                url="http://127.0.0.1/private",
                steps=[BrowserWorkflowStep(action="click", selector="#go")],
            )

        assert browser.contexts == []

    asyncio.run(run())


def test_read_creates_a_fresh_context_for_each_request() -> None:
    async def run() -> None:
        browser = FakeBrowser()
        reader = BrowserReader(browser, Settings(), policy=UrlPolicy(resolver=resolver))

        await reader.read("https://public.example/one")
        await reader.read("https://public.example/two")

        assert len(browser.contexts) == 2
        assert all(context.closed for context in browser.contexts)

    asyncio.run(run())


def test_read_rejects_unsafe_input_before_creating_context() -> None:
    async def run() -> None:
        browser = FakeBrowser()
        reader = BrowserReader(browser, Settings(), policy=UrlPolicy(resolver=resolver))

        with pytest.raises(UrlPolicyError):
            await reader.read("http://127.0.0.1/private")

        assert browser.contexts == []

    asyncio.run(run())


def test_read_timeout_closes_context() -> None:
    async def run() -> None:
        browser = FakeBrowser(page_delay_seconds=0.05)
        reader = BrowserReader(
            browser,
            Settings(request_timeout_seconds=0.01),
            policy=UrlPolicy(resolver=resolver),
        )

        with pytest.raises(BrowserReadTimeout):
            await reader.read("https://public.example/slow")

        assert browser.contexts[0].closed is True

    asyncio.run(run())


def test_initial_dns_resolution_is_covered_by_request_timeout() -> None:
    async def run() -> None:
        async def slow_resolver(hostname: str, port: int) -> list[str]:
            await asyncio.sleep(0.05)
            return [PUBLIC_IP]

        browser = FakeBrowser()
        reader = BrowserReader(
            browser,
            Settings(request_timeout_seconds=0.01),
            policy=UrlPolicy(resolver=slow_resolver),
        )

        with pytest.raises(BrowserReadTimeout):
            await reader.read("https://public.example/slow-dns")

        assert browser.contexts == []

    asyncio.run(run())
