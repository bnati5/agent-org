from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass

from org_control.config import Settings
from org_control.models import BrowserActionResponse, BrowserExtractResponse, BrowserReadResponse, BrowserWorkflowResponse


class BrowserExecutionError(RuntimeError):
    pass


@dataclass(frozen=True)
class BrowserExecutor:
    settings: Settings

    def read_public_url(self, url: str, include_screenshot: bool = False) -> dict:
        payload = json.dumps({"url": url, "include_screenshot": include_screenshot}).encode("utf-8")
        decoded = self._call_worker("/v1/browser/read", payload)
        return BrowserReadResponse(
            request_id="worker-only",
            action_id="worker-only",
            **decoded,
        ).model_dump(exclude={"request_id", "action_id"})

    def extract_public_url(self, url: str, include_screenshot: bool = False) -> dict:
        payload = json.dumps({"url": url, "include_screenshot": include_screenshot}).encode("utf-8")
        decoded = self._call_worker("/v1/browser/extract", payload)
        return BrowserExtractResponse(
            request_id="worker-only",
            action_id="worker-only",
            **decoded,
        ).model_dump(exclude={"request_id", "action_id"})

    def write_public_url(self, url: str, payload: dict) -> dict:
        worker_payload = {
            "url": url,
            "action": payload.get("action"),
            "selector": payload.get("selector"),
            "text": payload.get("text"),
            "value": payload.get("value"),
            "include_screenshot": bool(payload.get("include_screenshot", False)),
        }
        decoded = self._call_worker("/v1/browser/action", json.dumps(worker_payload).encode("utf-8"))
        return BrowserActionResponse(
            request_id="worker-only",
            action_id="worker-only",
            **decoded,
        ).model_dump(exclude={"request_id", "action_id"})

    def workflow_public_url(self, url: str, payload: dict) -> dict:
        worker_payload = {
            "url": url,
            "steps": payload.get("steps", []),
            "include_screenshot": bool(payload.get("include_screenshot", False)),
        }
        decoded = self._call_worker("/v1/browser/workflow", json.dumps(worker_payload).encode("utf-8"))
        return BrowserWorkflowResponse(
            request_id="worker-only",
            action_id="worker-only",
            **decoded,
        ).model_dump(exclude={"request_id", "action_id"})

    # --- Persistent supervised sessions (Phase 3 Slice 3F) ---------------------------
    # A signup or login the agent does as the owner can hit a step the agent must not
    # automate (a CAPTCHA, an email or SMS verification). A persistent session lets the
    # agent fill what it safely can, pause with the browser context kept open, surface the
    # page to the owner to solve that one step live, then resume in the SAME context. The
    # worker implements the four endpoints below (see docs/phase3-autonomous-org.md); this
    # client is the public-only, loopback boundary to them.

    def start_session(self, url: str) -> dict:
        payload = json.dumps({"url": url}).encode("utf-8")
        return self._call_worker("/v1/browser/session/start", payload)

    def run_session_steps(self, session_id: str, steps: list[dict]) -> dict:
        payload = json.dumps({"session_id": session_id, "steps": steps}).encode("utf-8")
        return self._call_worker("/v1/browser/session/steps", payload)

    def session_screenshot(self, session_id: str) -> dict:
        payload = json.dumps({"session_id": session_id}).encode("utf-8")
        return self._call_worker("/v1/browser/session/screenshot", payload)

    def close_session(self, session_id: str) -> dict:
        payload = json.dumps({"session_id": session_id}).encode("utf-8")
        return self._call_worker("/v1/browser/session/close", payload)

    def _call_worker(self, path: str, payload: bytes) -> dict:
        request = urllib.request.Request(
            f"{self.settings.browser_worker_url.rstrip('/')}{path}",
            data=payload,
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.settings.browser_worker_timeout_seconds) as response:
                body = response.read(self.settings.browser_worker_response_max_bytes + 1)
                if len(body) > self.settings.browser_worker_response_max_bytes:
                    raise BrowserExecutionError("browser worker response exceeded the configured size limit")
                return json.loads(body.decode("utf-8"))
        except json.JSONDecodeError as error:
            raise BrowserExecutionError("browser worker returned invalid JSON") from error
        except urllib.error.HTTPError as error:
            detail = error.read().decode("utf-8", errors="replace")[:240]
            raise BrowserExecutionError(f"browser worker rejected the request with HTTP {error.code}: {detail}") from error
        except urllib.error.URLError as error:
            raise BrowserExecutionError(f"browser worker is unreachable: {error.reason}") from error
        except TimeoutError as error:
            raise BrowserExecutionError("browser worker timed out") from error
