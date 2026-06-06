# Research Notes

## Pre-code review results

Research, security, and architecture reviews were run before implementation.

## Research findings accepted

- Use the direct LangGraph supervisor pattern with subagents exposed as tools or graph nodes. Do not use `langgraph-supervisor-py` as a default dependency in Phase 0.
- Keep the model path on chat completions. Ollama OpenAI compatibility is useful but should be treated as experimental.
- Dockerized LiteLLM should call Windows-hosted Ollama through `http://host.docker.internal:11434`.
- Use `ollama_chat` model identifiers in LiteLLM for local Ollama models.
- Use FastAPI routers and small internal modules.
- Use an isolated project environment instead of relying on global Python packages.

## Security findings accepted

- Keep all Compose ports loopback-only.
- Do not mount the Docker socket.
- Do not execute shell, browser, HTTP, file, or external tools from model output.
- Use deterministic policy before any side effect.
- Keep audit records redacted and summarized.
- Knowledge artifact approval must reference a controlled status flow. Phase 0 implements read of approved artifacts and draft-only worker writes.

## Architecture findings rejected

One architecture review drifted to an older Morning Brief and n8n scope and referenced an unrelated `jobpilot-os` repository. That recommendation is rejected for this implementation. The approved scope is Phase 0 Connect with `org-control`, LiteLLM, and a LangGraph supervisor prototype.

## Deferred integrations

- Langfuse becomes tracing later.
- Vikunja becomes the human review queue later.
- n8n becomes the workflow and connector harness later.
- MCP is allowlisted and sandboxed later.
- OpenHands becomes a coding-worker sandbox later.

## Phase 0C Hermes research

- Hermes should run in WSL2 on this workstation. Native Windows support exists but is less battle-tested.
- Hermes was not installed in WSL2 during the research gate. It was later installed under `~/.hermes/hermes-agent` with `messaging` and `web` extras.
- `http://127.0.0.1:8000/health` was reachable from WSL2 during the research gate.
- A normal Hermes user plugin is the right integration surface. Use `plugin.yaml` plus Python code under `~/.hermes/plugins/agent-org-control`.
- `ctx.register_command("org", handler=...)` gives a controlled slash command path that works in CLI and gateway sessions.
- `ctx.register_tool(...)` is a secondary tool path. It must not be the only way Telegram reaches `org-control`.
- `pre_tool_call` can block unsafe tool calls with an action of `block`.
- Telegram allowlisting must use numeric user IDs through `TELEGRAM_ALLOWED_USERS`.
- Hermes Telegram toolsets are broad by default, including terminal access, so Phase 0C must block non-org tools.
- Noninteractive WSL shells may not include `~/.local/bin` in `PATH`; scripts now check `~/.local/bin/hermes` explicitly.

## Phase 0C security findings accepted

- Add optional `ORG_CONTROL_GATEWAY_TOKEN` and require `X-Agent-Org-Token` on protected `/v1` endpoints when configured.
- Protect `/v1/org/policy/evaluate` and `/v1/audit/{request_id}`.
- Redact audit metadata recursively inside `AuditLogger`, not only at route call sites.
- Do not return handoff IDs to Telegram.
- Extend tracked secret scanning for Telegram bot token and bearer-token patterns.
- Keep Compose loopback-only and do not loosen WSL2 networking.

## Phase 0C architecture findings accepted

- The repo copy of the Hermes plugin is authoritative. WSL2 receives an installed runtime copy only.
- `org-control` remains the sole policy and audit authority.
- Hermes is transport plus the `/org` command adapter. It is not a supervisor.
- Do not add a separate Telegram bot, bridge service, Langfuse, Vikunja, n8n, MCP execution, OpenHands, cloud models, or databases in Phase 0C.

## GitHub and CI subagent findings accepted

- Keep the private GitHub repo as the durable handoff layer for Codex, Claude Code, and future agents.
- Use feature branches, pull requests, PR handoff notes, issue templates, and `CODEOWNERS` instead of relying on local chat history.
- Use GitHub Actions for repo-portable verification, but do not run live Hermes, Telegram, Ollama pulls, paid providers, MCP servers, or OpenHands in CI.
- Split CI into Python/static checks and Docker smoke checks. This keeps failures easier to diagnose.
- Check localhost-only published ports in CI so Compose cannot quietly widen exposure.
- Private branch protection may require a paid GitHub plan. If unavailable, use process controls: no direct agent pushes to `main`, CI before merge, clear PR handoffs, and human-owned sensitive paths.

## Phase 0D live ops findings accepted

- Live ops verification must fail if `ORG_CONTROL_GATEWAY_TOKEN` is empty because `/v1` endpoints are open when no server token is configured.
- Token values must never be printed. Compare local `.env` and WSL2 `~/.hermes/.env` by hash only.
- Verify both unauthenticated rejection and authenticated success for protected `/v1` paths.
- Treat WSL2, Hermes install, installed plugin, token mirroring, plugin parity, and audit visibility as required for Phase 0D local readiness.
- Keep Telegram live acceptance local-only. Require numeric `TELEGRAM_ALLOWED_USERS` when the Telegram env gate is requested.
- Do not treat the Hermes plugin hook as the only guardrail. Hermes gateway configuration must still restrict Telegram to the `agent-org-control` toolset.

## Phase 0E source refresh

- Current Hermes docs now describe both WSL2 and native Windows. Native Windows is still early beta, but gateway, browser tool, MCP servers, cron, and most features are listed as supported. WSL2 remains the verified path on this workstation.
- Hermes WSL2 docs say WSL is useful for POSIX-heavy work, while native Windows is fine or better when avoiding the Windows and WSL boundary matters.
- Hermes Telegram docs still require numeric `TELEGRAM_ALLOWED_USERS`; usernames are not enough.
- Hermes MCP docs recommend filtering tools immediately with explicit includes or excludes, and show a WSL2 to Windows Chrome bridge through `chrome-devtools-mcp`.
- Playwright docs warn against automating the default Chrome user data directory. Use a separate automation profile for repeatable browser workflows.
- n8n human-in-the-loop docs support selective approval for higher-risk tools and Telegram as an approval channel. That fits Phase 0E and 0F better than writing custom approval plumbing first.

Sources checked:

- https://hermes-agent.nousresearch.com/docs/user-guide/windows-wsl-quickstart
- https://hermes-agent.nousresearch.com/docs/user-guide/windows-native
- https://github.com/NousResearch/hermes-agent/blob/main/website/docs/user-guide/messaging/telegram.md
- https://github.com/NousResearch/hermes-agent/blob/main/website/docs/guides/use-mcp-with-hermes.md
- https://playwright.dev/docs/api/class-browsertype
- https://docs.n8n.io/advanced-ai/human-in-the-loop-tools/

## Phase 0H reboot resilience source refresh

- Current Hermes cron docs support recurring jobs, no-agent script jobs, and Telegram delivery. No-agent mode is the right heartbeat shape because it does not spend model calls for a deterministic health summary.
- Hermes cron jobs are executed by the gateway daemon, so a heartbeat job is only useful when the gateway is running after reboot.
- ntfy publishes notifications through simple HTTP POST requests with optional title, priority, and tags. It is the cheapest external watchdog option because it does not require a paid account.
- The current local startup design remains user-logon based. That is acceptable for Docker Desktop and WSL2 on this personal workstation, but it will not run before Windows login.

Sources checked:

- https://github.com/NousResearch/hermes-agent/blob/main/website/docs/user-guide/features/cron.md
- https://docs.ntfy.sh/publish/

## Shared memory source refresh

- Hermes built-in memory uses bounded `MEMORY.md` and `USER.md` files under the active Hermes profile.
- Hermes injects those files into later turns and provides a proactive memory tool for durable facts and preferences.
- Hermes memory writes use locking, atomic replacement, duplicate prevention, and lightweight injection scanning.
- Agent Org previously bypassed this benefit because `/org` posted directly to `org-control`.
- The accepted fix is one Hermes-compatible shared local memory directory used by `org-control` and linked into WSL2 Hermes.
- A bounded redacted `HISTORY.jsonl` file adds recent-work continuity for `/org` and Control Room follow-up requests without storing raw transcripts.

Source checked:

- https://github.com/NousResearch/hermes-agent/blob/main/website/docs/user-guide/features/memory.md

## Phase 0O public-web browser source refresh

- Playwright publishes a pinned Python Docker image with browser binaries and system dependencies. The Python package is still installed separately.
- Playwright warns that its Docker image is not recommended for visiting untrusted websites as root. For crawling and scraping it recommends a separate user and a seccomp profile.
- Playwright recommends `--init` to avoid zombie processes and `--ipc=host` for Chromium stability.
- Playwright browser contexts provide isolated, incognito-like sessions with separate cookies and local storage.
- Agent Org therefore runs a separate internal-only browser worker container under `pwuser`, gives it no control-plane tokens, uses a fresh browser context per read, and blocks private-network requests.

Sources checked:

- https://playwright.dev/python/docs/docker
- https://playwright.dev/python/docs/browser-contexts
- https://playwright.dev/python/docs/browsers

## Phase 1A local web search source refresh

- SearXNG supports a simple HTTP API on `/search` with `q` and `format=json`.
- JSON output must be enabled in `settings.yml` under `search.formats`; otherwise an instance can reject JSON requests.
- SearXNG loads settings from `SEARXNG_SETTINGS_PATH` or `/etc/searxng/settings.yml`, and `use_default_settings: true` keeps a small project settings file maintainable.
- The official container installation path uses the `searxng/searxng` image with `/etc/searxng` mounted for settings.
- Agent Org therefore runs SearXNG as an internal Compose service with no host port, enables JSON output, and exposes search only through `org-control`.

Sources checked:

- https://docs.searxng.org/dev/search_api.html
- https://docs.searxng.org/admin/settings/settings.html
- https://docs.searxng.org/admin/settings/settings_search.html
- https://docs.searxng.org/admin/installation-docker

## Phase 1B task-aware model routing

- LiteLLM already exposes local aliases for default, reason, code, uncensored, and fast-router models.
- The supervisor previously passed `agentorg-default` to all worker and manager calls.
- Phase 1B keeps routing deterministic to avoid spending a model call just to pick a model.
- Code-related requests route workers and manager synthesis to `agentorg-code`.
- Planning and multi-worker synthesis route to `agentorg-reason`.
- Simple research stays on `agentorg-default`.
- `agentorg-fast-router` remains available but unused until ambiguous routing needs justify the extra call.

## Phase 1C browser extract review

- Browser extraction stays inside the existing isolated Playwright worker and remains read-only. The worker returns rendered evidence only: page identity, visible text, markdown, links, metadata, and optional bounded screenshots.
- Model cleanup belongs in `org-control`, not the worker, because the worker must not receive model keys, gateway tokens, human approval tokens, repo mounts, or private files.
- `web_scrape` is low-risk and auto-approved only for public `http` and `https` targets. Private-network and localhost targets remain blocked.
- App-level URL validation blocks obvious SSRF paths and all browser requests pass through the guard, but DNS rebinding is still a residual risk. Phase 1D should add container-level egress proxy or firewall hardening before account workflows or wider browser-write sessions.

## Phase 1D egress proxy hardening

- Playwright Python supports per-context proxy settings through `browser.new_context(proxy={...})`, so the safest integration point is one browser-worker helper that creates every context with the same proxy option.
- MDN documents `CONNECT` as the tunnel mechanism used by HTTP proxies for HTTPS and warns that CONNECT proxies should restrict safe targets and ports.
- Agent Org adds a small internal `egress-proxy` service instead of a broad external proxy stack. It has no published host port, no repo mount, no secrets, and default allowed ports of `80` and `443`.
- Browser-worker still performs initial, redirect, subresource, and final URL validation. The proxy repeats DNS and public-IP validation before opening outbound sockets.
- This is enough for public opportunity discovery. Authenticated account workflows still need domain budgets, persistent automation profiles, and action-level approval policy.

Sources checked:

- https://playwright.dev/python/docs/api/class-browser
- https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Methods/CONNECT

## Phase 2A.2 local deep researcher scan gate

- `langchain-ai/local-deep-researcher` was cloned into ignored quarantine under `runtime/tool-lab/local-deep-researcher`.
- The scanned commit was `e1721099870bb6169a8b30d11a43e1dd7a7853ab`.
- The project license is MIT.
- The callable graph entrypoint is `ollama_deep_researcher.graph:graph`.
- `FETCH_FULL_PAGE=false` prevents the SearXNG code path from calling upstream `fetch_raw_content(url)`, but the source default is `True`, so the worker must set it explicitly.
- Semgrep found 0 source findings.
- pip-audit found 8 dependency vulnerabilities in 6 packages.
- Trivy found 6 HIGH dependency findings in the upstream locked dependency set.
- The adoption was stopped as-is per the approved scan gate.
- Safe retry is `Phase 2A.2b`: keep the same source commit, resolve a worker-owned patched dependency lock, rescan that exact environment, and only then wire an internal-only worker into `org-control`.

Blocking packages from the upstream locked set:

- `langchain-classic 1.0.3`, fixed in `1.0.7`.
- `langchain-core 1.3.0`, fixed in `1.3.3` or `0.3.85`.
- `langsmith 0.7.31`, fixed in `0.8.0`.
- `lxml 6.0.0`, fixed in `6.1.0`.
- `urllib3 2.6.3`, fixed in `2.7.0`.
- `aiohttp 3.13.4`, fixed in `3.14.0`.
- `idna 3.10`, fixed in `3.15`.

## Phase 2A.2b patched local deep researcher adapter

- The retry kept source commit `e1721099870bb6169a8b30d11a43e1dd7a7853ab`.
- The worker owns its dependency lock instead of using upstream `uv.lock`.
- Patched constraints force fixed versions for `aiohttp`, `idna`, `langchain-core`, `langchain-classic`, `langsmith`, `lxml`, and `urllib3`.
- The patched dependency graph passed pip-audit with no known vulnerabilities.
- The patched dependency graph passed Trivy with no HIGH or CRITICAL findings.
- The worker is internal-only, has no published host port, no `.env`, no control-plane tokens, no paid provider keys, no repo mount, and no private runtime mount.
- `org-control` keeps `DISCOVERY_ENGINE=builtin` as the default offline-safe engine.
- `DISCOVERY_ENGINE=local_deep_researcher` calls the worker and falls back to the built-in DiscoveryRunner as `engine_used=builtin_fallback` if the worker is unavailable.
- Control Room displays `engine_used` without changing the scan workflow.

## Phase 2B daily-life assistant review

- The right first slice is pasted text and public URLs, not Gmail, Calendar, OAuth, or sending.
- Raw pasted content must not use the generic `/v1/org/request` path because that path records bounded recent history.
- `daily_assist` is a typed, draft-only action. It can auto-approve because it produces summaries, drafts, questions, and next actions only.
- Pasted text is written to ignored `runtime/daily-inputs/`, read once by the executor, and deleted after success or failure.
- Action payloads and audit logs store metadata and bounded outputs only, not the raw paste.
- Public URL context uses the existing browser-worker extraction path and existing public URL validation.
- Draft replies remain copyable text. A future send action must be a separate reviewed executor behind the human approval token.

## Phase 2C nightly maintenance review

- Architecture review kept maintenance as a typed action behind `org-control`, not a browser or Hermes shell runner.
- Security review required reports to reject raw logs, environment dumps, secret fields, and secret-shaped text before storage.
- Ops review favored a hybrid model: GitHub Actions handles repo and dependency checks, while Windows Task Scheduler handles local runtime files that GitHub cannot see.
- Control Room may show the latest report and run lightweight ledger review, but it must not run PowerShell or arbitrary repair commands.
- Hermes `/org maintenance` returns bounded report text only. `/org maintenance review` calls the same lightweight org-control review path.
- The GitHub workflow uses `actions/upload-artifact@v7` because the upstream action latest release is v7.0.1 as of April 10, 2026.
- The workflow avoids `aquasecurity/trivy-action` and avoids floating Trivy Docker tags. Docker reported that Trivy `0.69.4` and `latest` tags were compromised in March 2026, so Phase 2C uses the pinned `aquasec/trivy:0.69.3` container without a Docker socket.

Sources checked:

- https://github.com/actions/upload-artifact
- https://www.docker.com/blog/trivy-supply-chain-compromise-what-docker-hub-users-should-know/
- https://www.trivy.dev/docs/v0.69/guide/target/container_image/
