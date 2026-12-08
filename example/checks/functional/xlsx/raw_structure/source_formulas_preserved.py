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
        source_header_row = int(check.options.get("source_header_row") or 1)
        location = find_source_table(
            original,
            workbook_of(final),
            str(check.options.get("target_sheet") or ""),
            source_header_row,
        )
        copied = location.worksheet
        original_headers = header_map(original, source_header_row)
        if check.options.get("columns"):
            source_columns = [
                resolve_header(original, header, source_header_row)
                for header in check.options["columns"]
            ]
        elif check.options.get("column"):
            source_columns = [resolve_header(original, check.options["column"], source_header_row)]
        else:
            source_columns = [
                column
                for column in original_headers.values()
                if any(
                    original.cell(row, column).data_type == "f"
                    for row in range(source_header_row + 1, original.max_row + 1)
                )
            ]
        formulas = [
            (row, column)
            for column in source_columns
            for row in range(source_header_row + 1, original.max_row + 1)
            if original.cell(row, column).data_type == "f"
        ]
        expected = check.options.get("expected_count")
        if expected is not None and len(formulas) != int(expected):
            raise ValueError(f"В фикстуре ожидалось {expected} формул, найдено {len(formulas)}")
        key_option = check.options.get("key_header") or original.cell(source_header_row, 1).value
        source_key_column = resolve_header(original, key_option, source_header_row)
        key_name = normalized_header(original.cell(source_header_row, source_key_column).value)
        target_key_column = location.columns[key_name]
        final_rows = {
            copied.cell(row, target_key_column).value: row
            for row in range(location.header_row + 1, copied.max_row + 1)
            if copied.cell(row, target_key_column).value is not None
        }
        differences = []
        target_formula_count = 0
        for source_column in source_columns:
            actual_header = normalized_header(original.cell(source_header_row, source_column).value)
            if actual_header not in location.columns:
                differences.append(f"нет столбца {actual_header!r}")
                continue
            target_column = location.columns[actual_header]
            target_formula_count += sum(
                copied.cell(row, target_column).data_type == "f"
                for row in range(location.header_row + 1, copied.max_row + 1)
            )
            for row, column in formulas:
                if column != source_column:
                    continue
                before = original.cell(row, column)
                key = original.cell(row, source_key_column).value
                if key not in final_rows:
                    differences.append(f"нет записи {key}")
                    continue
                after = copied.cell(final_rows[key], target_column)
                translated = Translator(before.value, origin=before.coordinate).translate_formula(after.coordinate)
                if after.data_type != "f" or after.value != translated:
                    differences.append(after.coordinate)
        if target_formula_count != len(formulas):
            differences.append(f"количество формул {target_formula_count} != {len(formulas)}")
        if differences:
            raise ValueError(f"Изменены или потеряны формулы: {differences[:8]}")
        return ok(check, f"Все {len(formulas)} исходных формул сохранены", artifacts, user_phrase)
    except Exception as error:
        return unavailable(check, f"Сохранность исходных формул нарушена: {error}", artifacts, user_phrase)
