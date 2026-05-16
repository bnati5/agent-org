from __future__ import annotations

import json
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

from org_control.config import Settings
from org_control.models import AuditRecord


SECRET_PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9_\-]{16,}"),
    re.compile(r"(?i)(api[_-]?key|token|secret|password)\s*[:=]\s*['\"]?[^'\"\s]+"),
]


def summarize_message(message: str, limit: int = 160) -> str:
    clean = " ".join(message.split())
    for pattern in SECRET_PATTERNS:
        clean = pattern.sub("[redacted]", clean)
    if len(clean) <= limit:
        return clean
    return f"{clean[: limit - 3]}..."


class AuditLogger:
    def __init__(self, settings: Settings):
        self.audit_dir = settings.audit_dir
        self.retention_days = settings.audit_retention_days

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

    def write(self, record: AuditRecord) -> AuditRecord:
        safe_record = record.model_copy(update={"message_summary": summarize_message(record.message_summary)})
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
                        records.append(AuditRecord.model_validate(data))
        return records
