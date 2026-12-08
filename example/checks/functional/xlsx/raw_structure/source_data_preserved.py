from __future__ import annotations

from example.checks._helpers import ok, unavailable
from example.checks.functional.xlsx._xlsx_helpers import (
    find_source_table,
    header_map,
    normalized_header,
    resolve_header,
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
        source_header_row = int(check.options.get("source_header_row") or 1)
        location = find_source_table(
            original,
            workbook_of(final),
            str(check.options.get("target_sheet") or ""),
            source_header_row,
        )
        copied = location.worksheet
        original_headers = header_map(original, source_header_row)
        key_option = check.options.get("key_header") or original.cell(source_header_row, 1).value
        source_key_column = resolve_header(original, key_option, source_header_row)
        key_name = normalized_header(original.cell(source_header_row, source_key_column).value)
        source_keys = [
            original.cell(row, source_key_column).value
            for row in range(source_header_row + 1, original.max_row + 1)
        ]
        expected_rows = int(check.options.get("expected_rows") or len(source_keys))
        if len(source_keys) != expected_rows:
            raise ValueError(f"В фикстуре ожидалось {expected_rows} записей, найдено {len(source_keys)}")
        if key_name not in location.columns:
            raise ValueError(f"Не найден ключевой столбец {key_name!r}")
        final_key_column = location.columns[key_name]
        known_keys = set(source_keys)
        final_rows = [
            row
            for row in range(location.header_row + 1, copied.max_row + 1)
            if copied.cell(row, final_key_column).value in known_keys
        ]
        final_keys = [copied.cell(row, final_key_column).value for row in final_rows]
        unknown_records = []
        if final_rows:
            first_known = min(final_rows)
            last_known = max(final_rows)
            for row in range(max(location.header_row + 1, first_known - 1), min(copied.max_row, last_known + 1) + 1):
                key = copied.cell(row, final_key_column).value
                if key is None or not str(key).strip() or key in known_keys:
                    continue
                key_cell = copied.cell(row, final_key_column)
                if any(key_cell.coordinate in merged for merged in copied.merged_cells.ranges):
                    continue
                unknown_records.append(f"{key_cell.coordinate}={key!r}")
        if unknown_records:
            raise ValueError(f"Обнаружены новые записи вне источника: {unknown_records[:5]}")
        if final_keys != source_keys:
            first = next(
                (index for index, pair in enumerate(zip(source_keys, final_keys)) if pair[0] != pair[1]),
                min(len(source_keys), len(final_keys)),
            )
            raise ValueError(
                f"Ожидалось {expected_rows} записей, получено {len(final_keys)}; "
                f"первое расхождение на позиции {first + 1}"
            )
        differences = []
        for source_row, final_row in zip(range(source_header_row + 1, original.max_row + 1), final_rows):
            for name, source_column in original_headers.items():
                if name not in location.columns:
                    differences.append(f"столбец {name!r} не найден")
                    continue
                before = original.cell(source_row, source_column)
                if before.data_type == "f":
                    continue
                after = copied.cell(final_row, location.columns[name])
                if before.data_type != after.data_type:
                    differences.append(f"{after.coordinate}: тип")
                if not values_match(normalize_value(after.value), normalize_value(before.value)):
                    differences.append(f"{after.coordinate}: {after.value!r} != {before.value!r}")
        if differences:
            raise ValueError("; ".join(differences[:8]))
        return ok(
            check,
            f"Все {expected_rows} записей, значения и типы соответствуют источнику",
            artifacts,
            user_phrase,
        )
    except Exception as error:
        return unavailable(check, f"Исходные данные перенесены с ошибками: {error}", artifacts, user_phrase)
