from __future__ import annotations

from fastapi import FastAPI

from org_control.api.routes import create_router
from org_control.audit import AuditLogger
from org_control.config import Settings, get_settings
from org_control.handoffs import HandoffRegistry
from org_control.llm import LLMClient
from org_control.memory import SharedMemoryStore


def create_app(settings: Settings | None = None) -> FastAPI:
    active_settings = settings or get_settings()
    audit = AuditLogger(active_settings)
    llm = LLMClient(active_settings)
    handoffs = HandoffRegistry()
    memory = SharedMemoryStore(active_settings)
    app = FastAPI(title="org-control", version="0.1.0")
    app.include_router(create_router(active_settings, audit, llm, handoffs, memory))
    return app


app = create_app()
