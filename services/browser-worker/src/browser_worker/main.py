from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Protocol

from fastapi import FastAPI, HTTPException, Request

from browser_worker.config import Settings
from browser_worker.models import (
    BrowserActionRequest,
    BrowserActionResponse,
    BrowserExtractRequest,
    BrowserExtractResponse,
    BrowserReadRequest,
    BrowserReadResponse,
    BrowserWorkflowRequest,
    BrowserWorkflowResponse,
)
from browser_worker.reader import BrowserReadError, BrowserReader, BrowserReadTimeout, ChromiumManager
from browser_worker.security import UrlPolicyError


class Reader(Protocol):
    async def read(self, url: str, include_screenshot: bool = False) -> BrowserReadResponse: ...

    async def extract(self, url: str, include_screenshot: bool = False) -> BrowserExtractResponse: ...

    async def act(
        self,
        *,
        url: str,
        action: str,
        selector: str,
        text: str | None = None,
        value: str | None = None,
        include_screenshot: bool = False,
    ) -> BrowserActionResponse: ...

    async def workflow(
        self,
        *,
        url: str,
        steps: list,
        include_screenshot: bool = False,
    ) -> BrowserWorkflowResponse: ...


def create_app(settings: Settings | None = None, reader: Reader | None = None) -> FastAPI:
    active_settings = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if reader is not None:
            app.state.browser_reader = reader
            yield
            return

        manager = ChromiumManager()
        await manager.start()
        app.state.browser_reader = BrowserReader(manager.browser, active_settings)
        try:
            yield
        finally:
            await manager.stop()

    app = FastAPI(title="browser-worker", version="0.1.0", lifespan=lifespan)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "service": "browser-worker"}

    @app.post("/v1/browser/read", response_model=BrowserReadResponse)
    async def browser_read(payload: BrowserReadRequest, request: Request) -> BrowserReadResponse:
        try:
            return await request.app.state.browser_reader.read(payload.url, include_screenshot=payload.include_screenshot)
        except UrlPolicyError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except BrowserReadTimeout as exc:
            raise HTTPException(status_code=504, detail=str(exc)) from exc
        except BrowserReadError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @app.post("/v1/browser/extract", response_model=BrowserExtractResponse)
    async def browser_extract(payload: BrowserExtractRequest, request: Request) -> BrowserExtractResponse:
        try:
            return await request.app.state.browser_reader.extract(payload.url, include_screenshot=payload.include_screenshot)
        except UrlPolicyError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except BrowserReadTimeout as exc:
            raise HTTPException(status_code=504, detail=str(exc)) from exc
        except BrowserReadError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @app.post("/v1/browser/action", response_model=BrowserActionResponse)
    async def browser_action(payload: BrowserActionRequest, request: Request) -> BrowserActionResponse:
        try:
            return await request.app.state.browser_reader.act(
                url=payload.url,
                action=payload.action,
                selector=payload.selector,
                text=payload.text,
                value=payload.value,
                include_screenshot=payload.include_screenshot,
            )
        except UrlPolicyError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except BrowserReadTimeout as exc:
            raise HTTPException(status_code=504, detail=str(exc)) from exc
        except BrowserReadError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @app.post("/v1/browser/workflow", response_model=BrowserWorkflowResponse)
    async def browser_workflow(payload: BrowserWorkflowRequest, request: Request) -> BrowserWorkflowResponse:
        try:
            return await request.app.state.browser_reader.workflow(
                url=payload.url,
                steps=payload.steps,
                include_screenshot=payload.include_screenshot,
            )
        except UrlPolicyError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except BrowserReadTimeout as exc:
            raise HTTPException(status_code=504, detail=str(exc)) from exc
        except BrowserReadError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    return app


app = create_app()
