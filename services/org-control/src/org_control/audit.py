from __future__ import annotations

import json
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

from org_control.config import Settings
from org_control.models import AuditRecord


SECRET_FIELD = (
    r"api[ _-]?key|token|secret|password|passwd|credentials?|authorization|"
    r"cookies?|private[ _-]?key|access[ _-]?key|accountkey|sharedaccesssignature"
)
SECRET_KEY = re.compile(rf"(?:{SECRET_FIELD})$", re.IGNORECASE)
SECRET_PATTERNS = [
    re.compile(r"(?i)\bcookie\s*:\s*.+"),
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]+"),
    re.compile(r"""(?i)authorization['"]?\s*[:=]\s*['"]?basic\s+[A-Za-z0-9+/=]+"""),
    re.compile(
        rf"""(?i)(?:{SECRET_FIELD})['"]?\s*[:=]\s*"""
        r'''(?:"(?:\\.|[^"\\])*(?:"|$)|'(?:\\.|[^'\\])*(?:'|$)|[^\s'"]+)'''
    ),
    re.compile(r"sk-[A-Za-z0-9_\-]{16,}"),
    re.compile(r"\b\d{6,}:[A-Za-z0-9_\-]{30,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+"),
    re.compile(r"(?i)\bhttps?://[^\s/@]+@[^\s'\"]+"),
    re.compile(r"(?i)\b(?:postgres|postgresql|mysql|mongodb|redis)://[^@\s]+@[^'\"]+"),
]


def redact_text(message: str) -> str:
    clean = " ".join(message.split())
    for pattern in SECRET_PATTERNS:
        clean = pattern.sub("[redacted]", clean)
    return clean


def contains_secret_like_text(message: str) -> bool:
    return any(pattern.search(message) for pattern in SECRET_PATTERNS)


def summarize_message(message: str, limit: int = 160) -> str:
    clean = redact_text(message)
    if len(clean) <= limit:
        return clean
    return f"{clean[: limit - 3]}..."


def redact_value(value, *, secrets: tuple[str, ...] = ()):
    if isinstance(value, str):
        for secret in secrets:
            value = value.replace(secret, "[redacted]")
        return redact_text(value)
    if isinstance(value, list):
        return [redact_value(item, secrets=secrets) for item in value]
    if isinstance(value, tuple):
        return tuple(redact_value(item, secrets=secrets) for item in value)
    if isinstance(value, dict):
        return {
            redact_value(str(key), secrets=secrets): (
                "[redacted]" if SECRET_KEY.search(str(key).strip()) else redact_value(item, secrets=secrets)
            )
            for key, item in value.items()
        }
    return value


class AuditLogger:
    def __init__(self, settings: Settings):
        self.audit_dir = settings.audit_dir
        self.retention_days = settings.audit_retention_days
        tokens = (settings.org_control_gateway_token, settings.human_approval_token, settings.litellm_api_key)
        self._secrets = tuple(sorted({t.strip() for t in tokens if t.strip()}, key=len, reverse=True))

    def _path_for(self, when: datetime | None = None) -> Path:
        when = when or datetime.now(UTC)
        return self.audit_dir / f"audit-{when.date().isoformat()}.jsonl"

    def prune_old(self, now: datetime | None = None) -> None:
        now = now or datetime.now(UTC)
        cutoff = now.date() - timedelta(days=self.retention_days)
        if not self.audit_dir.exists():
            return
        for path in self.audit_dir.glob("audit-*.jsonl"):
            date_text = path.stem.removeprefix("audit-")
            try:
                audit_date = datetime.fromisoformat(date_text).date()
            except ValueError:
                continue
            if audit_date < cutoff:
                path.unlink(missing_ok=True)

    def _sanitize(self, record: AuditRecord) -> AuditRecord:
        fields = record.model_dump(exclude={"timestamp", "event_type", "allowed"})
        safe = {name: redact_value(value, secrets=self._secrets) for name, value in fields.items()}
        safe["message_summary"] = summarize_message(safe["message_summary"])
        return record.model_copy(update=safe)

    def write(self, record: AuditRecord) -> AuditRecord:
        safe_record = self._sanitize(record)
        self.audit_dir.mkdir(parents=True, exist_ok=True)
        self.prune_old(safe_record.timestamp)
        path = self._path_for(safe_record.timestamp)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(safe_record.model_dump_json() + "\n")
        return safe_record

    def get_records(self, request_id: str) -> list[AuditRecord]:
        if not self.audit_dir.exists():
            return []
        records: list[AuditRecord] = []
        for path in sorted(self.audit_dir.glob("audit-*.jsonl")):
            with path.open("r", encoding="utf-8") as handle:
                for line in handle:
                    if not line.strip():
                        continue
                    data = json.loads(line)
                    if data.get("request_id") == request_id:
                        records.append(self._sanitize(AuditRecord.model_validate(data)))
        return records
