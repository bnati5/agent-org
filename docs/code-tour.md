# Agent Org code tour

Start with a question: can the assistant help answer a message without being allowed to send one?

## Follow a draft

In the Control Room, ask: **Draft a reply: The design review moved to Thursday at 10. Please confirm and bring the updated mockups.**

![Daily Assistant with summary, proposed reply, key points and next actions](images/daily-assistant.png)

Both screenshots use the built React UI with simulated API responses and fictional notes. The example deliberately assumes the time works. Check availability before using the draft. No calendar was consulted and no message was sent.

1. The [Control Room](../apps/control-room/src/main.tsx) routes a drafting prompt to the Daily Assistant API. Telegram uses the [Hermes plugin](../integrations/hermes/plugins/agent-org-control/__init__.py). Neither client is the policy authority.
2. The [API](../services/org-control/src/org_control/api/routes.py) validates the request and proposes a ledger action. The [policy](../services/org-control/src/org_control/policies.py) distinguishes drafting from external writes.
3. The [daily runner](../services/org-control/src/org_control/graph/daily.py) produces a summary, draft, decisions and next steps. The action retains bounded results. Transient input cleanup does not make the summary anonymous.
4. Use the request ID to correlate [audit events](../services/org-control/src/org_control/audit.py). The action ID identifies a single unit of work, not the entire conversation.

## Reproduce the checks

From a fresh checkout, install Python 3.12 and uv. The initial dependency sync needs network access. Tests use temporary state and do not require Docker, a GPU, a Telegram account or model credentials.

```sh
uv run --directory services/org-control --frozen --extra dev pytest -q tests/test_daily_assistant.py tests/test_action_ledger_concurrency.py tests/test_audit.py
```

Read the [daily tests](../services/org-control/tests/test_daily_assistant.py) for the distinction between generating a reply and sending one. They exercise the endpoint, failed input cleanup and unsafe URL rejection. Stub outputs verify behavior, not writing quality.

For frontend verification, use Node 20 and npm from the repository root:

```sh
npm ci --prefix apps/control-room
node --test apps/control-room/src/actionStatus.test.mjs scripts/publish-maintenance.test.cjs
npm run build --prefix apps/control-room
```

## When two clients act at once

Suppose a Telegram user approves a proposal while the Control Room is still displaying the old state. The [ledger](../services/org-control/src/org_control/actions.py) locks a stable sibling file, reads the current record and applies the decision under that lock. A gateway-only request cannot cancel a now-approved action. Atomic replacement protects readers from partial JSON. It cannot undo an external request if the process stops before recording the result.

```mermaid
stateDiagram-v2
    [*] --> proposed
    [*] --> approved : automatic
    [*] --> blocked
    proposed --> approved
    proposed --> rejected
    approved --> rejected : human revocation
    approved --> executed
    approved --> failed
    approved --> awaiting_human
    awaiting_human --> awaiting_human : next checkpoint
    awaiting_human --> executed
    awaiting_human --> failed
```

The [race tests](../services/org-control/tests/test_action_ledger_concurrency.py) pause a writer before publication and submit a competing operation. The [queue mapping](../apps/control-room/src/actionStatus.ts) keeps a human checkpoint visible without treating it as a fresh approval.

## Further investigation

| Question | Starting point | What to measure next |
| --- | --- | --- |
| Which claims have supporting evidence? | [Research pipeline](../services/org-control/src/org_control/research/pipeline.py) | Unsupported claims on a fixed source set |
| Can a restarted job safely resume? | [Job persistence](../services/org-control/src/org_control/jobs.py) | Recovery after interruption before and after a write |
| Which model fits local constraints? | [Internal evaluation harness](../services/org-control/src/org_control/graph/model_eval.py) | Cold and warm latency, task quality and fallback rate |

These are engineering questions, not guarantees of accuracy, availability or unattended operation.
