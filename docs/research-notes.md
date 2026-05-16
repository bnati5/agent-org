# Research Notes

## Pre-code review results

Research, security, and architecture reviews were run before implementation.

## Research findings accepted

- Use the direct LangGraph supervisor pattern with subagents exposed as tools or graph nodes. Do not use `langgraph-supervisor-py` as a default dependency in Phase 0.
- Keep the model path on chat completions. Ollama OpenAI compatibility is useful but should be treated as experimental.
- Dockerized LiteLLM should call Windows-hosted Ollama through `http://host.docker.internal:11434`.
- Use `ollama_chat` model identifiers in LiteLLM for local Ollama models.
- Use FastAPI routers and small internal modules.
- Use an isolated project environment instead of relying on global Python packages.

## Security findings accepted

- Keep all Compose ports loopback-only.
- Do not mount the Docker socket.
- Do not execute shell, browser, HTTP, file, or external tools from model output.
- Use deterministic policy before any side effect.
- Keep audit records redacted and summarized.
- Knowledge artifact approval must reference a controlled status flow. Phase 0 implements read of approved artifacts and draft-only worker writes.

## Architecture findings rejected

One architecture review drifted to an older Morning Brief and n8n scope and referenced an unrelated `jobpilot-os` repository. That recommendation is rejected for this implementation. The approved scope is Phase 0 Connect with `org-control`, LiteLLM, and a LangGraph supervisor prototype.

## Deferred integrations

- Hermes and Telegram become the human chat entry later.
- Langfuse becomes tracing later.
- Vikunja becomes the human review queue later.
- n8n becomes the workflow and connector harness later.
- MCP is allowlisted and sandboxed later.
- OpenHands becomes a coding-worker sandbox later.
