# Phase 0C Hermes And Telegram Prep

Phase 0C starts only after Phase 0B verification is green.

## Target integration

```text
Telegram
  -> Hermes gateway
  -> org-control
  -> supervisor
  -> LiteLLM
```

## Preconditions

- `.\scripts\verify.ps1` passes.
- `org-control` is reachable at `http://127.0.0.1:8000`.
- LiteLLM exposes `agentorg-default`, `agentorg-reason`, and `agentorg-code`.
- No cloud provider keys are configured.
- Telegram bot token and allowed Telegram user ID are available but not committed.

## Planned steps

1. Install or verify Hermes in WSL2.
2. Configure Hermes to call `org-control`, not raw model providers.
3. Configure Telegram gateway with one allowed user.
4. Send a Telegram request through Hermes to `POST /v1/org/request`.
5. Verify audit records and policy decisions.

## Explicit non-goals

- No Langfuse.
- No Vikunja.
- No n8n.
- No public exposure.
- No cloud models.
- No MCP execution.
- No money actions.
