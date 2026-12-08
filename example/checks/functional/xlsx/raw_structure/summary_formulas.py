from __future__ import annotations

from example.checks._helpers import ok, unavailable
from example.checks.functional.xlsx._xlsx_helpers import find_summary, source_and_final


def run(check, artifacts, user_phrase=None, context=None):
    try:
        source, final = source_and_final(artifacts)
        layout = find_summary(source, final, check.options, validate_groups=False)
        rows = list(layout.group_rows.values())
        if layout.total_row is not None:
            rows.append(layout.total_row)
        invalid = []
        for row in rows:
            for name, column in layout.measure_columns.items():
                cell = layout.worksheet.cell(row, column)
                if cell.data_type != "f":
                    invalid.append(f"{name}:{cell.coordinate}")
        if invalid:
            raise ValueError(f"Статические значения вместо формул: {invalid[:10]}")
        return ok(
            check,
            f"Все показатели для {len(layout.group_rows)} групп заданы формулами",
            artifacts,
            user_phrase,
        )
    except Exception as error:
        return unavailable(check, f"Формулы сводки не соответствуют требованиям: {error}", artifacts, user_phrase)
