# ADR 0002: Shared Hermes-Compatible Memory

## Status

Accepted.

## Context

Hermes has built-in durable memory through bounded `MEMORY.md` and `USER.md` files. Agent Org originally used Hermes only as a Telegram transport. The `/org` command posted directly to `org-control`, and the Control Room also posted directly to `org-control`. Neither path received Hermes memory context.

A Telegram-only fix would leave the Control Room forgetful. A second unrelated memory framework would add needless complexity.

## Decision

Use one local shared memory directory:

```text
C:\Projects\agent-org\runtime\memory
```

`org-control` mounts the directory at `/app/runtime/memory`. WSL2 Hermes links `~/.hermes/memories` to the same directory through `scripts/link-hermes-shared-memory.ps1`.

The files keep Hermes format:

```text
MEMORY.md
USER.md
```

Entries are bounded, separated with the Hermes section delimiter, and written atomically. `org-control` recalls the bounded memory before supervisor delegation and injects it as persistent context for workers and the manager.

`org-control` also stores a bounded redacted recent-work file:

```text
HISTORY.jsonl
```

This lets a later request continue recent work without requiring the operator to restate the full context. It stores short redacted summaries, not raw transcripts. The file keeps only the newest bounded set of records.

`org-control` automatically stores only:

- explicit remember requests;
- stable user profile statements such as `I prefer ...`;
- stable user profile statements such as `my name is ...`.

Automatic writes are scanned for secret-shaped values, prompt-injection-shaped content, invisible unicode, reserved delimiters, and size limits.

## Consequences

- Telegram and Control Room share one memory source.
- Hermes remains useful without becoming a second policy engine.
- Memory stays local and inspectable.
- Broad semantic extraction is deferred until local-model curation has tests and clear value.
- Task progress and large transcripts do not belong in curated memory.
- Recent request summaries stay bounded and redacted in `HISTORY.jsonl`.
