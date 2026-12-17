from __future__ import annotations

from example.checks._helpers import ok, unavailable
from example.checks.functional.docx._docx_helpers import normalize_text, section_text, structure_of


def run(check, artifacts, user_phrase=None, context=None):
    try:
        structure = structure_of(artifacts[-1])
        missing = []
        for item in check.options.get("required", []):
            if isinstance(item, str):
                item = {"value": item}
            scope = section_text(structure, item["section"]) if item.get("section") else structure.text
            normalized_scope = normalize_text(scope).casefold()
            alternatives = item.get("any_of") or [item.get("value", "")]
            if not any(normalize_text(value).casefold() in normalized_scope for value in alternatives):
                missing.append(item.get("label") or alternatives[0])
        if missing:
            raise ValueError(f"Отсутствуют обязательные данные: {missing}")
        return ok(check, f"Все обязательные значения присутствуют: {len(check.options.get('required', []))}", artifacts, user_phrase)
    except Exception as error:
        return unavailable(check, f"Обязательное содержание не подтверждено: {error}", artifacts, user_phrase)
