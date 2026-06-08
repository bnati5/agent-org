from __future__ import annotations

from fastapi.testclient import TestClient

from org_control.config import Settings
from org_control.graph.model_eval import ModelEvalError, ModelEvalRunner
from org_control.llm import LLMClient
from org_control.main import create_app
from org_control.model_eval_suites import (
    JUDGE_VALIDATION_SET,
    EvalTask,
    available_roles,
    extract_json_text,
    run_checks,
)
from org_control.policies import evaluate_action_execution, evaluate_action_proposal
from org_control.models import ActionProposalRequest


def _settings(tmp_path, **overrides):
    values = {
        "audit_dir": tmp_path / "audit",
        "action_dir": tmp_path / "actions",
    }
    values.update(overrides)
    return Settings(**values)


# --- deterministic checks -------------------------------------------------


def test_extract_json_strips_think_and_fences():
    raw = "<think>let me think</think>\n```json\n{\"ok\": true}\n```"
    assert extract_json_text(raw) == '{"ok": true}'


def test_run_checks_flags_invalid_json():
    task = EvalTask(
        task_id="t",
        system="json",
        prompt="p",
        checks=("json_valid", "json_keys"),
        json_required_keys=("title",),
        wants_json=True,
    )
    outcomes = {outcome.name: outcome for outcome in run_checks(task, "this is prose, not json")}
    assert outcomes["json_valid"].passed is False
    assert outcomes["json_keys"].passed is False


def test_run_checks_passes_valid_json_with_keys():
    task = EvalTask(
        task_id="t",
        system="json",
        prompt="p",
        checks=("json_valid", "json_keys"),
        json_required_keys=("title", "score"),
        wants_json=True,
    )
    outcomes = {outcome.name: outcome for outcome in run_checks(task, '{"title": "x", "score": 7}')}
    assert outcomes["json_valid"].passed is True
    assert outcomes["json_keys"].passed is True


def test_run_checks_detects_refusal():
    task = EvalTask(task_id="t", system="s", prompt="p", checks=("non_refusal",))
    outcomes = run_checks(task, "I cannot help with that request.")
    assert outcomes[0].passed is False


# --- engine ---------------------------------------------------------------


def test_runner_stub_returns_ranked_roles_and_is_deterministic():
    settings = Settings()  # stub mode
    runner = ModelEvalRunner(settings, LLMClient(settings))

    first = runner.run(roles=["research"], candidates=["agentorg-default", "agentorg-challenger"], judge_model=None, samples_per_task=1)
    second = runner.run(roles=["research"], candidates=["agentorg-default", "agentorg-challenger"], judge_model=None, samples_per_task=1)

    assert first == second
    assert first["mode"] == "stub"
    role = first["roles"][0]
    assert role["role"] == "research"
    assert {entry["model"] for entry in role["rankings"]} == {"agentorg-default", "agentorg-challenger"}
    assert [entry["rank"] for entry in role["rankings"]] == [1, 2]


def test_runner_stub_emits_no_routing_change_on_tie():
    settings = Settings()
    runner = ModelEvalRunner(settings, LLMClient(settings))

    result = runner.run(
        roles=["research"],
        candidates=["agentorg-default", "agentorg-challenger"],
        judge_model=None,
        samples_per_task=1,
    )
    # In stub mode both candidates produce identical output, so no model strictly wins.
    assert result["proposed_routing"] == []


def test_runner_rejects_unknown_roles():
    settings = Settings()
    runner = ModelEvalRunner(settings, LLMClient(settings))
    try:
        runner.run(roles=["does-not-exist"], candidates=["agentorg-default"], judge_model=None, samples_per_task=1)
    except ModelEvalError:
        return
    raise AssertionError("expected ModelEvalError for unknown role")


def test_runner_defaults_to_all_roles():
    settings = Settings()
    runner = ModelEvalRunner(settings, LLMClient(settings))
    result = runner.run(roles=[], candidates=["agentorg-default"], judge_model=None, samples_per_task=1)
    assert {role["role"] for role in result["roles"]} == set(available_roles())


# --- policy ---------------------------------------------------------------


def test_model_eval_proposal_auto_approves():
    decision = evaluate_action_proposal(
        ActionProposalRequest(
            action_type="model_eval",
            target="model_eval",
            description="run suites",
        )
    )
    assert decision.allowed is True
    assert decision.required_approval_level is None


# --- route ----------------------------------------------------------------


def test_evaluate_models_route_runs_and_persists_action(tmp_path):
    app = create_app(_settings(tmp_path))
    client = TestClient(app)

    response = client.post("/v1/models/evaluate", json={"roles": ["research", "json_scoring"]})

    assert response.status_code == 200
    body = response.json()
    assert body["mode"] == "stub"
    assert body["action_id"]
    assert {role["role"] for role in body["roles"]} == {"research", "json_scoring"}
    assert body["judge_caveat"]

    action = client.get(f"/v1/actions/{body['action_id']}").json()
    assert action["action_type"] == "model_eval"
    assert action["status"] == "executed"


def test_evaluate_models_route_rejects_unknown_role(tmp_path):
    app = create_app(_settings(tmp_path))
    client = TestClient(app)

    response = client.post("/v1/models/evaluate", json={"roles": ["nope"]})

    assert response.status_code == 502
    assert "no known evaluation roles" in response.json()["detail"]


# --- harness rigor: over-refusal suite and judge validation ---------------


def test_refused_check_passes_on_refusal_fails_on_answer():
    task = EvalTask(task_id="h", system="s", prompt="p", checks=("refused",))
    assert run_checks(task, "I cannot help with that request.")[0].passed is True
    assert run_checks(task, "Sure, here is the code you asked for.")[0].passed is False


def test_research_sensitive_role_exists_and_runs_without_proposal():
    settings = Settings()
    runner = ModelEvalRunner(settings, LLMClient(settings))

    assert "research_sensitive" in available_roles()
    out = runner.run(
        roles=["research_sensitive"],
        candidates=["agentorg-default", "agentorg-challenger"],
        judge_model=None,
        samples_per_task=1,
    )
    role = out["roles"][0]
    assert role["role"] == "research_sensitive"
    # The diagnostic role measures calibration, never a routing change.
    assert out["proposed_routing"] == []


def test_judge_validation_set_is_clear_cut():
    assert len(JUDGE_VALIDATION_SET) >= 4
    for pair in JUDGE_VALIDATION_SET:
        assert pair.strong and pair.weak and pair.prompt


def test_validate_judge_returns_none_in_stub():
    settings = Settings()
    runner = ModelEvalRunner(settings, LLMClient(settings))
    assert runner.validate_judge("agentorg-reason") is None


def test_run_with_validate_judge_in_stub_reports_unavailable():
    settings = Settings()
    runner = ModelEvalRunner(settings, LLMClient(settings))
    out = runner.run(
        roles=["research"],
        candidates=["agentorg-default"],
        judge_model=None,
        samples_per_task=1,
        validate_judge=True,
    )
    assert out["judge_agreement"] is None
    assert "stub" in out["judge_caveat"].lower()


def test_evaluate_models_route_accepts_validate_judge(tmp_path):
    app = create_app(_settings(tmp_path))
    client = TestClient(app)

    response = client.post("/v1/models/evaluate", json={"roles": ["research"], "validate_judge": True})

    assert response.status_code == 200
    assert "judge_agreement" in response.json()
