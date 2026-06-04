from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass

from org_control.config import Settings
from org_control.models import BrowserReadResponse


class BrowserExecutionError(RuntimeError):
    pass


@dataclass(frozen=True)
class BrowserExecutor:
    settings: Settings

    def read_public_url(self, url: str, include_screenshot: bool = False) -> dict:
        payload = json.dumps({"url": url, "include_screenshot": include_screenshot}).encode("utf-8")
        request = urllib.request.Request(
            f"{self.settings.browser_worker_url.rstrip('/')}/v1/browser/read",
            data=payload,
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.settings.browser_worker_timeout_seconds) as response:
                body = response.read(self.settings.browser_worker_response_max_bytes + 1)
                if len(body) > self.settings.browser_worker_response_max_bytes:
                    raise BrowserExecutionError("browser worker response exceeded the configured size limit")
                decoded = json.loads(body.decode("utf-8"))
                return BrowserReadResponse(
                    request_id="worker-only",
                    action_id="worker-only",
                    **decoded,
                ).model_dump(exclude={"request_id", "action_id"})
        except json.JSONDecodeError as error:
            raise BrowserExecutionError("browser worker returned invalid JSON") from error
        except urllib.error.HTTPError as error:
            detail = error.read().decode("utf-8", errors="replace")[:240]
            raise BrowserExecutionError(f"browser worker rejected the request with HTTP {error.code}: {detail}") from error
        except urllib.error.URLError as error:
            raise BrowserExecutionError(f"browser worker is unreachable: {error.reason}") from error
        except TimeoutError as error:
            raise BrowserExecutionError("browser worker timed out") from error
