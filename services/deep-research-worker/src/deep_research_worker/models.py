from __future__ import annotations

from pydantic import BaseModel, Field


class ResearchRequest(BaseModel):
    topic: str = Field(min_length=1, max_length=512)
    max_loops: int | None = Field(default=None, ge=1, le=4)


class ResearchSource(BaseModel):
    title: str = Field(default="", max_length=240)
    url: str = Field(min_length=1, max_length=1_000)


class ResearchResponse(BaseModel):
    topic: str
    report: str
    sources: list[ResearchSource] = Field(default_factory=list)
    model_used: str
    engine_version: str = "local_deep_researcher:e1721099"
    truncated: bool = False
    config: dict[str, str | int | bool] = Field(default_factory=dict)
