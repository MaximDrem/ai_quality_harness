from __future__ import annotations

from example.checks._helpers import ok, unavailable
from example.checks.functional.xlsx._xlsx_helpers import formula_error_values, is_xlsx, workbook_of


def run(check, artifacts, user_phrase=None, context=None):
    try:
        finals = [item for item in artifacts if item.role == "final" and is_xlsx(item)]
        if not finals:
            raise ValueError("Финальный XLSX-артефакт не найден")
        errors = []
        for artifact in finals:
            raw = artifact.raw_structure
            cached = getattr(raw, "cached_values", {})
            errors.extend(formula_error_values(workbook_of(artifact), cached))
        if errors:
            raise ValueError(f"Обнаружены ошибки формул: {errors[:12]}")
        return ok(check, "Ошибки формул не обнаружены", artifacts, user_phrase)
    except Exception as error:
        return unavailable(check, f"Проверка ошибок формул не пройдена: {error}", artifacts, user_phrase)
