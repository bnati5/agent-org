# Architecture

Phase 0 Connect uses a thin organization control layer over mature tools.

## Core path

```text
User or future Hermes
  -> org-control API
  -> LangGraph supervisor pattern
  -> LiteLLM
  -> Ollama
```

## Why LangGraph supervisor pattern

The organization model needs manager-controlled delegation. LangGraph supports explicit state graphs, tool-based delegation, and controllable worker boundaries. Phase 0 uses the direct supervisor pattern rather than a custom agent framework.

## Why LiteLLM

LiteLLM is the model gateway. The app talks to stable aliases such as `agentorg-default`, while LiteLLM maps those aliases to Ollama now and other providers later.

## Why n8n is deferred

n8n is a workflow and connector harness, not the core organization brain. It is useful for future approval workflows, scheduled automations, and integrations, but adding it to default Phase 0 would widen the blast radius before the control plane is proven.

## Why MCP is deferred

MCP is a useful plugin standard, but MCP servers can read files, call APIs, and expose tools. Phase 0 documents MCP as a future allowlisted and sandboxed integration. No MCP server runs in Phase 0.

## Why OpenHands is deferred

OpenHands is the right direction for a coding-worker sandbox later. Phase 0 only leaves the boundary for a future coding worker. It does not execute coding agents.
