from __future__ import annotations

import json
import re
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from org_control.audit import contains_secret_like_text, redact_text, summarize_message
from org_control.config import Settings
from org_control.models import (
    ActionRecord,
    MaintenanceActionSummary,
    MaintenanceCheck,
    MaintenanceFinding,
    MaintenanceReportRequest,
    MaintenanceReportResponse,
)


REPORT_LIST_LIMIT = 10
REPORT_JSON_LIMIT = 3600
REPORT_SUMMARY_LIMIT = 1200
FINDING_SUMMARY_LIMIT = 900
SKILL_DRAFT_LIMIT = 1600
FORBIDDEN_REPORT_KEYS = {
    "raw",
    "raw_log",
    "raw_logs",
    "stdout",
    "stderr",
    "environment",
    "env",
    "dotenv",
    ".env",
    "token",
    "secret",
    "password",
    "credential",
    "api_key",
    "apikey",
    "private_key",
}


def new_report_id() -> str:
    return f"maint-{uuid4()}"


def _cap(value: str, limit: int) -> str:
    clean = redact_text(" ".join(str(value or "").split()))
    if len(clean) <= limit:
        return clean
    return f"{clean[: limit - 3]}..."


def _bounded_list(values: list, limit: int = REPORT_LIST_LIMIT) -> list:
    return list(values[:limit])


def _has_forbidden_key(value) -> bool:
    if isinstance(value, dict):
        for key, item in value.items():
            normalized = str(key).strip().lower().replace("-", "_")
            if normalized in FORBIDDEN_REPORT_KEYS:
                return True
            if _has_forbidden_key(item):
                return True
    if isinstance(value, list):
        return any(_has_forbidden_key(item) for item in value)
    return False


def maintenance_report_payload_is_safe(payload: dict) -> tuple[bool, str]:
    report = payload.get("report")
    if not isinstance(report, dict):
        return False, "maintenance_report payload must include a report object"
    if _has_forbidden_key(report):
        return False, "maintenance_report cannot include raw logs, environment values, or secret fields"
    serialized = json.dumps(report, sort_keys=True)
    if len(serialized) > REPORT_JSON_LIMIT:
        return False, "maintenance_report payload is too large"
    if contains_secret_like_text(serialized):
        return False, "maintenance_report contains secret-shaped text"
    return True, "maintenance_report payload is valid"


def sanitize_maintenance_report(request: MaintenanceReportRequest | dict, *, created_at: datetime | None = None) -> dict:
    raw_serialized = json.dumps(request, default=str, sort_keys=True) if isinstance(request, dict) else request.model_dump_json()
    if contains_secret_like_text(raw_serialized):
        raise ValueError("maintenance_report contains secret-shaped text")
    if isinstance(request, dict):
        request = MaintenanceReportRequest.model_validate(request)
    created = created_at or datetime.now(UTC)
    report_id = request.report_id or new_report_id()
    checks = [
        MaintenanceCheck(
            name=_cap(check.name, 160),
            status=check.status,
            summary=_cap(check.summary, 700),
            duration_ms=check.duration_ms,
        ).model_dump()
        for check in _bounded_list(request.checks, 20)
    ]
    findings = [
        MaintenanceFinding(
            severity=finding.severity,
            title=_cap(finding.title, 180),
            summary=_cap(finding.summary, FINDING_SUMMARY_LIMIT),
            recommended_action=_cap(finding.recommended_action, 700),
        ).model_dump()
        for finding in _bounded_list(request.findings, 20)
    ]
    failed_actions = [
        _action_summary_dict(action)
        for action in _bounded_list(request.failed_actions, 12)
    ]
    stale_actions = [
        _action_summary_dict(action)
        for action in _bounded_list(request.stale_actions, 12)
    ]
    report = {
        "report_id": _cap(report_id, 128),
        "created_at": created.isoformat(),
        "status": request.status,
        "summary": _cap(request.summary, REPORT_SUMMARY_LIMIT),
        "checks": checks,
        "findings": findings,
        "failed_actions": failed_actions,
        "stale_actions": stale_actions,
        "skill_proposals": [_cap(item, 500) for item in _bounded_list(request.skill_proposals, 10)],
        "recommended_next_actions": [_cap(item, 500) for item in _bounded_list(request.recommended_next_actions, 10)],
        "github_issue_url": _cap(request.github_issue_url, 512),
        "github_pr_url": _cap(request.github_pr_url, 512),
        "truncated": False,
    }
    serialized = json.dumps(report, sort_keys=True)
    if len(serialized) > REPORT_JSON_LIMIT:
        report["truncated"] = True
        report["checks"] = report["checks"][:6]
        report["findings"] = report["findings"][:5]
        report["failed_actions"] = report["failed_actions"][:4]
        report["stale_actions"] = report["stale_actions"][:4]
        report["skill_proposals"] = report["skill_proposals"][:3]
        report["recommended_next_actions"] = report["recommended_next_actions"][:3]
    while len(json.dumps(report, sort_keys=True)) > REPORT_JSON_LIMIT:
        report["truncated"] = True
        if report["failed_actions"]:
            report["failed_actions"].pop()
            continue
        if report["stale_actions"]:
            report["stale_actions"].pop()
            continue
        if report["findings"]:
            report["findings"].pop()
            continue
        if report["skill_proposals"]:
            report["skill_proposals"].pop()
            continue
        if report["recommended_next_actions"]:
            report["recommended_next_actions"].pop()
            continue
        if report["checks"]:
            report["checks"].pop()
            continue
        report["summary"] = _cap(report["summary"], 500)
        break
    safe, reason = maintenance_report_payload_is_safe({"report": report})
    if not safe:
        raise ValueError(reason)
    return report


def _action_summary_dict(action: MaintenanceActionSummary | dict) -> dict:
    action = MaintenanceActionSummary.model_validate(action)
    return {
        "action_id": _cap(action.action_id, 128),
        "request_id": _cap(action.request_id, 128),
        "action_type": _cap(action.action_type, 128),
        "status": _cap(action.status, 64),
        "summary": _cap(action.summary, 320),
        "updated_at": action.updated_at.isoformat() if action.updated_at else None,
    }


def maintenance_response_from_action(action: ActionRecord) -> MaintenanceReportResponse:
    report = action.result or action.payload.get("report") or {}
    return MaintenanceReportResponse(
        report_id=str(report.get("report_id") or action.action_id),
        request_id=action.request_id,
        action_id=action.action_id,
        created_at=_parse_datetime(str(report.get("created_at") or action.created_at.isoformat())),
        status=report.get("status", "unknown"),
        summary=str(report.get("summary") or ""),
        checks=[MaintenanceCheck.model_validate(item) for item in report.get("checks", [])],
        findings=[MaintenanceFinding.model_validate(item) for item in report.get("findings", [])],
        failed_actions=[MaintenanceActionSummary.model_validate(item) for item in report.get("failed_actions", [])],
        stale_actions=[MaintenanceActionSummary.model_validate(item) for item in report.get("stale_actions", [])],
        skill_proposals=[str(item) for item in report.get("skill_proposals", [])],
        recommended_next_actions=[str(item) for item in report.get("recommended_next_actions", [])],
        github_issue_url=str(report.get("github_issue_url") or ""),
        github_pr_url=str(report.get("github_pr_url") or ""),
        truncated=bool(report.get("truncated", False)),
    )


def _parse_datetime(value: str) -> datetime:
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return datetime.now(UTC)


def build_lightweight_review(settings: Settings, actions: list[ActionRecord]) -> MaintenanceReportRequest:
    now = datetime.now(UTC)
    recent_window = now - timedelta(days=7)
    failed = [
        _record_to_summary(action)
        for action in actions
        if action.status in {"failed", "blocked"}
    ][:12]
    stale = [
        _record_to_summary(action)
        for action in actions
        if action.status == "approved" and action.updated_at < now - timedelta(hours=24)
    ][:12]
    repeated = _repeated_success_patterns(actions, since=recent_window)
    skill_proposals = _write_skill_drafts(settings, repeated, now=now)
    findings: list[MaintenanceFinding] = []
    if failed:
        findings.append(
            MaintenanceFinding(
                severity="medium",
                title="Failed or blocked actions need review",
                summary=f"{len(failed)} recent failed or blocked actions were found.",
                recommended_action="Open the action ledger and decide whether to retry, deny, or patch the related flow.",
            )
        )
    if stale:
        findings.append(
            MaintenanceFinding(
                severity="low",
                title="Approved actions are stale",
                summary=f"{len(stale)} approved actions have waited more than 24 hours.",
                recommended_action="Approve execution, deny the stale work, or adjust the approval workflow.",
            )
        )
    if skill_proposals:
        findings.append(
            MaintenanceFinding(
                severity="info",
                title="Repeated success patterns found",
                summary=f"{len(skill_proposals)} draft skill proposals were created under runtime.",
                recommended_action="Review the drafts before promoting any skill through a PR.",
            )
        )
    status = "passed" if not findings else "degraded"
    checks = [
        MaintenanceCheck(
            name="action ledger review",
            status="passed" if not failed and not stale else "warning",
            summary=f"{len(actions)} action records inspected.",
        ),
        MaintenanceCheck(
            name="skill proposal review",
            status="passed" if skill_proposals else "skipped",
            summary="Repeated successful action patterns reviewed.",
        ),
        MaintenanceCheck(
            name="audit directory visibility",
            status="passed" if settings.audit_dir.exists() else "skipped",
            summary="Audit files are visible to local review." if settings.audit_dir.exists() else "Audit directory has no files yet.",
        ),
    ]
    recommendations = []
    if failed:
        recommendations.append("Review failed and blocked actions from the last maintenance report.")
    if stale:
        recommendations.append("Clear stale approved actions so the queue stays honest.")
    if skill_proposals:
        recommendations.append("Read draft skill proposals and promote only tested candidates through PR.")
    if not recommendations:
        recommendations.append("No immediate local maintenance action is required.")
    return MaintenanceReportRequest(
        report_id=new_report_id(),
        status=status,
        summary="Local lightweight maintenance review completed.",
        checks=checks,
        findings=findings,
        failed_actions=failed,
        stale_actions=stale,
        skill_proposals=skill_proposals,
        recommended_next_actions=recommendations,
        source="org_control",
    )


def _record_to_summary(action: ActionRecord) -> MaintenanceActionSummary:
    return MaintenanceActionSummary(
        action_id=action.action_id,
        request_id=action.request_id,
        action_type=action.action_type,
        status=action.status,
        summary=summarize_message(f"{action.action_type} {action.target} {action.description}", 700),
        updated_at=action.updated_at,
    )


def _pattern_key(action: ActionRecord) -> str:
    target = action.target
    parsed = urlsplit(target)
    if parsed.scheme in {"http", "https"} and parsed.hostname:
        target = parsed.hostname
    else:
        target = re.sub(r"\s+", " ", target.strip().lower())[:80]
    return f"{action.action_type}:{target}"


def _repeated_success_patterns(actions: list[ActionRecord], *, since: datetime) -> list[tuple[str, int]]:
    counts = Counter(
        _pattern_key(action)
        for action in actions
        if action.status == "executed" and action.updated_at >= since
    )
    return [(pattern, count) for pattern, count in counts.most_common(8) if count >= 3]


def _write_skill_drafts(settings: Settings, patterns: list[tuple[str, int]], *, now: datetime) -> list[str]:
    if not patterns:
        return []
    settings.skill_drafts_dir.mkdir(parents=True, exist_ok=True)
    proposals: list[str] = []
    for pattern, count in patterns[:5]:
        slug = re.sub(r"[^a-z0-9]+", "-", pattern.lower()).strip("-")[:64] or "action-pattern"
        path = settings.skill_drafts_dir / f"{now.date().isoformat()}-{slug}.md"
        title = f"Draft skill proposal for {pattern}"
        body = (
            f"# {title}\n\n"
            f"Pattern: {pattern}\n\n"
            f"Successful executions in the last 7 days: {count}\n\n"
            "Proposed next step: review action results manually, write tests, and promote through a PR only if useful.\n"
        )
        body = _cap(body, SKILL_DRAFT_LIMIT)
        if contains_secret_like_text(body):
            continue
        path.write_text(body + "\n", encoding="utf-8")
        proposals.append(f"{title} ({path.as_posix()})")
    return proposals
