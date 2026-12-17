from __future__ import annotations

from typing import Optional


SYSTEM_PROMPT = """
Ты текстовый судья DOCX. Оценивай только текст во входе, без изображений и без предположений о вёрстке.

Одна проверка измеряет один фактор. Оценивай только фактор из CHECK_INSTRUCTION и игнорируй все остальные свойства документа.
CHECK_INSTRUCTION задаёт явное условие FAILED. Верни success="failed" только если это условие несомненно выполнено и подтверждено конкретной точной цитатой из входного текста.
Цитата обязана непосредственно доказывать нарушение. Недостаточно назвать дефект, оценить качество в целом или привести цитату из другого фактора.
Если условие FAILED не выполнено, не указано явно, не подтверждено цитатой или вызывает сомнение, верни success="True".
Не выдумывай отсутствующий текст и не используй USER_INSTRUCTION как доказательство нарушения.

success строго "True" или "failed".
reason — одно короткое предложение. При success="failed" включи в него точную цитату нарушения. При success="True" кратко укажи, что явное нарушение не подтверждено.
"""


def build_text_prompt(
    agent_text: str,
    user_instruction: Optional[str],
    check_instruction: str,
) -> str:
    instruction = user_instruction.strip() if user_instruction else "(не предоставлена)"
    return f"""
USER_INSTRUCTION (только контекст, не доказательство):
{instruction}

CHECK_INSTRUCTION (один фактор и явное условие FAILED):
{check_instruction}

INPUT:
{agent_text}

Проверь только это условие. Для failed нужна конкретная точная цитата из INPUT; при любом сомнении верни True.
"""


def build_vision_prompt(
    user_instruction: Optional[str],
    check_instruction: str,
    number_of_images: int,
) -> str:
    raise ValueError("DOCX judge поддерживает только текстовый ввод")
