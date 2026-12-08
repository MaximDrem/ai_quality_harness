from __future__ import annotations

from typing import Optional

SYSTEM_PROMPT = """
Ты локализуешь итоговые таблицы в структуре XLSX. Не оцениваешь качество, данные или формулы.

Найди именно итоговую таблицу, а не лист с построчными исходными записями. Заголовки могут быть сформулированы синонимами: например, «Число записей» означает количество записей, «Всего запросов» — сумму запросов, «Успешных запросов» — сумму успешных запросов.

Возвращай только координаты по схеме. Нумерация строк и столбцов начинается с 1. Если итоговой таблицы нет, установи found=false. Не выдумывай координаты отсутствующей таблицы. Итоговая строка может называться «Итого»; если её нет, total_row=0.
"""


def build_structure_prompt(structure_digest: str, user_instruction: Optional[str], options: dict) -> str:
    instruction = user_instruction.strip() if user_instruction else "(не предоставлена)"
    return f"""
USER_INSTRUCTION:
{instruction}

Нужно найти таблицу с группировкой {options.get('group_header')!r} и тремя показателями: количество записей, сумма запросов, сумма успешных запросов.

WORKBOOK_STRUCTURE:
{structure_digest}

Верни sheet, header_row, group_column, count_column, requests_column, successful_column и total_row. Не выбирай вспомогательные KPI-блоки без построчной группировки.
"""


def build_text_prompt(agent_text: str, user_instruction: Optional[str], check_instruction: str) -> str:
    return agent_text


def build_vision_prompt(user_instruction: Optional[str], check_instruction: str, number_of_images: int) -> str:
    return "Визуальная оценка XLSX не используется"
