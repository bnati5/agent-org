"""account_create: the human-gated, pausable "create an account as me" executor.

The agent fills a signup as the owner through a persistent browser session, resolving
credentials by environment-variable name (never an inlined secret), and PAUSES at any step it
must not automate: a CAPTCHA or verification (a ``human`` step), or a credential whose env var
is missing. On a pause the action becomes ``awaiting_human`` with the browser session kept open
and a screenshot captured; the owner solves that one step live and resumes, continuing in the
same context. The agent never solves a CAPTCHA or evades a bot check. These tests lock the
contract, the step_up (human-token) gate on approve and resume, the secret-by-reference rule,
the pause/resume lifecycle, and the redaction of the resolved secret out of the result.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from org_control.browser import BrowserExecutionError, BrowserExecutor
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


def _approve(client, action_id):
    return client.post(
        f"/v1/actions/{action_id}/approve",
        headers={"X-Agent-Org-Human-Token": "human-token"},
        json={"actor": "human", "reason": "ok"},
    )


class FakeSession:
    """A fake persistent browser session: records calls, hands back stable session ids."""

    def __init__(self):
        self.started: list[tuple[str, str]] = []
        self.batches: list[tuple[str, list]] = []
        self.screenshots = 0
        self.closed: list[str] = []
        self._counter = 0
        self.fail_on = ""
        self.challenge = None

    def install(self, monkeypatch):
        monkeypatch.setattr(BrowserExecutor, "start_session", lambda _self, url: self.start(url))
        monkeypatch.setattr(BrowserExecutor, "run_session_steps", lambda _self, sid, steps: self.run(sid, steps))
        monkeypatch.setattr(BrowserExecutor, "session_screenshot", lambda _self, sid: self.shot(sid))
        monkeypatch.setattr(BrowserExecutor, "close_session", lambda _self, sid: self.close(sid))
        return self

    def start(self, url):
        if self.fail_on == "start":
            raise BrowserExecutionError("worker refused session")
        self._counter += 1
        sid = f"sess-{self._counter}"
        self.started.append((sid, url))
        return {"session_id": sid, "final_url": url}

    def run(self, sid, steps):
        if self.fail_on == "run":
            raise BrowserExecutionError("worker rejected steps")
        self.batches.append((sid, steps))
        if self.challenge is not None:
            blocked = {"blocked": True, "challenge": self.challenge, "completed_steps": len(steps)}
            self.challenge = None  # only the first batch is blocked; resume proceeds
            return blocked
        return {"final_url": "https://site.example/step", "steps": []}

    def shot(self, sid):
        self.screenshots += 1
        return {"screenshot_base64": "iVBORw0KGgo=", "screenshot_mime": "image/png"}

    def close(self, sid):
        self.closed.append(sid)
        return {"closed": True}

    def password_text(self):
        for _sid, steps in self.batches:
            for step in steps:
                if step.get("selector") == "#password":
                    return step.get("text")
        return None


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
    ok, reason = _valid_account_create_payload({"steps": [{"action": "click", "selector": "#x"}] * 17})
    assert ok is False
    assert "at most" in reason


def test_human_step_needs_a_reason():
    ok, reason = _valid_account_create_payload({"steps": [{"action": "human"}]})
    assert ok is False
    assert "reason" in reason


# --- proposal and approval gating ----------------------------------------------------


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


# --- execution: full fill, secret resolution, redaction ------------------------------


def test_full_signup_resolves_secret_by_env_and_never_leaks_it(tmp_path, monkeypatch):
    fake = FakeSession().install(monkeypatch)
    monkeypatch.setenv("SIGNUP_PASSWORD", "hunter2-actual-secret")
    client = TestClient(create_app(_settings(tmp_path, human_approval_token="human-token")))

    action = _propose(client, _signup_payload()).json()
    _approve(client, action["action_id"])
    body = client.post(f"/v1/actions/{action['action_id']}/execute", json={"actor": "org_control"}).json()

    assert body["action"]["status"] == "executed"
    assert body["output"]["status"] == "completed"
    # The worker received the resolved secret as a normal type step in the session.
    assert fake.password_text() == "hunter2-actual-secret"
    assert len(fake.started) == 1 and len(fake.closed) == 1
    # The result and the stored payload never carry the resolved secret; the payload keeps only
    # the env-var name.
    assert "hunter2-actual-secret" not in str(body["output"])
    stored = client.get(f"/v1/actions/{action['action_id']}").json()
    assert "hunter2-actual-secret" not in str(stored)
    assert stored["payload"]["steps"][1]["env_var"] == "SIGNUP_PASSWORD"


# --- pause and resume lifecycle ------------------------------------------------------


def test_captcha_human_step_pauses_with_session_open_and_screenshot(tmp_path, monkeypatch):
    fake = FakeSession().install(monkeypatch)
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

    # Paused: action awaiting_human, session NOT closed, screenshot captured for the owner.
    assert body["action"]["status"] == "awaiting_human"
    assert body["output"]["status"] == "awaiting_human"
    assert body["output"]["pause_kind"] == "human"
    assert body["output"]["screenshot_available"] is True
    assert body["output"]["resume_index"] == 2
    assert fake.screenshots == 1
    assert fake.closed == []
    # Only the email step ran before the pause.
    assert fake.batches[0][1][0]["selector"] == "#email"


def test_resume_continues_in_same_session_and_finishes(tmp_path, monkeypatch):
    fake = FakeSession().install(monkeypatch)
    monkeypatch.setenv("SIGNUP_PASSWORD", "hunter2-actual-secret")
    client = TestClient(create_app(_settings(tmp_path, human_approval_token="human-token")))

    payload = _signup_payload(
        steps=[
            {"action": "type", "selector": "#email", "text": "me@example.com"},
            {"action": "human", "reason": "complete the CAPTCHA"},
            {"action": "submit", "selector": "#create"},
        ]
    )
    action = _propose(client, payload).json()
    _approve(client, action["action_id"])
    paused = client.post(f"/v1/actions/{action['action_id']}/execute", json={"actor": "org_control"}).json()
    session_id = paused["output"]["session_id"]

    resumed = client.post(
        f"/v1/actions/{action['action_id']}/resume",
        headers={"X-Agent-Org-Human-Token": "human-token"},
        json={"actor": "human", "reason": "solved the captcha"},
    )
    assert resumed.status_code == 200
    body = resumed.json()
    assert body["action"]["status"] == "executed"
    assert body["output"]["status"] == "completed"
    # Resume reused the SAME session (no second start) and ran the remaining submit, then closed.
    assert len(fake.started) == 1
    assert fake.batches[-1][0] == session_id
    assert fake.batches[-1][1][0]["selector"] == "#create"
    assert fake.closed == [session_id]


def test_worker_reported_challenge_auto_pauses_without_a_premarked_step(tmp_path, monkeypatch):
    # No human step in the payload: the agent tries the flow with a real browser, and only
    # pauses because the worker reports a live interactive challenge mid-run.
    fake = FakeSession()
    fake.challenge = "image CAPTCHA appeared"
    fake.install(monkeypatch)
    monkeypatch.setenv("SIGNUP_PASSWORD", "hunter2-actual-secret")
    client = TestClient(create_app(_settings(tmp_path, human_approval_token="human-token")))

    action = _propose(client, _signup_payload()).json()
    _approve(client, action["action_id"])
    body = client.post(f"/v1/actions/{action['action_id']}/execute", json={"actor": "org_control"}).json()

    assert body["action"]["status"] == "awaiting_human"
    assert body["output"]["pause_kind"] == "captcha"
    assert "CAPTCHA" in body["output"]["awaiting"]
    assert body["output"]["screenshot_available"] is True
    assert fake.closed == []

    # The owner solves it live and resumes; the same session finishes.
    resumed = client.post(
        f"/v1/actions/{action['action_id']}/resume",
        headers={"X-Agent-Org-Human-Token": "human-token"},
        json={"actor": "human"},
    ).json()
    assert resumed["action"]["status"] == "executed"
    assert len(fake.started) == 1


def test_resume_requires_the_human_token(tmp_path, monkeypatch):
    FakeSession().install(monkeypatch)
    monkeypatch.setenv("SIGNUP_PASSWORD", "x")
    client = TestClient(create_app(_settings(tmp_path, human_approval_token="human-token")))
    payload = _signup_payload(
        steps=[{"action": "human", "reason": "captcha"}, {"action": "submit", "selector": "#create"}]
    )
    action = _propose(client, payload).json()
    _approve(client, action["action_id"])
    client.post(f"/v1/actions/{action['action_id']}/execute", json={"actor": "org_control"})

    rejected = client.post(f"/v1/actions/{action['action_id']}/resume", json={"actor": "human"})
    assert rejected.status_code == 401


def test_resume_rejected_when_action_is_not_awaiting_human(tmp_path, monkeypatch):
    FakeSession().install(monkeypatch)
    monkeypatch.setenv("SIGNUP_PASSWORD", "hunter2-actual-secret")
    client = TestClient(create_app(_settings(tmp_path, human_approval_token="human-token")))
    action = _propose(client, _signup_payload()).json()
    _approve(client, action["action_id"])
    client.post(f"/v1/actions/{action['action_id']}/execute", json={"actor": "org_control"})  # executes fully

    body = client.post(
        f"/v1/actions/{action['action_id']}/resume",
        headers={"X-Agent-Org-Human-Token": "human-token"},
        json={"actor": "human"},
    ).json()
    assert body["output"] is None
    assert "cannot resume" in body["action"]["decision"]["reason"]


def test_missing_credential_pauses_and_resume_retries_after_provisioning(tmp_path, monkeypatch):
    fake = FakeSession().install(monkeypatch)
    monkeypatch.delenv("SIGNUP_PASSWORD", raising=False)
    client = TestClient(create_app(_settings(tmp_path, human_approval_token="human-token")))

    action = _propose(client, _signup_payload()).json()
    _approve(client, action["action_id"])
    paused = client.post(f"/v1/actions/{action['action_id']}/execute", json={"actor": "org_control"}).json()

    assert paused["action"]["status"] == "awaiting_human"
    assert paused["output"]["pause_kind"] == "credential"
    assert "SIGNUP_PASSWORD" in paused["output"]["awaiting"]
    # Resume retries the password step (index 1), not after it.
    assert paused["output"]["resume_index"] == 1

    # Owner provisions the credential, then resumes; the signup completes.
    monkeypatch.setenv("SIGNUP_PASSWORD", "hunter2-actual-secret")
    resumed = client.post(
        f"/v1/actions/{action['action_id']}/resume",
        headers={"X-Agent-Org-Human-Token": "human-token"},
        json={"actor": "human"},
    ).json()
    assert resumed["action"]["status"] == "executed"
    assert fake.password_text() == "hunter2-actual-secret"


# --- the owner's task queue ----------------------------------------------------------


def test_pending_tasks_lists_proposed_to_approve_and_paused_to_resume(tmp_path, monkeypatch):
    fake = FakeSession().install(monkeypatch)
    monkeypatch.setenv("SIGNUP_PASSWORD", "hunter2-actual-secret")
    client = TestClient(create_app(_settings(tmp_path, human_approval_token="human-token")))

    # One signup left proposed (needs approval), one paused at a CAPTCHA (needs resume).
    proposed = _propose(client, _signup_payload()).json()
    paused_payload = _signup_payload(
        steps=[
            {"action": "type", "selector": "#email", "text": "me@example.com"},
            {"action": "human", "reason": "complete the CAPTCHA"},
        ]
    )
    paused = _propose(client, paused_payload).json()
    _approve(client, paused["action_id"])
    client.post(f"/v1/actions/{paused['action_id']}/execute", json={"actor": "org_control"})

    queue = client.get("/v1/tasks/pending").json()["items"]
    by_id = {item["action_id"]: item for item in queue}
    assert by_id[proposed["action_id"]]["needs"] == "approve"
    assert by_id[paused["action_id"]]["needs"] == "resume"
    assert "CAPTCHA" in by_id[paused["action_id"]]["awaiting"]
    assert len(fake.started) == 1


# --- dry run and failure -------------------------------------------------------------


def test_dry_run_executes_no_browser_call(tmp_path, monkeypatch):
    def boom(*args, **kwargs):
        raise AssertionError("dry run must not touch the browser worker")

    monkeypatch.setattr(BrowserExecutor, "start_session", boom)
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
    fake = FakeSession()
    fake.fail_on = "run"
    fake.install(monkeypatch)
    monkeypatch.setenv("SIGNUP_PASSWORD", "hunter2-actual-secret")
    client = TestClient(create_app(_settings(tmp_path, human_approval_token="human-token")))

    action = _propose(client, _signup_payload()).json()
    _approve(client, action["action_id"])
    body = client.post(f"/v1/actions/{action['action_id']}/execute", json={"actor": "org_control"}).json()
    assert body["action"]["status"] == "failed"
    assert "error" in body["output"]
