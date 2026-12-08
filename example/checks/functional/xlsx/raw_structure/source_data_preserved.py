from __future__ import annotations

from example.checks._helpers import ok, unavailable
from example.checks.functional.xlsx._xlsx_helpers import (
    cached_value,
    find_source_copy,
    source_and_final,
    source_sheet,
    values_match,
    workbook_of,
)
from example.checks.processors.processor_xlsx import normalize_value


def run(check, artifacts, user_phrase=None, context=None):
    try:
        source, final = source_and_final(artifacts)
        original = source_sheet(source, check.options)
        copied = find_source_copy(
            original,
            workbook_of(final),
            str(check.options.get("target_sheet") or ""),
        )
        expected_rows = int(check.options.get("expected_rows") or original.max_row - 1)
        if copied.max_row - 1 != expected_rows:
            raise ValueError(f"Ожидалось {expected_rows} записей, получено {copied.max_row - 1}")
        if copied.max_column != original.max_column:
            raise ValueError(
                f"Число столбцов отличается: ожидалось {original.max_column}, получено {copied.max_column}"
            )
        differences = []
        for row in range(1, original.max_row + 1):
            for column in range(1, original.max_column + 1):
                before = original.cell(row, column)
                after = copied.cell(row, column)
                if before.data_type == "f":
                    expected = cached_value(source, original.title, before.coordinate)
                    actual = cached_value(final, copied.title, after.coordinate)
                else:
                    expected = normalize_value(before.value)
                    actual = normalize_value(after.value)
                    if before.data_type != after.data_type:
                        differences.append(f"{after.coordinate}: тип")
                if not values_match(actual, expected):
                    differences.append(f"{after.coordinate}: {actual!r} != {expected!r}")
                if before.number_format != after.number_format:
                    differences.append(f"{after.coordinate}: числовой формат")
        if differences:
            raise ValueError("; ".join(differences[:8]))
        return ok(
            check,
            f"Все {expected_rows} записей, заголовки, значения, типы и форматы соответствуют источнику",
            artifacts,
            user_phrase,
        )
    except Exception as error:
        return unavailable(check, f"Исходные данные перенесены с ошибками: {error}", artifacts, user_phrase)
