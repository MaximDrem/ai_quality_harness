from __future__ import annotations

from pydantic import BaseModel, Field


class JudgeResult(BaseModel):
    observations: str = Field(
        description="Краткие факты по CHECK_INSTRUCTION с номерами страниц рендера и названиями видимых элементов."
    )
    defect_pages: str = Field(
        description="Номера страниц с подтверждёнными дефектами через запятую или пустая строка."
    )
    success: str = Field(
        description='"True", если проверяемый фактор соблюдён, иначе "failed".'
    )
    reason: str = Field(
        description="Обоснование в 1-3 предложениях строго по CHECK_INSTRUCTION с указанием страниц и дефектов."
    )
