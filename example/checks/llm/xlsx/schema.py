from __future__ import annotations

from pydantic import BaseModel, Field


class JudgeResult(BaseModel):
    success: str
    reason: str


class LayoutResult(BaseModel):
    found: bool = Field(description="True, если итоговая таблица присутствует во входной структуре")
    sheet: str = Field(default="", description="Точное название листа итоговой таблицы")
    header_row: int = Field(default=0, description="Номер строки заголовков, начиная с 1")
    group_column: int = Field(default=0, description="Столбец группировки, начиная с 1")
    count_column: int = Field(default=0, description="Столбец количества записей, начиная с 1")
    requests_column: int = Field(default=0, description="Столбец суммы запросов, начиная с 1")
    successful_column: int = Field(default=0, description="Столбец суммы успешных запросов, начиная с 1")
    total_row: int = Field(default=0, description="Номер итоговой строки или 0, если её нет")
