# org-control

`org-control` is the thin control plane for Phase 0 Connect.

It owns:

- Policy decisions.
- Audit records.
- Request IDs.
- Supervisor orchestration.
- The model gateway adapter boundary.

It does not own:

- Provider secrets.
- Telegram.
- Browser automation.
- MCP server execution.
- Money movement.
- Public exposure.

## Run

```powershell
uv sync --extra dev
uv run --extra dev pytest
uv run uvicorn org_control.main:app --host 127.0.0.1 --port 8000 --reload
```
