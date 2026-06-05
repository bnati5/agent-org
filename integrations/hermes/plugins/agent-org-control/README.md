# agent-org-control Hermes Plugin

This plugin is the controlled Phase 0C bridge from Hermes to `org-control`.

It registers:

- `/org <request>` for Telegram and CLI sessions.
- `/org browse <url>` to propose a controlled `browser_read` action and execute it only when org-control auto-approves it.
- `/org search <query>` to run a controlled public web search through `org-control`.
- `agentorg_request`, `agentorg_browse`, and `agentorg_search` as controlled tool paths.
- A Telegram tool guard that blocks tools other than `agentorg_request`, `agentorg_browse`, and `agentorg_search`.

Required runtime configuration lives in `~/.hermes/.env`, not in this repo.
