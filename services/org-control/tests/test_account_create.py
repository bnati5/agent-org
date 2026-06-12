"""account_create: the human-gated "create an account as me" executor.

The agent fills a signup form through the sandboxed browser worker, resolves credentials by
environment-variable name (never an inlined secret), and hands off to the owner at any step it
must not automate: a CAPTCHA, a verification, a payment or identity step, or a missing
credential. It never solves a CAPTCHA or evades a bot check. These tests lock that contract,
the step_up (human-token) gate, the secret-by-reference rule, and the redaction of the resolved
secret out of the result and audit.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from org_control.browser import BrowserExecutor
from org_control.config import Settings
from org_control.main import create_app
from org_control.policies import _valid_account_create_payload


def _settings(tmp_path, **overrides):
    values = {"audit_dir": tmp_path / "audit", "action_dir": tmp_path / "actions"}
    values.update(overrides)
    return Settings(**values)


def _signup_payload(**overrides):
    payload = {
        "steps": [
            {"action": "type", "selector": "#email", "text": "me@example.com", "note": "email"},
            {"action": "type", "selector": "#password", "env_var": "SIGNUP_PASSWORD", "note": "password"},
            {"action": "submit", "selector": "#create", "note": "create account"},
        ]
    }
    payload.update(overrides)
    return payload


def _propose(client, payload, target="https://site.example/signup"):
    return client.post(
        "/v1/actions/propose",
        json={
            "request_id": "req-account-create",
            "proposer": "org_control",
            "department": "accounts",
            "action_type": "account_create",
            "target": target,
            "description": "Create an account on the user's behalf.",
            "risk": "medium",
            "payload": payload,
        },
    )


# --- payload policy (deterministic, no model) ----------------------------------------


def test_valid_signup_payload_passes():
    ok, _ = _valid_account_create_payload(_signup_payload())
    assert ok is True


def test_inlined_secret_in_text_is_rejected():
    bad = _signup_payload(
        steps=[{"action": "type", "selector": "#password", "text": "password: hunter2-secret-value"}]
    )
    ok, reason = _valid_account_create_payload(bad)
    assert ok is False
    assert "secret" in reason


def test_env_var_must_be_an_env_name_not_a_value():
    bad = _signup_payload(
        steps=[{"action": "type", "selector": "#password", "env_var": "hunter2-actual-secret"}]
    )
    ok, reason = _valid_account_create_payload(bad)
    assert ok is False
    assert "environment variable name" in reason


def test_captcha_solver_reference_is_rejected():
    for token in ("solve the captcha", "2captcha", "captcha bypass"):
        bad = _signup_payload(steps=[{"action": "human", "reason": token}])
        ok, reason = _valid_account_create_payload(bad)
        assert ok is False
        assert "CAPTCHA" in reason


def test_empty_or_oversized_step_lists_are_rejected():
    ok, _ = _valid_account_create_payload({"steps": []})
    assert ok is False
    ok, reason = _valid_account_create_payload(
        {"steps": [{"action": "click", "selector": "#x"}] * 17}
    )
    assert ok is False
    assert "at most" in reason


def test_human_step_needs_a_reason():
    ok, reason = _valid_account_create_payload({"steps": [{"action": "human"}]})
    assert ok is False
    assert "reason" in reason


# --- proposal gating -----------------------------------------------------------------


def test_account_create_requires_human_approval_and_rejects_non_https(tmp_path):
    client = TestClient(create_app(_settings(tmp_path, human_approval_token="human-token")))

    good = _propose(client, _signup_payload())
    assert good.status_code == 200
    body = good.json()
    assert body["status"] == "proposed"
    assert body["decision"]["allowed"] is True
    assert body["decision"]["required_approval_level"] == "human"

    bad = _propose(client, _signup_payload(), target="http://10.0.0.1/signup")
    assert bad.json()["decision"]["allowed"] is False


def test_account_create_cannot_execute_without_human_approval(tmp_path):
    client = TestClient(create_app(_settings(tmp_path, human_approval_token="human-token")))
    action = _propose(client, _signup_payload()).json()
    blocked = client.post(f"/v1/actions/{action['action_id']}/execute", json={"actor": "org_control"})
    assert blocked.status_code == 200
    assert blocked.json()["output"] is None
    assert blocked.json()["action"]["status"] == "proposed"


# --- execution: form fill, secret resolution, redaction, handoff ---------------------


def _approve(client, action_id):
    return client.post(
        f"/v1/actions/{action_id}/approve",
        headers={"X-Agent-Org-Human-Token": "human-token"},
        json={"actor": "human", "reason": "ok"},
    )


def _workflow_response():
    return {
        "title": "Welcome",
        "final_url": "https://site.example/welcome",
        "text": "Account created.",
        "status_code": 200,
        "steps": [],
        "truncated": False,
        "screenshot_base64": None,
        "screenshot_mime": None,
    }


def test_execution_resolves_secret_by_env_and_never_leaks_it(tmp_path, monkeypatch):
    captured = {}

    def fake_workflow(self, url, payload):
        captured["url"] = url
        captured["payload"] = payload
        return _workflow_response()

    monkeypatch.setattr(BrowserExecutor, "workflow_public_url", fake_workflow)
    monkeypatch.setenv("SIGNUP_PASSWORD", "hunter2-actual-secret")
    client = TestClient(create_app(_settings(tmp_path, human_approval_token="human-token")))

    action = _propose(client, _signup_payload()).json()
    _approve(client, action["action_id"])
    executed = client.post(f"/v1/actions/{action['action_id']}/execute", json={"actor": "org_control"})

    assert executed.status_code == 200
    body = executed.json()
    assert body["action"]["status"] == "executed"
    # The worker received the resolved secret as a normal type step (sandboxed, loopback).
    pw_step = next(s for s in captured["payload"]["steps"] if s["selector"] == "#password")
    assert pw_step["text"] == "hunter2-actual-secret"
    assert pw_step["action"] == "type"
    # The result and the stored payload never carry the resolved secret; the payload keeps
    # only the env-var name.
    assert "hunter2-actual-secret" not in str(body["output"])
    stored = client.get(f"/v1/actions/{action['action_id']}").json()
    assert "hunter2-actual-secret" not in str(stored)
    assert stored["payload"]["steps"][1]["env_var"] == "SIGNUP_PASSWORD"
    assert body["output"]["human_handoff_required"] is False
    assert body["output"]["filled_steps"] == 3


def test_missing_credential_becomes_a_handoff_not_a_guess(tmp_path, monkeypatch):
    calls = {"n": 0}

    def fake_workflow(self, url, payload):
        calls["n"] += 1
        return _workflow_response()

    monkeypatch.setattr(BrowserExecutor, "workflow_public_url", fake_workflow)
    monkeypatch.delenv("SIGNUP_PASSWORD", raising=False)
    client = TestClient(create_app(_settings(tmp_path, human_approval_token="human-token")))

    action = _propose(client, _signup_payload()).json()
    _approve(client, action["action_id"])
    body = client.post(f"/v1/actions/{action['action_id']}/execute", json={"actor": "org_control"}).json()

    assert body["action"]["status"] == "executed"
    assert body["output"]["human_handoff_required"] is True
    assert any("SIGNUP_PASSWORD" in line for line in body["output"]["handoff"])
    # Only the email step ran before the unresolved credential stopped the fill.
    assert body["output"]["filled_steps"] == 1


def test_captcha_human_step_stops_the_fill_and_hands_off(tmp_path, monkeypatch):
    monkeypatch.setattr(BrowserExecutor, "workflow_public_url", lambda self, url, payload: _workflow_response())
    monkeypatch.setenv("SIGNUP_PASSWORD", "hunter2-actual-secret")
    client = TestClient(create_app(_settings(tmp_path, human_approval_token="human-token")))

    payload = _signup_payload(
        steps=[
            {"action": "type", "selector": "#email", "text": "me@example.com"},
            {"action": "human", "reason": "complete the CAPTCHA and email verification"},
            {"action": "submit", "selector": "#create"},
        ]
    )
    action = _propose(client, payload).json()
    _approve(client, action["action_id"])
    body = client.post(f"/v1/actions/{action['action_id']}/execute", json={"actor": "org_control"}).json()

    assert body["output"]["human_handoff_required"] is True
    assert body["output"]["filled_steps"] == 1
    assert "CAPTCHA" in body["output"]["note"]


def test_dry_run_executes_no_browser_call(tmp_path, monkeypatch):
    def fake_workflow(self, url, payload):
        raise AssertionError("dry run must not call the browser worker")

    monkeypatch.setattr(BrowserExecutor, "workflow_public_url", fake_workflow)
    client = TestClient(create_app(_settings(tmp_path, human_approval_token="human-token")))

    action = _propose(client, _signup_payload()).json()
    _approve(client, action["action_id"])
    dry = client.post(
        f"/v1/actions/{action['action_id']}/execute", json={"actor": "org_control", "dry_run": True}
    )
    assert dry.status_code == 200
    assert dry.json()["output"]["dry_run"] is True
    assert dry.json()["output"]["step_count"] == 3
    assert client.get(f"/v1/actions/{action['action_id']}").json()["status"] == "approved"


def test_browser_failure_is_recorded_as_failed_action(tmp_path, monkeypatch):
    def fake_workflow(self, url, payload):
        from org_control.browser import BrowserExecutionError

        raise BrowserExecutionError("worker rejected the signup")

    monkeypatch.setattr(BrowserExecutor, "workflow_public_url", fake_workflow)
    monkeypatch.setenv("SIGNUP_PASSWORD", "hunter2-actual-secret")
    client = TestClient(create_app(_settings(tmp_path, human_approval_token="human-token")))

    action = _propose(client, _signup_payload()).json()
    _approve(client, action["action_id"])
    body = client.post(f"/v1/actions/{action['action_id']}/execute", json={"actor": "org_control"}).json()
    assert body["action"]["status"] == "failed"
    assert "error" in body["output"]
