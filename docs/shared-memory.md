# Shared Persistent Memory

Agent Org now shares bounded persistent memory across Telegram, Hermes, and the Control Room.

## What It Remembers

The automatic curator stores low-risk durable facts when a request contains:

- `remember that ...`
- `my name is ...`
- `call me ...`
- `my timezone is ...`
- `I prefer ...`
- `I do not want ...`

Examples:

```text
/org remember that I prefer short status updates
/org I prefer implementation work in small PRs.
```

The next `/org` request receives the stored context automatically. The Control Room uses the same memory because recall happens inside `org-control`, not inside a frontend.

## Telegram Commands

List memories:

```text
/org memories
```

Store an explicit durable fact:

```text
/org remember the workstation uses Windows 11 with WSL2
```

## Storage

The shared files are local and ignored by git:

```text
runtime/memory/MEMORY.md
runtime/memory/USER.md
runtime/memory/HISTORY.jsonl
```

`HISTORY.jsonl` stores bounded redacted summaries of recent Agent Org requests and outcomes. It gives follow-up requests short-term continuity without storing raw transcripts. Older records are pruned automatically.

Link WSL2 Hermes to the same files once:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\link-hermes-shared-memory.ps1
```

The script backs up an existing Hermes memories directory before creating the link. If both locations contain different files, it stops and requires a manual merge.

## API

Protected endpoints:

```text
GET  /v1/memory
POST /v1/memory/remember
```

Memory contents are not exposed through `/health` or `/ready`.

## Guardrails

- Secret-shaped content is rejected.
- Prompt-injection-shaped content is rejected.
- Entries are bounded by character limits.
- Writes use atomic replacement.
- Memory write and recall events are audited.
- Recent work history is redacted, bounded, and limited to the latest few requests.
- Workers still cannot write long-term memory directly.

This is curated memory plus a small recent-work buffer, not a task database. Large transcripts and long-running task state belong in the audit and a future work-history layer.
