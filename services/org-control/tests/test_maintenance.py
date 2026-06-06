from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from org_control.config import Settings
from org_control.main import create_app
from org_control.models import ActionRecord, PolicyDecision


def _settings(tmp_path, **overrides):
    values = {
        "audit_dir": tmp_path / "audit",
        "action_dir": tmp_path / "actions",
        "maintenance_dir": tmp_path / "maintenance",
        "skill_drafts_dir": tmp_path / "skill-drafts",
    }
    values.update(overrides)
    return Settings(**values)


def _maintenance_payload(summary: str = "Nightly checks passed.") -> dict:
    return {
        "status": "passed",
        "summary": summary,
        "checks": [{"name": "pytest", "status": "passed", "summary": "tests passed", "duration_ms": 123}],
        "findings": [],
        "failed_actions": [],
        "stale_actions": [],
        "skill_proposals": [],
        "recommended_next_actions": ["Keep monitoring the local stack."],
        "source": "test",
    }


def test_maintenance_report_ingests_and_returns_latest(tmp_path):
    app = create_app(_settings(tmp_path))
    client = TestClient(app)

    response = client.post("/v1/maintenance/reports", json=_maintenance_payload())

    assert response.status_code == 200
    body = response.json()
    assert body["request_id"]
    assert body["action_id"]
    assert body["report_id"].startswith("maint-")
    assert body["status"] == "passed"
    assert body["checks"][0]["name"] == "pytest"

    latest = client.get("/v1/maintenance/reports/latest")

    assert latest.status_code == 200
    assert latest.json()["report"]["action_id"] == body["action_id"]
    action = client.get(f"/v1/actions/{body['action_id']}").json()
    assert action["action_type"] == "maintenance_report"
    assert action["status"] == "executed"


def test_maintenance_report_rejects_secret_shaped_text(tmp_path):
    app = create_app(_settings(tmp_path))
    client = TestClient(app)

    payload = _maintenance_payload("token=" + ("x" * 64))
    response = client.post("/v1/maintenance/reports", json=payload)

    assert response.status_code == 400
    assert "secret" in response.json()["detail"]


def test_maintenance_report_rejects_raw_log_fields(tmp_path):
    app = create_app(_settings(tmp_path))
    client = TestClient(app)

    response = client.post(
        "/v1/actions/propose",
        json={
            "action_type": "maintenance_report",
            "target": "maint-test",
            "description": "Store maintenance report.",
            "risk": "low",
            "payload": {"report": {**_maintenance_payload(), "raw_log": "do not store raw output"}},
        },
    )

    assert response.status_code == 200
    assert response.json()["status"] == "blocked"


def test_maintenance_review_summarizes_failed_stale_and_skill_drafts(tmp_path):
    settings = _settings(tmp_path)
    app = create_app(settings)
    client = TestClient(app)
    now = datetime.now(UTC)
    actions_dir = tmp_path / "actions"
    actions_dir.mkdir(parents=True, exist_ok=True)

    records = [
        ActionRecord(
            action_id="11111111-1111-1111-1111-111111111111",
            request_id="req-failed",
            created_at=now - timedelta(hours=2),
            updated_at=now - timedelta(hours=1),
            status="failed",
            proposer="org_control",
            department="browser",
            action_type="web_scrape",
            target="https://example.test/fail",
            description="Failed scrape.",
            risk="low",
            decision=PolicyDecision(allowed=True, reason="ok"),
            payload={},
            result={"error": "worker failed"},
        ),
        ActionRecord(
            action_id="22222222-2222-2222-2222-222222222222",
            request_id="req-stale",
            created_at=now - timedelta(days=2),
            updated_at=now - timedelta(days=2),
            status="approved",
            proposer="org_control",
            department="browser",
            action_type="browser_write",
            target="https://example.test/form",
            description="Needs approval.",
            risk="medium",
            decision=PolicyDecision(allowed=True, reason="ok"),
            payload={},
            result=None,
        ),
        *[
            ActionRecord(
                action_id=f"33333333-3333-3333-3333-33333333333{index}",
                request_id=f"req-success-{index}",
                created_at=now - timedelta(days=1),
                updated_at=now - timedelta(hours=index),
                status="executed",
                proposer="org_control",
                department="search",
                action_type="web_search",
                target="local AI tools",
                description="Repeated useful search.",
                risk="low",
                decision=PolicyDecision(allowed=True, reason="ok"),
                payload={},
                result={"query": "local AI tools"},
            )
            for index in range(3)
        ],
    ]
    for record in records:
        (actions_dir / f"{record.action_id}.json").write_text(record.model_dump_json() + "\n", encoding="utf-8")

    response = client.post("/v1/maintenance/review")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "degraded"
    assert body["failed_actions"][0]["request_id"] == "req-failed"
    assert body["stale_actions"][0]["request_id"] == "req-stale"
    assert body["skill_proposals"]
    assert list((tmp_path / "skill-drafts").glob("*.md"))


def test_maintenance_action_dry_run_does_not_execute(tmp_path):
    app = create_app(_settings(tmp_path))
    client = TestClient(app)

    action = client.post(
        "/v1/actions/propose",
        json={
            "action_type": "maintenance_report",
            "target": "maint-test",
            "description": "Store maintenance report.",
            "risk": "low",
            "payload": {"report": _maintenance_payload()},
        },
    ).json()

    dry_run = client.post(f"/v1/actions/{action['action_id']}/execute", json={"actor": "org_control", "dry_run": True})

    assert dry_run.status_code == 200
    assert dry_run.json()["output"]["dry_run"] is True
    fetched = client.get(f"/v1/actions/{action['action_id']}").json()
    assert fetched["status"] == "approved"
    assert fetched["result"] is None


def test_unknown_repair_and_shell_actions_remain_blocked(tmp_path):
    app = create_app(_settings(tmp_path))
    client = TestClient(app)

    for action_type in ["shell_exec", "run_script", "git_push", "auto_merge", "repair_command"]:
        response = client.post(
            "/v1/actions/propose",
            json={
                "action_type": action_type,
                "target": "local",
                "description": "Do not execute from maintenance.",
                "risk": "high",
            },
        )
        assert response.status_code == 200
        assert response.json()["status"] == "blocked"


def test_maintenance_result_is_redacted_at_action_layer(tmp_path):
    app = create_app(_settings(tmp_path))
    client = TestClient(app)

    response = client.post(
        "/v1/actions/propose",
        json={
            "action_type": "maintenance_report",
            "target": "maint-test",
            "description": "Store maintenance report.",
            "risk": "low",
            "payload": {
                "report": {
                    **_maintenance_payload(),
                    "summary": "Safe summary",
                    "github_issue_url": "https://example.test/?api_key=" + ("x" * 64),
                }
            },
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "blocked"
    runtime_text = "\n".join(path.read_text(encoding="utf-8") for path in (tmp_path / "actions").glob("*.json"))
    assert "x" * 64 not in runtime_text
    assert "[redacted]" in runtime_text
