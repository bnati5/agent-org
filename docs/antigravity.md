# Antigravity Setup And Troubleshooting

This repo works best in Antigravity when Antigravity is pointed at the real repo root and given explicit project instructions.

## Open The Correct Root

Open this folder:

```text
C:\Projects\agent-org
```

Do not open:

```text
C:\Projects
```

`C:\Projects` contains unrelated AI experiments. Opening the parent folder makes the agent index the wrong projects and can cause it to run commands from the wrong directory.

## Why It May Not Work

The repo is healthy if CI and local verification pass. Antigravity can still fail for these practical reasons:

- The local checkout is stale. Run `git pull --ff-only`.
- Antigravity is opened at `C:\Projects` instead of `C:\Projects\agent-org`.
- Antigravity has not finished indexing.
- The agent is reading ignored folders, runtime logs, caches, or local environment state instead of source files.
- The command is run without PowerShell execution-policy bypass.
- Docker Desktop is not running.
- `.env` is missing or does not contain the required local placeholder tokens.
- Hermes is expected to be active, but the WSL2 gateway is not running.
- Antigravity is trying to use native Windows Hermes even though WSL2 Hermes is the verified runtime.

## First Commands

Run these from PowerShell:

```powershell
cd C:\Projects\agent-org
git status -sb
git pull --ff-only
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\verify.ps1
```

If Docker Desktop is not running, start it first and rerun verification.

## Live Ops Commands

Use these only on the local workstation:

```powershell
cd C:\Projects\agent-org
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\verify-live-ops.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\smoke-hermes-org-control.ps1
```

When Telegram credentials and the Hermes gateway are configured:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\verify-live-ops.ps1 -RequireTelegramEnv -RequireGatewayActive
```

## Project Instruction Files

- `AGENTS.md` is the authoritative cross-agent instruction file.
- `GEMINI.md` points Antigravity and Gemini-based tools back to `AGENTS.md`.
- `CLAUDE.md` points Claude Code back to `AGENTS.md`.
- `docs/component-excellence.md` is the living per-component plan and continuation contract. To improve any component, read its row there, advance it on a feature branch, and record findings in `docs/component-excellence.md` and `docs/research-notes.md`.
- `docs/model-strategy.md` holds the measured local-model decisions and the 8 GB VRAM ceiling.

## Context Exclusion Files

The repo tracks:

- `.aiexclude`, Gemini Code Assist context exclusion.
- `.geminiignore`, Gemini CLI context exclusion.
- `.antigravityignore`, best-effort Antigravity context exclusion.

These files exclude local secrets, runtime logs, caches, virtual environments, build outputs, and unrelated local agent state. They do not exclude source, docs, infra, tests, or CI.

## Current Capabilities

- Local `org-control` API behind gateway-token auth.
- LiteLLM model aliases for local Ollama-backed model calls.
- Hermes plugin for controlled Telegram commands.
- `/org` request path through the supervisor.
- Action ledger for proposed, approved, rejected, and executed actions.
- Telegram `/org propose`, `/org actions`, `/org approve`, and `/org deny` commands.
- Harmless executable action: `browser_read` against `agent-org://local-test-page`.

## Not Yet Implemented

- Real external website browsing.
- Browser writes, form submits, or account creation.
- Sending replies to real people.
- Public posting.
- Purchases or money movement.
- MCP server execution.
- Langfuse, Vikunja, n8n, OpenHands, or cloud model routing.

Those should be added as promoted action executors behind policy, audit, and approval rules.
