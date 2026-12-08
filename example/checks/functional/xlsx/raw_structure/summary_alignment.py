from __future__ import annotations

from example.checks._helpers import ok, unavailable
from example.checks.functional.xlsx._xlsx_helpers import find_summary, source_and_final


def run(check, artifacts, user_phrase=None, context=None):
    try:
        source, final = source_and_final(artifacts)
        layout = find_summary(source, final, check.options, validate_groups=False)
        invalid = []
        for row in layout.group_rows.values():
            group_alignment = layout.worksheet.cell(row, layout.group_column).alignment.horizontal
            if group_alignment not in (None, "left"):
                invalid.append(layout.worksheet.cell(row, layout.group_column).coordinate)
            for column in layout.measure_columns.values():
                cell = layout.worksheet.cell(row, column)
                if cell.alignment.horizontal not in (None, "right"):
                    invalid.append(cell.coordinate)
        header_alignments = {
            layout.worksheet.cell(layout.header_row, column).alignment.horizontal
            for column in [layout.group_column, *layout.measure_columns.values()]
        }
        if len(header_alignments) != 1:
            invalid.append("заголовки выровнены неодинаково")
        if invalid:
            raise ValueError(f"Нарушения выравнивания: {invalid[:10]}")
        return ok(check, "Выравнивание групп, показателей и заголовков логично и единообразно", artifacts, user_phrase)
    except Exception as error:
        return unavailable(check, f"Проверка выравнивания не пройдена: {error}", artifacts, user_phrase)
