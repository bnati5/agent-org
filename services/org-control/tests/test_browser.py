from __future__ import annotations

import io
import urllib.error

import pytest

from org_control.browser import BrowserExecutionError, BrowserExecutor
from org_control.config import Settings
from org_control.main import create_app
from fastapi.testclient import TestClient


class FakeResponse:
    def __init__(self, body: bytes):
        self.body = io.BytesIO(body)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False

    def read(self, amount: int = -1) -> bytes:
        return self.body.read(amount)


def test_browser_executor_returns_bounded_worker_json(monkeypatch):
    monkeypatch.setattr(
        "org_control.browser.urllib.request.urlopen",
        lambda request, timeout: FakeResponse(
            b'{"title":"Example","text":"Body","final_url":"https://example.com/","status_code":200,"truncated":false}'
        ),
    )

    result = BrowserExecutor(Settings()).read_public_url("https://example.com/")

    assert result == {
        "title": "Example",
        "text": "Body",
        "final_url": "https://example.com/",
        "status_code": 200,
        "truncated": False,
        "screenshot_base64": None,
        "screenshot_mime": None,
    }


def test_browser_executor_extract_returns_bounded_worker_json(monkeypatch):
    monkeypatch.setattr(
        "org_control.browser.urllib.request.urlopen",
        lambda request, timeout: FakeResponse(
            b'{"title":"Example","text":"Body","markdown":"# Example\\n\\nBody",'
            b'"links":[{"text":"Docs","url":"https://example.com/docs"}],'
            b'"metadata":{"description":"Example"},"final_url":"https://example.com/",'
            b'"status_code":200,"truncated":false}'
        ),
    )

    result = BrowserExecutor(Settings()).extract_public_url("https://example.com/")

    assert result == {
        "title": "Example",
        "text": "Body",
        "markdown": "# Example\n\nBody",
        "links": [{"text": "Docs", "url": "https://example.com/docs"}],
        "metadata": {"description": "Example"},
        "model_used": "none",
        "final_url": "https://example.com/",
        "status_code": 200,
        "truncated": False,
        "screenshot_base64": None,
        "screenshot_mime": None,
    }


def test_browser_executor_rejects_oversized_worker_response(monkeypatch):
    monkeypatch.setattr(
        "org_control.browser.urllib.request.urlopen",
        lambda request, timeout: FakeResponse(b"x" * 33),
    )

    with pytest.raises(BrowserExecutionError, match="exceeded"):
        BrowserExecutor(Settings(browser_worker_response_max_bytes=32)).read_public_url("https://example.com/")


def test_browser_executor_returns_safe_worker_http_error(monkeypatch):
    def fail(request, timeout):
        raise urllib.error.HTTPError(
            request.full_url,
            422,
            "blocked",
            {},
            io.BytesIO(b'{"detail":"private network target blocked"}'),
        )

    monkeypatch.setattr("org_control.browser.urllib.request.urlopen", fail)

    with pytest.raises(BrowserExecutionError, match="private network target blocked"):
        BrowserExecutor(Settings()).read_public_url("http://127.0.0.1/")


def test_org_control_browser_read_endpoint_routes_through_action_ledger(tmp_path, monkeypatch):
    def fake_read(self, url, include_screenshot=False):
        assert url == "https://example.com/"
        assert include_screenshot is True
        return {
            "title": "Example",
            "final_url": "https://example.com/",
            "text": "Visible text",
            "status_code": 200,
            "truncated": False,
            "screenshot_base64": "abc",
            "screenshot_mime": "image/jpeg",
        }

    monkeypatch.setattr(BrowserExecutor, "read_public_url", fake_read)
    app = create_app(Settings(audit_dir=tmp_path / "audit", action_dir=tmp_path / "actions"))
    client = TestClient(app)

    response = client.post(
        "/v1/browser/read",
        json={"url": "https://example.com/", "include_screenshot": True, "source": "test"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["request_id"]
    assert body["action_id"]
    assert body["title"] == "Example"
    assert body["screenshot_base64"] == "abc"


def test_org_control_browser_extract_endpoint_routes_through_action_ledger(tmp_path, monkeypatch):
    def fake_extract(self, url, include_screenshot=False):
        assert url == "https://example.com/"
        assert include_screenshot is False
        return {
            "title": "Example",
            "final_url": "https://example.com/",
            "text": "Visible text",
            "markdown": "# Example\n\nVisible text",
            "links": [{"text": "Docs", "url": "https://example.com/docs"}],
            "metadata": {"description": "Example"},
            "status_code": 200,
            "truncated": False,
            "model_used": "none",
            "screenshot_base64": None,
            "screenshot_mime": None,
        }

    monkeypatch.setattr(BrowserExecutor, "extract_public_url", fake_extract)
    app = create_app(Settings(audit_dir=tmp_path / "audit", action_dir=tmp_path / "actions"))
    client = TestClient(app)

    response = client.post(
        "/v1/browser/extract",
        json={"url": "https://example.com/", "source": "test"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["request_id"]
    assert body["action_id"]
    assert body["title"] == "Example"
    assert body["markdown"] == "# Example\n\nVisible text"
    assert body["links"][0]["url"] == "https://example.com/docs"
    assert body["metadata"]["description"] == "Example"
    assert body["model_used"] == "none"


def test_org_control_browser_read_endpoint_rejects_private_targets(tmp_path):
    app = create_app(Settings(audit_dir=tmp_path / "audit", action_dir=tmp_path / "actions"))
    client = TestClient(app)

    response = client.post("/v1/browser/read", json={"url": "http://127.0.0.1:8000/ready"})

    assert response.status_code == 400


def test_org_control_browser_extract_endpoint_rejects_private_targets(tmp_path):
    app = create_app(Settings(audit_dir=tmp_path / "audit", action_dir=tmp_path / "actions"))
    client = TestClient(app)

    response = client.post("/v1/browser/extract", json={"url": "http://127.0.0.1:8000/ready"})

    assert response.status_code == 400


def test_browser_executor_write_returns_bounded_worker_json(monkeypatch):
    monkeypatch.setattr(
        "org_control.browser.urllib.request.urlopen",
        lambda request, timeout: FakeResponse(
            b'{"title":"Submitted","text":"Thanks","final_url":"https://example.com/done",'
            b'"status_code":200,"action":"click","selector":"#go","truncated":false}'
        ),
    )

    result = BrowserExecutor(Settings()).write_public_url(
        "https://example.com/form",
        {"action": "click", "selector": "#go", "text": None, "value": None, "include_screenshot": False},
    )

    assert result == {
        "title": "Submitted",
        "text": "Thanks",
        "final_url": "https://example.com/done",
        "status_code": 200,
        "action": "click",
        "selector": "#go",
        "truncated": False,
        "screenshot_base64": None,
        "screenshot_mime": None,
    }


def test_browser_executor_workflow_returns_bounded_worker_json(monkeypatch):
    monkeypatch.setattr(
        "org_control.browser.urllib.request.urlopen",
        lambda request, timeout: FakeResponse(
            b'{"title":"Done","text":"Thanks","final_url":"https://example.com/done",'
            b'"status_code":200,"steps":[{"index":1,"action":"type","selector":"#name",'
            b'"final_url":"https://example.com/form","title":"Form","status":"completed"},'
            b'{"index":2,"action":"submit","selector":"#submit","final_url":"https://example.com/done",'
            b'"title":"Done","status":"completed"}],"truncated":false}'
        ),
    )

    result = BrowserExecutor(Settings()).workflow_public_url(
        "https://example.com/form",
        {
            "steps": [
                {"action": "type", "selector": "#name", "text": "Nathy"},
                {"action": "submit", "selector": "#submit"},
            ],
            "include_screenshot": False,
        },
    )

    assert result == {
        "title": "Done",
        "text": "Thanks",
        "final_url": "https://example.com/done",
        "status_code": 200,
        "steps": [
            {
                "index": 1,
                "action": "type",
                "selector": "#name",
                "final_url": "https://example.com/form",
                "title": "Form",
                "status": "completed",
            },
            {
                "index": 2,
                "action": "submit",
                "selector": "#submit",
                "final_url": "https://example.com/done",
                "title": "Done",
                "status": "completed",
            },
        ],
        "truncated": False,
        "screenshot_base64": None,
        "screenshot_mime": None,
    }


def test_org_control_browser_action_endpoint_proposes_supervised_write(tmp_path):
    app = create_app(Settings(audit_dir=tmp_path / "audit", action_dir=tmp_path / "actions"))
    client = TestClient(app)

    response = client.post(
        "/v1/browser/action",
        json={"url": "https://example.com/form", "action": "click", "selector": "#go", "source": "test"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["action_id"]
    assert body["action_type"] == "browser_write"
    assert body["status"] == "proposed"
    assert body["decision"]["allowed"] is True
    assert body["decision"]["required_approval_level"] == "human"
    assert body["payload"]["action"] == "click"
    assert body["payload"]["selector"] == "#go"


def test_org_control_browser_action_endpoint_rejects_private_targets(tmp_path):
    app = create_app(Settings(audit_dir=tmp_path / "audit", action_dir=tmp_path / "actions"))
    client = TestClient(app)

    response = client.post(
        "/v1/browser/action",
        json={"url": "http://127.0.0.1:8000/ready", "action": "click", "selector": "#go"},
    )

    assert response.status_code == 400


def test_org_control_browser_workflow_endpoint_proposes_supervised_workflow(tmp_path):
    app = create_app(Settings(audit_dir=tmp_path / "audit", action_dir=tmp_path / "actions"))
    client = TestClient(app)

    response = client.post(
        "/v1/browser/workflow",
        json={
            "url": "https://example.com/form",
            "steps": [
                {"action": "type", "selector": "#name", "text": "Nathy", "note": "Fill name."},
                {"action": "submit", "selector": "#submit", "note": "Submit form."},
            ],
            "source": "test",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["action_id"]
    assert body["action_type"] == "browser_workflow"
    assert body["status"] == "proposed"
    assert body["decision"]["allowed"] is True
    assert body["decision"]["required_approval_level"] == "human"
    assert len(body["payload"]["steps"]) == 2
    assert body["payload"]["steps"][0]["text"] == "Nathy"


def test_org_control_browser_workflow_endpoint_rejects_private_targets(tmp_path):
    app = create_app(Settings(audit_dir=tmp_path / "audit", action_dir=tmp_path / "actions"))
    client = TestClient(app)

    response = client.post(
        "/v1/browser/workflow",
        json={"url": "http://127.0.0.1:8000/ready", "steps": [{"action": "click", "selector": "#go"}]},
    )

    assert response.status_code == 400
