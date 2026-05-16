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


def test_tool_guard_does_not_block_non_telegram_context():
    plugin = load_plugin()

    decision = plugin._block_non_org_tools_in_telegram(
        tool_name="terminal",
        args={"command": "pwd"},
        platform="cli",
    )

    assert decision is None
