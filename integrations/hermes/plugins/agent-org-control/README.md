# agent-org-control Hermes Plugin

This plugin is the controlled Phase 0C bridge from Hermes to `org-control`.

It registers:

- `/org <request>` for Telegram and CLI sessions.
- `agentorg_request` as a secondary tool path.
- A Telegram tool guard that blocks non-`agentorg_request` tool calls.

Required runtime configuration lives in `~/.hermes/.env`, not in this repo.
