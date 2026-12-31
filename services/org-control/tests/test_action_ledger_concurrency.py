from concurrent.futures import ThreadPoolExecutor, wait
from threading import Event
from unittest.mock import Mock

import pytest

from org_control.actions import ActionLedger
from org_control.audit import AuditLogger
from org_control.config import Settings
from org_control.models import ActionDecisionRequest, ActionExecuteRequest, ActionProposalRequest


HUMAN = ActionDecisionRequest(actor="human")
AGENT = ActionDecisionRequest(actor="agent")
RUN = ActionExecuteRequest()


@pytest.fixture
def ledgers(tmp_path):
    settings = Settings(action_dir=tmp_path / "actions", audit_dir=tmp_path / "audit")
    first, second = [ActionLedger(settings, AuditLogger(settings)) for _ in range(2)]
    action = first.propose(ActionProposalRequest(
        action_type="browser_read", target="agent-org://local-test-page", description="Local read"
    ))
    return first, second, action


def race(monkeypatch, first, operation, *contenders):
    # Stop the first caller after policy/executor work but before publication.
    entered, release = Event(), Event()
    write = first._write

    def paused(record):
        entered.set()
        assert release.wait(5)
        return write(record)

    monkeypatch.setattr(first, "_write", paused)
    with ThreadPoolExecutor(max_workers=1 + len(contenders)) as pool:
        winner = pool.submit(operation)
        try:
            assert entered.wait(5)
            others = [pool.submit(call) for call in contenders]
            assert not wait(others, timeout=0.2).done
        finally:
            release.set()
        return winner.result(), others


def test_approval_rechecks_reject_authority(ledgers, monkeypatch):
    first, second, action = ledgers
    key = action.action_id
    assert not first.approve(key, AGENT).decision.allowed
    approved, (reject,) = race(
        monkeypatch, first, lambda: first.approve(key, HUMAN), lambda: second.reject(key, AGENT)
    )
    with pytest.raises(PermissionError):
        reject.result()
    assert second.get(key) == approved
    event = second.audit.get_records(action.request_id)[-1]
    assert event.event_type == "policy_block" and not event.allowed
    assert second.reject(key, HUMAN).status == "rejected"


def test_rejection_cannot_be_overwritten_by_approval(ledgers, monkeypatch):
    first, second, action = ledgers
    key = action.action_id
    rejected, (approval,) = race(
        monkeypatch, first, lambda: first.reject(key, AGENT), lambda: second.approve(key, HUMAN)
    )
    assert not approval.result().decision.allowed
    assert second.get(key) == rejected
    assert rejected.status == "rejected"


def test_execute_excludes_duplicate_and_reject(ledgers, monkeypatch):
    first, second, action = ledgers
    key = action.action_id
    first.approve(key, HUMAN)
    assert first.execute(key, ActionExecuteRequest(dry_run=True)).action.status == "approved"
    result, (duplicate, reject) = race(
        monkeypatch, first, lambda: first.execute(key, RUN),
        lambda: second.execute(key.upper(), RUN), lambda: second.reject(key, HUMAN),
    )
    assert result.action.status == "executed"
    assert duplicate.result().output is None
    assert not reject.result().decision.allowed
    assert second.get(key) == result.action
    events = first.audit.get_records(action.request_id)
    assert sum(event.event_type == "action_executed" for event in events) == 1


def test_duplicate_resume_does_not_consume_next_pause(ledgers, monkeypatch):
    first, second, action = ledgers
    key = action.action_id
    first.approve(key, HUMAN)
    first._write(action.model_copy(update={
        "action_type": "account_create", "status": "awaiting_human",
        "result": {"session_id": "local", "resume_index": 1},
    }))
    run = Mock(return_value=({"session_id": "local", "resume_index": 2}, "awaiting_human"))
    monkeypatch.setattr(ActionLedger, "_run_account_create", run)
    result, (duplicate,) = race(
        monkeypatch, first, lambda: first.resume(key, HUMAN), lambda: second.resume(key, HUMAN)
    )
    assert duplicate.result().output is None
    run.assert_called_once()
    assert second.get(key) == result.action
    assert result.action.result["resume_index"] == 2


def test_transition_table_covers_statuses_and_terminal_states(ledgers):
    from typing import get_args
    from org_control.actions import ALLOWED_TRANSITIONS
    from org_control.models import ActionStatus

    assert set(ALLOWED_TRANSITIONS) == {None, *get_args(ActionStatus)}
    for status in ("blocked", "failed", "executed", "rejected"):
        assert not ALLOWED_TRANSITIONS[status]
    first, second, action = ledgers
    with pytest.raises(ValueError, match="invalid action transition"):
        first._write(action.model_copy(update={"status": "executed"}))
    assert second.get(action.action_id) == action


def test_failed_replacement_preserves_record_and_cleans_temp(ledgers, monkeypatch):
    first, second, action = ledgers
    monkeypatch.setattr("org_control.actions.os.replace", Mock(side_effect=OSError("disk full")))
    with pytest.raises(OSError, match="disk full"):
        first.approve(action.action_id, HUMAN)
    assert second.get(action.action_id) == action
    assert {path.suffix for path in first.action_dir.iterdir()} == {".json", ".lock"}
