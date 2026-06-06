from __future__ import annotations

import json

from fastapi.testclient import TestClient

from org_control.browser import BrowserExecutionError, BrowserExecutor
from org_control.config import Settings
from org_control.main import create_app


def _settings(tmp_path, **overrides):
    values = {
        "audit_dir": tmp_path / "audit",
        "action_dir": tmp_path / "actions",
        "daily_input_dir": tmp_path / "daily-inputs",
    }
    values.update(overrides)
    return Settings(**values)


def _read_all_runtime_text(tmp_path) -> str:
    chunks = []
    for path in (tmp_path / "actions").glob("*.json"):
        chunks.append(path.read_text(encoding="utf-8"))
    for path in (tmp_path / "audit").glob("audit-*.jsonl"):
        chunks.append(path.read_text(encoding="utf-8"))
    history = tmp_path / "memory" / "HISTORY.jsonl"
    if history.exists():
        chunks.append(history.read_text(encoding="utf-8"))
    return "\n".join(chunks)


def test_daily_assist_returns_summary_draft_and_actions(tmp_path):
    app = create_app(_settings(tmp_path))
    client = TestClient(app)

    response = client.post(
        "/v1/daily/assist",
        json={
            "task": "summarize this and draft a friendly reply",
            "content": "Alex asked if I can review the proposal by Friday. They want a short yes or no.",
            "tone": "friendly",
            "source": "test",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["request_id"]
    assert body["action_id"]
    assert body["summary"]
    assert body["draft_reply"]
    assert body["key_points"]
    assert body["next_actions"]
    assert {stage["worker"] for stage in body["stages"]} == {
        "context_worker",
        "reply_worker",
        "decision_worker",
        "manager_worker",
    }

    action = client.get(f"/v1/actions/{body['action_id']}").json()
    assert action["status"] == "executed"
    assert action["payload"]["has_content"] is True
    assert "content_path" not in action["payload"]
    assert action["result"]["summary"] == body["summary"]

    audit = client.get(f"/v1/audit/{body['request_id']}").json()["records"]
    assert "action_auto_approved" in [record["event_type"] for record in audit]
    assert "action_executed" in [record["event_type"] for record in audit]
    assert [record["event_type"] for record in audit].count("worker_return") >= 4


def test_daily_assist_extracts_public_url_context(tmp_path, monkeypatch):
    def fake_extract(self, url, include_screenshot=False):
        return {
            "title": "Example page",
            "final_url": url,
            "markdown": "The page says the appointment starts at 3 PM.",
            "text": "The page says the appointment starts at 3 PM.",
            "links": [],
            "metadata": {},
            "model_used": "none",
            "status_code": 200,
            "truncated": False,
            "screenshot_base64": None,
            "screenshot_mime": None,
        }

    monkeypatch.setattr(BrowserExecutor, "extract_public_url", fake_extract)
    app = create_app(_settings(tmp_path))
    client = TestClient(app)

    response = client.post(
        "/v1/daily/assist",
        json={"task": "summarize the page", "urls": ["https://example.test/page"], "source": "test"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["sources"] == ["https://example.test/page"]


def test_daily_assist_blocks_unsafe_url(tmp_path):
    app = create_app(_settings(tmp_path))
    client = TestClient(app)

    response = client.post(
        "/v1/daily/assist",
        json={"task": "summarize the page", "urls": ["http://127.0.0.1:8000/health"]},
    )

    assert response.status_code == 400
    assert "private" in response.json()["detail"] or "localhost" in response.json()["detail"]


def test_daily_assist_rejects_empty_task(tmp_path):
    app = create_app(_settings(tmp_path))
    client = TestClient(app)

    response = client.post("/v1/daily/assist", json={"task": "", "content": ""})

    assert response.status_code == 422


def test_daily_assist_rejects_oversized_content(tmp_path):
    app = create_app(_settings(tmp_path))
    client = TestClient(app)

    response = client.post("/v1/daily/assist", json={"task": "summarize", "content": "a" * 20_001})

    assert response.status_code == 422


def test_daily_assist_rejects_secret_shaped_content(tmp_path):
    app = create_app(_settings(tmp_path))
    client = TestClient(app)

    response = client.post(
        "/v1/daily/assist",
        json={"task": "summarize", "content": "Here is token=super-secret-value that should not be processed."},
    )

    assert response.status_code == 400
    assert "secret" in response.json()["detail"]


def test_daily_assist_does_not_persist_raw_pasted_content(tmp_path):
    app = create_app(_settings(tmp_path))
    client = TestClient(app)
    raw_content = "PRIVATE RAW PHRASE DO NOT STORE EXACTLY. The reply should say yes."

    response = client.post(
        "/v1/daily/assist",
        json={"task": "draft a reply", "content": raw_content, "tone": "concise"},
    )

    assert response.status_code == 200
    runtime_text = _read_all_runtime_text(tmp_path)
    assert raw_content not in runtime_text
    assert not list((tmp_path / "daily-inputs").glob("*.txt"))


def test_daily_assist_deletes_transient_content_after_failure(tmp_path, monkeypatch):
    def fail_extract(self, url, include_screenshot=False):
        raise BrowserExecutionError("browser worker failed")

    monkeypatch.setattr(BrowserExecutor, "extract_public_url", fail_extract)
    app = create_app(_settings(tmp_path))
    client = TestClient(app)

    response = client.post(
        "/v1/daily/assist",
        json={"task": "summarize", "content": "Private context to remove.", "urls": ["https://example.test/fail"]},
    )

    assert response.status_code == 502
    assert not list((tmp_path / "daily-inputs").glob("*.txt"))


def test_daily_assist_dry_run_does_not_mutate_state(tmp_path):
    app = create_app(_settings(tmp_path))
    client = TestClient(app)

    action = client.post(
        "/v1/actions/propose",
        json={
            "action_type": "daily_assist",
            "target": "draft a reply",
            "description": "Draft only.",
            "risk": "low",
            "payload": {"content_chars": 0, "has_content": False, "urls": [], "tone": "clear"},
        },
    ).json()

    assert action["status"] == "approved"
    dry_run = client.post(f"/v1/actions/{action['action_id']}/execute", json={"actor": "org_control", "dry_run": True})

    assert dry_run.status_code == 200
    assert dry_run.json()["output"]["dry_run"] is True
    fetched = client.get(f"/v1/actions/{action['action_id']}").json()
    assert fetched["status"] == "approved"
    assert fetched["result"] is None


def test_message_send_still_has_no_executor(tmp_path):
    app = create_app(_settings(tmp_path))
    client = TestClient(app)

    action = client.post(
        "/v1/actions/propose",
        json={
            "action_type": "message_send",
            "target": "someone@example.test",
            "description": "Send a real message.",
            "risk": "medium",
        },
    ).json()
    assert action["status"] == "proposed"

    executed = client.post(f"/v1/actions/{action['action_id']}/execute", json={"actor": "org_control"})

    assert executed.status_code == 200
    assert executed.json()["output"] is None
    assert executed.json()["action"]["status"] == "proposed"


def test_daily_assist_action_records_redact_secret_like_result(tmp_path):
    app = create_app(_settings(tmp_path, model_mode="stub"))
    client = TestClient(app)

    action = client.post(
        "/v1/actions/propose",
        json={
            "action_type": "daily_assist",
            "target": "draft a reply",
            "description": "Draft only.",
            "risk": "low",
            "payload": {
                "content_chars": 0,
                "has_content": False,
                "urls": [],
                "tone": "clear",
                "client_secret": "should-redact",
            },
        },
    ).json()

    action_file = next((tmp_path / "actions").glob("*.json"))
    data = json.loads(action_file.read_text(encoding="utf-8"))
    assert data["payload"]["client_secret"] == "[redacted]"
    assert action["payload"]["client_secret"] == "[redacted]"
