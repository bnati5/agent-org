# 0001 Multi Surface Control Plane

## Status

Accepted.

## Decision

Every human or agent interface must route through `org-control`.

This applies to:

- Telegram through Hermes.
- The local Control Room web UI.
- CLI helpers.
- Future mobile, browser, workflow, MCP, or hosted surfaces.

Interfaces are transport and presentation layers only. They may collect operator input, render status, and call documented `org-control` APIs. They must not own business logic, policy decisions, action execution, audit writes, task routing, or model routing.

## Permanent Rules

- No interface bypasses the `org-control` policy layer.
- No frontend reads or writes the database, audit log files, action ledger files, runtime files, or model gateway directly.
- No interface calls external tools directly unless `org-control` has explicitly approved and logged the action.
- No interface stores tokens in source code or committed environment files.
- Browser UIs should not ask the operator to paste local service tokens when a trusted local proxy can inject them server-side.
- Telegram, web UI, CLI, and future surfaces use the same protected `org-control` token model internally unless a later reviewed decision replaces it.
- Human-facing surfaces should feel like normal apps. Tokens belong in local runtime config, not in chat messages or browser forms.

## Rationale

Agent Org will have multiple control surfaces. If each surface grows its own rules, the system becomes impossible to audit and easy to bypass. Keeping policy, audit, and action execution inside `org-control` gives one place to enforce permission levels, approval gates, budget limits, and future autonomous behavior.

This also keeps future UI work cheap. A richer dashboard, graph view, mobile surface, or hosted workstation can be added without duplicating the agent brain.

## Consequences

- UI code stays thin and mostly stateless.
- `org-control` remains the contract boundary for tests.
- New surfaces must start with API integration, not direct storage access.
- Any missing API needed by a surface should be added to `org-control` rather than worked around from the interface.
