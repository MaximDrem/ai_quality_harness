from __future__ import annotations

from example.checks._helpers import ok, unavailable
from example.checks.functional.xlsx._xlsx_helpers import (
    resolve_header,
    source_and_final,
    unique_record_rows,
    values_match,
    workbook_of,
    worksheet_by_name,
)


def run(check, artifacts, user_phrase=None, context=None):
    try:
        _, final = source_and_final(artifacts)
        workbook = workbook_of(final)
        worksheet = worksheet_by_name(workbook, check.options["sheet"])
        mode = check.options.get("mode")
        rows = unique_record_rows(worksheet, check.options.get("key_header", "Код"))
        expected_records = check.options.get("expected_records")
        if expected_records is not None and len(rows) != int(expected_records):
            raise ValueError(f"Ожидалось {expected_records} записей, получено {len(rows)}")
        if mode == "add_column":
            column = resolve_header(worksheet, check.options["target_header"])
            empty = [worksheet.cell(row, column).coordinate for row in rows.values() if worksheet.cell(row, column).value is None]
            if empty:
                raise ValueError(f"Новый столбец заполнен не полностью: {empty[:10]}")
            message = f"Добавленный столбец заполнен для всех {len(rows)} записей"
        elif mode == "set_value":
            key = check.options["record"]
            if key not in rows:
                raise ValueError(f"Запись {key!r} не найдена")
            column = resolve_header(worksheet, check.options["column"])
            cell = worksheet.cell(rows[key], column)
            expected = check.options["value"]
            if not values_match(cell.value, expected):
                raise ValueError(f"{cell.coordinate}: получено {cell.value!r}, ожидалось {expected!r}")
            message = f"Для записи {key} установлено значение {expected!r}"
        else:
            raise ValueError(f"Неподдерживаемый mode: {mode!r}")
        return ok(check, message, artifacts, user_phrase)
    except Exception as error:
        return unavailable(check, f"Запрошенная правка не выполнена: {error}", artifacts, user_phrase)
