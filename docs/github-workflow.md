# GitHub Workflow

The private GitHub repo is the durable handoff surface for Codex, Claude Code, and future agents.

## Repository

- Owner: `bnati5`
- Repo: `agent-org`
- Visibility: private
- Default branch: `main`

## Working Rules

- Do not work directly on `main`.
- Create a short-lived feature branch for each change.
- Open a pull request before merging.
- Keep PR descriptions updated with current status, verification, blockers, and next action.
- Use the `Agent handoff` issue template when work stops without an open PR.
- Use `docs/agent-handoff.md` as the standard continuation runbook.
- Keep `.env`, `~/.hermes/.env`, runtime logs, audit logs, caches, and local credentials out of git.

## Local Continuation

```powershell
cd C:\Projects
git clone https://github.com/bnati5/agent-org.git
cd agent-org
copy .env.example .env
cd services\org-control
uv sync --extra dev
uv run --extra dev pytest
```

For Docker verification:

```powershell
cd C:\Projects\agent-org
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\verify.ps1
```

For an active PR:

```powershell
cd C:\Projects\agent-org
gh pr checkout <number>
git status --short
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\verify.ps1
```

## CI

GitHub Actions runs on pull requests and pushes to `main`.

The CI jobs:

- `python and static checks`: runs org-control pytest, scans for em dashes, and scans tracked files for secret-shaped values.
- `docker smoke`: validates Compose, builds the local stack, checks readiness, verifies localhost-only published ports, and runs API smoke checks.

CI does not require real Telegram, Hermes tokens, DeepSeek, OpenAI, Anthropic, or other cloud provider keys.

## Branch Protection

Target settings for `main`:

- Pull request before merge.
- Passing GitHub Actions checks.
- No force pushes.
- No deletions.
- Linear history when practical.

Private branch protection may require a paid GitHub plan. If GitHub refuses branch protection on this private repo, use the process controls in `docs/github-ops.md`: feature branches, PR handoffs, CI before merge, and `CODEOWNERS` for sensitive paths.

## Related Docs

- `docs/agent-handoff.md`
- `docs/github-ops.md`
