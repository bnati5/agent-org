# Model Strategy

This is the durable, evidence-based policy for which local models the org runs, why, and how
model choice is validated and updated over time. It exists because the master plan calls for
"a company of specialized local agents, each on a model suited to its task," and that promise
has to be reconciled with the actual hardware and proven with measurement, not guessed.

## Constraint that drives everything

The workstation is an RTX 3070 Ti with 8 GB VRAM. At Q4_K_M an 8B to 9B model is roughly 5 to
7 GB of weights, plus KV cache for context. That means one 8B-to-9B model fits in VRAM at a
time. Holding two at once does not fit, so any routing table that sends a single request to
several different models forces Ollama to evict and reload between roles, costing seconds per
swap. On this GPU, model-count minimization is a quality lever, not just a speed lever: a
resident model answers immediately and keeps its KV cache warm.

The user direction is quality and intelligence first, speed second. The user can wait. That
does not change the VRAM ceiling, but it does mean we may spend a model swap or CPU offload
when an evaluation proves the quality gain is real.

## Decision: one resident workhorse (chosen by measurement, not by paper benchmarks)

The first plan named `qwen3.5:9b` as the workhorse on the strength of mid-2026 web benchmarks.
Running the actual eval harness on this exact machine reversed that. `qwen3.5:9b` (6.2 GB of
weights) spills about 20 percent of its layers to CPU on the 8 GB card even with flash attention
and a q8 KV cache, so it runs at roughly 40 to 60 seconds per call, while `qwen3:8b` (5.3 GB)
loads 100 percent on GPU at about 7 seconds per call and won the JSON-scoring evaluation. The
measured numbers are recorded in `docs/research-notes.md`.

| Role | Model | Notes |
|------|-------|-------|
| default, reasoning, code, synthesis, JSON scoring, local judge | `qwen3:8b` (5.3 GB) | Resident workhorse. Measured 100 percent GPU at ~7s/call; won the json_scoring eval (checks 1.00, judge 3:1). Qwen3 family: hybrid thinking, tool calling. |
| eval challenger | `qwen3.5:9b` (6.2 GB) | Higher paper score, but spills to CPU on 8 GB (~6x slower) even tuned. Kept as the harness challenger; re-tested as hardware, tuning, or quants change. Not resident. |
| legal adult / creative | `dolphin3:8b` | Loaded on demand only. Rare path, accepts one swap. |
| neutral eval judge | `qwen2.5:7b` (4.7 GB) | A third model, fast and neutral to both candidates, so pairwise judging avoids self-preference bias. |
| tiny classifier (optional) | `qwen3.5:2b` (2.7 GB) | Unused by default. Routing is deterministic today. A learned router would prefer this or an embedding model, not a 4B generative router. |

Why a single workhorse rather than five specialists:

- On 8 GB, five specialists thrash. Pointing default, reasoning, and code at the same model
  means the GPU never reloads between the common roles, so quality-critical work also gets the
  warm, immediate path.
- The measured ceiling on this 8 GB card is an 8B-class model at Q4. A 9B (6.2 GB) already
  spills to CPU; larger models spill further. "Bigger" is not better here when it cannot fit.
- The lesson is the whole point of Slice 2X: validate on the real hardware. The paper-best model
  lost to the older, smaller model that actually fits. The harness caught it on first use.
- DeepSeek-R1 8B distill stays retired from default roles (verbose think traces, weaker strict
  JSON). It remains a harness candidate only.

See `docs/research-notes.md`, sections "Slice 2X ..." and "Slice 2X first real eval result," for
the cited evidence and the measured numbers behind these choices.

## Required pulls before leaving stub mode

`org-control` defaults to `ORG_CONTROL_MODEL_MODE=stub`, so tests and offline runs need no
models. Before switching to live model calls, pull the workhorse:

```
ollama pull qwen3:8b
```

Optional, only if used:

```
ollama pull qwen3.5:9b       # eval challenger, re-tested by the harness
ollama pull qwen2.5:7b       # neutral eval judge
ollama pull dolphin3:8b      # legal adult / creative path
ollama pull qwen3.5:2b       # tiny classifier, if a model router is adopted
```

Ollama does not auto-pull on API calls. A configured-but-unpulled model returns
model-not-found, so a live request that routes to a model you have not pulled will fail.

## Ollama host tuning for 8 GB

Ollama runs on the Windows host, not in Compose, so these are host environment variables. They
let a 6.6 GB model keep useful context inside 8 GB and stay resident. Set them on the host
(PowerShell `setx`, then restart the Ollama service):

| Variable | Value | Why |
|----------|-------|-----|
| `OLLAMA_FLASH_ATTENTION` | `1` | Smaller, faster attention. Frees VRAM for context. |
| `OLLAMA_KV_CACHE_TYPE` | `q8_0` | Quantizes the KV cache so larger contexts fit in 8 GB. |
| `OLLAMA_MAX_LOADED_MODELS` | `1` | Enforces no-thrash on a single 8 GB GPU. |
| `OLLAMA_KEEP_ALIVE` | `30m` | Keeps the workhorse resident between requests. Use `-1` to pin it. |

Applied state: `OLLAMA_FLASH_ATTENTION=1`, `OLLAMA_KV_CACHE_TYPE=q8_0`, and
`OLLAMA_MAX_LOADED_MODELS=1` are set at user scope on this workstation and the Ollama server was
restarted to pick them up. Measured outcome: the tuning helps the resident `qwen3:8b` keep
context headroom, but it does not make `qwen3.5:9b` fit; that model still spilled ~20 percent to
CPU at 4096 context after tuning, which is why it is the challenger and not the workhorse.

## How model choice is validated and updated (the measurement loop)

Model selection is treated as a science, not a static guess. The mechanism is Slice 2X:

1. A role-based eval harness scores candidate models on golden task suites per role (research,
   planning, code, JSON scoring, synthesis, legal-creative). It uses pairwise relative judging
   rather than absolute scalar scores to avoid positional, verbosity, and style biases, plus
   hard programmatic checks (JSON-valid rate, format adherence, refusal rate, latency, tokens
   per second). The local judge is validated against a small human-labeled golden set.
2. Per-call production telemetry records model, latency, tokens per second, JSON validity,
   retries, and critic-pass rate alongside the audit spine.
3. Nightly maintenance re-runs the eval, produces a leaderboard, and proposes routing-table
   changes as draft proposals under the existing approval spine. Offline eval sets the prior,
   online telemetry refines it (a contextual-bandit framing), and a human approves changes.

This is how the org "picks the best model for each kind of work" and keeps doing so as new
local models ship, without any change becoming an unreviewed automatic action.

## Open challenger experiment: larger models via quantization and MoE offload

Owner-approved direction (2026-06-10): explore whether a larger model at lower bits beats the
resident `qwen3:8b` Q4 on our measured tasks. Hardware reality measured the same day: 8 GB
VRAM (about 6.8 GB usable) and 48 GB system RAM (about 31 GB free), which makes a CPU-offloaded
MoE the leading candidate (`qwen3-30b-a3b`: 30B total, 3.3B active, experts in RAM, attention
on GPU), with a 14B dense at IQ3/Q3 as the second challenger. Q2-class dense quants and 32B+
dense are rejected without testing (sub-3-bit quality crossover; unavoidable spill). The
decision gate is the research-grounding eval suite, because low-bit quants degrade verbatim
quote reproduction and schema adherence first, which generic benchmarks miss. The full
experiment design, candidates, decision rule, and done-criteria live in
`docs/phase2y-continuation.md` item P13.
