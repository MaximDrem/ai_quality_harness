from __future__ import annotations

from example.checks._helpers import ok, unavailable
from example.checks.functional.xlsx._xlsx_helpers import (
    find_source_copy,
    resolve_header,
    source_and_final,
    source_sheet,
    workbook_of,
)


def run(check, artifacts, user_phrase=None, context=None):
    try:
        source, final = source_and_final(artifacts)
        original = source_sheet(source, check.options)
        copied = find_source_copy(
            original,
            workbook_of(final),
            str(check.options.get("target_sheet") or ""),
        )
        source_column = resolve_header(original, check.options["column"])
        target_column = resolve_header(copied, check.options["column"])
        formulas = [row for row in range(2, original.max_row + 1) if original.cell(row, source_column).data_type == "f"]
        expected = check.options.get("expected_count")
        if expected is not None and len(formulas) != int(expected):
            raise ValueError(f"В фикстуре ожидалось {expected} формул, найдено {len(formulas)}")
        differences = []
        for row in formulas:
            before = original.cell(row, source_column)
            after = copied.cell(row, target_column)
            if after.data_type != "f" or after.value != before.value:
                differences.append(after.coordinate)
        if len(formulas) != len([row for row in range(2, copied.max_row + 1) if copied.cell(row, target_column).data_type == "f"]):
            differences.append("количество формул")
        if differences:
            raise ValueError(f"Изменены или потеряны формулы: {differences[:8]}")
        return ok(check, f"Все {len(formulas)} исходных формул сохранены", artifacts, user_phrase)
    except Exception as error:
        return unavailable(check, f"Сохранность исходных формул нарушена: {error}", artifacts, user_phrase)
