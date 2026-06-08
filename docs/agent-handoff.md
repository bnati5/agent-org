# Agent Handoff

This repo is designed so Codex, Claude Code, and future agents can continue work without guessing local context.

## Start Here

1. Read `AGENTS.md`.
2. Read `docs/component-excellence.md` to pick the next action for the component you are improving, then record findings there and in `docs/research-notes.md`.
3. Check the active branch and PR.
4. Read the PR handoff section before changing code.
5. Run the cheapest relevant verification first.

```powershell
cd C:\Projects\agent-org
git status --short
gh pr status
```

## Continuation Checklist

- Confirm you are not on `main`.
- Pull the latest branch state.
- Inspect the diff before editing.
- Keep `.env`, runtime logs, WSL2 private config, and local credentials out of git.
- Keep services bound to `127.0.0.1`.
- Run focused tests after each meaningful change.
- Update the PR handoff section before stopping.

## Standard Verification

Use the full local verification when Docker is available:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\verify.ps1
```

Use the faster Python check while editing org-control:

```powershell
cd C:\Projects\agent-org\services\org-control
uv run --extra dev pytest
```

Use GitHub Actions for repo-portable proof:

```powershell
gh pr checks --watch
```

## Handoff Format

Put this in the PR body or as the latest PR comment:

```text
Current status:

Next action:

Known blockers:

Files touched:

Verification run:

Open risks:
```

## What Not To Do

- Do not push directly to `main`.
- Do not add paid cloud providers without explicit approval.
- Do not add public exposure.
- Do not install or execute MCP servers in Phase 0C.
- Do not wire money actions, email sending, browser automation, or uncontrolled external writes.
- Do not treat free-form Hermes chat as the organization control plane.
