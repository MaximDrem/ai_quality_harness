from __future__ import annotations

from datetime import date, datetime

from example.checks._helpers import ok, unavailable
from example.checks.functional.xlsx._xlsx_helpers import (
    cached_value,
    find_source_table,
    header_map,
    matching_record_rows,
    normalized_header,
    source_and_final,
    source_sheet,
    unique_record_rows,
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
        headers = header_map(original, source_header_row)
        key_header = check.options.get("key_header") or original.cell(source_header_row, 1).value
        key_name = normalized_header(key_header)
        if key_name not in location.columns:
            raise ValueError(f"Не найден ключевой столбец {key_header!r}")
        source_rows = unique_record_rows(original, key_header, source_header_row)
        final_rows = matching_record_rows(
            location.worksheet,
            key_header,
            location.header_row,
            source_rows,
        )
        invalid = []
        checked = 0
        for key, source_row in source_rows.items():
            if key not in final_rows:
                raise ValueError(f"Запись {key!r} не найдена в результате")
            for source_column in range(1, original.max_column + 1):
                before = original.cell(source_row, source_column)
                if not before.is_date:
                    continue
                header = normalized_header(original.cell(source_header_row, source_column).value)
                if header not in location.columns:
                    raise ValueError(f"Не найден столбец даты {header!r}")
                after = location.worksheet.cell(final_rows[key], location.columns[header])
                value = (
                    cached_value(final, location.worksheet.title, after.coordinate)
                    if after.data_type == "f"
                    else after.value
                )
                checked += 1
                if not isinstance(value, (datetime, date)) or not any(
                    token in after.number_format.casefold() for token in ("d", "y")
                ):
                    invalid.append(
                        f"{location.worksheet.title}!{after.coordinate}: "
                        f"значение={value!r}, формат={after.number_format!r}"
                    )
        if not checked:
            return ok(check, "В исходной таблице нет дат", artifacts, user_phrase)
        if invalid:
            raise ValueError("; ".join(invalid[:10]))
        return ok(check, f"Даты источника читаются как даты: {checked}", artifacts, user_phrase)
    except Exception as error:
        return unavailable(check, f"Проверка отображения дат не пройдена: {error}", artifacts, user_phrase)
