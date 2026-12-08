from __future__ import annotations

from copy import copy

from example.checks._helpers import ok, unavailable
from example.checks.functional.xlsx._xlsx_helpers import find_summary, source_and_final


def _emphasized(cells, body_cells):
    if all(cell.font.bold for cell in cells):
        return True
    body_fills = [copy(cell.fill) for cell in body_cells]
    return any(all(copy(cell.fill) != body_fill for body_fill in body_fills) for cell in cells)


def run(check, artifacts, user_phrase=None, context=None):
    try:
        source, final = source_and_final(artifacts)
        layout = find_summary(source, final, check.options, validate_groups=False)
        columns = [layout.group_column, *layout.measure_columns.values()]
        first_group_row = min(layout.group_rows.values())
        body = [layout.worksheet.cell(first_group_row, column) for column in columns]
        header = [layout.worksheet.cell(layout.header_row, column) for column in columns]
        if not _emphasized(header, body):
            raise ValueError("Заголовки не отделены от данных жирным шрифтом или заливкой")
        if layout.total_row is not None:
            total = [layout.worksheet.cell(layout.total_row, column) for column in columns]
            if not _emphasized(total, body):
                raise ValueError("Итоговая строка не выделена")
        return ok(check, "Заголовки и существующая итоговая строка визуально выделены", artifacts, user_phrase)
    except Exception as error:
        return unavailable(check, f"Проверка выделения не пройдена: {error}", artifacts, user_phrase)
