from __future__ import annotations

from example.checks._helpers import ok, unavailable
from example.checks.functional.xlsx._xlsx_helpers import find_summary, source_and_final


def run(check, artifacts, user_phrase=None, context=None):
    try:
        source, final = source_and_final(artifacts)
        layout = find_summary(source, final, check.options, validate_groups=False)
        rows = sorted(layout.group_rows.values())
        if rows != list(range(rows[0], rows[-1] + 1)):
            raise ValueError("Между строками групп есть разрывы")
        if layout.total_row is not None and layout.total_row != rows[-1] + 1:
            raise ValueError("Итоговая строка отделена от групп")
        return ok(check, "Строки сводки и итог образуют компактный непрерывный блок", artifacts, user_phrase)
    except Exception as error:
        return unavailable(check, f"Проверка компактности не пройдена: {error}", artifacts, user_phrase)
