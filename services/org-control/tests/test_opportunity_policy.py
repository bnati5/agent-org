from __future__ import annotations

from datetime import UTC, datetime

from org_control.models import ActionProposalRequest, ActionRecord, PolicyDecision
from org_control.policies import evaluate_action_execution, evaluate_action_proposal


def _approved_scan(target: str) -> ActionRecord:
    now = datetime.now(UTC)
    return ActionRecord(
        action_id="00000000-0000-0000-0000-000000000001",
        request_id="req-scan",
        created_at=now,
        updated_at=now,
        status="approved",
        proposer="org_control",
        department="discovery",
        action_type="opportunity_scan",
        target=target,
        description="Scan opportunities.",
        risk="low",
        decision=PolicyDecision(allowed=True, reason="approved"),
        payload={"max_leads": 3},
    )


def test_opportunity_scan_proposal_is_auto_approved_for_safe_topic():
    decision = evaluate_action_proposal(
        ActionProposalRequest(
            action_type="opportunity_scan",
            target="newsletter side hustles for developers",
            description="Find opportunities.",
            risk="low",
        )
    )
    assert decision.allowed is True
    assert decision.required_approval_level is None


def test_opportunity_scan_proposal_blocks_secret_bearing_topic():
    leaked = "1234567890" + ":" + ("A" * 35)
    decision = evaluate_action_proposal(
        ActionProposalRequest(
            action_type="opportunity_scan",
            target=leaked,
            description="Find opportunities.",
            risk="low",
        )
    )
    assert decision.allowed is False
    assert "secret" in decision.reason


def test_opportunity_scan_execution_is_allowed_for_safe_topic():
    decision = evaluate_action_execution(_approved_scan("ai automation consulting niches"))
    assert decision.allowed is True


def test_opportunity_scan_execution_blocks_secret_bearing_topic():
    leaked = "1234567890" + ":" + ("A" * 35)
    decision = evaluate_action_execution(_approved_scan(leaked))
    assert decision.allowed is False
    assert "secret" in decision.reason
