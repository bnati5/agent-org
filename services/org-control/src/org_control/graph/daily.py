from __future__ import annotations

import re
from datetime import UTC, datetime

from org_control.audit import AuditLogger, contains_secret_like_text, redact_text, summarize_message
from org_control.browser import BrowserExecutionError, BrowserExecutor
from org_control.config import Settings
from org_control.graph.agents import build_daily_workers
from org_control.graph.pool import run_parallel
from org_control.llm import LLMClient
from org_control.models import AgentMessageRequest, AuditRecord, WorkerResult
from org_control.policies import evaluate_message


class DailyAssistantError(RuntimeError):
    pass


SEND_LIKE_PATTERN = re.compile(
    r"(?i)\b(send|sent|post|publish|buy|purchase|subscribe|delete|create\s+account|message\s+them|reply\s+to\s+them)\b"
)
QUESTION_PATTERN = re.compile(r"(?m)([^.\n?]+\?)")
LIST_PREFIX_PATTERN = re.compile(r"^\s*(?:[-*]|\d+[.)])\s+")


def daily_content_is_safe(content: str | None) -> tuple[bool, str]:
    if not content:
        return True, "no pasted content"
    if contains_secret_like_text(content):
        return False, "daily assistant pasted content contains secret-shaped text"
    return True, "pasted content is safe to process"


class DailyAssistantRunner:
    """Draft-only daily-life assistant department orchestrator."""

    def __init__(self, settings: Settings, llm: LLMClient, browser: BrowserExecutor, audit: AuditLogger):
        self.settings = settings
        self.llm = llm
        self.browser = browser
        self.audit = audit
        self.workers = build_daily_workers(settings)

    def run(
        self,
        *,
        task: str,
        content: str | None,
        urls: list[str],
        tone: str,
        request_id: str,
        department: str,
    ) -> dict:
        clean_task = " ".join(task.strip().split())
        if not clean_task:
            raise DailyAssistantError("daily assistant task is required")
        safe_content, reason = daily_content_is_safe(content)
        if not safe_content:
            raise DailyAssistantError(reason)
        bounded_urls = [url.strip() for url in urls if url.strip()][: self.settings.daily_max_urls]

        evidence = self._collect_evidence(content=content, urls=bounded_urls)
        context_text = self._render_context(clean_task, tone, evidence)
        stages: list[dict] = []

        thunks = [
            lambda: self.workers["context_worker"].run(context_text, self.llm),
            lambda: self.workers["reply_worker"].run(self._reply_prompt(clean_task, tone, context_text), self.llm),
            lambda: self.workers["decision_worker"].run(self._decision_prompt(clean_task, context_text), self.llm),
        ]
        context_result, reply_result, decision_result = run_parallel(thunks, max_workers=3)
        for result in (context_result, reply_result, decision_result):
            self._audit_worker(result, request_id=request_id, department=department)
            stages.append({"worker": result.agent, "model_used": result.model_used})

        manager_prompt = (
            f"Task: {clean_task}\nTone: {tone}\n"
            f"Context summary:\n{context_result.content}\n\n"
            f"Draft:\n{reply_result.content}\n\n"
            f"Decisions:\n{decision_result.content}"
        )
        manager_result = self.workers["manager_worker"].run(manager_prompt, self.llm)
        self._audit_worker(manager_result, request_id=request_id, department=department)
        stages.append({"worker": manager_result.agent, "model_used": manager_result.model_used})

        result = self._shape_result(
            task=clean_task,
            tone=tone,
            evidence=evidence,
            context_result=context_result,
            reply_result=reply_result,
            decision_result=decision_result,
            manager_result=manager_result,
        )
        result["stages"] = stages
        result["model_used"] = manager_result.model_used
        return result

    def _collect_evidence(self, *, content: str | None, urls: list[str]) -> list[dict]:
        evidence: list[dict] = []
        if content:
            normalized = redact_text(content)
            truncated = len(normalized) > self.settings.daily_context_max_chars
            evidence.append(
                {
                    "kind": "paste",
                    "title": "Pasted content",
                    "url": "",
                    "text": normalized[: self.settings.daily_context_max_chars],
                    "truncated": truncated,
                }
            )
        for url in urls:
            try:
                page = self.browser.extract_public_url(url, include_screenshot=False)
            except BrowserExecutionError as error:
                raise DailyAssistantError(str(error)) from error
            text = redact_text(str(page.get("markdown") or page.get("text") or ""))
            evidence.append(
                {
                    "kind": "url",
                    "title": str(page.get("title") or url)[:180],
                    "url": str(page.get("final_url") or url)[:512],
                    "text": text[: self.settings.daily_context_max_chars],
                    "truncated": bool(page.get("truncated")) or len(text) > self.settings.daily_context_max_chars,
                }
            )
        if not evidence:
            evidence.append(
                {
                    "kind": "task",
                    "title": "Task only",
                    "url": "",
                    "text": "No pasted content or URL context was provided.",
                    "truncated": False,
                }
            )
        return evidence

    def _render_context(self, task: str, tone: str, evidence: list[dict]) -> str:
        blocks = [f"Task: {task}", f"Tone: {tone}", "Evidence:"]
        for item in evidence:
            title = item["title"]
            url = item["url"]
            text = item["text"]
            heading = f"{item['kind']}: {title}"
            if url:
                heading = f"{heading} ({url})"
            blocks.append(f"\n{heading}\n{text}")
        return "\n".join(blocks)[: self.settings.daily_context_max_chars * 2]

    def _reply_prompt(self, task: str, tone: str, context_text: str) -> str:
        return (
            f"Task: {task}\nTone: {tone}\n"
            "Create a draft-only reply or note that the user can copy manually. "
            "Do not claim anything was sent.\n\n"
            f"{context_text}"
        )

    def _decision_prompt(self, task: str, context_text: str) -> str:
        return (
            f"Task: {task}\n"
            "Extract key points, open questions, and practical next actions. "
            "Do not propose sending, buying, posting, deleting, or account changes as completed.\n\n"
            f"{context_text}"
        )

    def _shape_result(
        self,
        *,
        task: str,
        tone: str,
        evidence: list[dict],
        context_result: WorkerResult,
        reply_result: WorkerResult,
        decision_result: WorkerResult,
        manager_result: WorkerResult,
    ) -> dict:
        limit = self.settings.daily_result_max_chars
        source_count = len([item for item in evidence if item["kind"] != "task"])
        if self.settings.model_mode == "stub":
            summary = f"Daily summary: handled '{task[:120]}' using {source_count} source item(s)."
            draft_reply = f"Draft reply ({tone}): Thanks for the context. Here is a concise response based on the provided material."
            key_points = self._fallback_points(evidence)
            open_questions = self._fallback_questions(evidence)
            next_actions = self._fallback_actions(task)
        else:
            summary = self._bounded(manager_result.content or context_result.content, limit)
            draft_reply = self._bounded(reply_result.content, limit)
            key_points = self._lines_or_fallback(context_result.content, self._fallback_points(evidence))
            open_questions = self._questions_or_fallback(decision_result.content, self._fallback_questions(evidence))
            next_actions = self._lines_or_fallback(decision_result.content, self._fallback_actions(task))

        if SEND_LIKE_PATTERN.search(task):
            note = "Draft only: this slice cannot send, post, buy, delete, create accounts, or message people."
            if note not in next_actions:
                next_actions.append(note)
            if "Confirm where this draft should be used manually." not in open_questions:
                open_questions.append("Confirm where this draft should be used manually.")

        sources = [item["url"] for item in evidence if item["url"]]
        truncated = any(bool(item["truncated"]) for item in evidence) or any(
            len(value) >= limit for value in [summary, draft_reply]
        )
        return {
            "task": task,
            "summary": self._bounded(summary, limit),
            "draft_reply": self._bounded(draft_reply, limit),
            "key_points": [self._bounded(item, 500) for item in key_points[:6]],
            "open_questions": [self._bounded(item, 500) for item in open_questions[:6]],
            "next_actions": [self._bounded(item, 500) for item in next_actions[:6]],
            "sources": sources[: self.settings.daily_max_urls],
            "truncated": truncated,
        }

    def _audit_worker(self, result: WorkerResult, *, request_id: str, department: str) -> None:
        decision = evaluate_message(
            AgentMessageRequest(
                from_agent=result.agent,
                to_agent="same_department_manager",
                department=department,
                message=result.content,
            )
        )
        self.audit.write(
            AuditRecord(
                request_id=request_id,
                timestamp=datetime.now(UTC),
                event_type="worker_return",
                from_agent=result.agent,
                to_agent="same_department_manager",
                department=department,
                allowed=decision.allowed,
                reason=decision.reason,
                message_summary=summarize_message(result.content),
                model_used=result.model_used,
                trace_id=None,
                metadata={"department_kind": "daily_life"},
            )
        )

    def _fallback_points(self, evidence: list[dict]) -> list[str]:
        points = []
        for item in evidence:
            if item["kind"] == "task":
                continue
            points.append(f"Reviewed {item['title']}.")
        return points or ["No extra context was provided beyond the task."]

    def _fallback_questions(self, evidence: list[dict]) -> list[str]:
        questions = []
        for item in evidence:
            for match in QUESTION_PATTERN.findall(item["text"]):
                questions.append(match.strip())
                if len(questions) >= 3:
                    return questions
        return ["What outcome should this draft optimize for?"]

    def _fallback_actions(self, task: str) -> list[str]:
        actions = ["Review the draft before using it."]
        if "summar" in task.lower():
            actions.append("Decide whether any extracted item needs a follow-up.")
        if "reply" in task.lower() or "draft" in task.lower():
            actions.append("Copy the draft manually into the target app if it looks right.")
        return actions

    def _lines_or_fallback(self, text: str, fallback: list[str]) -> list[str]:
        lines = []
        for raw in text.splitlines():
            line = LIST_PREFIX_PATTERN.sub("", raw).strip()
            if len(line) >= 8:
                lines.append(line)
            if len(lines) >= 5:
                break
        return lines or fallback

    def _questions_or_fallback(self, text: str, fallback: list[str]) -> list[str]:
        questions = [match.strip() for match in QUESTION_PATTERN.findall(text)]
        return questions[:5] or fallback

    @staticmethod
    def _bounded(text: str, limit: int) -> str:
        safe = redact_text(text).strip()
        if len(safe) <= limit:
            return safe
        return f"{safe[: limit - 3]}..."
