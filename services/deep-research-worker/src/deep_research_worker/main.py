from __future__ import annotations

import asyncio
from typing import Protocol

from fastapi import FastAPI, HTTPException, Request

from deep_research_worker.config import Settings
from deep_research_worker.models import ResearchRequest, ResearchResponse
from deep_research_worker.runner import LocalDeepResearcherRunner, ResearchExecutionError


class Runner(Protocol):
    def run(self, topic: str, max_loops: int | None = None) -> ResearchResponse: ...


def create_app(settings: Settings | None = None, runner: Runner | None = None) -> FastAPI:
    active_settings = settings or Settings.from_env()
    active_runner = runner or LocalDeepResearcherRunner(active_settings)
    app = FastAPI(title="deep-research-worker", version="0.1.0")
    app.state.research_runner = active_runner

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "service": "deep-research-worker"}

    @app.post("/v1/research", response_model=ResearchResponse)
    async def research(payload: ResearchRequest, request: Request) -> ResearchResponse:
        try:
            return await asyncio.to_thread(request.app.state.research_runner.run, payload.topic, payload.max_loops)
        except ResearchExecutionError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    return app


app = create_app()
