from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class JudgeResult(BaseModel):
    success: Literal["True", "failed"] = Field(
        description='"True", если явное условие FAILED не подтверждено; "failed", если оно подтверждено цитатой'
    )
    reason: str = Field(
        min_length=1,
        max_length=300,
        description="Одно короткое предложение; при failed обязательна точная цитата нарушения",
    )
