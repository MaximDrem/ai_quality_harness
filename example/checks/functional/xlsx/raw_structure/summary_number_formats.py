from __future__ import annotations

from example.checks._helpers import ok, unavailable
from example.checks.functional.xlsx._xlsx_helpers import find_summary, source_and_final


def run(check, artifacts, user_phrase=None, context=None):
    try:
        source, final = source_and_final(artifacts)
        layout = find_summary(source, final, check.options, validate_groups=False)
        invalid = []
        rows = list(layout.group_rows.values())
        if layout.total_row is not None:
            rows.append(layout.total_row)
        for row in rows:
            for name, column in layout.measure_columns.items():
                cell = layout.worksheet.cell(row, column)
                number_format = cell.number_format.casefold()
                if "@" in number_format or "%" in number_format or any(token in number_format for token in ("yy", "dd", "mm")):
                    invalid.append(f"{cell.coordinate} ({cell.number_format})")
        if invalid:
            raise ValueError(f"Нечисловые форматы показателей: {invalid[:10]}")
        return ok(check, "Количество записей, запросы и успешные запросы имеют числовые форматы", artifacts, user_phrase)
    except Exception as error:
        return unavailable(check, f"Проверка числовых форматов не пройдена: {error}", artifacts, user_phrase)
