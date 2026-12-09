from __future__ import annotations

from pydantic import BaseModel, Field


class JudgeResult(BaseModel):
    success: str
    reason: str


class ArtifactSelectionResult(BaseModel):
    found: bool
    selected_path: str = Field(default="")
