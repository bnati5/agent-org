# Phase 2A.2 Local Deep Researcher Adapter

Status: patched adapter implemented

## Decision

Do not adopt `langchain-ai/local-deep-researcher` at commit `e1721099870bb6169a8b30d11a43e1dd7a7853ab` using its current locked dependency set.

The source is a good architectural fit, but the scan gate found HIGH dependency findings. The approved Phase 2A.2 plan said to stop adoption when high or critical dependency risk appears, so this slice ships the scan report and rejection note instead of wiring the worker into `org-control`.

## What Was Scanned

- Repository: `https://github.com/langchain-ai/local-deep-researcher`
- Commit: `e1721099870bb6169a8b30d11a43e1dd7a7853ab`
- Local ignored checkout: `runtime/tool-lab/local-deep-researcher`
- License: MIT
- LangGraph entrypoint: `ollama_deep_researcher.graph:graph`
- Input shape: `{"research_topic": "..."}`
- Output shape: `{"running_summary": "..."}`

## Scan Results

Local scan artifacts were written under `runtime/tool-lab/scan-results/`. That directory is ignored and is not committed.

Summary:

- License check: MIT, acceptable.
- Semgrep: 0 findings.
- pip-audit: 8 known vulnerabilities in 6 packages.
- Trivy: 6 HIGH findings.

Blocking Trivy findings:

| Package | Installed | Fixed | Severity | Issue |
| --- | --- | --- | --- | --- |
| `langchain-classic` | `1.0.3` | `1.0.7` | HIGH | LangSmith public prompt pull deserialization path |
| `langchain-core` | `1.3.0` | `1.3.3` or `0.3.85` | HIGH | LangChain unsafe deserialization path |
| `langsmith` | `0.7.31` | `0.8.0` | HIGH | Public prompt pull deserialization path |
| `lxml` | `6.0.0` | `6.1.0` | HIGH | Local file disclosure through XML parser defaults |
| `urllib3` | `2.6.3` | `2.7.0` | HIGH | Redirect header disclosure |
| `urllib3` | `2.6.3` | `2.7.0` | HIGH | Decompression resource exhaustion |

Additional pip-audit findings:

- `aiohttp 3.13.4`, fixed in `3.14.0`.
- `idna 3.10`, fixed in `3.15`.

## Source Review Findings

The package is callable from a narrow worker:

```python
from ollama_deep_researcher.graph import graph

result = graph.invoke(
    {"research_topic": topic},
    config={
        "configurable": {
            "search_api": "searxng",
            "fetch_full_page": False,
            "llm_provider": "ollama",
            "local_llm": "qwen3:8b",
            "ollama_base_url": "http://host.docker.internal:11434/",
            "max_web_research_loops": 2,
        }
    },
)
```

Important caveat: upstream `Configuration.fetch_full_page` defaults to `True` in source. It must be set explicitly to `False` in worker environment and per-call config.

With `SEARCH_API=searxng` and `FETCH_FULL_PAGE=false`, this code path uses SearXNG snippets and does not call upstream `fetch_raw_content(url)`. SearXNG itself still performs search. Rendered page extraction should remain in the existing `browser-worker`.

## Rejection Rationale

The repo should not run the upstream locked dependency set in the control plane, even inside an isolated worker, because the fixes are available and this project already has a scan gate. The safe route is to retry adoption with patched dependency constraints, then scan the exact resolved worker environment before wiring it into Compose.

## Safe Retry Plan

Create a follow-up slice, `Phase 2A.2b`, with these constraints:

1. Keep the source commit pinned to `e1721099870bb6169a8b30d11a43e1dd7a7853ab`.
2. Do not install from the upstream `uv.lock`.
3. Add worker-level dependency constraints that force at least:
   - `aiohttp>=3.14.0`
   - `idna>=3.15`
   - `langchain-core>=1.3.3`
   - `langchain-classic>=1.0.7`
   - `langsmith>=0.8.0`
   - `lxml>=6.1.0`
   - `urllib3>=2.7.0`
4. Run `uv lock` for the worker and scan that resolved environment.
5. Proceed only if pip-audit and Trivy have no HIGH or CRITICAL findings.
6. Keep the worker internal-only:
   - no published ports,
   - no `.env` file,
   - no gateway token,
   - no human token,
   - no API provider keys,
   - no repo mount,
   - no private runtime mount.
7. Force local-only settings:
   - `SEARCH_API=searxng`
   - `SEARXNG_URL=http://searxng:8080`
   - `FETCH_FULL_PAGE=false`
   - `LLM_PROVIDER=ollama`
   - `OLLAMA_BASE_URL=http://host.docker.internal:11434/`
8. Add `engine_used` to `OpportunityScanResponse` only after the patched worker passes the scan gate.

## Current Outcome

The as-is adoption was blocked. The safe retry was implemented in Phase 2A.2b with a worker-owned patched dependency lock.

## Patched Adapter

The patched adapter keeps the same source commit and adds worker-owned dependency constraints. The patched resolved environment was scanned before implementation:

- pip-audit: no known vulnerabilities found.
- Trivy: no HIGH or CRITICAL findings.
- Semgrep: upstream source scan found 0 findings, and the patched retry did not change upstream source.

Patched dependency floor:

- `aiohttp>=3.14.0`
- `idna>=3.15`
- `langchain-core>=1.3.3`
- `langchain-classic>=1.0.7`
- `langsmith>=0.8.0`
- `lxml>=6.1.0`
- `urllib3>=2.7.0`

Tracked implementation:

- `services/deep-research-worker/`
- `services/org-control/src/org_control/deep_research.py`
- `DISCOVERY_ENGINE=builtin|local_deep_researcher`
- `DEEP_RESEARCH_WORKER_URL=http://deep-research-worker:8200`

The public interface stays `POST /v1/opportunities/scan`. `engine_used` is additive and reports one of:

- `builtin`
- `local_deep_researcher`
- `builtin_fallback`

The worker is internal-only and receives no org-control gateway token, human approval token, paid provider keys, repo mount, private runtime mount, or published host port.

The worker forces:

- `SEARCH_API=searxng`
- `SEARXNG_URL=http://searxng:8080`
- `FETCH_FULL_PAGE=false`
- `LLM_PROVIDER=ollama`
- `OLLAMA_BASE_URL=http://host.docker.internal:11434/`

If `DISCOVERY_ENGINE=local_deep_researcher` and the worker fails, org-control falls back to the built-in DiscoveryRunner and marks the result as `engine_used=builtin_fallback`.
