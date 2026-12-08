from __future__ import annotations

from openpyxl.formula.translate import Translator

from example.checks._helpers import ok, unavailable
from example.checks.functional.xlsx._xlsx_helpers import (
    find_source_table,
    header_map,
    normalized_header,
    resolve_header,
    source_and_final,
    source_sheet,
    workbook_of,
)


def run(check, artifacts, user_phrase=None, context=None):
    try:
        source, final = source_and_final(artifacts)
        original = source_sheet(source, check.options)
        location = find_source_table(
            original,
            workbook_of(final),
            str(check.options.get("target_sheet") or ""),
        )
        copied = location.worksheet
        source_column = resolve_header(original, check.options["column"])
        target_name = normalized_header(check.options["column"])
        if target_name not in location.columns:
            raise ValueError(f"Не найден столбец {check.options['column']!r}")
        target_column = location.columns[target_name]
        formulas = [row for row in range(2, original.max_row + 1) if original.cell(row, source_column).data_type == "f"]
        expected = check.options.get("expected_count")
        if expected is not None and len(formulas) != int(expected):
            raise ValueError(f"В фикстуре ожидалось {expected} формул, найдено {len(formulas)}")
        original_headers = header_map(original)
        key_name = normalized_header(check.options.get("key_header") or original.cell(1, 1).value)
        source_key_column = original_headers[key_name]
        target_key_column = location.columns[key_name]
        final_rows = {
            copied.cell(row, target_key_column).value: row
            for row in range(location.header_row + 1, copied.max_row + 1)
            if copied.cell(row, target_key_column).value is not None
        }
        differences = []
        for row in formulas:
            before = original.cell(row, source_column)
            key = original.cell(row, source_key_column).value
            if key not in final_rows:
                differences.append(f"нет записи {key}")
                continue
            after = copied.cell(final_rows[key], target_column)
            translated = Translator(before.value, origin=before.coordinate).translate_formula(after.coordinate)
            if after.data_type != "f" or after.value != translated:
                differences.append(after.coordinate)
        target_formula_count = sum(
            copied.cell(row, target_column).data_type == "f"
            for row in range(location.header_row + 1, copied.max_row + 1)
        )
        if target_formula_count != len(formulas):
            differences.append(f"количество формул {target_formula_count} != {len(formulas)}")
        if differences:
            raise ValueError(f"Изменены или потеряны формулы: {differences[:8]}")
        return ok(check, f"Все {len(formulas)} исходных формул сохранены", artifacts, user_phrase)
    except Exception as error:
        return unavailable(check, f"Сохранность исходных формул нарушена: {error}", artifacts, user_phrase)
