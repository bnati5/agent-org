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

## CI Offline-Safe Constraint

CI runs only offline-safe checks. `verify-live-ops.ps1` is explicitly excluded because it requires a local WSL2 environment, an active Hermes install, Docker secrets, and a live gateway token. Running it in CI would require committing secrets and would fail without a Telegram-ready workstation.

The CI header comment in `.github/workflows/ci.yml` states this constraint explicitly. Do not add any step that calls `verify-live-ops.ps1`, `smoke-hermes-org-control.ps1`, or any live Telegram or Hermes command to a CI job.

## PR Merge Guard

The `pr-merge-guard` CI job catches direct pushes to `main` that bypass the pull request workflow. It runs only on `push` events to `main` (not on pull requests or workflow dispatches). It checks every commit listed in the push event payload, not just the final `HEAD` commit.

The guard uses two checks in sequence:

1. `git log --merges` - detects regular merge commits with two parents. This is the approach specified in the project requirements.
2. GitHub API (`/commits/{sha}/pulls`) - handles squash and rebase merges, where `git log --merges` produces no output because the merged commit has a single parent.

**Why both checks are needed:** The existing PRs in this repo were merged using squash or rebase strategy, so `git log --merges` alone would cause the guard to fail for all future legitimate PRs. The GitHub API tracks PR associations for squash and rebase merges and is used as the fallback for each pushed non-merge commit.

The API association can lag for a few seconds immediately after a squash merge. The guard retries the association lookup for up to two minutes before failing.

**Limitation:** If GitHub's association API is unavailable or returns an empty result for a legitimate squash-merged PR after retries (for example, due to rate limiting or a network error), the guard will fail. This is a false positive. In that case, re-run the failing job. If it continues to fail for a commit known to come from a PR, investigate with:

```bash
gh api repos/bnati5/agent-org/commits/<sha>/pulls
```

**If the guard fails for a direct push:** That is the intended behavior. Open a pull request, get CI green, and merge through GitHub. Do not bypass the guard.

## Related Docs

- `docs/agent-handoff.md`
- `docs/github-ops.md`
