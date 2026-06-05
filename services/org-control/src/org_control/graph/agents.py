from __future__ import annotations

from org_control.config import Settings
from org_control.llm import LLMClient
from org_control.models import WorkerResult


class WorkerAgent:
    def __init__(self, name: str, system_prompt: str, model: str):
        self.name = name
        self.system_prompt = system_prompt
        self.model = model

    def run(self, message: str, llm: LLMClient, memory_context: str = "", model: str | None = None) -> WorkerResult:
        prompt = message
        if memory_context:
            prompt = f"{memory_context}\n\nCURRENT REQUEST:\n{message}"
        result = llm.complete(system=self.system_prompt, prompt=prompt, model=model or self.model)
        return WorkerResult(agent=self.name, content=result.content, model_used=result.model_used)


def build_workers(settings: Settings) -> dict[str, WorkerAgent]:
    return {
        "research_worker": WorkerAgent(
            name="research_worker",
            system_prompt="You are a research worker. Return concise facts and constraints.",
            model=settings.default_model,
        ),
        "planning_worker": WorkerAgent(
            name="planning_worker",
            system_prompt="You are a planning worker. Return ordered implementation steps.",
            model=settings.default_model,
        ),
    }
