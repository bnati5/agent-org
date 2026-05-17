# Phase 0E Action Ledger Review

Reviewed by: Claude Code (claude-sonnet-4-6), 2026-05-17

## Scope

Files merged in PR #8 (dab666d):

- `services/org-control/src/org_control/actions.py`
- `services/org-control/src/org_control/api/routes.py`
- `services/org-control/src/org_control/models.py`
- `services/org-control/src/org_control/policies.py`
- `services/org-control/src/org_control/audit.py`
- `services/org-control/tests/test_actions.py`

Two subagents ran independently: a security review subagent and an architecture review subagent. Findings were cross-checked before this document was written.

---

## Findings summary

| # | Severity | Category | Title | Disposition |
|---|----------|----------|-------|-------------|
| 1 | HIGH | Architecture | Error paths in `approve()` and `reject()` write to disk | Patched in this PR |
| 2 | HIGH | Architecture | Error paths in `execute()` write to disk | Patched in this PR |
| 3 | MEDIUM | Architecture | `reject()` allows rejecting already-approved actions | Filed as issue |
| 4 | MEDIUM | Architecture | No explicit state machine transition table | Filed as issue |
| 5 | MEDIUM | Security | Race condition on approve/execute (TOCTOU, no file locking) | Filed as issue |
| 6 | MEDIUM | Security | Non-atomic disk writes (write_text is not atomic) | Filed as issue |
| 7 | MEDIUM | Security | Audit redaction gaps (AWS keys, connection strings) | Filed as issue |
| 8 | LOW | Architecture | `list()` reads all action files (no pagination) | Filed as issue |
| 9 | INFO | Security | UUID4 entropy on Windows | No issue (os.urandom backed) |
| 10 | INFO | Security | Token comparison timing safety | No issue (compare_digest used correctly) |
| 11 | FALSE POSITIVE | Security | Empty approval token bypass | Not a bug (see analysis below) |

---

## Detailed findings

### Finding 1 (HIGH, PATCHED): Error paths in approve() and reject() write to disk

**Location**: `actions.py:162-168`, `actions.py:172-179`, `actions.py:196-202`

**Description**: When `approve()` encounters an invalid status (not "proposed") or a non-human actor, it creates a policy-block decision, writes it to disk via `_write()`, and returns. When `reject()` encounters an invalid status, it does the same. This overwrites the action's original persisted decision with a transient error decision.

Example: an action is created with `status=executed, decision.allowed=True` (from the successful execution). A caller then tries to approve this action (which is invalid). The error path writes `decision.allowed=False, reason="cannot approve action with status executed"` back to disk. The action now has contradictory state: `status=executed` but `decision.allowed=False`. The original execution decision is permanently lost.

**Fix applied**: Removed `_write()` from all error paths in `approve()` and `reject()`. Error paths now return a `model_copy()` of the action with the error decision in memory only. The `_audit()` call is kept so the attempt is recorded. Disk state is preserved.

**Tests added**: `test_approve_error_does_not_mutate_disk_state` verifies that an invalid approve attempt (wrong actor) does not change the persisted decision field.

---

### Finding 2 (HIGH, PATCHED): Error paths in execute() write to disk

**Location**: `actions.py:220-222`

**Description**: When `execute()` is called on an action that fails policy evaluation (e.g., a proposed-but-not-approved message_send), the code updates the action's decision field and writes to disk. This creates an asymmetry: `dry_run=True` on a blocked action correctly does NOT write to disk, but `dry_run=False` on a blocked action DOES write to disk, overwriting the original proposal decision.

The `test_dry_run_denied_action_does_not_mutate_decision` test confirms the dry_run path is correct; a corresponding test for the non-dry-run path was missing.

**Fix applied**: Removed `_write()` from the execution failure path. The response still reflects the block decision (from `model_copy()` in memory), and the audit event is still recorded, but disk state is not mutated on a failed execute attempt.

---

### Finding 3 (MEDIUM, FILED AS ISSUE): reject() allows rejecting approved actions

**Location**: `actions.py:190`

**Description**: The status guard in `reject()` is `if action.status not in {"proposed", "approved"}`, meaning a human-approved action can be silently rejected by anyone with the gateway token. This contradicts the autonomy ladder intent: once human-approved, an action should require explicit human revocation rather than being rejectable by org_control. Whether this is a bug or a design choice depends on whether "revoke approval" is a valid flow, which the Phase 0F design should clarify.

**Recommendation**: If rejecting an approved action is valid, add a separate audit event type (`action_approval_revoked`) and require the human token for it. If it is not valid, change the guard to `if action.status != "proposed"`.

---

### Finding 4 (MEDIUM, FILED AS ISSUE): No explicit state machine transition table

**Location**: `models.py:119`, `policies.py:146-174`, `actions.py` throughout

**Description**: The valid status transitions (proposed to approved/rejected/blocked, approved to executed/rejected) are enforced piecemeal across `approve()`, `reject()`, `execute()`, and `evaluate_action_execution()`. There is no single place that defines the full allowed transition graph. This makes it easy to miss transitions when adding new action types or statuses in Phase 0F.

**Recommendation**: Add an `ALLOWED_TRANSITIONS` constant and validate against it at the start of each state-mutating method. Example:

```python
ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    "proposed": {"approved", "rejected"},
    "approved": {"executed"},
    "rejected": set(),
    "executed": set(),
    "blocked": set(),
}
```

---

### Finding 5 (MEDIUM, FILED AS ISSUE): Race condition on approve/execute (TOCTOU)

**Location**: `actions.py:156-184`, `actions.py:205-240`

**Description**: Both `approve()` and `execute()` follow a read-check-write pattern (get from disk, check status, write to disk) with no file locking. Under concurrent requests, two callers can both read an action in "proposed" state and both successfully approve it. The second write silently overwrites the first, creating two audit records for a single approval with only the second persisted on disk.

**Impact for Phase 0F**: The Telegram approval flow will make concurrent access more likely (approve arrives via Telegram while execute is triggered via API).

**Recommendation**: Use file-level locking around the read-check-write cycle, or adopt an atomic rename pattern (write to a temp file, rename to the canonical path). This is tracked as a Phase 0F prerequisite.

---

### Finding 6 (MEDIUM, FILED AS ISSUE): Non-atomic disk writes

**Location**: `actions.py:73`

**Description**: `Path.write_text()` is not atomic on any OS. A crash between the old file being truncated and the new content being flushed leaves a corrupted (empty or partial) action file. A subsequent `list()` or `get()` call will fail to parse it, which propagates as an unhandled exception.

**Recommendation**: Use a write-then-rename pattern:

```python
import tempfile, shutil

tmp = self.action_dir / f".tmp-{safe_action.action_id}"
tmp.write_text(safe_action.model_dump_json(indent=2) + "\n", encoding="utf-8")
shutil.move(str(tmp), str(self._path_for(safe_action.action_id)))
```

---

### Finding 7 (MEDIUM, FILED AS ISSUE): Audit redaction gaps

**Location**: `audit.py:12-16`

**Description**: The `SECRET_PATTERNS` list covers Anthropic/OpenAI-style API keys (`sk-...`), Telegram bot tokens, and generic `key=value` patterns. It does not cover AWS access key IDs (`AKIA...`), Azure connection strings, GCP JSON service account blobs, PostgreSQL connection URIs (`postgresql://user:pass@host`), or JWT tokens (three base64 segments separated by dots).

For the current Phase 0E scope (only `browser_read` against a local test page), this is low urgency. As Phase 0F adds real browser actions with richer payloads, the risk increases.

**Recommendation**: Add patterns for common secrets before Phase 0F ships real browser integration.

---

### Finding 8 (LOW, FILED AS ISSUE): list() reads all action files

**Location**: `actions.py:146-154`

**Description**: `list()` reads and parses every `.json` file in the action directory. With no pagination or TTL, a long-running deployment accumulates action files indefinitely. The response time and memory use grow linearly.

**Recommendation**: Add `limit` and `offset` parameters, and optionally add an index file or directory sharding after a threshold.

---

### Finding 9 (INFO, NO ISSUE): UUID4 entropy on Windows

Python's `uuid.uuid4()` uses `os.urandom()` on Windows, which is backed by `CryptGenRandom`. No entropy concern.

---

### Finding 10 (INFO, NO ISSUE): Token comparison timing safety

Both `require_gateway_token` and `require_human_approval_token` use `secrets.compare_digest()`. The `if not provided:` short-circuit before `compare_digest` is safe: a zero-length token is rejected before reaching the constant-time comparison, so no oracle is created.

---

### Finding 11 (FALSE POSITIVE): Empty approval token bypass

The security subagent flagged that `compare_digest("", "")` returns True and could bypass authentication if `HUMAN_APPROVAL_TOKEN` is empty. This is not a bug. When `human_approval_token` is empty, `require_human_approval_token` raises `HTTP 403` immediately (line 103-106) before any token comparison. No bypass is possible.

---

## What was not found

- Path traversal: `_safe_action_id()` normalizes all inputs through `UUID()`. Any non-UUID string (including `../etc/passwd` variants) is rejected and returns None.
- SQL injection: no database is used.
- Payload size bypass: the validator uses `len(str(self.payload))`, which is conservative (Python's dict str representation includes formatting overhead). The limit is safe.
- Insecure secret key parts: `SECRET_KEY_PARTS` in `actions.py` correctly matches "token", "secret", "password", "credential", "api_key", "apikey". The test `test_action_ledger_redacts_payload_and_description` confirms "access_token" (contains "token") and "client_secret" (contains "secret") are redacted. The regex in `audit.py` redacts `token=super-secret-value` in description text.

---

## Verification

All 44 tests pass before and after patching. New test added: `test_approve_error_does_not_mutate_disk_state`.

```
tests/test_actions.py - 14 passed (13 pre-existing + 1 new)
Full suite - 45 passed
```
