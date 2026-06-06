# Phase 2C Nightly Maintenance And Self-Improvement

Phase 2C adds a maintenance layer without adding new platform services. It keeps repo checks in GitHub Actions and local runtime inspection on the Windows workstation.

## What It Adds

- `maintenance_report` action type.
- `POST /v1/maintenance/reports` for sanitized report ingestion.
- `GET /v1/maintenance/reports/latest` for the latest stored report.
- `POST /v1/maintenance/review` for lightweight action-ledger review only.
- `scripts/run-maintenance.ps1` for local maintenance checks and report posting.
- `scripts/install-agent-org-maintenance-task.ps1` and `scripts/uninstall-agent-org-maintenance-task.ps1`.
- `.github/workflows/nightly-maintenance.yml` for nightly and manual repo audits.
- Control Room maintenance panel.
- Hermes `/org maintenance` and `agentorg_maintenance`.

## Boundaries

- No shell commands run from Control Room or Hermes.
- No auto-merge.
- No money, account, browser-write, email, posting, MCP, OpenHands, or cloud LLM action.
- Reports store bounded summaries only.
- Raw logs, environment dumps, tokens, and secret-shaped text are rejected before storage.
- Draft skill proposals are written only under ignored `runtime/skill-drafts/`.

## Local Maintenance

Run from the repo root:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\run-maintenance.ps1 -Mode Local -NoDockerSmoke
```

The script writes:

```text
runtime/maintenance/latest.json
runtime/maintenance/latest.md
runtime/maintenance/maint-*.json
runtime/maintenance/maint-*.md
```

If `.env` has `ORG_CONTROL_GATEWAY_TOKEN` and `org-control` is reachable, the script posts the sanitized report to `POST /v1/maintenance/reports`.

Install the nightly local scheduled task:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\install-agent-org-maintenance-task.ps1
```

Remove it:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\uninstall-agent-org-maintenance-task.ps1
```

Task name:

```text
AgentOrgNightlyMaintenance
```

Default time:

```text
3:30 AM local Windows time
```

## GitHub Maintenance

The nightly workflow runs at 08:30 UTC and by manual dispatch. It runs repo-portable checks, uploads `runtime/maintenance` as an artifact, and opens a GitHub issue if findings exist.

GitHub only exposes `workflow_dispatch` for workflow files already present on the default branch. For the PR that introduces this workflow, run the local maintenance and PR CI checks before merge, then dispatch `Nightly Maintenance` once after the workflow lands on `main`.

The workflow uses:

- Existing Python and frontend checks through `scripts/run-maintenance.ps1`.
- `npm audit`.
- `uvx pip-audit`.
- A pinned Trivy filesystem scan using `aquasec/trivy:0.69.3`.

It does not use `aquasecurity/trivy-action` because recent Trivy tags and related actions were compromised in 2026. The pinned container runs without the Docker socket and mounts the repo read-only.

## Control Room

Open:

```text
http://127.0.0.1:3000
```

The Maintenance panel shows:

- Latest status.
- Failed checks.
- Failed or blocked actions.
- Stale approvals.
- Draft skill proposals.
- Recommended next actions.

The `Review now` button calls only `POST /api/maintenance/review`, which maps to `POST /v1/maintenance/review`. It does not run local shell commands from the browser.

## Hermes

Telegram or CLI:

```text
/org maintenance
/org maintenance review
```

Tool:

```text
agentorg_maintenance
```

The default command reads the latest report. The `review` subcommand runs the lightweight org-control review only.

## Skill Writer MVP

The local review looks for repeated successful action patterns in the last 7 days. If a pattern appears at least 3 times, it writes a draft under:

```text
runtime/skill-drafts/
```

Drafts are not installed, committed, or promoted automatically. A future slice can test and promote useful drafts through a PR.

## Acceptance

Required checks:

```powershell
uv run --extra dev pytest
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\run-maintenance.ps1 -Mode Local -NoDockerSmoke
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\verify.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\smoke-control-room.ps1
```

Manual GitHub check:

```text
For later edits to this workflow, run Nightly Maintenance with workflow_dispatch before merge.
For the PR that first adds the workflow, dispatch it immediately after merge because GitHub cannot see it before it exists on main.
```
