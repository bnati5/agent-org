from fastapi.testclient import TestClient

from org_control.config import Settings
from org_control.main import create_app


def test_health_returns_ok(tmp_path):
    app = create_app(Settings(audit_dir=tmp_path))
    client = TestClient(app)

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "org-control"}


def test_ready_returns_ready(tmp_path):
    app = create_app(Settings(audit_dir=tmp_path))
    client = TestClient(app)

    response = client.get("/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ready", "service": "org-control"}


def test_models_returns_aliases(tmp_path):
    app = create_app(Settings(audit_dir=tmp_path))
    client = TestClient(app)

    response = client.get("/v1/models")

    assert response.status_code == 200
    assert [item["id"] for item in response.json()] == [
        "agentorg-default",
        "agentorg-reason",
        "agentorg-code",
        "agentorg-uncensored",
        "agentorg-fast-router",
    ]
