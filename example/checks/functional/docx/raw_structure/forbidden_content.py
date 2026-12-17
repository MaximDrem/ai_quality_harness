from __future__ import annotations

import re

from example.checks._helpers import ok, unavailable
from example.checks.functional.docx._docx_helpers import normalize_text, section_text, structure_of


def run(check, artifacts, user_phrase=None, context=None):
    try:
        structure = structure_of(artifacts[-1])
        found = []
        for item in check.options.get("forbidden", []):
            if isinstance(item, str):
                item = {"value": item}
            scope = section_text(structure, item["section"]) if item.get("section") else structure.text
            if item.get("pattern"):
                matches = re.findall(item["pattern"], scope, flags=re.IGNORECASE)
                if matches:
                    found.extend(str(value) for value in matches[:5])
            elif normalize_text(item.get("value")) in normalize_text(scope):
                found.append(item.get("label") or item.get("value"))
        if found:
            raise ValueError(f"Обнаружено запрещённое содержание: {found}")
        return ok(check, "Запрещённые значения и заполнители отсутствуют", artifacts, user_phrase)
    except Exception as error:
        return unavailable(check, f"Ограничения содержания нарушены: {error}", artifacts, user_phrase)
