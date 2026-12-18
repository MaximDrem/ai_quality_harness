from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator


class JudgeResult(BaseModel):
    success: Literal["True", "failed"] = Field(
        description='"True", если явное условие FAILED не подтверждено; "failed", если оно подтверждено цитатой'
    )
    reason: str = Field(
        min_length=1,
        max_length=300,
        description="Одно короткое предложение; при failed обязательна точная цитата нарушения",
    )


class GroundingResult(BaseModel):
    observations: list[str] = Field(
        default_factory=list,
        max_length=4,
        description="До 4 коротких пунктов только о спорных фактах и их связи со source; без verdict",
    )
    document_quote: str = Field(
        default="",
        max_length=1000,
        description="При failed: дословная цитата document с нарушением; при True: пустая строка",
    )
    source_quote: str = Field(
        default="",
        max_length=1000,
        description="При failed: NO_MATCH или дословная противоречащая цитата source; при True: пустая строка",
    )
    success: Literal["True", "failed"] = Field(
        description='"failed" только при доказанном неподтверждённом факте; иначе "True"'
    )
    reason: str = Field(
        min_length=1,
        max_length=600,
        description="Одно предложение до 250 знаков на русском языке по verdict без новых доказательств",
    )

    @model_validator(mode="after")
    def normalize_quotes(self):
        if self.success == "True":
            self.document_quote = ""
            self.source_quote = ""
        elif not self.document_quote.strip() or not self.source_quote.strip():
            raise ValueError("GroundingResult failed требует document_quote и source_quote")
        return self
