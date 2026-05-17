# Agent Org Instructions For Antigravity And Gemini

Read `AGENTS.md` first. It is the authoritative cross-agent instruction file for this repository.

This file exists so Google Antigravity and Gemini-based tools start with the same operating rules as Codex and Claude Code.

## Project root

Open this exact folder as the workspace root:

```text
C:\Projects\agent-org
```

Do not open `C:\Projects` as the workspace. That parent folder contains unrelated experiments and will confuse indexing, commands, and git operations.

## Current runtime shape

- `org-control` is the FastAPI control plane.
- LiteLLM is the model gateway.
- Hermes is the Telegram gateway.
- The repo-owned Hermes plugin lives at `integrations/hermes/plugins/agent-org-control`.
- WSL2 Hermes is the verified runtime. Native Windows Hermes is only a fallback if WSL2 blocks progress.

## Required command style on this machine

Use PowerShell from the repo root:

```powershell
cd C:\Projects\agent-org
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\verify.ps1
```

Do not run local scripts as `.\scripts\name.ps1` unless execution policy is already configured. This machine commonly blocks profile and script execution, while `-ExecutionPolicy Bypass` works for repo verification.

## What to run before changing code

```powershell
git status -sb
git pull --ff-only
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\verify.ps1
```

For live Hermes checks, use:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\verify-live-ops.ps1
```

Do not run `verify-live-ops.ps1` in CI. It is local-operator-only because it depends on WSL2, Hermes, Docker Desktop, and private environment variables.

## Safety boundaries

- Never print `.env`, WSL2 `~/.hermes/.env`, tokens, API keys, passwords, cookies, or browser session files.
- Never commit runtime logs, caches, virtual environments, local secrets, or generated audit files.
- Keep public ports closed. Services must bind to `127.0.0.1`.
- Paid cloud providers are off by default.
- Browser and account automation must go through the action ledger, approval policy, and audit trail.
- Purchases, money movement, public posts, irreversible deletes, and messages to real people need explicit promotion before autonomous execution.

## Current high-signal files

- `AGENTS.md`, durable agent rules.
- `README.md`, setup and current status.
- `docs/operations.md`, run, verify, logs, recovery.
- `docs/phase0f-telegram-approval.md`, current Telegram approval loop.
- `services/org-control/src/org_control/actions.py`, action ledger.
- `integrations/hermes/plugins/agent-org-control/__init__.py`, Hermes command plugin.
- `.github/workflows/ci.yml`, offline-safe CI.

## Git workflow

Use feature branches and pull requests for non-trivial changes. Do not push directly to `main`.

If you are interrupted, leave the repo in a state another agent can continue:

- current branch
- commands run
- tests passed or failed
- blocker
- next action
