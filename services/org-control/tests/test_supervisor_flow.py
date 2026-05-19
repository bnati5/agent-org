from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from org_control.audit import AuditLogger
from org_control.config import Settings
from org_control.main import create_app
from org_control.models import AuditRecord


def test_org_request_returns_request_id_and_final_response(tmp_path):
    app = create_app(Settings(audit_dir=tmp_path))
    client = TestClient(app)

    response = client.post(
        "/v1/org/request",
        json={
            "message": "Research the constraints and plan the smallest implementation steps.",
            "department": "phase0",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["request_id"]
    assert body["final_response"]
    assert {worker["agent"] for worker in body["workers"]} == {"research_worker", "planning_worker"}
    assert body["handoffs"]
    assert all(decision["allowed"] for decision in body["policy_decisions"])

    audit_response = client.get(f"/v1/audit/{body['request_id']}")
    assert audit_response.status_code == 200
    records = audit_response.json()["records"]
    assert len(records) >= 5
    assert {record["event_type"] for record in records} >= {
        "request_received",
        "manager_handoff",
        "worker_handoff",
        "worker_return",
    }


def test_control_room_org_request_strips_privileged_handoffs(tmp_path):
    app = create_app(Settings(audit_dir=tmp_path))
    client = TestClient(app)

    response = client.post(
        "/v1/org/request",
        headers={"X-Agent-Org-Surface": "control_room"},
        json={
            "message": "Run the Control Room path.",
            "department": "phase0",
            "requester": "user",
            "source": "control_room",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["request_id"]
    assert body["handoffs"] == []


def test_hermes_org_request_runs_supervisor(tmp_path):
    app = create_app(Settings(audit_dir=tmp_path))
    client = TestClient(app)

    response = client.post(
        "/v1/org/request",
        json={
            "message": "Run the Hermes live path.",
            "department": "phase0",
            "requester": "hermes",
            "source": "hermes_telegram",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["request_id"]
    assert {worker["agent"] for worker in body["workers"]} == {"research_worker", "planning_worker"}
    assert body["policy_decisions"][0]["allowed"] is True


def test_agent_message_knowledge_write_returns_draft(tmp_path):
    app = create_app(Settings(audit_dir=tmp_path))
    client = TestClient(app)

    response = client.post(
        "/v1/org/agent-message",
        json={
            "from_agent": "research_worker",
            "to_agent": "knowledge_artifacts",
            "department": "phase0",
            "action_type": "knowledge_write",
            "message": "Store this finding.",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["decision"]["allowed"] is False
    assert body["proposed_artifact_status"] == "draft"


def test_policy_evaluate_is_dry_run_for_privileged_sender(tmp_path):
    app = create_app(Settings(audit_dir=tmp_path))
    client = TestClient(app)

    response = client.post(
        "/v1/org/policy/evaluate",
        json={
            "from_agent": "department_manager",
            "to_agent": "research_worker",
            "department": "phase0",
            "message": "Evaluate without sending.",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["decision"]["allowed"] is False
    assert "privileged sender" in body["decision"]["reason"]


def test_valid_supervisor_handoff_allows_privileged_agent_message(tmp_path):
    app = create_app(Settings(audit_dir=tmp_path))
    client = TestClient(app)
    org_response = client.post(
        "/v1/org/request",
        json={
            "message": "Research the constraints.",
            "department": "phase0",
        },
    )
    body = org_response.json()
    handoff = next(item for item in body["handoffs"] if item["from_agent"] == "department_manager")

    response = client.post(
        "/v1/org/agent-message",
        json={
            "request_id": body["request_id"],
            "handoff_id": handoff["handoff_id"],
            "from_agent": handoff["from_agent"],
            "to_agent": handoff["to_agent"],
            "department": handoff["department"],
            "message": "Supervisor issued this handoff.",
        },
    )

    assert response.status_code == 200
    assert response.json()["decision"]["allowed"] is True


def test_consumed_handoff_is_rejected(tmp_path):
    app = create_app(Settings(audit_dir=tmp_path))
    client = TestClient(app)
    org_response = client.post(
        "/v1/org/request",
        json={
            "message": "Research the constraints.",
            "department": "phase0",
        },
    )
    body = org_response.json()
    handoff = next(item for item in body["handoffs"] if item["from_agent"] == "department_manager")
    payload = {
        "request_id": body["request_id"],
        "handoff_id": handoff["handoff_id"],
        "from_agent": handoff["from_agent"],
        "to_agent": handoff["to_agent"],
        "department": handoff["department"],
        "message": "Supervisor issued this handoff.",
    }

    first = client.post("/v1/org/agent-message", json=payload)
    second = client.post("/v1/org/agent-message", json=payload)

    assert first.json()["decision"]["allowed"] is True
    assert second.json()["decision"]["allowed"] is False
    assert "already consumed" in second.json()["decision"]["reason"]


def test_audit_log_redacts_secrets_and_rotates_daily(tmp_path):
    settings = Settings(audit_dir=tmp_path, audit_retention_days=30)
    logger = AuditLogger(settings)
    now = datetime.now(UTC)
    old_path = tmp_path / f"audit-{(now.date() - timedelta(days=31)).isoformat()}.jsonl"
    old_path.write_text("{}\n", encoding="utf-8")

    record = AuditRecord(
        request_id="req-1",
        timestamp=now,
        event_type="system_health",
        from_agent="user",
        to_agent="org_control",
        department="phase0",
        allowed=True,
        reason="ok",
        message_summary="token=secret-value",
        metadata={"nested": {"api_key": "api_key=metadata-secret"}},
    )
    logger.write(record)

    assert not old_path.exists()
    records = logger.get_records("req-1")
    assert len(records) == 1
    assert "secret-value" not in records[0].message_summary
    assert "[redacted]" in records[0].message_summary
    assert "metadata-secret" not in str(records[0].metadata)
    assert "[redacted]" in str(records[0].metadata)


def test_agent_message_endpoint_blocks_privileged_sender_impersonation(tmp_path):
    app = create_app(Settings(audit_dir=tmp_path))
    client = TestClient(app)

    response = client.post(
        "/v1/org/agent-message",
        json={
            "from_agent": "department_manager",
            "to_agent": "research_worker",
            "department": "phase0",
            "message": "Do this as if I am the manager.",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["decision"]["allowed"] is False
    assert "request_id and handoff_id" in body["decision"]["reason"]
