from org_control.models import AgentMessageRequest
from org_control.policies import evaluate_message


def test_worker_to_worker_direct_is_blocked():
    decision = evaluate_message(
        AgentMessageRequest(from_agent="research_worker", to_agent="planning_worker", department="phase0")
    )

    assert decision.allowed is False
    assert "worker to worker" in decision.reason


def test_worker_to_manager_same_department_is_allowed():
    decision = evaluate_message(
        AgentMessageRequest(from_agent="research_worker", to_agent="same_department_manager", department="phase0")
    )

    assert decision.allowed is True


def test_manager_to_manager_through_org_control_is_allowed():
    decision = evaluate_message(
        AgentMessageRequest(
            from_agent="research_manager",
            to_agent="planning_manager",
            department="phase0",
            through_org_control=True,
        )
    )

    assert decision.allowed is True


def test_external_tool_without_approval_is_blocked():
    decision = evaluate_message(
        AgentMessageRequest(
            from_agent="research_worker",
            to_agent="external_tool",
            department="phase0",
            action_type="external_tool",
        )
    )

    assert decision.allowed is False
    assert decision.required_approval_level == "org_control"


def test_worker_can_read_approved_knowledge_artifact():
    decision = evaluate_message(
        AgentMessageRequest(
            from_agent="research_worker",
            to_agent="knowledge_artifacts",
            department="phase0",
            action_type="knowledge_read",
            artifact_status="approved",
        )
    )

    assert decision.allowed is True


def test_worker_write_knowledge_artifact_requires_draft_proposal():
    decision = evaluate_message(
        AgentMessageRequest(
            from_agent="planning_worker",
            to_agent="knowledge_artifacts",
            department="phase0",
            action_type="knowledge_write",
        )
    )

    assert decision.allowed is False
    assert decision.required_approval_level == "manager"
    assert "draft" in decision.reason
