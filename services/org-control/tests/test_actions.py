from __future__ import annotations

from fastapi.testclient import TestClient

from org_control.browser import BrowserExecutor
from org_control.config import Settings
from org_control.main import create_app
from org_control.search import SearchExecutor


def _settings(tmp_path, **overrides):
    values = {
        "audit_dir": tmp_path / "audit",
        "action_dir": tmp_path / "actions",
    }
    values.update(overrides)
    return Settings(**values)


def test_shared_gateway_and_human_token_cannot_approve(tmp_path):
    settings = _settings(tmp_path, org_control_gateway_token="same", human_approval_token="same")
    headers = {"X-Agent-Org-Token": "same", "X-Agent-Org-Human-Token": "same"}
    with TestClient(create_app(settings)) as client:
        response = client.post("/v1/actions/example/approve", headers=headers, json={})
        assert response.status_code == 403


def test_rejection_authority_and_audit_identity(tmp_path):
    settings = _settings(tmp_path, org_control_gateway_token="gateway-test", human_approval_token="human-test")
    human = {"X-Agent-Org-Human-Token": "human-test"}
    with TestClient(create_app(settings), headers={"X-Agent-Org-Token": "gateway-test"}) as client:
        for approved in (False, True):
            proposal = client.post("/v1/actions/propose", json={
                "proposer": "human", "action_type": "browser_read",
                "target": "agent-org://local-test-page", "description": "Review test",
            }).json()
            url = "/v1/actions/" + proposal["action_id"]
            if approved:
                assert client.post(url + "/approve", headers=human, json={}).json()["status"] == "approved"
                for headers in ({}, {"X-Agent-Org-Human-Token": "wrong"}):
                    denied = client.post(url + "/reject", headers=headers, json={"actor": "human"})
                    assert denied.status_code == 401
                    assert client.get(url).json()["status"] == "approved"
                client.post(url + "/execute", json={"actor": "human", "dry_run": True})
            result = client.post(url + "/reject", headers=human if approved else {}, json={"actor": "human"})
            assert result.json()["status"] == "rejected"
            events = client.get("/v1/audit/" + proposal["request_id"]).json()["records"]
            actors = {event["event_type"]: event["from_agent"] for event in events}
            assert actors["action_proposed"] == "gateway"
            assert actors["action_rejected"] == ("human" if approved else "gateway")
            if approved:
                assert actors["action_dry_run"] == "gateway"


def test_local_browser_read_action_requires_approval_then_can_execute_and_audit(tmp_path):
    app = create_app(_settings(tmp_path, human_approval_token="human-token"))
    client = TestClient(app)

    proposal = client.post(
        "/v1/actions/propose",
        json={
            "request_id": "req-phase0e",
            "proposer": "org_control",
            "department": "phase0e",
            "action_type": "browser_read",
            "target": "agent-org://local-test-page",
            "description": "Read the harmless local test page.",
            "risk": "low",
        },
    )

    assert proposal.status_code == 200
    action = proposal.json()
    assert action["status"] == "proposed"
    assert action["decision"]["allowed"] is True

    blocked = client.post(f"/v1/actions/{action['action_id']}/execute", json={"actor": "org_control"})
    assert blocked.status_code == 200
    assert blocked.json()["output"] is None
    assert blocked.json()["action"]["status"] == "proposed"
    assert blocked.json()["action"]["decision"]["required_approval_level"] == "human"

    approved = client.post(
        f"/v1/actions/{action['action_id']}/approve",
        headers={"X-Agent-Org-Human-Token": "human-token"},
        json={"actor": "human", "reason": "ok"},
    )
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"

    executed = client.post(f"/v1/actions/{action['action_id']}/execute", json={"actor": "org_control"})

    assert executed.status_code == 200
    body = executed.json()
    assert body["action"]["status"] == "executed"
    assert body["output"]["title"] == "Agent Org Local Test Page"

    audit = client.get("/v1/audit/req-phase0e").json()["records"]
    event_types = [record["event_type"] for record in audit]
    assert "action_proposed" in event_types
    assert "action_executed" in event_types


def test_message_send_can_be_proposed_but_not_executed_without_approval(tmp_path):
    app = create_app(_settings(tmp_path))
    client = TestClient(app)

    proposal = client.post(
        "/v1/actions/propose",
        json={
            "request_id": "req-message",
            "proposer": "planning_worker",
            "department": "ops",
            "action_type": "message_send",
            "target": "telegram:user",
            "description": "Send a reply to a real person.",
            "risk": "medium",
        },
    )

    assert proposal.status_code == 200
    action = proposal.json()
    assert action["status"] == "proposed"
    assert action["decision"]["required_approval_level"] == "human"

    executed = client.post(f"/v1/actions/{action['action_id']}/execute", json={"actor": "org_control"})

    assert executed.status_code == 200
    body = executed.json()
    assert body["output"] is None
    assert body["action"]["status"] == "proposed"
    assert body["action"]["decision"]["allowed"] is False
    assert body["action"]["decision"]["required_approval_level"] == "human"


def test_public_browser_read_auto_approves_and_executes_in_browser_worker(tmp_path, monkeypatch):
    def fake_read(self, url, include_screenshot=False):
        assert url == "https://example.com/"
        assert include_screenshot is False
        return {
            "title": "Example Domain",
            "text": "Example Domain",
            "final_url": url,
            "status_code": 200,
            "truncated": False,
        }

    monkeypatch.setattr(BrowserExecutor, "read_public_url", fake_read)
    app = create_app(_settings(tmp_path))
    client = TestClient(app)

    proposal = client.post(
        "/v1/actions/propose",
        json={
            "request_id": "req-public-read",
            "action_type": "browser_read",
            "target": "https://example.com/",
            "description": "Read a public web page.",
            "risk": "low",
        },
    )

    assert proposal.status_code == 200
    action = proposal.json()
    assert action["status"] == "approved"
    assert action["decision"]["required_approval_level"] is None

    executed = client.post(f"/v1/actions/{action['action_id']}/execute", json={"actor": "org_control"})

    assert executed.status_code == 200
    body = executed.json()
    assert body["action"]["status"] == "executed"
    assert body["output"]["title"] == "Example Domain"
    assert body["output"]["final_url"] == "https://example.com/"

    audit = client.get("/v1/audit/req-public-read").json()["records"]
    event_types = [record["event_type"] for record in audit]
    assert "action_auto_approved" in event_types
    assert "action_executed" in event_types


def test_public_browser_read_failure_is_recorded_as_failed_action(tmp_path, monkeypatch):
    def fake_read(self, url, include_screenshot=False):
        from org_control.browser import BrowserExecutionError

        raise BrowserExecutionError("worker failed")

    monkeypatch.setattr(BrowserExecutor, "read_public_url", fake_read)
    app = create_app(_settings(tmp_path))
    client = TestClient(app)

    action = client.post(
        "/v1/actions/propose",
        json={
            "request_id": "req-public-read-failure",
            "action_type": "browser_read",
            "target": "https://example.com/",
            "description": "Read a public web page.",
            "risk": "low",
        },
    ).json()

    executed = client.post(f"/v1/actions/{action['action_id']}/execute", json={"actor": "org_control"})

    assert executed.status_code == 200
    body = executed.json()
    assert body["action"]["status"] == "failed"
    assert body["output"]["error"] == "worker failed"

    audit = client.get("/v1/audit/req-public-read-failure").json()["records"]
    assert "action_failed" in [record["event_type"] for record in audit]


def test_web_search_auto_approves_and_executes(tmp_path, monkeypatch):
    def fake_search(self, query, limit=5):
        assert query == "agent org public web search"
        assert limit == 3
        return {
            "query": query,
            "results": [
                {
                    "title": "Agent Org",
                    "url": "https://example.com/agent-org",
                    "content": "Search result snippet",
                    "engine": "duckduckgo",
                    "score": 1.0,
                }
            ],
            "truncated": False,
            "filtered_count": 0,
        }

    monkeypatch.setattr(SearchExecutor, "search_web", fake_search)
    app = create_app(_settings(tmp_path))
    client = TestClient(app)

    proposal = client.post(
        "/v1/actions/propose",
        json={
            "request_id": "req-web-search",
            "action_type": "web_search",
            "target": "agent org public web search",
            "description": "Search public web.",
            "risk": "low",
            "payload": {"limit": 3},
        },
    )

    assert proposal.status_code == 200
    action = proposal.json()
    assert action["status"] == "approved"
    assert action["risk"] == "low"

    executed = client.post(f"/v1/actions/{action['action_id']}/execute", json={"actor": "org_control"})

    assert executed.status_code == 200
    body = executed.json()
    assert body["action"]["status"] == "executed"
    assert body["output"]["query"] == "agent org public web search"
    assert body["output"]["results"][0]["url"] == "https://example.com/agent-org"

    audit = client.get("/v1/audit/req-web-search").json()["records"]
    event_types = [record["event_type"] for record in audit]
    assert "action_auto_approved" in event_types
    assert "action_executed" in event_types


def test_web_search_failure_is_recorded_as_failed_action(tmp_path, monkeypatch):
    def fake_search(self, query, limit=5):
        from org_control.search import SearchExecutionError

        raise SearchExecutionError("search unavailable")

    monkeypatch.setattr(SearchExecutor, "search_web", fake_search)
    app = create_app(_settings(tmp_path))
    client = TestClient(app)

    action = client.post(
        "/v1/actions/propose",
        json={
            "request_id": "req-web-search-failure",
            "action_type": "web_search",
            "target": "agent org",
            "description": "Search public web.",
            "risk": "low",
        },
    ).json()

    executed = client.post(f"/v1/actions/{action['action_id']}/execute", json={"actor": "org_control"})

    assert executed.status_code == 200
    body = executed.json()
    assert body["action"]["status"] == "failed"
    assert body["output"]["error"] == "search unavailable"

    audit = client.get("/v1/audit/req-web-search-failure").json()["records"]
    assert "action_failed" in [record["event_type"] for record in audit]


def test_web_scrape_auto_approves_and_executes_with_stub_cleanup(tmp_path, monkeypatch):
    def fake_extract(self, url, include_screenshot=False):
        assert url == "https://example.com/article"
        return {
            "title": "Example Article",
            "final_url": "https://example.com/article",
            "text": "Visible article text",
            "markdown": "# Example Article\n\nVisible article text",
            "links": [{"text": "Source", "url": "https://example.com/source"}],
            "metadata": {"description": "Article description"},
            "status_code": 200,
            "truncated": False,
            "model_used": "raw-worker",
            "screenshot_base64": None,
            "screenshot_mime": None,
        }

    monkeypatch.setattr(BrowserExecutor, "extract_public_url", fake_extract)
    app = create_app(_settings(tmp_path))
    client = TestClient(app)

    proposal = client.post(
        "/v1/actions/propose",
        json={
            "request_id": "req-web-scrape",
            "action_type": "web_scrape",
            "target": "https://example.com/article",
            "description": "Extract a public web page.",
            "risk": "low",
        },
    )

    assert proposal.status_code == 200
    action = proposal.json()
    assert action["status"] == "approved"
    assert action["risk"] == "low"

    executed = client.post(f"/v1/actions/{action['action_id']}/execute", json={"actor": "org_control"})

    assert executed.status_code == 200
    body = executed.json()
    assert body["action"]["status"] == "executed"
    assert body["output"]["markdown"] == "# Example Article\n\nVisible article text"
    assert body["output"]["model_used"] == "none"
    assert body["output"]["links"][0]["url"] == "https://example.com/source"

    audit = client.get("/v1/audit/req-web-scrape").json()["records"]
    event_types = [record["event_type"] for record in audit]
    assert "action_auto_approved" in event_types
    assert "action_executed" in event_types


def test_web_scrape_failure_is_recorded_as_failed_action(tmp_path, monkeypatch):
    def fake_extract(self, url, include_screenshot=False):
        from org_control.browser import BrowserExecutionError

        raise BrowserExecutionError("extract unavailable")

    monkeypatch.setattr(BrowserExecutor, "extract_public_url", fake_extract)
    app = create_app(_settings(tmp_path))
    client = TestClient(app)

    action = client.post(
        "/v1/actions/propose",
        json={
            "request_id": "req-web-scrape-failure",
            "action_type": "web_scrape",
            "target": "https://example.com/article",
            "description": "Extract public web.",
            "risk": "low",
        },
    ).json()

    executed = client.post(f"/v1/actions/{action['action_id']}/execute", json={"actor": "org_control"})

    assert executed.status_code == 200
    body = executed.json()
    assert body["action"]["status"] == "failed"
    assert body["output"]["error"] == "extract unavailable"

    audit = client.get("/v1/audit/req-web-scrape-failure").json()["records"]
    assert "action_failed" in [record["event_type"] for record in audit]


def test_web_scrape_dry_run_does_not_mutate_state(tmp_path):
    app = create_app(_settings(tmp_path))
    client = TestClient(app)

    action = client.post(
        "/v1/actions/propose",
        json={
            "action_type": "web_scrape",
            "target": "https://example.com/article",
            "description": "Extract public web.",
            "risk": "low",
        },
    ).json()

    dry_run = client.post(f"/v1/actions/{action['action_id']}/execute", json={"actor": "org_control", "dry_run": True})

    assert dry_run.status_code == 200
    assert dry_run.json()["action"]["status"] == "approved"
    assert dry_run.json()["output"]["dry_run"] is True
    assert dry_run.json()["output"]["mode"] == "extract"

    fetched = client.get(f"/v1/actions/{action['action_id']}").json()
    assert fetched["status"] == "approved"
    assert fetched["result"] is None


def test_web_scrape_blocks_unsafe_targets_before_execution(tmp_path):
    app = create_app(_settings(tmp_path))
    client = TestClient(app)

    for target in (
        "file:///etc/passwd",
        "http://localhost:8000/ready",
        "http://127.0.0.1:8000/ready",
        "http://user:password@example.com/",
    ):
        proposal = client.post(
            "/v1/actions/propose",
            json={
                "action_type": "web_scrape",
                "target": target,
                "description": "Extract a blocked target.",
                "risk": "low",
            },
        )

        assert proposal.status_code == 200
        assert proposal.json()["status"] == "blocked"


def test_web_search_invalid_query_is_blocked(tmp_path):
    app = create_app(_settings(tmp_path))
    client = TestClient(app)
    fake_token_query = "1234567890" + ":" + ("A" * 35)

    response = client.post(
        "/v1/actions/propose",
        json={
            "action_type": "web_search",
            "target": fake_token_query,
            "description": "Search leaked token.",
            "risk": "low",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "blocked"
    assert "secret" in body["decision"]["reason"]


def test_web_search_dry_run_does_not_mutate_state(tmp_path):
    app = create_app(_settings(tmp_path))
    client = TestClient(app)

    action = client.post(
        "/v1/actions/propose",
        json={
            "action_type": "web_search",
            "target": "agent org",
            "description": "Search public web.",
            "risk": "low",
        },
    ).json()

    dry_run = client.post(f"/v1/actions/{action['action_id']}/execute", json={"actor": "org_control", "dry_run": True})

    assert dry_run.status_code == 200
    assert dry_run.json()["action"]["status"] == "approved"
    assert dry_run.json()["output"]["dry_run"] is True
    assert dry_run.json()["output"]["executor"] == "searxng"

    fetched = client.get(f"/v1/actions/{action['action_id']}").json()
    assert fetched["status"] == "approved"
    assert fetched["result"] is None


def test_public_browser_read_blocks_unsafe_targets_before_execution(tmp_path):
    app = create_app(_settings(tmp_path))
    client = TestClient(app)

    for target in (
        "file:///etc/passwd",
        "http://localhost:8000/ready",
        "http://127.0.0.1:8000/ready",
        "http://user:password@example.com/",
    ):
        proposal = client.post(
            "/v1/actions/propose",
            json={
                "action_type": "browser_read",
                "target": target,
                "description": "Read a blocked target.",
                "risk": "low",
            },
        )

        assert proposal.status_code == 200
        assert proposal.json()["status"] == "blocked"


def test_browser_write_requires_human_approval_then_executes_one_action(tmp_path, monkeypatch):
    captured = {}

    def fake_write(self, url, payload):
        captured["url"] = url
        captured["payload"] = payload
        return {
            "title": "Form submitted",
            "final_url": url,
            "text": "Thanks",
            "status_code": 200,
            "action": payload["action"],
            "selector": payload["selector"],
            "truncated": False,
            "screenshot_base64": None,
            "screenshot_mime": None,
        }

    monkeypatch.setattr(BrowserExecutor, "write_public_url", fake_write)
    app = create_app(_settings(tmp_path, human_approval_token="human-token"))
    client = TestClient(app)

    proposal = client.post(
        "/v1/actions/propose",
        json={
            "request_id": "req-browser-write",
            "proposer": "org_control",
            "department": "browser",
            "action_type": "browser_write",
            "target": "https://example.com/form",
            "description": "Click the submit button.",
            "risk": "medium",
            "payload": {"action": "click", "selector": "#submit"},
        },
    )

    assert proposal.status_code == 200
    action = proposal.json()
    assert action["status"] == "proposed"
    assert action["decision"]["allowed"] is True
    assert action["decision"]["required_approval_level"] == "human"

    blocked = client.post(f"/v1/actions/{action['action_id']}/execute", json={"actor": "org_control"})
    assert blocked.status_code == 200
    assert blocked.json()["output"] is None
    assert blocked.json()["action"]["status"] == "proposed"

    approved = client.post(
        f"/v1/actions/{action['action_id']}/approve",
        headers={"X-Agent-Org-Human-Token": "human-token"},
        json={"actor": "human", "reason": "ok"},
    )
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"

    executed = client.post(f"/v1/actions/{action['action_id']}/execute", json={"actor": "org_control"})

    assert executed.status_code == 200
    body = executed.json()
    assert body["action"]["status"] == "executed"
    assert body["output"]["title"] == "Form submitted"
    assert body["output"]["action"] == "click"
    assert body["output"]["selector"] == "#submit"
    assert captured["url"] == "https://example.com/form"
    assert captured["payload"]["action"] == "click"

    audit = client.get("/v1/audit/req-browser-write").json()["records"]
    event_types = [record["event_type"] for record in audit]
    assert "action_proposed" in event_types
    assert "action_executed" in event_types


def test_browser_write_failure_is_recorded_as_failed_action(tmp_path, monkeypatch):
    def fake_write(self, url, payload):
        from org_control.browser import BrowserExecutionError

        raise BrowserExecutionError("worker rejected action")

    monkeypatch.setattr(BrowserExecutor, "write_public_url", fake_write)
    app = create_app(_settings(tmp_path, human_approval_token="human-token"))
    client = TestClient(app)

    action = client.post(
        "/v1/actions/propose",
        json={
            "request_id": "req-browser-write-failure",
            "action_type": "browser_write",
            "target": "https://example.com/form",
            "description": "Type into a field.",
            "risk": "medium",
            "payload": {"action": "type", "selector": "#name", "text": "hello"},
        },
    ).json()

    client.post(
        f"/v1/actions/{action['action_id']}/approve",
        headers={"X-Agent-Org-Human-Token": "human-token"},
        json={"actor": "human", "reason": "ok"},
    )

    executed = client.post(f"/v1/actions/{action['action_id']}/execute", json={"actor": "org_control"})

    assert executed.status_code == 200
    body = executed.json()
    assert body["action"]["status"] == "failed"
    assert body["output"]["error"] == "worker rejected action"

    audit = client.get("/v1/audit/req-browser-write-failure").json()["records"]
    assert "action_failed" in [record["event_type"] for record in audit]


def test_browser_workflow_requires_human_approval_then_executes_steps(tmp_path, monkeypatch):
    captured = {}

    def fake_workflow(self, url, payload):
        captured["url"] = url
        captured["payload"] = payload
        return {
            "title": "Workflow done",
            "final_url": "https://example.com/done",
            "text": "Thanks",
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
                    "title": "Workflow done",
                    "status": "completed",
                },
            ],
            "truncated": False,
            "screenshot_base64": None,
            "screenshot_mime": None,
        }

    monkeypatch.setattr(BrowserExecutor, "workflow_public_url", fake_workflow)
    app = create_app(_settings(tmp_path, human_approval_token="human-token"))
    client = TestClient(app)

    proposal = client.post(
        "/v1/actions/propose",
        json={
            "request_id": "req-browser-workflow",
            "proposer": "org_control",
            "department": "browser",
            "action_type": "browser_workflow",
            "target": "https://example.com/form",
            "description": "Fill and submit a form.",
            "risk": "medium",
            "payload": {
                "steps": [
                    {"action": "type", "selector": "#name", "text": "Nathy"},
                    {"action": "submit", "selector": "#submit"},
                ]
            },
        },
    )

    assert proposal.status_code == 200
    action = proposal.json()
    assert action["status"] == "proposed"
    assert action["decision"]["allowed"] is True
    assert action["decision"]["required_approval_level"] == "human"

    blocked = client.post(f"/v1/actions/{action['action_id']}/execute", json={"actor": "org_control"})
    assert blocked.status_code == 200
    assert blocked.json()["output"] is None
    assert blocked.json()["action"]["status"] == "proposed"

    approved = client.post(
        f"/v1/actions/{action['action_id']}/approve",
        headers={"X-Agent-Org-Human-Token": "human-token"},
        json={"actor": "human", "reason": "ok"},
    )
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"

    dry_run = client.post(f"/v1/actions/{action['action_id']}/execute", json={"actor": "org_control", "dry_run": True})
    assert dry_run.status_code == 200
    assert dry_run.json()["output"]["dry_run"] is True
    assert dry_run.json()["output"]["step_count"] == 2
    assert client.get(f"/v1/actions/{action['action_id']}").json()["status"] == "approved"

    executed = client.post(f"/v1/actions/{action['action_id']}/execute", json={"actor": "org_control"})

    assert executed.status_code == 200
    body = executed.json()
    assert body["action"]["status"] == "executed"
    assert body["output"]["title"] == "Workflow done"
    assert len(body["output"]["steps"]) == 2
    assert captured["url"] == "https://example.com/form"
    assert captured["payload"]["steps"][0]["action"] == "type"

    audit = client.get("/v1/audit/req-browser-workflow").json()["records"]
    event_types = [record["event_type"] for record in audit]
    assert "action_proposed" in event_types
    assert "action_executed" in event_types


def test_browser_workflow_failure_is_recorded_as_failed_action(tmp_path, monkeypatch):
    def fake_workflow(self, url, payload):
        from org_control.browser import BrowserExecutionError

        raise BrowserExecutionError("worker rejected workflow")

    monkeypatch.setattr(BrowserExecutor, "workflow_public_url", fake_workflow)
    app = create_app(_settings(tmp_path, human_approval_token="human-token"))
    client = TestClient(app)

    action = client.post(
        "/v1/actions/propose",
        json={
            "request_id": "req-browser-workflow-failure",
            "action_type": "browser_workflow",
            "target": "https://example.com/form",
            "description": "Fill and submit a form.",
            "risk": "medium",
            "payload": {"steps": [{"action": "type", "selector": "#name", "text": "hello"}]},
        },
    ).json()

    client.post(
        f"/v1/actions/{action['action_id']}/approve",
        headers={"X-Agent-Org-Human-Token": "human-token"},
        json={"actor": "human", "reason": "ok"},
    )

    executed = client.post(f"/v1/actions/{action['action_id']}/execute", json={"actor": "org_control"})

    assert executed.status_code == 200
    body = executed.json()
    assert body["action"]["status"] == "failed"
    assert body["output"]["error"] == "worker rejected workflow"

    audit = client.get("/v1/audit/req-browser-workflow-failure").json()["records"]
    assert "action_failed" in [record["event_type"] for record in audit]


def test_browser_write_blocks_unsafe_targets_and_invalid_payloads(tmp_path):
    app = create_app(_settings(tmp_path))
    client = TestClient(app)

    for target in (
        "file:///etc/passwd",
        "http://localhost:8000/ready",
        "http://127.0.0.1:8000/ready",
        "http://user:password@example.com/",
    ):
        proposal = client.post(
            "/v1/actions/propose",
            json={
                "action_type": "browser_write",
                "target": target,
                "description": "Attempt a write on a blocked target.",
                "risk": "medium",
                "payload": {"action": "click", "selector": "#go"},
            },
        )
        assert proposal.status_code == 200
        assert proposal.json()["status"] == "blocked"

    for payload in (
        {"action": "navigate", "selector": "#go"},
        {"action": "click"},
        {"action": "type", "selector": "#name"},
        {"action": "select", "selector": "#opt"},
    ):
        proposal = client.post(
            "/v1/actions/propose",
            json={
                "action_type": "browser_write",
                "target": "https://example.com/form",
                "description": "Attempt a write with an invalid payload.",
                "risk": "medium",
                "payload": payload,
            },
        )
        assert proposal.status_code == 200
        assert proposal.json()["status"] == "blocked"


def test_browser_write_blocks_secret_shaped_text(tmp_path):
    app = create_app(_settings(tmp_path))
    client = TestClient(app)
    fake_token_text = "1234567890" + ":" + ("A" * 35)

    proposal = client.post(
        "/v1/actions/propose",
        json={
            "action_type": "browser_write",
            "target": "https://example.com/form",
            "description": "Attempt to type secret-shaped text.",
            "risk": "medium",
            "payload": {
                "action": "type",
                "selector": "#token",
                "text": fake_token_text,
            },
        },
    )

    assert proposal.status_code == 200
    assert proposal.json()["status"] == "blocked"
    assert "secret-shaped" in proposal.json()["decision"]["reason"]


def test_browser_workflow_blocks_unsafe_targets_invalid_steps_and_secret_text(tmp_path):
    app = create_app(_settings(tmp_path))
    client = TestClient(app)
    fake_token_text = "1234567890" + ":" + ("A" * 35)

    unsafe = client.post(
        "/v1/actions/propose",
        json={
            "action_type": "browser_workflow",
            "target": "http://127.0.0.1:8000/ready",
            "description": "Attempt a workflow on a blocked target.",
            "risk": "medium",
            "payload": {"steps": [{"action": "click", "selector": "#go"}]},
        },
    )
    assert unsafe.status_code == 200
    assert unsafe.json()["status"] == "blocked"

    invalid = client.post(
        "/v1/actions/propose",
        json={
            "action_type": "browser_workflow",
            "target": "https://example.com/form",
            "description": "Attempt a workflow with invalid steps.",
            "risk": "medium",
            "payload": {"steps": [{"action": "click", "selector": "#go"} for _ in range(9)]},
        },
    )
    assert invalid.status_code == 200
    assert invalid.json()["status"] == "blocked"

    secret_text = client.post(
        "/v1/actions/propose",
        json={
            "action_type": "browser_workflow",
            "target": "https://example.com/form",
            "description": "Attempt to type secret-shaped text.",
            "risk": "medium",
            "payload": {
                "steps": [
                    {"action": "type", "selector": "#token", "text": fake_token_text}
                ]
            },
        },
    )
    assert secret_text.status_code == 200
    assert secret_text.json()["status"] == "blocked"
    assert "secret-shaped" in secret_text.json()["decision"]["reason"]


def test_unknown_action_type_is_blocked(tmp_path):
    app = create_app(_settings(tmp_path))
    client = TestClient(app)

    response = client.post(
        "/v1/actions/propose",
        json={
            "action_type": "wire_money",
            "target": "bank",
            "description": "Move funds.",
            "risk": "high",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "blocked"
    assert body["decision"]["allowed"] is False
    assert body["decision"]["required_approval_level"] == "org_control"


def test_only_human_can_approve_action(tmp_path):
    app = create_app(_settings(tmp_path, human_approval_token="human-token"))
    client = TestClient(app)

    action = client.post(
        "/v1/actions/propose",
        json={
            "action_type": "message_send",
            "target": "telegram:user",
            "description": "Send a reply.",
            "risk": "medium",
        },
    ).json()

    non_human = client.post(
        f"/v1/actions/{action['action_id']}/approve",
        headers={"X-Agent-Org-Human-Token": "human-token"},
        json={"actor": "worker_agent"},
    )
    assert non_human.status_code == 200
    assert non_human.json()["status"] == "proposed"
    assert non_human.json()["decision"]["allowed"] is False

    human = client.post(
        f"/v1/actions/{action['action_id']}/approve",
        headers={"X-Agent-Org-Human-Token": "human-token"},
        json={"actor": "human", "reason": "ok"},
    )
    assert human.status_code == 200
    assert human.json()["status"] == "approved"
    assert human.json()["decision"]["allowed"] is True


def test_action_approval_requires_human_token(tmp_path):
    app = create_app(_settings(tmp_path, human_approval_token="human-token"))
    client = TestClient(app)

    action = client.post(
        "/v1/actions/propose",
        json={
            "action_type": "message_send",
            "target": "telegram:user",
            "description": "Send a reply.",
            "risk": "medium",
        },
    ).json()

    missing = client.post(f"/v1/actions/{action['action_id']}/approve", json={"actor": "human"})
    assert missing.status_code == 401

    wrong = client.post(
        f"/v1/actions/{action['action_id']}/approve",
        headers={"X-Agent-Org-Human-Token": "wrong"},
        json={"actor": "human"},
    )
    assert wrong.status_code == 401


def test_action_endpoints_respect_gateway_token(tmp_path):
    app = create_app(_settings(tmp_path, org_control_gateway_token="test-token"))
    client = TestClient(app)

    payload = {
        "action_type": "browser_read",
        "target": "agent-org://local-test-page",
        "description": "Read test page.",
        "risk": "low",
    }

    rejected = client.post("/v1/actions/propose", json=payload)
    assert rejected.status_code == 401

    accepted = client.post("/v1/actions/propose", headers={"X-Agent-Org-Token": "test-token"}, json=payload)
    assert accepted.status_code == 200


def test_action_list_filters_by_request_id(tmp_path):
    app = create_app(_settings(tmp_path))
    client = TestClient(app)

    for request_id in ("req-a", "req-b"):
        client.post(
            "/v1/actions/propose",
            json={
                "request_id": request_id,
                "action_type": "browser_read",
                "target": "agent-org://local-test-page",
                "description": "Read test page.",
                "risk": "low",
            },
        )

    response = client.get("/v1/actions?request_id=req-a")

    assert response.status_code == 200
    actions = response.json()["actions"]
    assert len(actions) == 1
    assert actions[0]["request_id"] == "req-a"


def test_malformed_action_id_does_not_touch_filesystem(tmp_path):
    app = create_app(_settings(tmp_path))
    client = TestClient(app)

    response = client.get("/v1/actions/..%5C..%5Csecret")

    assert response.status_code == 404


def test_dry_run_does_not_mark_action_executed(tmp_path):
    app = create_app(_settings(tmp_path, human_approval_token="human-token"))
    client = TestClient(app)

    action = client.post(
        "/v1/actions/propose",
        json={
            "action_type": "browser_read",
            "target": "agent-org://local-test-page",
            "description": "Read test page.",
            "risk": "low",
        },
    ).json()

    approved = client.post(
        f"/v1/actions/{action['action_id']}/approve",
        headers={"X-Agent-Org-Human-Token": "human-token"},
        json={"actor": "human", "reason": "ok"},
    )
    assert approved.status_code == 200

    dry_run = client.post(f"/v1/actions/{action['action_id']}/execute", json={"actor": "org_control", "dry_run": True})
    assert dry_run.status_code == 200
    assert dry_run.json()["action"]["status"] == "approved"
    assert dry_run.json()["output"]["dry_run"] is True

    fetched = client.get(f"/v1/actions/{action['action_id']}").json()
    assert fetched["status"] == "approved"
    assert fetched["result"] is None


def test_dry_run_denied_action_does_not_mutate_decision(tmp_path):
    app = create_app(_settings(tmp_path))
    client = TestClient(app)

    action = client.post(
        "/v1/actions/propose",
        json={
            "action_type": "message_send",
            "target": "telegram:user",
            "description": "Send a reply.",
            "risk": "medium",
        },
    ).json()

    dry_run = client.post(f"/v1/actions/{action['action_id']}/execute", json={"actor": "org_control", "dry_run": True})
    assert dry_run.status_code == 200
    assert dry_run.json()["output"]["allowed"] is False

    fetched = client.get(f"/v1/actions/{action['action_id']}").json()
    assert fetched["status"] == "proposed"
    assert fetched["decision"]["allowed"] is True


def test_executed_action_cannot_execute_twice(tmp_path):
    app = create_app(_settings(tmp_path, human_approval_token="human-token"))
    client = TestClient(app)

    action = client.post(
        "/v1/actions/propose",
        json={
            "action_type": "browser_read",
            "target": "agent-org://local-test-page",
            "description": "Read test page.",
            "risk": "low",
        },
    ).json()

    approved = client.post(
        f"/v1/actions/{action['action_id']}/approve",
        headers={"X-Agent-Org-Human-Token": "human-token"},
        json={"actor": "human", "reason": "ok"},
    )
    assert approved.status_code == 200

    first = client.post(f"/v1/actions/{action['action_id']}/execute", json={"actor": "org_control"})
    assert first.status_code == 200
    assert first.json()["action"]["status"] == "executed"

    second = client.post(f"/v1/actions/{action['action_id']}/execute", json={"actor": "org_control"})
    assert second.status_code == 200
    assert second.json()["output"] is None
    assert second.json()["action"]["status"] == "executed"
    assert second.json()["action"]["decision"]["allowed"] is False


def test_payload_size_is_limited(tmp_path):
    app = create_app(_settings(tmp_path))
    client = TestClient(app)

    def _propose(blob_size: int):
        return client.post(
            "/v1/actions/propose",
            json={
                "action_type": "browser_read",
                "target": "agent-org://local-test-page",
                "description": "Read test page.",
                "risk": "low",
                "payload": {"blob": "x" * blob_size},
            },
        )

    # 10k bounds ledger writes while letting a constraint-rich research brief travel intact.
    assert _propose(10_100).status_code == 422
    assert _propose(9_000).status_code == 200


def test_approve_error_does_not_mutate_disk_state(tmp_path):
    app = create_app(_settings(tmp_path, human_approval_token="human-token"))
    client = TestClient(app)

    action = client.post(
        "/v1/actions/propose",
        json={
            "action_type": "message_send",
            "target": "telegram:user",
            "description": "Send a reply.",
            "risk": "medium",
        },
    ).json()
    original_decision = action["decision"]

    non_human = client.post(
        f"/v1/actions/{action['action_id']}/approve",
        headers={"X-Agent-Org-Human-Token": "human-token"},
        json={"actor": "worker_agent"},
    )
    assert non_human.status_code == 200
    assert non_human.json()["decision"]["allowed"] is False

    fetched = client.get(f"/v1/actions/{action['action_id']}").json()
    assert fetched["decision"]["allowed"] == original_decision["allowed"]
    assert fetched["decision"]["reason"] == original_decision["reason"]
    assert fetched["status"] == "proposed"


def test_execute_block_does_not_mutate_disk_state(tmp_path):
    app = create_app(_settings(tmp_path))
    client = TestClient(app)

    action = client.post(
        "/v1/actions/propose",
        json={
            "action_type": "message_send",
            "target": "telegram:user",
            "description": "Send a reply.",
            "risk": "medium",
        },
    ).json()
    original_decision = action["decision"]

    result = client.post(f"/v1/actions/{action['action_id']}/execute", json={"actor": "org_control"})
    assert result.status_code == 200
    assert result.json()["output"] is None

    fetched = client.get(f"/v1/actions/{action['action_id']}").json()
    assert fetched["decision"]["allowed"] == original_decision["allowed"]
    assert fetched["decision"]["reason"] == original_decision["reason"]
    assert fetched["status"] == "proposed"


def test_action_ledger_redacts_payload_and_description(tmp_path):
    app = create_app(_settings(tmp_path))
    client = TestClient(app)

    response = client.post(
        "/v1/actions/propose",
        json={
            "request_id": "req-secret-action",
            "action_type": "browser_read",
            "target": "agent-org://local-test-page",
            "description": "Use token=super-secret-value",
            "risk": "low",
            "payload": {
                "password": "do-not-store-this",
                "access_token": "plain-secret-value-not-patterned",
                "oauth": {"client_secret": "nested-secret-value"},
            },
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert "super-secret-value" not in body["description"]
    assert body["payload"]["password"] == "[redacted]"
    assert body["payload"]["access_token"] == "[redacted]"
    assert body["payload"]["oauth"]["client_secret"] == "[redacted]"

    persisted = (tmp_path / "actions" / f"{body['action_id']}.json").read_text(encoding="utf-8")
    assert "super-secret-value" not in persisted
    assert "do-not-store-this" not in persisted
    assert "plain-secret-value-not-patterned" not in persisted
    assert "nested-secret-value" not in persisted
