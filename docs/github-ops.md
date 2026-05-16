# GitHub Operations

The GitHub repo is private and is the durable coordination layer for agents.

## Repo

- Owner: `bnati5`
- Name: `agent-org`
- Default branch: `main`
- Remote: `https://github.com/bnati5/agent-org.git`

## Daily Flow

Create a branch:

```powershell
git switch main
git pull --ff-only
git switch -c chore/my-change
```

Commit intentionally:

```powershell
git status --short
git diff --check
git add <files>
git commit -m "Describe the change"
```

Push and open a PR:

```powershell
git push -u origin (git branch --show-current)
gh pr create --base main --head (git branch --show-current) --title "Describe the change" --body-file .github\pull_request_template.md
```

Watch checks:

```powershell
gh pr checks --watch
```

## CI

GitHub Actions runs on pull requests and pushes to `main`.

Jobs:

- `python and static checks`: runs pytest, scans for em dashes, and scans tracked files for secret-shaped values.
- `docker smoke`: validates Compose, builds the local stack, checks readiness, verifies localhost-only published ports, and calls the public local API path.

CI intentionally does not run:

- Hermes live gateway.
- Telegram live acceptance.
- Ollama model pulls.
- LiteLLM live model calls.
- Paid cloud providers.
- MCP servers.
- OpenHands.

## Branch Protection Reality

GitHub branch protection for a private repo may require a paid GitHub plan. If the API refuses protection settings, treat this as the active process control:

- Agents do not push directly to `main`.
- Work happens on branches.
- PRs carry the latest handoff.
- CI must pass before human merge.
- Sensitive paths have `CODEOWNERS` entries for `@bnati5`.

## Recover A Failed CI Run

```powershell
gh run list --branch (git branch --show-current) --limit 5
gh run view --log
```

Patch only the failing issue, rerun local checks, push again, and watch the new run.

## Recover A Stale Local Branch

```powershell
git fetch origin
git status --short
git rebase origin/main
```

If the branch has unrelated local changes, stop and inspect before resolving conflicts.
