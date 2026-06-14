from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from org_control.api.routes import create_router
from org_control.audit import AuditLogger
from org_control.config import Settings, get_settings
from org_control.handoffs import HandoffRegistry
from org_control.jobs import JobRunner
from org_control.llm import LLMClient
from org_control.memory import SharedMemoryStore


def create_app(settings: Settings | None = None) -> FastAPI:
    active_settings = settings or get_settings()
    audit = AuditLogger(active_settings)
    llm = LLMClient(active_settings)
    handoffs = HandoffRegistry()
    memory = SharedMemoryStore(active_settings)
    job_runner = JobRunner(active_settings)
    # Clean up any job a prior process left running mid-flight (only touches disk if the job DB
    # already exists, so a fresh app creates nothing).
    job_runner.recover_if_exists()

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            job_runner.shutdown()

    app = FastAPI(title="org-control", version="0.1.0", lifespan=lifespan)
    app.include_router(create_router(active_settings, audit, llm, handoffs, memory, job_runner))
    return app


app = create_app()
