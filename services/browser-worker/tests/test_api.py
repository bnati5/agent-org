from __future__ import annotations

from fastapi.testclient import TestClient

from browser_worker.main import create_app
from browser_worker.models import (
    BrowserActionResponse,
    BrowserExtractResponse,
    BrowserReadResponse,
    BrowserSessionCloseResponse,
    BrowserSessionResponse,
    BrowserSessionScreenshotResponse,
    BrowserSessionStepsResponse,
    BrowserWorkflowResponse,
)
from browser_worker.reader import BrowserReadError, BrowserReadTimeout, BrowserSessionNotFound
from browser_worker.security import UrlPolicyError


class StubReader:
    def __init__(
        self,
        result: BrowserReadResponse | BrowserExtractResponse | BrowserActionResponse | BrowserWorkflowResponse | Exception,
    ) -> None:
        self.result = result

    async def read(self, url: str, include_screenshot: bool = False) -> BrowserReadResponse:
        if isinstance(self.result, Exception):
            raise self.result
        return self.result

    async def extract(self, url: str, include_screenshot: bool = False) -> BrowserExtractResponse:
        if isinstance(self.result, Exception):
            raise self.result
        return self.result

    async def act(
        self,
        *,
        url: str,
        action: str,
        selector: str,
        text: str | None = None,
        value: str | None = None,
        include_screenshot: bool = False,
    ) -> BrowserActionResponse:
        if isinstance(self.result, Exception):
            raise self.result
        return self.result

    async def workflow(
        self,
        *,
        url: str,
        steps: list,
        include_screenshot: bool = False,
    ) -> BrowserWorkflowResponse:
        if isinstance(self.result, Exception):
            raise self.result
        return self.result

    async def start_session(self, url: str) -> BrowserSessionResponse:
        if isinstance(self.result, Exception):
            raise self.result
        return BrowserSessionResponse(session_id="sess-1", final_url=url, title="Signup", status_code=200)

    async def run_session_steps(self, session_id: str, steps: list) -> BrowserSessionStepsResponse:
        if isinstance(self.result, Exception):
            raise self.result
        return BrowserSessionStepsResponse(
            session_id=session_id,
            final_url="https://public.example/step",
            title="Signup",
            steps=[],
            completed_steps=len(steps),
            challenge=None,
            blocked=False,
        )

    async def session_screenshot(self, session_id: str) -> BrowserSessionScreenshotResponse:
        if isinstance(self.result, Exception):
            raise self.result
        return BrowserSessionScreenshotResponse(
            session_id=session_id,
            final_url="https://public.example/step",
            screenshot_base64="aGk=",
            screenshot_mime="image/jpeg",
        )

    async def close_session(self, session_id: str) -> BrowserSessionCloseResponse:
        if isinstance(self.result, Exception):
            raise self.result
        return BrowserSessionCloseResponse(session_id=session_id, closed=True)


def test_health_returns_ok() -> None:
    with TestClient(create_app(reader=StubReader(UrlPolicyError("unused")))) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "browser-worker"}


def test_read_returns_browser_result() -> None:
    result = BrowserReadResponse(
        title="Example",
        final_url="https://public.example/final",
        text="Visible text",
        status_code=200,
    )
    with TestClient(create_app(reader=StubReader(result))) as client:
        response = client.post("/v1/browser/read", json={"url": "https://public.example"})

    assert response.status_code == 200
    assert response.json() == result.model_dump()


def test_read_rejects_overlong_input() -> None:
    with TestClient(create_app(reader=StubReader(UrlPolicyError("unused")))) as client:
        response = client.post("/v1/browser/read", json={"url": "https://" + ("a" * 4_096)})

    assert response.status_code == 422


def test_read_maps_policy_errors() -> None:
    with TestClient(create_app(reader=StubReader(UrlPolicyError("blocked")))) as client:
        response = client.post("/v1/browser/read", json={"url": "http://127.0.0.1"})

    assert response.status_code == 400
    assert response.json() == {"detail": "blocked"}


def test_read_maps_timeout_errors() -> None:
    with TestClient(create_app(reader=StubReader(BrowserReadTimeout("timed out")))) as client:
        response = client.post("/v1/browser/read", json={"url": "https://public.example"})

    assert response.status_code == 504


def test_read_maps_navigation_errors() -> None:
    with TestClient(create_app(reader=StubReader(BrowserReadError("failed")))) as client:
        response = client.post("/v1/browser/read", json={"url": "https://public.example"})

    assert response.status_code == 502


def test_extract_returns_browser_result() -> None:
    result = BrowserExtractResponse(
        title="Example",
        final_url="https://public.example/final",
        markdown="# Example\n\nVisible text",
        text="Visible text",
        links=[{"text": "Docs", "url": "https://public.example/docs"}],
        metadata={"description": "Example page"},
        status_code=200,
    )
    with TestClient(create_app(reader=StubReader(result))) as client:
        response = client.post("/v1/browser/extract", json={"url": "https://public.example"})

    assert response.status_code == 200
    assert response.json() == result.model_dump()


def test_extract_maps_policy_errors() -> None:
    with TestClient(create_app(reader=StubReader(UrlPolicyError("blocked")))) as client:
        response = client.post("/v1/browser/extract", json={"url": "http://127.0.0.1"})

    assert response.status_code == 400
    assert response.json() == {"detail": "blocked"}


def test_action_returns_browser_result() -> None:
    result = BrowserActionResponse(
        title="Example",
        final_url="https://public.example/final",
        text="Clicked",
        status_code=200,
        action="click",
        selector="#go",
    )
    with TestClient(create_app(reader=StubReader(result))) as client:
        response = client.post(
            "/v1/browser/action",
            json={"url": "https://public.example", "action": "click", "selector": "#go"},
        )

    assert response.status_code == 200
    assert response.json() == result.model_dump()


def test_action_rejects_missing_type_text() -> None:
    with TestClient(create_app(reader=StubReader(BrowserReadError("type action requires text")))) as client:
        response = client.post(
            "/v1/browser/action",
            json={"url": "https://public.example", "action": "type", "selector": "#name"},
        )

    assert response.status_code == 502


def test_workflow_returns_browser_result() -> None:
    result = BrowserWorkflowResponse(
        title="Example",
        final_url="https://public.example/done",
        text="Done",
        status_code=200,
        steps=[
            {
                "index": 1,
                "action": "type",
                "selector": "#name",
                "final_url": "https://public.example/form",
                "title": "Example",
                "status": "completed",
            },
            {
                "index": 2,
                "action": "submit",
                "selector": "#submit",
                "final_url": "https://public.example/done",
                "title": "Example",
                "status": "completed",
            },
        ],
    )
    with TestClient(create_app(reader=StubReader(result))) as client:
        response = client.post(
            "/v1/browser/workflow",
            json={
                "url": "https://public.example/form",
                "steps": [
                    {"action": "type", "selector": "#name", "text": "Nathy"},
                    {"action": "submit", "selector": "#submit"},
                ],
            },
        )

    assert response.status_code == 200
    assert response.json() == result.model_dump()


def test_workflow_rejects_too_many_steps() -> None:
    with TestClient(create_app(reader=StubReader(UrlPolicyError("unused")))) as client:
        response = client.post(
            "/v1/browser/workflow",
            json={
                "url": "https://public.example/form",
                "steps": [{"action": "click", "selector": "#go"} for _ in range(9)],
            },
        )

    assert response.status_code == 422


def test_workflow_maps_policy_errors() -> None:
    with TestClient(create_app(reader=StubReader(UrlPolicyError("blocked")))) as client:
        response = client.post(
            "/v1/browser/workflow",
            json={"url": "http://127.0.0.1", "steps": [{"action": "click", "selector": "#go"}]},
        )

    assert response.status_code == 400
    assert response.json() == {"detail": "blocked"}


_OK = BrowserReadResponse(title="ok", final_url="https://public.example", text="ok", status_code=200)


def test_session_start_returns_session_id() -> None:
    with TestClient(create_app(reader=StubReader(_OK))) as client:
        response = client.post("/v1/browser/session/start", json={"url": "https://public.example/signup"})

    assert response.status_code == 200
    assert response.json()["session_id"] == "sess-1"


def test_session_steps_returns_progress_and_challenge_fields() -> None:
    with TestClient(create_app(reader=StubReader(_OK))) as client:
        response = client.post(
            "/v1/browser/session/steps",
            json={
                "session_id": "sess-1",
                "steps": [{"action": "type", "selector": "#email", "text": "me@example.com"}],
            },
        )

    assert response.status_code == 200
    body = response.json()
    assert body["completed_steps"] == 1
    assert body["blocked"] is False
    assert body["challenge"] is None


def test_session_steps_maps_unknown_session_to_404() -> None:
    with TestClient(create_app(reader=StubReader(BrowserSessionNotFound("gone")))) as client:
        response = client.post(
            "/v1/browser/session/steps",
            json={"session_id": "missing", "steps": [{"action": "click", "selector": "#go"}]},
        )

    assert response.status_code == 404
    assert response.json() == {"detail": "gone"}


def test_session_steps_rejects_too_many_steps() -> None:
    with TestClient(create_app(reader=StubReader(_OK))) as client:
        response = client.post(
            "/v1/browser/session/steps",
            json={"session_id": "sess-1", "steps": [{"action": "click", "selector": "#go"} for _ in range(17)]},
        )

    assert response.status_code == 422


def test_session_screenshot_returns_image_and_maps_unknown_session() -> None:
    with TestClient(create_app(reader=StubReader(_OK))) as client:
        ok = client.post("/v1/browser/session/screenshot", json={"session_id": "sess-1"})
    assert ok.status_code == 200
    assert ok.json()["screenshot_mime"] == "image/jpeg"

    with TestClient(create_app(reader=StubReader(BrowserSessionNotFound("gone")))) as client:
        missing = client.post("/v1/browser/session/screenshot", json={"session_id": "missing"})
    assert missing.status_code == 404


def test_session_close_returns_closed_flag() -> None:
    with TestClient(create_app(reader=StubReader(_OK))) as client:
        response = client.post("/v1/browser/session/close", json={"session_id": "sess-1"})

    assert response.status_code == 200
    assert response.json() == {"session_id": "sess-1", "closed": True}
