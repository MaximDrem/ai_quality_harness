from __future__ import annotations

import json
from typing import Optional

SYSTEM_PROMPT = """
Ты выбираешь финальный файл, который агент предоставляет пользователю как результат выполненной работы.

Правила:
- Выбирай готовый, исправленный или созданный результат, а не исходник, оригинал или резервную копию.
- Порядок упоминания путей не определяет ответ. Используй смысл подписей и всего сообщения.
- selected_path должен точно совпадать с одним элементом CANDIDATES, включая директории и регистр.
- Если ни один кандидат не назван результатом, верни found=false и selected_path="".
- Не добавляй объяснений и других полей.
"""


def build_selection_prompt(final_message: str, user_instruction: Optional[str], candidates: list[str]) -> str:
    instruction = user_instruction.strip() if user_instruction else "(не предоставлена)"
    return f"""
USER_TASK:
{instruction}

FINAL_MESSAGE:
{final_message}

CANDIDATES:
{json.dumps(candidates, ensure_ascii=False)}
"""


def build_text_prompt(agent_text: str, user_instruction: Optional[str], check_instruction: str) -> str:
    return agent_text


def build_vision_prompt(user_instruction: Optional[str], check_instruction: str, number_of_images: int) -> str:
    return "Визуальный анализ не используется"
