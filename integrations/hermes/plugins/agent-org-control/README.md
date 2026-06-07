# agent-org-control Hermes Plugin

This plugin is the controlled Phase 0C bridge from Hermes to `org-control`.

It registers:

- `/org <request>` for Telegram and CLI sessions.
- `/org browse <url>` to propose a controlled `browser_read` action and execute it only when org-control auto-approves it.
- `/org workflow <url> <json_steps>` to propose a supervised multi-step `browser_workflow`.
- `/org execute <id>` to execute an already approved action.
- `/org search <query>` to run a controlled public web search through `org-control`.
- `agentorg_request`, `agentorg_browse`, `agentorg_workflow`, and `agentorg_search` as controlled tool paths.
- A Telegram tool guard that blocks tools outside the `agent-org-control` allowlist.

Example workflow:

```text
/org workflow https://example.com/form [{"action":"type","selector":"#name","text":"Nathy"},{"action":"submit","selector":"form"}]
/org approve <action_id>
/org execute <action_id>
```

Approval does not silently execute `browser_workflow`. Execution is a separate command.

Required runtime configuration lives in `~/.hermes/.env`, not in this repo.
