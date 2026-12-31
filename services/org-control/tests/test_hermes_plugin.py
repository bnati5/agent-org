from __future__ import annotations

import importlib.util
import json
from pathlib import Path


PLUGIN_PATH = Path(__file__).resolve().parents[3] / "integrations" / "hermes" / "plugins" / "agent-org-control" / "__init__.py"


def load_plugin():
    spec = importlib.util.spec_from_file_location("agent_org_control_plugin", PLUGIN_PATH)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeResponse:
    def __init__(self, body: dict):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        return False

    def read(self):
        return json.dumps(self.body).encode("utf-8")


def make_urlopen_sequence(*bodies: dict):
    responses = iter(bodies)

    def fake_urlopen(request, timeout):
        return FakeResponse(next(responses))

    return fake_urlopen


def test_org_command_posts_to_org_control_and_drops_handoffs(monkeypatch):
    plugin = load_plugin()
    captured = {}

    def fake_urlopen(request, timeout):
        captured["url"] = request.full_url
        captured["timeout"] = timeout
        captured["headers"] = dict(request.header_items())
        captured["payload"] = json.loads(request.data.decode("utf-8"))
        return FakeResponse(
            {
                "request_id": "req-1",
                "final_response": "done",
                "manager": "executive_manager",
                "workers": [{"agent": "research_worker", "content": "researched", "model_used": "stub"}],
                "policy_decisions": [{"allowed": True, "reason": "ok", "required_approval_level": None}],
                "handoffs": [{"handoff_id": "secret-handoff"}],
            }
        )

    monkeypatch.setenv("AGENT_ORG_CONTROL_URL", "http://127.0.0.1:8000")
    monkeypatch.setenv("AGENT_ORG_CONTROL_TOKEN", "test-token")
    monkeypatch.setattr(plugin.urllib.request, "urlopen", fake_urlopen)

    output = plugin._handle_org_command("run a smoke test")

    assert captured["url"] == "http://127.0.0.1:8000/v1/org/request"
    assert captured["payload"]["message"] == "run a smoke test"
    assert captured["payload"]["source"] == "hermes_telegram"
    assert captured["headers"]["X-agent-org-token"] == "test-token"
    assert "req-1" in output
    assert "done" in output
    assert "secret-handoff" not in output


def test_agentorg_request_tool_returns_safe_json(monkeypatch):
    plugin = load_plugin()

    def fake_urlopen(request, timeout):
        return FakeResponse(
            {
                "request_id": "req-2",
                "final_response": "tool done",
                "manager": "executive_manager",
                "workers": [],
                "policy_decisions": [],
                "handoffs": [{"handoff_id": "hidden"}],
            }
        )

    monkeypatch.setattr(plugin.urllib.request, "urlopen", fake_urlopen)

    result = json.loads(plugin._handle_agentorg_request({"message": "hello"}))

    assert result["success"] is True
    assert result["response"]["request_id"] == "req-2"
    assert "handoffs" not in result["response"]


def test_telegram_tool_guard_blocks_non_org_tools():
    plugin = load_plugin()

    decision = plugin._block_non_org_tools_in_telegram(
        tool_name="terminal",
        args={"command": "pwd"},
        platform="telegram",
    )

    assert decision["action"] == "block"
    assert "org-control" in decision["message"]


def test_telegram_tool_guard_allows_agentorg_request():
    plugin = load_plugin()

    decision = plugin._block_non_org_tools_in_telegram(
        tool_name="agentorg_request",
        args={"message": "hello"},
        platform="telegram",
    )

    assert decision is None


def test_telegram_tool_guard_allows_agentorg_browse():
    plugin = load_plugin()

    decision = plugin._block_non_org_tools_in_telegram(
        tool_name="agentorg_browse",
        args={"url": "https://example.test/"},
        platform="telegram",
    )

    assert decision is None


def test_telegram_tool_guard_allows_agentorg_search():
    plugin = load_plugin()

    decision = plugin._block_non_org_tools_in_telegram(
        tool_name="agentorg_search",
        args={"query": "agent org"},
        platform="telegram",
    )

    assert decision is None


def test_telegram_tool_guard_allows_agentorg_extract():
    plugin = load_plugin()

    decision = plugin._block_non_org_tools_in_telegram(
        tool_name="agentorg_extract",
        args={"url": "https://example.test/"},
        platform="telegram",
    )

    assert decision is None


def test_telegram_tool_guard_allows_agentorg_workflow():
    plugin = load_plugin()

    decision = plugin._block_non_org_tools_in_telegram(
        tool_name="agentorg_workflow",
        args={"url": "https://example.test/", "steps": [{"action": "click", "selector": "button"}]},
        platform="telegram",
    )

    assert decision is None


def test_telegram_tool_guard_allows_agentorg_assist():
    plugin = load_plugin()

    decision = plugin._block_non_org_tools_in_telegram(
        tool_name="agentorg_assist",
        args={"task": "draft a reply"},
        platform="telegram",
    )

    assert decision is None


def test_telegram_tool_guard_allows_agentorg_maintenance():
    plugin = load_plugin()

    decision = plugin._block_non_org_tools_in_telegram(
        tool_name="agentorg_maintenance",
        args={},
        platform="telegram",
    )

    assert decision is None


def test_tool_guard_does_not_block_non_telegram_context():
    plugin = load_plugin()

    decision = plugin._block_non_org_tools_in_telegram(
        tool_name="terminal",
        args={"command": "pwd"},
        platform="cli",
    )

    assert decision is None


def test_register_includes_agentorg_browse_tool():
    plugin = load_plugin()
    tools = []

    class FakeContext:
        def register_tool(self, **kwargs):
            tools.append(kwargs)

        def register_command(self, *args, **kwargs):
            pass

        def register_hook(self, *args, **kwargs):
            pass

    plugin.register(FakeContext())

    browse = next(tool for tool in tools if tool["name"] == "agentorg_browse")
    assert browse["schema"]["parameters"]["required"] == ["url"]
    assert browse["handler"] is plugin._handle_agentorg_browse


def test_register_includes_agentorg_search_tool():
    plugin = load_plugin()
    tools = []

    class FakeContext:
        def register_tool(self, **kwargs):
            tools.append(kwargs)

        def register_command(self, *args, **kwargs):
            pass

        def register_hook(self, *args, **kwargs):
            pass

    plugin.register(FakeContext())

    search = next(tool for tool in tools if tool["name"] == "agentorg_search")
    assert search["schema"]["parameters"]["required"] == ["query"]
    assert search["handler"] is plugin._handle_agentorg_search


def test_register_includes_agentorg_extract_tool():
    plugin = load_plugin()
    tools = []

    class FakeContext:
        def register_tool(self, **kwargs):
            tools.append(kwargs)

        def register_command(self, *args, **kwargs):
            pass

        def register_hook(self, *args, **kwargs):
            pass

    plugin.register(FakeContext())

    extract = next(tool for tool in tools if tool["name"] == "agentorg_extract")
    assert extract["schema"]["parameters"]["required"] == ["url"]
    assert extract["handler"] is plugin._handle_agentorg_extract


def test_register_includes_agentorg_workflow_tool():
    plugin = load_plugin()
    tools = []

    class FakeContext:
        def register_tool(self, **kwargs):
            tools.append(kwargs)

        def register_command(self, *args, **kwargs):
            pass

        def register_hook(self, *args, **kwargs):
            pass

    plugin.register(FakeContext())

    workflow = next(tool for tool in tools if tool["name"] == "agentorg_workflow")
    assert workflow["schema"]["parameters"]["required"] == ["url", "steps"]
    assert workflow["handler"] is plugin._handle_agentorg_workflow


def test_register_includes_agentorg_assist_tool():
    plugin = load_plugin()
    tools = []

    class FakeContext:
        def register_tool(self, **kwargs):
            tools.append(kwargs)

        def register_command(self, *args, **kwargs):
            pass

        def register_hook(self, *args, **kwargs):
            pass

    plugin.register(FakeContext())

    assist = next(tool for tool in tools if tool["name"] == "agentorg_assist")
    assert assist["schema"]["parameters"]["required"] == ["task"]
    assert assist["handler"] is plugin._handle_agentorg_assist


def test_register_includes_agentorg_maintenance_tool():
    plugin = load_plugin()
    tools = []

    class FakeContext:
        def register_tool(self, **kwargs):
            tools.append(kwargs)

        def register_command(self, *args, **kwargs):
            pass

        def register_hook(self, *args, **kwargs):
            pass

    plugin.register(FakeContext())

    maintenance = next(tool for tool in tools if tool["name"] == "agentorg_maintenance")
    assert maintenance["schema"]["parameters"]["properties"]["run_review"]["type"] == "boolean"
    assert maintenance["handler"] is plugin._handle_agentorg_maintenance


def test_org_assist_command_posts_to_daily_assist(monkeypatch):
    plugin = load_plugin()
    captured = {}

    def fake_urlopen(request, timeout):
        captured["url"] = request.full_url
        captured["payload"] = json.loads(request.data.decode("utf-8"))
        return FakeResponse(
            {
                "request_id": "daily-req",
                "action_id": "daily-action",
                "task": "draft a reply",
                "summary": "Summarized.",
                "draft_reply": "Thanks for the update.",
                "key_points": ["Point one"],
                "open_questions": [],
                "next_actions": ["Review the draft."],
                "sources": [],
                "stages": [],
                "model_used": "stub",
                "truncated": False,
            }
        )

    monkeypatch.setattr(plugin.urllib.request, "urlopen", fake_urlopen)

    output = plugin._handle_org_command("assist draft a reply")

    assert captured["url"] == "http://127.0.0.1:8000/v1/daily/assist"
    assert captured["payload"]["task"] == "draft a reply"
    assert captured["payload"]["department"] == "daily_life"
    assert "daily-req" in output
    assert "Thanks for the update." in output


def test_org_maintenance_command_returns_latest_report(monkeypatch):
    plugin = load_plugin()
    captured = {}

    def fake_urlopen(request, timeout):
        captured["url"] = request.full_url
        return FakeResponse(
            {
                "report": {
                    "report_id": "maint-1",
                    "request_id": "req-maint",
                    "action_id": "action-maint",
                    "status": "degraded",
                    "summary": "Maintenance found one issue.",
                    "checks": [{"name": "pytest", "status": "passed", "summary": "tests passed"}],
                    "findings": [{"severity": "medium", "title": "Failed action", "summary": "one failed action"}],
                    "recommended_next_actions": ["Review failed action."],
                    "skill_proposals": [],
                }
            }
        )

    monkeypatch.setattr(plugin.urllib.request, "urlopen", fake_urlopen)

    output = plugin._handle_org_command("maintenance")

    assert captured["url"] == "http://127.0.0.1:8000/v1/maintenance/reports/latest"
    assert "maintenance: degraded" in output
    assert "Review failed action." in output


def test_agentorg_maintenance_tool_returns_bounded_redacted_json(monkeypatch):
    plugin = load_plugin()

    monkeypatch.setattr(
        plugin.urllib.request,
        "urlopen",
        lambda request, timeout: FakeResponse(
            {
                "report": {
                    "report_id": "maint-1",
                    "request_id": "req-maint",
                    "action_id": "action-maint",
                    "status": "passed",
                    "summary": "token=" + ("x" * 64),
                    "checks": [],
                    "findings": [],
                    "recommended_next_actions": [],
                    "skill_proposals": [],
                }
            }
        ),
    )

    result = json.loads(plugin._handle_agentorg_maintenance({}))
    dumped = json.dumps(result)

    assert result["success"] is True
    assert "[redacted]" in dumped
    assert "x" * 64 not in dumped


# Phase 0F: action approval command tests


_SAMPLE_PROPOSED_ACTION = {
    "action_id": "aaaaaaaa-0000-0000-0000-000000000001",
    "request_id": "req-phase0f",
    "created_at": "2026-05-17T00:00:00Z",
    "updated_at": "2026-05-17T00:00:00Z",
    "status": "proposed",
    "proposer": "hermes",
    "department": "phase0f",
    "action_type": "browser_read",
    "target": "agent-org://local-test-page",
    "description": "Read the local test page.",
    "risk": "low",
    "decision": {"allowed": True, "reason": "local browser-read test action is allowlisted", "required_approval_level": None},
    "payload": {},
    "result": None,
}

_SAMPLE_APPROVED_ACTION = {
    **_SAMPLE_PROPOSED_ACTION,
    "status": "approved",
    "decision": {"allowed": True, "reason": "approved via telegram", "required_approval_level": None},
}

_SAMPLE_AUTO_APPROVED_BROWSE_ACTION = {
    **_SAMPLE_APPROVED_ACTION,
    "action_id": "dddddddd-0000-0000-0000-000000000004",
    "target": "https://example.test/start",
    "description": "Read this URL through org-control.",
    "decision": {"allowed": True, "reason": "safe URL auto-approved", "required_approval_level": None},
}

_SAMPLE_EXECUTED_BROWSE_RESULT = {
    "action": {
        **_SAMPLE_AUTO_APPROVED_BROWSE_ACTION,
        "status": "executed",
    },
    "output": {
        "title": "Example Page",
        "text": "Readable page text",
        "final_url": "https://example.test/final",
    },
}

_SAMPLE_SEARCH_RESPONSE = {
    "request_id": "req-search",
    "action_id": "ffffffff-0000-0000-0000-000000000006",
    "query": "agent org local search",
    "results": [
        {
            "title": "Agent Org Search Result",
            "url": "https://example.test/search-result",
            "content": "Useful result snippet",
            "engine": "duckduckgo",
            "score": 1.0,
        }
    ],
    "truncated": False,
    "filtered_count": 0,
}

_SAMPLE_EXTRACT_RESPONSE = {
    "request_id": "req-extract",
    "action_id": "99999999-0000-0000-0000-000000000009",
    "title": "Extracted Page",
    "final_url": "https://example.test/extracted",
    "markdown": "# Extracted Page\n\nUseful markdown",
    "text": "Useful markdown",
    "links": [{"text": "Source", "url": "https://example.test/source"}],
    "metadata": {"description": "Extracted page"},
    "model_used": "none",
    "status_code": 200,
    "truncated": False,
}

_SAMPLE_EXECUTED_RESULT = {
    "action": {
        **_SAMPLE_APPROVED_ACTION,
        "status": "executed",
        "result": {"title": "Agent Org Local Test Page", "text": "This is a harmless local browser-read target for Phase 0E.", "url": "agent-org://local-test-page"},
    },
    "output": {
        "title": "Agent Org Local Test Page",
        "text": "This is a harmless local browser-read target for Phase 0E.",
        "url": "agent-org://local-test-page",
    },
}

_SAMPLE_MESSAGE_SEND_ACTION = {
    **_SAMPLE_PROPOSED_ACTION,
    "action_id": "bbbbbbbb-0000-0000-0000-000000000002",
    "action_type": "message_send",
    "target": "telegram:user",
    "risk": "medium",
    "decision": {"allowed": True, "reason": "message_send requires explicit human approval", "required_approval_level": "human"},
}

_SAMPLE_APPROVED_MESSAGE_SEND = {
    **_SAMPLE_MESSAGE_SEND_ACTION,
    "status": "approved",
    "decision": {"allowed": True, "reason": "approved via telegram", "required_approval_level": None},
}

_SAMPLE_WORKFLOW_ACTION = {
    **_SAMPLE_PROPOSED_ACTION,
    "action_id": "12121212-0000-0000-0000-000000000012",
    "request_id": "req-workflow",
    "action_type": "browser_workflow",
    "target": "https://example.test/form",
    "description": "Run supervised browser workflow with 2 steps from hermes_telegram.",
    "risk": "medium",
    "decision": {
        "allowed": True,
        "reason": "browser_workflow is supervised and requires human approval before bounded multi-step browser execution",
        "required_approval_level": "human",
    },
    "payload": {
        "steps": [
            {"action": "type", "selector": "#name", "text": "Nathy", "note": "Fill name."},
            {"action": "submit", "selector": "form", "note": "Submit form."},
        ],
        "include_screenshot": False,
    },
}

_SAMPLE_APPROVED_WORKFLOW_ACTION = {
    **_SAMPLE_WORKFLOW_ACTION,
    "status": "approved",
    "decision": {"allowed": True, "reason": "approved via telegram", "required_approval_level": None},
}

_SAMPLE_EXECUTED_WORKFLOW_RESULT = {
    "action": {
        **_SAMPLE_APPROVED_WORKFLOW_ACTION,
        "status": "executed",
        "result": {
            "title": "Workflow Done",
            "final_url": "https://example.test/done",
            "text": "Workflow completed.",
            "steps": [
                {
                    "index": 1,
                    "action": "type",
                    "selector": "#name",
                    "status": "completed",
                    "title": "Form",
                    "final_url": "https://example.test/form",
                },
                {
                    "index": 2,
                    "action": "submit",
                    "selector": "form",
                    "status": "completed",
                    "title": "Workflow Done",
                    "final_url": "https://example.test/done",
                },
            ],
        },
    },
    "output": {
        "title": "Workflow Done",
        "final_url": "https://example.test/done",
        "text": "Workflow completed.",
        "steps": [
            {
                "index": 1,
                "action": "type",
                "selector": "#name",
                "status": "completed",
                "title": "Form",
                "final_url": "https://example.test/form",
            },
            {
                "index": 2,
                "action": "submit",
                "selector": "form",
                "status": "completed",
                "title": "Workflow Done",
                "final_url": "https://example.test/done",
            },
        ],
    },
}


def test_org_propose_subcommand_creates_action(monkeypatch):
    plugin = load_plugin()
    captured = {}

    def fake_urlopen(request, timeout):
        captured["url"] = request.full_url
        captured["method"] = request.get_method()
        captured["payload"] = json.loads(request.data.decode("utf-8"))
        return FakeResponse(_SAMPLE_PROPOSED_ACTION)

    monkeypatch.setenv("AGENT_ORG_CONTROL_URL", "http://127.0.0.1:8000")
    monkeypatch.setattr(plugin.urllib.request, "urlopen", fake_urlopen)

    result = plugin._handle_org_command("propose browser_read agent-org://local-test-page Read the local test page.")

    assert captured["url"] == "http://127.0.0.1:8000/v1/actions/propose"
    assert captured["method"] == "POST"
    assert captured["payload"]["action_type"] == "browser_read"
    assert captured["payload"]["target"] == "agent-org://local-test-page"
    assert "proposed" in result
    assert "aaaaaaaa" in result


def test_org_propose_blocked_action_returns_reason(monkeypatch):
    plugin = load_plugin()
    blocked = {
        **_SAMPLE_PROPOSED_ACTION,
        "status": "blocked",
        "decision": {"allowed": False, "reason": "action type is not allowlisted", "required_approval_level": "org_control"},
    }

    monkeypatch.setattr(plugin.urllib.request, "urlopen", lambda req, timeout: FakeResponse(blocked))

    result = plugin._handle_org_command("propose wire_money bank Move funds.")

    assert "blocked" in result
    assert "allowlisted" in result


def test_org_propose_missing_args_returns_usage():
    plugin = load_plugin()

    result = plugin._handle_org_command("propose browser_read")

    assert "usage" in result.lower()


def test_org_workflow_subcommand_proposes_without_execution(monkeypatch):
    plugin = load_plugin()
    captured = {}

    def fake_urlopen(request, timeout):
        captured["url"] = request.full_url
        captured["method"] = request.get_method()
        captured["payload"] = json.loads(request.data.decode("utf-8"))
        return FakeResponse(_SAMPLE_WORKFLOW_ACTION)

    monkeypatch.setattr(plugin.urllib.request, "urlopen", fake_urlopen)

    result = plugin._handle_org_command(
        'workflow https://example.test/form [{"action":"type","selector":"#name","text":"Nathy"},{"action":"submit","selector":"form"}]'
    )

    assert captured["url"] == "http://127.0.0.1:8000/v1/browser/workflow"
    assert captured["method"] == "POST"
    assert captured["payload"]["url"] == "https://example.test/form"
    assert captured["payload"]["steps"][0]["action"] == "type"
    assert "proposed [12121212]" in result
    assert "/org approve 12121212-0000-0000-0000-000000000012" in result
    assert "/org execute 12121212-0000-0000-0000-000000000012" in result


_SAMPLE_ACCOUNT_CREATE_ACTION = {
    **_SAMPLE_PROPOSED_ACTION,
    "action_id": "13131313-0000-0000-0000-000000000013",
    "request_id": "req-account-create",
    "action_type": "account_create",
    "target": "https://site.example/signup",
    "description": "Create an account on the owner's behalf (human-approved signup).",
    "risk": "medium",
    "decision": {
        "allowed": True,
        "reason": "account_create is identity-binding and requires explicit human approval before execution",
        "required_approval_level": "human",
    },
    "payload": {
        "steps": [
            {"action": "type", "selector": "#email", "text": "me@example.com"},
            {"action": "type", "selector": "#password", "env_var": "[redacted]", "note": "password"},
            {"action": "human", "reason": "complete the captcha and verify email"},
        ]
    },
}


def test_org_signup_subcommand_proposes_account_create_and_passes_env_ref(monkeypatch):
    plugin = load_plugin()
    captured = {}

    def fake_urlopen(request, timeout):
        captured["url"] = request.full_url
        captured["payload"] = json.loads(request.data.decode("utf-8"))
        return FakeResponse(_SAMPLE_ACCOUNT_CREATE_ACTION)

    monkeypatch.setattr(plugin.urllib.request, "urlopen", fake_urlopen)

    result = plugin._handle_org_command(
        'signup https://site.example/signup '
        '[{"action":"type","selector":"#email","text":"me@example.com"},'
        '{"action":"type","selector":"#password","env_var":"SIGNUP_PASSWORD"},'
        '{"action":"human","reason":"complete the captcha"}]'
    )

    assert captured["url"] == "http://127.0.0.1:8000/v1/actions/propose"
    assert captured["payload"]["action_type"] == "account_create"
    assert captured["payload"]["target"] == "https://site.example/signup"
    # The credential travels as an env-var NAME, never an inlined secret.
    steps = captured["payload"]["payload"]["steps"]
    assert steps[1]["env_var"] == "SIGNUP_PASSWORD"
    assert "text" not in steps[1]
    assert steps[2]["action"] == "human"
    assert "proposed [13131313]" in result
    assert "do not solve CAPTCHAs" in result
    assert "/org approve 13131313-0000-0000-0000-000000000013" in result


def test_org_signup_subcommand_rejects_inlined_secret_as_env_ref(monkeypatch):
    plugin = load_plugin()

    def fake_urlopen(request, timeout):  # pragma: no cover - must not be called
        raise AssertionError("a malformed signup must never reach org-control")

    monkeypatch.setattr(plugin.urllib.request, "urlopen", fake_urlopen)

    result = plugin._handle_org_command(
        'signup https://site.example/signup '
        '[{"action":"type","selector":"#password","env_var":"hunter2-actual-secret"}]'
    )
    assert "signup failed" in result
    assert "environment variable name" in result


def test_agentorg_workflow_tool_returns_bounded_proposal(monkeypatch):
    plugin = load_plugin()

    monkeypatch.setattr(plugin.urllib.request, "urlopen", lambda req, timeout: FakeResponse(_SAMPLE_WORKFLOW_ACTION))

    result = json.loads(
        plugin._handle_agentorg_workflow(
            {
                "url": "https://example.test/form",
                "steps": [{"action": "click", "selector": "button", "note": "Open form."}],
            }
        )
    )

    assert result["success"] is True
    assert result["response"]["action_id"] == "12121212-0000-0000-0000-000000000012"
    assert result["response"]["steps"][0]["selector"] == "#name"


def test_org_browse_subcommand_executes_auto_approved_browser_read(monkeypatch):
    plugin = load_plugin()
    captured = []

    def fake_urlopen(request, timeout):
        captured.append(
            {
                "url": request.full_url,
                "payload": json.loads(request.data.decode("utf-8")),
            }
        )
        if request.full_url.endswith("/v1/actions/propose"):
            return FakeResponse(_SAMPLE_AUTO_APPROVED_BROWSE_ACTION)
        return FakeResponse(_SAMPLE_EXECUTED_BROWSE_RESULT)

    monkeypatch.setattr(plugin.urllib.request, "urlopen", fake_urlopen)

    result = plugin._handle_org_command("browse https://example.test/start")

    assert [call["url"] for call in captured] == [
        "http://127.0.0.1:8000/v1/actions/propose",
        "http://127.0.0.1:8000/v1/actions/dddddddd-0000-0000-0000-000000000004/execute",
    ]
    assert captured[0]["payload"]["action_type"] == "browser_read"
    assert captured[0]["payload"]["target"] == "https://example.test/start"
    assert captured[1]["payload"] == {"actor": "hermes"}
    assert "title: Example Page" in result
    assert "final_url: https://example.test/final" in result
    assert "Readable page text" in result


def test_org_browse_subcommand_leaves_non_auto_approved_action_pending(monkeypatch):
    plugin = load_plugin()
    calls = []

    def fake_urlopen(request, timeout):
        calls.append(request.full_url)
        return FakeResponse(
            {
                **_SAMPLE_PROPOSED_ACTION,
                "action_id": "eeeeeeee-0000-0000-0000-000000000005",
                "target": "https://example.test/review",
                "decision": {
                    "allowed": True,
                    "reason": "browser read requires supervised approval",
                    "required_approval_level": "human",
                },
            }
        )

    monkeypatch.setattr(plugin.urllib.request, "urlopen", fake_urlopen)

    result = plugin._handle_org_command("browse https://example.test/review")

    assert calls == ["http://127.0.0.1:8000/v1/actions/propose"]
    assert "browse proposed [eeeeeeee]" in result
    assert "status: proposed" in result
    assert "/org approve eeeeeeee-0000-0000-0000-000000000005" in result


def test_agentorg_browse_tool_returns_bounded_redacted_output(monkeypatch):
    plugin = load_plugin()
    long_secret_text = f"token={'x' * 64} {'a' * (plugin.SAFE_BROWSE_TEXT_LIMIT + 20)}"
    executed = {
        **_SAMPLE_EXECUTED_BROWSE_RESULT,
        "output": {
            "title": f"password={'y' * 64}",
            "text": long_secret_text,
            "url": f"https://example.test/final?api_key={'z' * 64}",
        },
    }
    monkeypatch.setattr(
        plugin.urllib.request,
        "urlopen",
        make_urlopen_sequence(_SAMPLE_AUTO_APPROVED_BROWSE_ACTION, executed),
    )

    result = json.loads(plugin._handle_agentorg_browse({"url": "https://example.test/start"}))
    output = result["response"]["output"]

    assert result["success"] is True
    assert output["title"] == "[redacted]"
    assert output["final_url"] == "https://example.test/final?[redacted]"
    assert output["text"].startswith("[redacted] ")
    assert output["text"].endswith("...")
    assert len(output["text"]) == plugin.SAFE_BROWSE_TEXT_LIMIT
    assert "x" * 64 not in json.dumps(result)
    assert "y" * 64 not in json.dumps(result)
    assert "z" * 64 not in json.dumps(result)


def test_org_search_subcommand_calls_search_endpoint(monkeypatch):
    plugin = load_plugin()
    captured = {}

    def fake_urlopen(request, timeout):
        captured["url"] = request.full_url
        captured["method"] = request.get_method()
        captured["payload"] = json.loads(request.data.decode("utf-8"))
        return FakeResponse(_SAMPLE_SEARCH_RESPONSE)

    monkeypatch.setattr(plugin.urllib.request, "urlopen", fake_urlopen)

    result = plugin._handle_org_command("search agent org local search")

    assert captured["url"] == "http://127.0.0.1:8000/v1/search"
    assert captured["method"] == "POST"
    assert captured["payload"]["query"] == "agent org local search"
    assert "request_id: req-search" in result
    assert "Agent Org Search Result" in result
    assert "https://example.test/search-result" in result


def test_org_extract_subcommand_calls_extract_endpoint(monkeypatch):
    plugin = load_plugin()
    captured = {}

    def fake_urlopen(request, timeout):
        captured["url"] = request.full_url
        captured["method"] = request.get_method()
        captured["payload"] = json.loads(request.data.decode("utf-8"))
        return FakeResponse(_SAMPLE_EXTRACT_RESPONSE)

    monkeypatch.setattr(plugin.urllib.request, "urlopen", fake_urlopen)

    result = plugin._handle_org_command("extract https://example.test/extracted")

    assert captured["url"] == "http://127.0.0.1:8000/v1/browser/extract"
    assert captured["method"] == "POST"
    assert captured["payload"]["url"] == "https://example.test/extracted"
    assert "request_id: req-extract" in result
    assert "Extracted Page" in result
    assert "Useful markdown" in result
    assert "https://example.test/source" in result


def test_agentorg_search_tool_returns_bounded_redacted_output(monkeypatch):
    plugin = load_plugin()
    secret_response = {
        **_SAMPLE_SEARCH_RESPONSE,
        "query": "token=" + ("x" * 64),
        "results": [
            {
                "title": "password=" + ("y" * 64),
                "url": "https://example.test/?api_key=" + ("z" * 64),
                "content": "token=" + ("a" * 64),
                "engine": "duckduckgo",
            }
        ],
    }
    monkeypatch.setattr(plugin.urllib.request, "urlopen", lambda request, timeout: FakeResponse(secret_response))

    result = json.loads(plugin._handle_agentorg_search({"query": "agent org"}))
    dumped = json.dumps(result)

    assert result["success"] is True
    assert "[redacted]" in dumped
    assert "x" * 64 not in dumped
    assert "y" * 64 not in dumped
    assert "z" * 64 not in dumped
    assert "a" * 64 not in dumped


def test_agentorg_extract_tool_returns_bounded_redacted_output(monkeypatch):
    plugin = load_plugin()
    secret_response = {
        **_SAMPLE_EXTRACT_RESPONSE,
        "title": "password=" + ("y" * 64),
        "final_url": "https://example.test/?api_key=" + ("z" * 64),
        "markdown": "token=" + ("a" * 64) + " " + ("m" * (plugin.SAFE_EXTRACT_MARKDOWN_LIMIT + 20)),
        "links": [{"text": "secret=" + ("b" * 64), "url": "https://example.test/source?token=" + ("c" * 64)}],
    }
    monkeypatch.setattr(plugin.urllib.request, "urlopen", lambda request, timeout: FakeResponse(secret_response))

    result = json.loads(plugin._handle_agentorg_extract({"url": "https://example.test/extracted"}))
    dumped = json.dumps(result)

    assert result["success"] is True
    assert "[redacted]" in dumped
    assert result["response"]["markdown"].endswith("...")
    assert len(result["response"]["markdown"]) == plugin.SAFE_EXTRACT_MARKDOWN_LIMIT
    assert "a" * 64 not in dumped
    assert "b" * 64 not in dumped
    assert "c" * 64 not in dumped
    assert "y" * 64 not in dumped
    assert "z" * 64 not in dumped


def test_org_search_subcommand_returns_usage_without_query():
    plugin = load_plugin()

    result = plugin._handle_org_command("search")

    assert "usage: /org search <query>" in result


def test_org_extract_subcommand_returns_usage_without_url():
    plugin = load_plugin()

    result = plugin._handle_org_command("extract")

    assert "usage: /org extract <url>" in result


def test_org_browse_subcommand_formats_browser_worker_error_safely(monkeypatch):
    plugin = load_plugin()
    executed = {
        **_SAMPLE_EXECUTED_BROWSE_RESULT,
        "action": _SAMPLE_AUTO_APPROVED_BROWSE_ACTION,
        "output": {"error": f"token={'x' * 64} worker unavailable"},
    }
    monkeypatch.setattr(
        plugin.urllib.request,
        "urlopen",
        make_urlopen_sequence(_SAMPLE_AUTO_APPROVED_BROWSE_ACTION, executed),
    )

    result = plugin._handle_org_command("browse https://example.test/start")

    assert result == "browse failed: [redacted] worker unavailable"


def test_org_browse_subcommand_returns_usage_without_url():
    plugin = load_plugin()

    result = plugin._handle_org_command("browse")

    assert "usage: /org browse <url>" in result


def test_org_remember_subcommand_stores_shared_memory(monkeypatch):
    plugin = load_plugin()
    captured = {}

    def fake_urlopen(request, timeout):
        captured["url"] = request.full_url
        captured["payload"] = json.loads(request.data.decode("utf-8"))
        return FakeResponse(
            {
                "request_id": "req-memory",
                "stored": True,
                "reason": "memory entry stored",
                "entry": {"target": "user", "content": "I prefer concise updates"},
            }
        )

    monkeypatch.setattr(plugin.urllib.request, "urlopen", fake_urlopen)

    result = plugin._handle_org_command("remember I prefer concise updates")

    assert captured["url"].endswith("/v1/memory/remember")
    assert captured["payload"]["target"] == "user"
    assert "remembered" in result


def test_org_memories_subcommand_lists_shared_memory(monkeypatch):
    plugin = load_plugin()

    monkeypatch.setattr(
        plugin.urllib.request,
        "urlopen",
        lambda request, timeout: FakeResponse(
            {"entries": [{"target": "user", "content": "I prefer concise updates"}]}
        ),
    )

    result = plugin._handle_org_command("memories")

    assert "shared memories" in result
    assert "I prefer concise updates" in result


def test_org_actions_subcommand_lists_pending_proposed(monkeypatch):
    plugin = load_plugin()

    list_response = {
        "actions": [
            _SAMPLE_PROPOSED_ACTION,
            {**_SAMPLE_PROPOSED_ACTION, "action_id": "cccccccc-0000-0000-0000-000000000003", "status": "executed"},
        ]
    }

    monkeypatch.setattr(plugin.urllib.request, "urlopen", lambda req, timeout: FakeResponse(list_response))

    result = plugin._handle_org_command("actions")

    assert "aaaaaaaa" in result
    assert "cccccccc" not in result
    assert "pending" in result


def test_org_approve_subcommand_approves_and_executes_browser_read(monkeypatch):
    plugin = load_plugin()
    captured_urls = []

    def fake_urlopen(request, timeout):
        captured_urls.append(request.full_url)
        if "approve" in request.full_url:
            return FakeResponse(_SAMPLE_APPROVED_ACTION)
        return FakeResponse(_SAMPLE_EXECUTED_RESULT)

    monkeypatch.setenv("AGENT_ORG_CONTROL_HUMAN_TOKEN", "human-secret")
    monkeypatch.setattr(plugin.urllib.request, "urlopen", fake_urlopen)

    result = plugin._handle_org_command("approve aaaaaaaa-0000-0000-0000-000000000001")

    assert any("approve" in u for u in captured_urls)
    assert any("execute" in u for u in captured_urls)
    assert "Agent Org Local Test Page" in result


def test_org_approve_subcommand_ignores_pasted_helper_text(monkeypatch):
    plugin = load_plugin()
    captured_urls = []

    def fake_urlopen(request, timeout):
        captured_urls.append(request.full_url)
        if "approve" in request.full_url:
            return FakeResponse(_SAMPLE_APPROVED_ACTION)
        return FakeResponse(_SAMPLE_EXECUTED_RESULT)

    monkeypatch.setenv("AGENT_ORG_CONTROL_HUMAN_TOKEN", "human-secret")
    monkeypatch.setattr(plugin.urllib.request, "urlopen", fake_urlopen)

    result = plugin._handle_org_command("approve aaaaaaaa-0000-0000-0000-000000000001 to execute")

    assert any("approve" in u for u in captured_urls)
    assert "Agent Org Local Test Page" in result


_SAMPLE_PAUSED_SIGNUP = {
    "action": {
        **_SAMPLE_PROPOSED_ACTION,
        "action_id": "13131313-0000-0000-0000-000000000013",
        "action_type": "account_create",
        "status": "awaiting_human",
        "target": "https://site.example/signup",
    },
    "output": {
        "status": "awaiting_human",
        "pause_kind": "human",
        "awaiting": "complete the CAPTCHA and email verification",
        "note": "I filled what I safely could and paused with the browser open.",
        "resume_index": 2,
        "screenshot_available": True,
    },
}

_SAMPLE_RESUMED_SIGNUP = {
    "action": {**_SAMPLE_PAUSED_SIGNUP["action"], "status": "executed"},
    "output": {"status": "completed", "filled_steps": 3},
}


def test_org_resume_subcommand_sends_human_token_and_renders_paused_then_done(monkeypatch):
    plugin = load_plugin()
    captured = {}

    def fake_urlopen(request, timeout):
        captured["url"] = request.full_url
        captured["headers"] = dict(request.header_items())
        return FakeResponse(_SAMPLE_RESUMED_SIGNUP)

    monkeypatch.setenv("AGENT_ORG_CONTROL_HUMAN_TOKEN", "human-secret")
    monkeypatch.setattr(plugin.urllib.request, "urlopen", fake_urlopen)

    result = plugin._handle_org_command("resume 13131313-0000-0000-0000-000000000013")

    assert captured["url"].endswith("/v1/actions/13131313-0000-0000-0000-000000000013/resume")
    assert captured["headers"]["X-agent-org-human-token"] == "human-secret"
    assert "executed [13131313]" in result


def test_paused_signup_execute_formats_a_resume_prompt():
    plugin = load_plugin()
    rendered = plugin._format_execute_response(_SAMPLE_PAUSED_SIGNUP)
    assert "paused [13131313]" in rendered
    assert "awaiting: complete the CAPTCHA" in rendered
    assert "/org resume 13131313-0000-0000-0000-000000000013" in rendered


def test_org_tasks_lists_the_human_queue_with_clearing_commands(monkeypatch):
    plugin = load_plugin()
    queue = {
        "items": [
            {
                "action_id": "13131313-0000-0000-0000-000000000013",
                "action_type": "account_create",
                "department": "accounts",
                "status": "awaiting_human",
                "target": "https://site.example/signup",
                "needs": "resume",
                "awaiting": "complete the CAPTCHA and email verification",
                "updated_at": "2026-06-12T10:00:00Z",
            },
            {
                "action_id": "14141414-0000-0000-0000-000000000014",
                "action_type": "browser_workflow",
                "department": "browser",
                "status": "proposed",
                "target": "https://example.test/form",
                "needs": "approve",
                "awaiting": "",
                "updated_at": "2026-06-12T09:00:00Z",
            },
        ]
    }
    monkeypatch.setattr(plugin.urllib.request, "urlopen", lambda req, timeout: FakeResponse(queue))

    result = plugin._handle_org_command("tasks")

    assert "your task queue (2)" in result
    assert "/org resume 13131313-0000-0000-0000-000000000013" in result
    assert "/org approve 14141414-0000-0000-0000-000000000014" in result
    assert "waiting on: complete the CAPTCHA" in result


def test_org_tasks_reports_empty_queue(monkeypatch):
    plugin = load_plugin()
    monkeypatch.setattr(plugin.urllib.request, "urlopen", lambda req, timeout: FakeResponse({"items": []}))
    assert "empty" in plugin._handle_org_command("tasks")


def test_org_resume_requires_human_token(monkeypatch):
    plugin = load_plugin()
    monkeypatch.delenv("AGENT_ORG_CONTROL_HUMAN_TOKEN", raising=False)

    def fake_urlopen(request, timeout):  # pragma: no cover - must not be called
        raise AssertionError("resume must not call org-control without the human token")

    monkeypatch.setattr(plugin.urllib.request, "urlopen", fake_urlopen)
    result = plugin._handle_org_command("resume 13131313-0000-0000-0000-000000000013")
    assert "not configured" in result


def test_org_approve_subcommand_accepts_short_action_id(monkeypatch):
    plugin = load_plugin()
    captured_urls = []

    def fake_urlopen(request, timeout):
        captured_urls.append(request.full_url)
        if request.full_url.endswith("/v1/actions"):
            return FakeResponse({"actions": [_SAMPLE_PROPOSED_ACTION]})
        if "approve" in request.full_url:
            return FakeResponse(_SAMPLE_APPROVED_ACTION)
        return FakeResponse(_SAMPLE_EXECUTED_RESULT)

    monkeypatch.setenv("AGENT_ORG_CONTROL_HUMAN_TOKEN", "human-secret")
    monkeypatch.setattr(plugin.urllib.request, "urlopen", fake_urlopen)

    result = plugin._handle_org_command("approve aaaaaaaa")

    assert any(u.endswith("/v1/actions") for u in captured_urls)
    assert any("approve" in u for u in captured_urls)
    assert "Agent Org Local Test Page" in result


def test_org_approve_subcommand_does_not_execute_browser_workflow(monkeypatch):
    plugin = load_plugin()
    captured_urls = []

    def fake_urlopen(request, timeout):
        captured_urls.append(request.full_url)
        if request.full_url.endswith("/v1/actions"):
            return FakeResponse({"actions": [_SAMPLE_WORKFLOW_ACTION]})
        if "approve" in request.full_url:
            return FakeResponse(_SAMPLE_APPROVED_WORKFLOW_ACTION)
        raise AssertionError(f"unexpected URL {request.full_url}")

    monkeypatch.setenv("AGENT_ORG_CONTROL_HUMAN_TOKEN", "human-secret")
    monkeypatch.setattr(plugin.urllib.request, "urlopen", fake_urlopen)

    result = plugin._handle_org_command("approve 12121212")

    assert any(u.endswith("/v1/actions") for u in captured_urls)
    assert any("approve" in u for u in captured_urls)
    assert not any("execute" in u for u in captured_urls)
    assert "approved [12121212] browser_workflow" in result
    assert "/org execute 12121212-0000-0000-0000-000000000012" in result


def test_org_execute_subcommand_runs_approved_workflow(monkeypatch):
    plugin = load_plugin()
    captured_urls = []

    def fake_urlopen(request, timeout):
        captured_urls.append(request.full_url)
        if request.full_url.endswith("/v1/actions"):
            return FakeResponse({"actions": [_SAMPLE_APPROVED_WORKFLOW_ACTION]})
        if "execute" in request.full_url:
            return FakeResponse(_SAMPLE_EXECUTED_WORKFLOW_RESULT)
        raise AssertionError(f"unexpected URL {request.full_url}")

    monkeypatch.setattr(plugin.urllib.request, "urlopen", fake_urlopen)

    result = plugin._handle_org_command("execute 12121212")

    assert any(u.endswith("/v1/actions") for u in captured_urls)
    assert any("execute" in u for u in captured_urls)
    assert "executed [12121212] browser_workflow" in result
    assert "Workflow Done" in result
    assert "#name completed" in result


def test_org_deny_subcommand_rejects_action(monkeypatch):
    plugin = load_plugin()

    def fake_urlopen(request, timeout):
        assert "reject" in request.full_url
        rejected = {**_SAMPLE_PROPOSED_ACTION, "status": "rejected"}
        return FakeResponse(rejected)

    monkeypatch.setattr(plugin.urllib.request, "urlopen", fake_urlopen)

    result = plugin._handle_org_command("deny aaaaaaaa-0000-0000-0000-000000000001")

    assert "denied" in result
    assert "rejected" in result


def test_org_deny_subcommand_accepts_short_action_id(monkeypatch):
    plugin = load_plugin()
    captured_urls = []

    def fake_urlopen(request, timeout):
        captured_urls.append(request.full_url)
        if request.full_url.endswith("/v1/actions"):
            return FakeResponse({"actions": [_SAMPLE_PROPOSED_ACTION]})
        assert "reject" in request.full_url
        rejected = {**_SAMPLE_PROPOSED_ACTION, "status": "rejected"}
        return FakeResponse(rejected)

    monkeypatch.setattr(plugin.urllib.request, "urlopen", fake_urlopen)

    result = plugin._handle_org_command("deny aaaaaaaa")

    assert any(u.endswith("/v1/actions") for u in captured_urls)
    assert "denied" in result


def test_actions_command_lists_pending_proposed(monkeypatch):
    plugin = load_plugin()

    list_response = {
        "actions": [
            _SAMPLE_PROPOSED_ACTION,
            {**_SAMPLE_PROPOSED_ACTION, "action_id": "cccccccc-0000-0000-0000-000000000003", "status": "executed"},
        ]
    }

    monkeypatch.setenv("AGENT_ORG_CONTROL_URL", "http://127.0.0.1:8000")
    monkeypatch.setattr(plugin.urllib.request, "urlopen", lambda req, timeout: FakeResponse(list_response))

    result = plugin._handle_actions_command("")

    assert "aaaaaaaa" in result
    assert "cccccccc" not in result
    assert "pending" in result
    assert "browser_read" in result


def test_actions_command_returns_empty_message_when_none_pending(monkeypatch):
    plugin = load_plugin()

    list_response = {
        "actions": [
            {**_SAMPLE_PROPOSED_ACTION, "status": "executed"},
        ]
    }

    monkeypatch.setattr(plugin.urllib.request, "urlopen", lambda req, timeout: FakeResponse(list_response))

    result = plugin._handle_actions_command("")

    assert "no pending" in result


def test_approve_command_approves_and_executes_browser_read(monkeypatch):
    plugin = load_plugin()
    captured_urls = []

    def fake_urlopen(request, timeout):
        captured_urls.append(request.full_url)
        if "approve" in request.full_url:
            return FakeResponse(_SAMPLE_APPROVED_ACTION)
        return FakeResponse(_SAMPLE_EXECUTED_RESULT)

    monkeypatch.setenv("AGENT_ORG_CONTROL_URL", "http://127.0.0.1:8000")
    monkeypatch.setenv("AGENT_ORG_CONTROL_HUMAN_TOKEN", "human-secret")
    monkeypatch.setattr(plugin.urllib.request, "urlopen", fake_urlopen)

    result = plugin._handle_approve_command("aaaaaaaa-0000-0000-0000-000000000001")

    assert any("approve" in u for u in captured_urls)
    assert any("execute" in u for u in captured_urls)
    assert "Agent Org Local Test Page" in result
    assert "harmless" in result


def test_approve_command_sends_human_token_header(monkeypatch):
    plugin = load_plugin()
    captured_headers = {}

    def fake_urlopen(request, timeout):
        captured_headers.update(dict(request.header_items()))
        if "approve" in request.full_url:
            return FakeResponse(_SAMPLE_APPROVED_ACTION)
        return FakeResponse(_SAMPLE_EXECUTED_RESULT)

    monkeypatch.setenv("AGENT_ORG_CONTROL_HUMAN_TOKEN", "my-human-token")
    monkeypatch.setenv("AGENT_ORG_CONTROL_TOKEN", "my-gateway-token")
    monkeypatch.setattr(plugin.urllib.request, "urlopen", fake_urlopen)

    plugin._handle_approve_command("aaaaaaaa-0000-0000-0000-000000000001")

    header_keys_lower = {k.lower() for k in captured_headers}
    assert "x-agent-org-human-token" in header_keys_lower
    assert "x-agent-org-token" in header_keys_lower


def test_approve_command_short_id_not_found_gives_next_step(monkeypatch):
    plugin = load_plugin()

    monkeypatch.setenv("AGENT_ORG_CONTROL_HUMAN_TOKEN", "human-secret")
    monkeypatch.setattr(plugin.urllib.request, "urlopen", lambda req, timeout: FakeResponse({"actions": []}))

    result = plugin._handle_approve_command("ffffffff")

    assert "not found" in result
    assert "/org actions" in result


def test_approve_command_short_id_ambiguous_requires_full_uuid(monkeypatch):
    plugin = load_plugin()
    action_1 = {**_SAMPLE_PROPOSED_ACTION, "action_id": "aaaaaaaa-0000-0000-0000-000000000001"}
    action_2 = {**_SAMPLE_PROPOSED_ACTION, "action_id": "aaaaaaaa-1111-1111-1111-111111111111"}

    monkeypatch.setenv("AGENT_ORG_CONTROL_HUMAN_TOKEN", "human-secret")
    monkeypatch.setattr(plugin.urllib.request, "urlopen", lambda req, timeout: FakeResponse({"actions": [action_1, action_2]}))

    result = plugin._handle_approve_command("aaaaaaaa")

    assert "more than one" in result
    assert "full UUID" in result


def test_approve_command_records_approval_for_high_risk_action(monkeypatch):
    plugin = load_plugin()
    captured_urls = []

    def fake_urlopen(request, timeout):
        captured_urls.append(request.full_url)
        return FakeResponse(_SAMPLE_APPROVED_MESSAGE_SEND)

    monkeypatch.setenv("AGENT_ORG_CONTROL_HUMAN_TOKEN", "human-secret")
    monkeypatch.setattr(plugin.urllib.request, "urlopen", fake_urlopen)

    result = plugin._handle_approve_command("bbbbbbbb-0000-0000-0000-000000000002")

    assert len(captured_urls) == 1
    assert "approved" in result
    assert "no executor" in result


def test_approve_command_fails_gracefully_without_human_token(monkeypatch):
    plugin = load_plugin()

    monkeypatch.delenv("AGENT_ORG_CONTROL_HUMAN_TOKEN", raising=False)

    result = plugin._handle_approve_command("aaaaaaaa-0000-0000-0000-000000000001")

    assert "Approval is not configured" in result
    assert "local token setup script" in result


def test_approve_command_returns_usage_when_no_action_id():
    plugin = load_plugin()

    result = plugin._handle_approve_command("")

    assert "usage" in result.lower()


def test_approve_command_returns_block_reason_when_approve_fails(monkeypatch):
    plugin = load_plugin()
    rejected_approval = {
        **_SAMPLE_PROPOSED_ACTION,
        "status": "proposed",
        "decision": {"allowed": False, "reason": "cannot approve action with status executed", "required_approval_level": "human"},
    }

    monkeypatch.setenv("AGENT_ORG_CONTROL_HUMAN_TOKEN", "human-secret")
    monkeypatch.setattr(plugin.urllib.request, "urlopen", lambda req, timeout: FakeResponse(rejected_approval))

    result = plugin._handle_approve_command("aaaaaaaa-0000-0000-0000-000000000001")

    assert "blocked" in result
    assert "cannot approve" in result


def test_deny_command_rejects_action(monkeypatch):
    plugin = load_plugin()
    monkeypatch.setenv("AGENT_ORG_CONTROL_HUMAN_TOKEN", "human-test")
    captured = {}

    def fake_urlopen(request, timeout):
        captured["token"] = request.get_header("X-agent-org-human-token")
        captured["url"] = request.full_url
        captured["method"] = request.get_method()
        captured["payload"] = json.loads(request.data.decode("utf-8"))
        rejected = {**_SAMPLE_PROPOSED_ACTION, "status": "rejected"}
        return FakeResponse(rejected)

    monkeypatch.setenv("AGENT_ORG_CONTROL_URL", "http://127.0.0.1:8000")
    monkeypatch.setattr(plugin.urllib.request, "urlopen", fake_urlopen)

    result = plugin._handle_deny_command("aaaaaaaa-0000-0000-0000-000000000001")

    assert "reject" in captured["url"]
    assert captured["token"] == "human-test"
    assert captured["payload"]["actor"] == "human"
    assert captured["payload"]["reason"] == "denied via telegram"
    assert "denied" in result
    assert "rejected" in result


def test_deny_command_returns_usage_when_no_action_id():
    plugin = load_plugin()

    result = plugin._handle_deny_command("")

    assert "usage" in result.lower()


def test_approve_command_rejects_non_uuid_action_id():
    plugin = load_plugin()

    for bad_id in ("../v1/org/request", "not-a-uuid", "'; DROP TABLE actions; --"):
        result = plugin._handle_approve_command(bad_id)
        assert "usage" in result.lower(), f"expected usage error for bad_id={bad_id!r}"


def test_deny_command_rejects_non_uuid_action_id():
    plugin = load_plugin()

    for bad_id in ("../v1/org/request", "not-a-uuid"):
        result = plugin._handle_deny_command(bad_id)
        assert "usage" in result.lower(), f"expected usage error for bad_id={bad_id!r}"


def test_full_propose_list_approve_execute_cycle(monkeypatch):
    plugin = load_plugin()

    list_response = {"actions": [_SAMPLE_PROPOSED_ACTION]}
    action_id = _SAMPLE_PROPOSED_ACTION["action_id"]
    call_log = []

    def fake_urlopen(request, timeout):
        url = request.full_url
        call_log.append(url)
        if url.endswith("/v1/actions/propose"):
            return FakeResponse(_SAMPLE_PROPOSED_ACTION)
        if url.endswith("/v1/actions"):
            return FakeResponse(list_response)
        if "approve" in url:
            return FakeResponse(_SAMPLE_APPROVED_ACTION)
        if "execute" in url:
            return FakeResponse(_SAMPLE_EXECUTED_RESULT)
        raise RuntimeError(f"unexpected url: {url}")

    monkeypatch.setenv("AGENT_ORG_CONTROL_URL", "http://127.0.0.1:8000")
    monkeypatch.setenv("AGENT_ORG_CONTROL_HUMAN_TOKEN", "human-secret")
    monkeypatch.setattr(plugin.urllib.request, "urlopen", fake_urlopen)

    propose_result = plugin._handle_org_command(
        "propose browser_read agent-org://local-test-page Read the local test page."
    )
    assert "proposed" in propose_result

    actions_result = plugin._handle_actions_command("")
    assert "aaaaaaaa" in actions_result
    assert "pending" in actions_result

    approve_result = plugin._handle_approve_command(action_id)
    assert "Agent Org Local Test Page" in approve_result

    assert any("propose" in u for u in call_log)
    assert any("approve" in u for u in call_log)
    assert any("execute" in u for u in call_log)


_SAMPLE_RESEARCH_RESPONSE = {
    "request_id": "req-research-1",
    "action_id": "act-research-1",
    "objective": "verified rentals near transit",
    "entity": "rental listing",
    "verified": [
        {
            "title": "Real Listing",
            "primary_url": "https://realsite.example/listing/1",
            "verdict": "verified",
            "rank_score": 0.9,
            "support_score": 0.8,
            "freshness": "fresh",
            "flags": [],
            "fields": [
                {"field": "rent", "value": "$2,500/month", "support": "quoted",
                 "quote": "Rent is $2,500", "source_url": "https://realsite.example/listing/1",
                 "source_date": "2026-06-01"},
                {"field": "gym", "value": "Unknown", "support": "unknown",
                 "quote": "", "source_url": "", "source_date": ""},
            ],
            "verification_notes": ["only one source backs this record"],
        }
    ],
    "could_not_verify": [
        {
            "title": "Thin Portal Page",
            "primary_url": "https://portal.example/search",
            "verdict": "needs_verification",
            "rank_score": 0.2,
            "support_score": 0.0,
            "freshness": "unknown",
            "flags": ["no_quoted_fields"],
            "fields": [],
            "verification_notes": [],
        }
    ],
    "provenance": ["https://realsite.example/listing/1", "https://portal.example/search"],
    "coverage_notes": ["verified 1 of a target 3"],
    "next_search_plan": [],
    "questions_for_user": ["Several sources did not state: gym."],
    "requirements": [
        "blocked by anti-bot protection: portal.example. Getting further requires a supervised "
        "browser session you approve, or an operator-provided account login (a step_up action). "
        "CAPTCHA bypass is never attempted."
    ],
    "rounds_run": 2,
}


def _make_research_async_urlopen(calls, *, job_status="done"):
    """Route the async research flow: submit a job, poll it, then fetch the action result."""

    def fake_urlopen(request, timeout):
        url = request.full_url
        calls.append(
            {
                "url": url,
                "method": request.get_method(),
                "timeout": timeout,
                "payload": json.loads(request.data.decode("utf-8")) if request.data else None,
            }
        )
        if url.endswith("/v1/research/jobs"):
            return FakeResponse(
                {"job_id": "job-research-1", "action_id": "act-research-1", "request_id": "req-research-1", "status": "queued"}
            )
        if "/v1/jobs/" in url:
            return FakeResponse({"job_id": "job-research-1", "status": job_status, "action_id": "act-research-1", "kind": "research_run"})
        if "/v1/actions/" in url:
            return FakeResponse({"action_id": "act-research-1", "status": "executed", "result": _SAMPLE_RESEARCH_RESPONSE})
        raise AssertionError(f"unexpected url {url}")

    return fake_urlopen


def test_org_research_command_submits_a_job_polls_and_formats_the_report(monkeypatch):
    plugin = load_plugin()
    calls = []

    monkeypatch.setenv("AGENT_ORG_CONTROL_URL", "http://127.0.0.1:8000")
    monkeypatch.setattr(plugin.urllib.request, "urlopen", _make_research_async_urlopen(calls))

    output = plugin._handle_org_command("research verified rentals near transit")

    # The run is submitted as a durable job, then polled with a short per-call timeout (no single
    # ~17 minute socket), then its result is read from the action.
    submit = calls[0]
    assert submit["url"] == "http://127.0.0.1:8000/v1/research/jobs"
    assert submit["payload"]["topic"] == "verified rentals near transit"
    assert submit["payload"]["source"] == "hermes_telegram"
    assert submit["timeout"] == plugin.RESEARCH_HTTP_TIMEOUT_SECONDS
    assert any("/v1/jobs/job-research-1" in call["url"] for call in calls)
    assert any("/v1/actions/act-research-1" in call["url"] for call in calls)
    # The verified listing, its real link, and the honest Unknown all reach the user.
    assert "Real Listing" in output
    assert "https://realsite.example/listing/1" in output
    assert "rent: $2,500/month" in output
    assert "gym: Unknown" in output
    assert "could not verify" in output
    assert "Thin Portal Page" in output
    # Proactive contract: a blocked source becomes a stated requirement, not a bare cannot.
    assert "to get further, this needs:" in output
    assert "supervised browser session" in output


def test_org_research_reports_job_still_running_past_budget(monkeypatch):
    plugin = load_plugin()
    calls = []
    monkeypatch.setenv("AGENT_ORG_CONTROL_URL", "http://127.0.0.1:8000")
    monkeypatch.setattr(plugin.urllib.request, "urlopen", _make_research_async_urlopen(calls, job_status="running"))
    monkeypatch.setattr(plugin.time, "sleep", lambda _seconds: None)
    monkeypatch.setattr(plugin, "RESEARCH_TIMEOUT_SECONDS", 0.0)  # one poll, then give up

    output = plugin._handle_org_command("research verified rentals")
    assert "still running" in output
    assert "/org progress" in output
    # It never fetched the action result, because the job had not finished.
    assert not any("/v1/actions/" in call["url"] for call in calls)


def test_org_research_reports_a_failed_job(monkeypatch):
    plugin = load_plugin()
    calls = []
    monkeypatch.setenv("AGENT_ORG_CONTROL_URL", "http://127.0.0.1:8000")
    monkeypatch.setattr(plugin.urllib.request, "urlopen", _make_research_async_urlopen(calls, job_status="failed"))

    output = plugin._handle_org_command("research verified rentals")
    assert "research" in output and "failed" in output


def test_org_research_tolerates_transient_poll_failures(monkeypatch):
    plugin = load_plugin()
    state = {"job_polls": 0}

    def fake_urlopen(request, timeout):
        url = request.full_url
        if url.endswith("/v1/research/jobs"):
            return FakeResponse(
                {"job_id": "job-1", "action_id": "act-1", "request_id": "req-1", "status": "queued"}
            )
        if "/v1/jobs/" in url:
            state["job_polls"] += 1
            if state["job_polls"] <= 2:  # two transient blips, then it recovers
                raise plugin.urllib.error.URLError("connection reset")
            return FakeResponse({"job_id": "job-1", "status": "done", "action_id": "act-1"})
        if "/v1/actions/" in url:
            return FakeResponse({"action_id": "act-1", "status": "executed", "result": _SAMPLE_RESEARCH_RESPONSE})
        raise AssertionError(f"unexpected url {url}")

    monkeypatch.setenv("AGENT_ORG_CONTROL_URL", "http://127.0.0.1:8000")
    monkeypatch.setattr(plugin.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(plugin.time, "sleep", lambda _seconds: None)

    output = plugin._handle_org_command("research verified rentals")
    # A blip did not abort the run; it polled through and delivered the report.
    assert state["job_polls"] >= 3
    assert "Real Listing" in output


def test_org_research_command_requires_topic(monkeypatch):
    plugin = load_plugin()
    output = plugin._handle_org_command("research")
    assert "usage: /org research" in output


def test_agentorg_research_tool_returns_user_ready_report_text(monkeypatch):
    """The tool hands the chat model final prose, not JSON to rewrite.

    Live finding 2026-06-12: given structured JSON, the small chat model summarized the
    report into generic advice and dropped every real lead, link, and requirement. The
    tool result is now the formatted report itself behind a verbatim-relay instruction.
    """

    plugin = load_plugin()

    monkeypatch.setenv("AGENT_ORG_CONTROL_URL", "http://127.0.0.1:8000")
    monkeypatch.setattr(plugin.urllib.request, "urlopen", _make_research_async_urlopen([]))

    output = plugin._handle_agentorg_research({"topic": "verified rentals"})

    assert output.startswith("FINAL RESEARCH REPORT")
    assert "verbatim" in output
    # The same deterministic formatting the /org research command produces.
    assert "Real Listing" in output
    assert "https://realsite.example/listing/1" in output
    assert "rent: $2,500/month" in output
    assert "gym: Unknown" in output
    assert "to get further, this needs:" in output
    assert "supervised browser session" in output


def test_agentorg_research_tool_failure_is_plain_text(monkeypatch):
    plugin = load_plugin()

    def fake_urlopen(request, timeout):
        raise plugin.urllib.error.URLError("connection refused")

    monkeypatch.setenv("AGENT_ORG_CONTROL_URL", "http://127.0.0.1:8000")
    monkeypatch.setattr(plugin.urllib.request, "urlopen", fake_urlopen)

    output = plugin._handle_agentorg_research({"topic": "verified rentals"})

    assert output.startswith("research failed:")
    assert "unreachable" in output


def test_telegram_tool_gate_allows_agentorg_research():
    plugin = load_plugin()
    decision = plugin._block_non_org_tools_in_telegram(
        "agentorg_research", {}, platform="telegram"
    )
    assert decision is None
