from fastapi.testclient import TestClient

from org_control.config import Settings
from org_control.main import create_app


def test_health_and_ready_do_not_require_gateway_token(tmp_path):
    app = create_app(Settings(audit_dir=tmp_path, org_control_gateway_token="test-token"))
    client = TestClient(app)

    health = client.get("/health")
    ready = client.get("/ready")

    assert health.status_code == 200
    assert ready.status_code == 200


def test_v1_endpoint_rejects_missing_gateway_token(tmp_path):
    app = create_app(Settings(audit_dir=tmp_path, org_control_gateway_token="test-token"))
    client = TestClient(app)

    response = client.get("/v1/models")

    assert response.status_code == 401
    assert "gateway token" in response.json()["detail"]


def test_v1_endpoint_rejects_wrong_gateway_token(tmp_path):
    app = create_app(Settings(audit_dir=tmp_path, org_control_gateway_token="test-token"))
    client = TestClient(app)

    response = client.get("/v1/models", headers={"X-Agent-Org-Token": "wrong-token"})

    assert response.status_code == 401


def test_v1_endpoint_accepts_correct_gateway_token(tmp_path):
    app = create_app(Settings(audit_dir=tmp_path, org_control_gateway_token="test-token"))
    client = TestClient(app)

    response = client.get("/v1/models", headers={"X-Agent-Org-Token": "test-token"})

    assert response.status_code == 200
    assert [item["id"] for item in response.json()] == [
        "agentorg-default",
        "agentorg-reason",
        "agentorg-code",
        "agentorg-uncensored",
        "agentorg-fast-router",
    ]


def test_policy_evaluate_requires_gateway_token_when_configured(tmp_path):
    app = create_app(Settings(audit_dir=tmp_path, org_control_gateway_token="test-token"))
    client = TestClient(app)

    response = client.post(
        "/v1/org/policy/evaluate",
        json={"from_agent": "research_worker", "to_agent": "planning_worker", "department": "phase0"},
    )

    assert response.status_code == 401


def test_org_request_accepts_gateway_token_when_configured(tmp_path):
    app = create_app(Settings(audit_dir=tmp_path, org_control_gateway_token="test-token"))
    client = TestClient(app)

    response = client.post(
        "/v1/org/request",
        headers={"X-Agent-Org-Token": "test-token"},
        json={
            "message": "Run the auth smoke test.",
            "department": "phase0",
            "requester": "hermes",
            "source": "hermes_telegram",
        },
    )

    assert response.status_code == 200
    assert response.json()["request_id"]


def test_memory_endpoint_requires_gateway_token_when_configured(tmp_path):
    app = create_app(Settings(audit_dir=tmp_path, memory_dir=tmp_path / "memory", org_control_gateway_token="test-token"))
    client = TestClient(app)

    response = client.get("/v1/memory")

    assert response.status_code == 401
