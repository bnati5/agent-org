# Phase 0F: Telegram Propose-and-Approve Loop

Phase 0F adds the "agent proposes action, you approve from phone" flow to the Hermes plugin. All approval decisions go through the org-control action ledger. The human approval token is never typed into Telegram.

## New Telegram commands

### /org propose

Proposes a new action in the ledger without executing it. Available in addition to the existing /org supervisor flow.

```
/org propose <action_type> <target> <description>
```

Examples:

```
/org propose browser_read agent-org://local-test-page Read the local test page.
/org propose message_send telegram:user Draft a reply to the morning brief.
```

Blocked action types return the policy reason. Allowed proposals return the action ID and instruct you to use `/org approve`.

### /org actions

Lists all pending proposed actions (status=proposed). Executed, rejected, and blocked actions are not shown.

```
/org actions
```

Output format:

```
pending actions (2):
[aaaaaaaa] browser_read agent-org://local-test-page
  Read the local test page.
[bbbbbbbb] message_send telegram:user
  Draft a reply to the morning brief.
```

### /org approve

Approves a proposed action. The human approval token is looked up server-side from `AGENT_ORG_CONTROL_HUMAN_TOKEN`; you never type it in Telegram.

For `browser_read` actions against `agent-org://local-test-page`, the action executes immediately and the result is returned.

For public `http` and `https` browser reads, use `/org browse <url>`. That command proposes, auto-approves, executes, and returns the bounded browser-worker result in one step.

For all other action types, the approval is recorded but execution is not triggered (no executor exists yet in Phase 0F).

```
/org approve <action_id>
```

Example with local browser_read:

```
/org approve aaaaaaaa-0000-0000-0000-000000000001

executed: Agent Org Local Test Page
This is a harmless local browser-read target for Phase 0E.
```

Example with message_send (approval recorded, no executor):

```
/org approve bbbbbbbb-0000-0000-0000-000000000002

approved [bbbbbbbb] message_send telegram:user
status: approved
approval recorded; no executor yet for this action type
```

### /org deny

Denies a proposed or approved action. Sets status to rejected. Does not require the human approval token.

```
/org deny <action_id>
```

Top-level `/actions`, `/approve`, and `/deny` may not work in every Hermes surface because Hermes has its own slash-command handling. Use the `/org ...` forms above in Telegram.

### /org browse

Reads a public web page through the isolated browser worker.

```
/org browse https://www.iana.org/
```

The response includes the action ID, title, final URL, status code, and bounded visible text. Localhost, private IPs, link-local addresses, credentials in URLs, non-HTTP schemes, WebSockets, service workers, downloads, and non-read requests are blocked by the browser-worker policy.

## Environment setup

In `~/.hermes/.env` (WSL2) or the Hermes native Windows config, add:

```
AGENT_ORG_CONTROL_HUMAN_TOKEN=<value matching HUMAN_APPROVAL_TOKEN in org-control .env>
```

The existing `AGENT_ORG_CONTROL_TOKEN` (gateway token) is still required. The human token is the separate `HUMAN_APPROVAL_TOKEN` value.

Keep both tokens out of git. Treat them like passwords.

The normal setup helper generates and mirrors both values:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\setup-org-control-token.ps1 -MirrorToHermes
docker compose up -d --build
```

## Approval flow

```
1. /org propose browser_read agent-org://local-test-page Read the page.
   -> returns: proposed [aaaaaaaa] ... use /org approve <full-id> to execute

2. /org actions
   -> returns: pending actions (1): [aaaaaaaa] browser_read ...

3. /org approve aaaaaaaa-0000-0000-0000-000000000001
   -> calls POST /v1/actions/{id}/approve (with both gateway and human tokens)
   -> since action_type=browser_read and target=agent-org://local-test-page:
      calls POST /v1/actions/{id}/execute
   -> returns: executed: Agent Org Local Test Page\n...

4. /org actions
   -> returns: no pending proposed actions
```

## Security properties

- The human token is never sent over Telegram. It is read from `AGENT_ORG_CONTROL_HUMAN_TOKEN` in the Hermes process environment.
- The gateway token authenticates Hermes to org-control. The human token authorizes the approval decision.
- Both tokens are validated with `secrets.compare_digest` in org-control.
- Action IDs are UUIDs validated server-side; malformed IDs return 404.
- Audit records are written for every approve, reject, and execute event.
- Public `http` and `https` browser reads can execute automatically through the isolated browser worker.
- The local test target still executes automatically after approval for smoke testing.
- Browser writes, account creation, and messages still require future typed executors.

## What does not work yet

- `/org approve` on `browser_write`, `account_create`, or `message_send` records the approval but cannot execute. A dedicated executor for each action type must be added before Phase 0G.
- Concurrent approve and execute calls are not locked (see issue #9). Single-user use avoids the race in practice.

## Test coverage

```
tests/test_hermes_plugin.py:
  test_org_propose_subcommand_creates_action
  test_org_propose_blocked_action_returns_reason
  test_org_propose_missing_args_returns_usage
  test_actions_command_lists_pending_proposed
  test_actions_command_returns_empty_message_when_none_pending
  test_approve_command_approves_and_executes_browser_read
  test_approve_command_sends_human_token_header
  test_approve_command_records_approval_for_high_risk_action
  test_approve_command_fails_gracefully_without_human_token
  test_approve_command_returns_usage_when_no_action_id
  test_approve_command_returns_block_reason_when_approve_fails
  test_deny_command_rejects_action
  test_deny_command_returns_usage_when_no_action_id
  test_full_propose_list_approve_execute_cycle
```

All tests use stub HTTP responses and do not require a live org-control service or Telegram connection.
