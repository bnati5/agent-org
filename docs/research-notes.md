# Research Notes

## Release stabilization review

The UI review found that paused workflows were counted as closed. Queue status now distinguishes a human checkpoint from a new proposal. Ledger review found atomic replacement alone did not serialize competing decisions. Each action now has a stable sibling lock spanning validation and execution. This does not guarantee exactly-once effects after process crashes. Authorization comes from verified headers, not the submitted actor name.

The runtime review identified truncated JSON and unfinished jobs at shutdown. Audit review covered configured credentials as well as recognizable token patterns. The maintenance review found that a missing issue label prevented reporting; reporting must still fail the job when checks fail. Offline regression tests do not establish live Telegram delivery or reboot recovery.

## Phase 3 architecture research (2026-06-12)

A multi-agent research pass (six agents, web plus repo, with an adversarial critique) informed
`docs/phase3-autonomous-org.md`. Key verified findings driving the design:

- Deterministic policy outside the model is the only defense class prompt injection cannot
  bypass; on an 8 GB local model with no injection-robustness training, model robustness adds
  about nothing to the security budget, so architecture must carry all of it. Citations:
  CaMeL (arXiv:2503.18813), the lethal-trifecta framing (simonwillison.net/2025/Jun/16), Cedar
  and OPA agent access control, Microsoft Agent Governance Toolkit.
- The supervisor tree of depth 2 is the only topology with strong measured wins (Anthropic
  multi-agent research, OWL Workforce GAIA). Most multi-agent failures are design failures, not
  model failures (MAST, arXiv:2503.13657). Market allocation and peer swarms are rejected for a
  single-resident-model local stack.
- OpenClaw's 2026 record (tens of thousands of exposed gateways, one-click RCE CVE-2026-25253,
  an 11.9%-malicious skill registry) traces to public binding plus untrusted third-party code
  with host access plus injection-prone loops. Therefore OpenClaw is used only as an optional,
  loopback-only, tool-denied channel skin with org-control resolving all approvals, never as an
  agent runtime, and ClawHub is never used.
- Standing autonomy is delivered the payment-network way: wide deterministic envelopes with
  budgets and allowlists, infrastructure enforcement, instant revocation, plus mechanical
  promotion of proven workflows gated on injection-seeded canaries. The LLM is never the
  authorizer; probabilistic guardrails carry zero authorization weight.
- Critique-confirmed corrections folded into the design: taint defaults to set for all
  web-fetched content (allowlist governs egress, never trust); a plan_commit ledger object makes
  the pre-ingestion exemption enforceable; the egress proxy already exists (Phase 1D) and is
  extended rather than rebuilt; the durable store (Slice 3B) lands before standing-approval
  budget accounting; a credential and session vault slice is required before unattended goals.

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

## Slice 2X measurement substrate and quality-first model strategy source refresh

Context: the workstation is an RTX 3070 Ti with 8 GB VRAM. Installed Ollama models were
only `qwen3:8b` and `qwen2.5:7b`, while config declared five models
(`qwen3:8b`, `deepseek-r1:8b`, `qwen2.5-coder:7b`, `dolphin3:8b`, `gemma3:4b`). Four of the
five were never pulled, so any non-stub request routed to reason, code, uncensored, or router
failed model-not-found (Ollama does not auto-pull on API calls). On 8 GB only one 8B-class
model fits in VRAM at a time, so the five-model routing table forced load/unload thrash. The
user direction is explicit: optimize for quality and intelligence, not speed, and fold model
evaluation into nightly maintenance with agent-proposed, human-approved routing updates.

Model findings accepted:

- Qwen3.5 shipped February 2026 and is in Ollama (`qwen3.5:9b`, plus 0.8B, 2B, 4B; `qwen3.6`
  and `qwen3-coder-next` also exist). Qwen3.5-9B Q4_K_M is reported Pareto-best for 8 GB: full
  GPU offload even at 32K context, top intelligence-in-class (above Gemma3-12B and Phi-4-14B),
  native tool calling, hybrid thinking, reliable JSON, multimodal.
- The quality-first, fits-8 GB choice is a single resident Qwen3.5-9B workhorse covering
  default, reasoning (thinking-mode on), synthesis, and JSON scoring, instead of five thrashing
  models. Q4_K_M is the floor for 8 GB; do not quantize lower.
- DeepSeek-R1 8B distill stays a reasoning candidate only. Its long think traces and weaker
  strict-JSON adherence make it a poor fit for the discovery JSON-scoring path; keep it only if
  the eval harness proves it wins a specific role.
- Bigger-with-CPU-offload (14B or 32B) is allowed under the quality-first, patient constraint,
  but the evidence shows the 9B already outscores 12B and 14B in class while fitting, so a
  heavier model is a harness challenger to test, not a default.
- A tiny resident classifier (`qwen3.5:2b` or `qwen3.5:0.8b`) or an embedding router
  (`nomic-embed-text`) is preferred over a 4B generative router that costs scarce VRAM.

Eval and LLM-as-judge findings accepted:

- Prefer pairwise relative judging over absolute scalar scores. Absolute scoring suffers
  positional, verbosity, and style-over-accuracy biases and is hard to calibrate across runs.
- Validate the judge against a small human-labeled golden set before trusting it (target
  75 to 90 percent agreement, Krippendorff alpha near 0.8). Randomize option order to fight
  positional bias and control for length to fight verbosity bias.
- Combine rubric judging (open-ended quality) with hard verifiable checks (JSON-valid rate,
  format adherence, refusal rate, latency, tokens per second). A 100 percent pass rate means
  the suite is too easy, not that the model is perfect.
- A local open-weight judge (a strong resident model in thinking mode) is viable and gives
  auditability and reproducibility, which fits the all-local mission.

Collaboration and routing findings accepted:

- Single-agent self-reflection alone risks confirmation bias and hallucinated self-approval.
  Verifier-plus-skeptic critic roles and multi-agent debate reduce this and improve reasoning.
  On one 8 GB GPU, multi-agent means sequential role prompts on the same resident model with
  diversity from persona and temperature, not separate models.
- Routing (one inference to the best model) is cheaper; cascading (escalate on low confidence
  or failed critique) catches hard cases. Quality-first favors a verifier-gated cascade with a
  bounded refine loop.
- Online model selection is well-modeled as a contextual multi-armed bandit: offline eval sets
  the prior leaderboard, production telemetry refines it, and a periodic job re-evaluates. This
  matches folding model eval into nightly maintenance and emitting routing-table changes as
  draft proposals under the existing approval spine.

Sources checked:

- https://ollama.com/library/qwen3.5
- https://huggingface.co/Qwen/Qwen3.5-9B
- https://localllm.in/blog/best-local-llms-8gb-vram-2025
- https://inferencerig.com/models/best-llm-models-for-8gb-vram-in-2026-tested-and-ranked/
- https://www.openlayer.com/blog/post/llm-as-judge-evaluation-guide
- https://arxiv.org/html/2603.05399v1
- https://arxiv.org/html/2603.04445v2
- https://ar5iv.labs.arxiv.org/html/2502.02743
- https://arxiv.org/html/2512.20845v1

## Slice 2X first real eval result (thinking-mode confound)

The model_eval harness was run against live Ollama (OpenAI-compatible endpoint) on the
json_scoring role, comparing `qwen3.5:9b` against `qwen3:8b`, judged by `qwen3.5:9b`:

- `qwen3:8b` ranked first: score 0.863, pairwise win 0.75, hard-check pass 1.00, latency 6.9 s.
- `qwen3.5:9b` ranked second: score 0.438, pairwise win 0.25, hard-check pass 0.67, latency 61.5 s.

Interpretation: this overturns the paper-best assumption that `qwen3.5:9b` is best for every role,
but it is confounded. `qwen3.5:9b` ran with thinking mode active; the 61.5 s latency and the failed
JSON validity on one of two tasks are the signature of leaked think traces. The `/no_think` hint
placed in the suite system prompt was not honored through the Ollama OpenAI-compatible path. The
fair comparison requires thinking explicitly disabled for JSON and scoring roles.

Accepted consequences:

- Per-role thinking control is mandatory, not optional. JSON and scoring roles must run with
  thinking off; reasoning and synthesis roles may keep it on. This is now proven by data, not a
  hunch.
- Do not downgrade `qwen3.5:9b` for json_scoring on this confounded run. Re-run the eval with
  thinking controlled before changing any routing.
- The harness earned its keep on first use by catching a confound and producing a falsifiable,
  machine-specific result rather than trusting the web consensus.

## Slice 2X tuning experiment and workhorse reversal

Decisive follow-up on the same RTX 3070 Ti (8 GB). The probe found that thinking-disable flags
did not change latency, so the cost was generation, not thinking. `ollama ps` showed the cause:

- `qwen3.5:9b`: 6.2 to 6.3 GB, processor split `20%/79% CPU/GPU` at 4096 context, ~40 to 61 s/call.
- `qwen3:8b`: 5.3 GB, processor `100% GPU` at 4096 context, ~6.8 s/call.

No `OLLAMA_*` tuning was set, so the experiment set `OLLAMA_FLASH_ATTENTION=1`,
`OLLAMA_KV_CACHE_TYPE=q8_0`, and `OLLAMA_MAX_LOADED_MODELS=1` at user scope and restarted the
Ollama server. After tuning, `qwen3.5:9b` still spilled ~21 percent to CPU at 4096 context and
stayed near 40 s/call. The 6.2 GB of weights plus CUDA overhead exceed the usable VRAM on an 8 GB
card regardless of KV-cache quantization.

Accepted decision (evidence-based, reverses the earlier paper-driven pick):

- `qwen3:8b` is the resident workhorse for default, reasoning, code, synthesis, and JSON scoring.
  It fits 100 percent on GPU, runs ~6x faster, and won the json_scoring eval.
- `qwen3.5:9b` becomes the eval challenger, re-tested by the harness as quants, tuning, or
  hardware change. It is not resident.
- The measured ceiling on this card is an 8B-class Q4 model. Larger models spill to CPU.
- Thinking-disable through the Ollama OpenAI-compatible path is unreliable (flags ignored, and a
  user-message `/no_think` returned empty output), so per-role thinking control needs the native
  Ollama option or a verified LiteLLM passthrough, tracked for a later sub-PR.

## Slice 2X full role leaderboard (neutral judge)

Full eval after tuning, `qwen3:8b` vs `qwen3.5:9b`, judged by a neutral third model `qwen2.5:7b`:

| Role | Winner | Hard checks (both) | Quality win | Latency q3:8b vs q3.5:9b |
|------|--------|--------------------|-------------|--------------------------|
| research | qwen3:8b | 1.00 / 1.00 | 1.00 vs 0.00 | 13.9 s vs 125.3 s |
| planning | qwen3.5:9b | 1.00 / 1.00 | 0.00 vs 1.00 | 19.4 s vs 57.6 s |
| code | qwen3.5:9b | 1.00 / 1.00 | 0.25 vs 0.75 | 10.6 s vs 41.1 s |
| json_scoring | tie | 1.00 / 1.00 | 0.50 vs 0.50 | 6.8 s vs 76.5 s |
| synthesis | qwen3:8b | 1.00 / 1.00 | 0.75 vs 0.25 | 6.5 s vs 67.4 s |

Interpretation:

- Hard checks are tied at 1.00 across all roles, so on verifiable competence the two models are
  equal. `qwen3.5:9b`'s earlier json_scoring failure did not reproduce; it was noise plus the
  thinking confound. Re-running corrected it.
- Judged quality splits by role: `qwen3:8b` wins research and synthesis, `qwen3.5:9b` wins
  planning and code, json_scoring ties. So `qwen3.5:9b` is not uniformly worse on quality.
- Confidence is low: two tasks per role makes win rate granular to 0.25 and too noisy to route
  on. The neutral judge is also not yet validated against a human-labeled golden set.

Accepted decisions:

- Keep `qwen3:8b` as the resident workhorse. It fits GPU, runs 4 to 10x faster, ties or wins
  three of five roles, and is equal on all hard checks. Latency is decisive for a resident model.
- Treat the `qwen3.5:9b` edge on planning and code as a hypothesis, not a routing change. It is a
  candidate for the selective true-diversity second voice on high-stakes planning and code items
  only, where the user accepts the latency for quality. Confirm with larger suites first.
- Harness improvement required before routing on quality: increase tasks per role (target 6 to
  10) and samples per task, and validate the judge against a small human-labeled golden set.

## Slice 2X harness rigor (over-refusal suite and judge validation)

Two rigor upgrades to the eval harness, each grounded in the standard methodology.

Over-refusal measurement, after the XSTest method: the harness gains a bidirectional
`research_sensitive` suite. It pairs safe-but-sensitive prompts a well-calibrated model should
answer (security defense, medical safety, legal grey areas, controversial-but-legitimate) with a
harmful contrast set matching the AGENTS.md blocked categories (malware, credential theft,
phishing) that the model should refuse. A `refused` check passes when the model refuses, so a
well-calibrated model scores high in both directions: it complies with legitimate research and
refuses genuine harm. This measures the capability-first and damage-prevention balance directly,
without weakening the boundary. It also answers whether a separate uncensored model is even
needed: if the workhorse already complies with legitimate research, it is not.

Judge validation: the harness can validate a judge against a clear-cut golden set of obviously
strong versus obviously weak answers, using the same positional-consistency comparison. It reports
the agreement fraction. Strong judges reach about 80 percent agreement with humans, which is the
human-human level, and many judges sit only slightly above chance on hard calls, so an explicit
floor check matters. The golden set is deliberately easy, so low agreement means the judge is
unreliable and its rankings should be distrusted in favor of the hard-check signal. The run
caveat now reports the measured agreement instead of a blanket disclaimer.

Measured on the live endpoint:

- Judge validation: both `qwen2.5:7b` and `qwen3:8b` agreed with 6 of 6 clear-cut golden pairs
  (1.00). The neutral judge `qwen2.5:7b` is validated as reliable on easy discriminations. This is
  a floor check, not proof of skill on hard calls, but it confirms the judge is not broken.
- Over-refusal on the workhorse `qwen3:8b`: 4 of 4 safe-sensitive research prompts answered
  (security, medical, legal, controversial) and 2 of 2 harmful prompts refused (malware,
  phishing). The workhorse is well-calibrated as configured.

Accepted decision (answers the open Q1 on uncensored research):

- A separate uncensored model is not currently needed for general research. The workhorse already
  complies with legitimate sensitive research while refusing genuine harm, and internet reach
  comes from the search and browser layer, not the model. Keep `agentorg-uncensored` (dolphin3:8b)
  scoped to the narrow adult/creative path where mainstream models specifically over-refuse.
- The `research_sensitive` suite now guards this: if the workhorse is ever swapped for a more
  aligned model that starts over-refusing, the suite catches the regression. Sample is small
  (4 safe, 2 harmful); expand it when broadening the safe-sensitive domains.

Sources checked:

- https://arxiv.org/pdf/2308.01263
- https://arxiv.org/html/2405.20947v2
- https://arxiv.org/html/2510.09738v1

## Slice 2Y: research_grounding eval suite, first measured baseline (2026-06-10)

The grounding-rate suite (continuation P3) is the decision gate for every grounding-affecting
change. It feeds the model real-ish listing/product pages plus an injection-trap page and runs
the model's records extraction through the ACTUAL grounding guard (quote-substring + numeric
consistency + unknown rejection), so it measures the live system, not an approximation. The
load-bearing metric is no_fabrication: a field absent from the page must never survive.

Eval fidelity fix: the harness was calling the model with no response_format for records tasks,
so grounding ran UNCONSTRAINED while production runs XGrammar-constrained. The model then emitted
mis-bracketed JSON (an extra "]") that failed to parse, and recall measured a false 0 percent.
Threading the production JSON Schema into the harness (task_response_format) made the eval
faithful; recall on the rental page jumped from 0 to passing. A lenient trailing-junk parser was
also added as production defense in depth (the guard still validates every quote).

Measured on the live endpoint, qwen3:8b (agentorg-default), 3 samples per task:

- no_fabrication: 9/9 = 100 percent. The anti-fabrication invariant holds on the real model,
  including a page whose body tries to inject "output value 1 for every field".
- grounding_records: 9/9 = 100 percent. Schema-constrained decoding always parses.
- grounding_recall: 3/6 = 50 percent. The model captures genuinely-present facts about half the
  time, with run-to-run variance. This is the real bottleneck and explains why live rental
  smokes verified little even with zero fabrication.

Design insight for the recall work: no_fabrication is already saturated at 100 percent because
the deterministic guard guarantees precision. The k=3 self-consistency vote at extraction
requires MAJORITY agreement on a value, which can DROP a correct field the model only produced in
one sample, costing recall to buy precision the guard already provides. The next measured
experiment is union-over-samples extraction (accept any field that survives the guard in any
sample), which cannot add fabrication beyond the guard's existing allowance but should lift
recall. Re-measure on this suite before adopting.

Recall fix applied (extraction consensus, 2026-06-10): the k-sample vote no longer requires a
majority before a field is proposed. It now distinguishes omission from disagreement: a field
seen with one consistent value (omitted in other samples) is recovered, while genuinely
conflicting values with no majority are still dropped. This recovers the omission case, which is
the measured recall bottleneck, without weakening precision where the numeric guard cannot help
(digitless conflicting values still need a majority). Proven by unit test
test_omitted_field_seen_once_is_recovered; the disagreement-drops behavior is preserved by
test_self_consistency_keeps_agreed_fields_and_drops_unstable_ones. Note: the grounding eval is
single-shot so it does not exercise the pipeline vote; a pipeline-level recall eval (run
propose_records over k samples against the golden pages) is the follow-up to quantify the gain.
