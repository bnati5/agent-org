from __future__ import annotations

from fastapi.testclient import TestClient

from org_control.config import Settings
from org_control.main import create_app
from org_control.model_routing import select_manager_model, select_worker_model


def test_select_worker_model_routes_code_tasks_to_code_alias():
    settings = Settings()

    assert (
        select_worker_model(settings, worker_name="research_worker", message="Patch the Python API and open a PR")
        == "agentorg-code"
    )


def test_select_worker_model_routes_planning_reasoning_to_reason_alias():
    settings = Settings()

    assert (
        select_worker_model(settings, worker_name="planning_worker", message="Compare risk and plan the rollout")
        == "agentorg-reason"
    )


def test_select_worker_model_keeps_simple_research_on_default_alias():
    settings = Settings()

    assert select_worker_model(settings, worker_name="research_worker", message="Research current constraints") == "agentorg-default"


def test_select_worker_model_uses_token_boundaries_for_keywords():
    settings = Settings()

    assert (
        select_worker_model(settings, worker_name="research_worker", message="Improve the capital report about planets")
        == "agentorg-default"
    )


def test_select_manager_model_prefers_reason_for_multi_worker_synthesis():
    settings = Settings()

    assert select_manager_model(settings, message="Summarize the result", worker_count=2) == "agentorg-reason"


def test_select_manager_model_prefers_reason_for_code_synthesis():
    settings = Settings()

    assert select_manager_model(settings, message="Summarize the Python API patch", worker_count=2) == "agentorg-reason"


def test_org_request_code_task_uses_code_alias_for_workers(tmp_path):
    app = create_app(Settings(audit_dir=tmp_path / "audit", action_dir=tmp_path / "actions"))
    client = TestClient(app)

    response = client.post(
        "/v1/org/request",
        json={
            "message": "Research and plan a Python API patch.",
            "department": "phase1b",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert {worker["model_used"] for worker in body["workers"]} == {"stub/agentorg-code"}


def test_org_request_reasoning_plan_uses_reason_alias_for_planning(tmp_path):
    app = create_app(Settings(audit_dir=tmp_path / "audit", action_dir=tmp_path / "actions"))
    client = TestClient(app)

    response = client.post(
        "/v1/org/request",
        json={
            "message": "Plan the risk and tradeoff review.",
            "department": "phase1b",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["workers"][0]["agent"] == "planning_worker"
    assert body["workers"][0]["model_used"] == "stub/agentorg-reason"
