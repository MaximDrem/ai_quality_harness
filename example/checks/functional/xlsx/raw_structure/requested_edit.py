from __future__ import annotations

from example.checks._helpers import ok, unavailable
from example.checks.functional.xlsx._xlsx_helpers import (
    find_header_row,
    matching_record_rows,
    resolve_header,
    source_and_final,
    unique_record_rows,
    values_match,
    workbook_of,
    worksheet_by_name,
)


def run(check, artifacts, user_phrase=None, context=None):
    try:
        source, final = source_and_final(artifacts)
        workbook = workbook_of(final)
        worksheet = worksheet_by_name(workbook, check.options["sheet"])
        mode = check.options.get("mode")
        changes = check.options.get("changes")
        if changes is None and mode in ("set_value", "set_values"):
            changes = [{
                "record": check.options["record"],
                "column": check.options["column"],
                "value": check.options["value"],
            }]
        required = [check.options["key_header"]]
        if mode == "add_column":
            required.append(check.options["target_header"])
        else:
            required.extend(change["column"] for change in changes or [])
        header_row = find_header_row(
            worksheet,
            required,
            int(check.options.get("header_row") or 1),
        )
        source_worksheet = worksheet_by_name(workbook_of(source), check.options["sheet"])
        source_rows = unique_record_rows(
            source_worksheet,
            check.options["key_header"],
            int(check.options.get("source_header_row") or 1),
        )
        rows = matching_record_rows(worksheet, check.options["key_header"], header_row, source_rows)
        expected_records = check.options.get("expected_records")
        if expected_records is not None and len(rows) != int(expected_records):
            raise ValueError(f"Ожидалось {expected_records} записей, получено {len(rows)}")
        if mode == "add_column":
            column = resolve_header(worksheet, check.options["target_header"], header_row)
            empty = [
                worksheet.cell(row, column).coordinate
                for row in rows.values()
                if worksheet.cell(row, column).value is None
            ]
            if empty:
                raise ValueError(f"Новый столбец заполнен не полностью: {empty[:10]}")
            message = f"Добавленный столбец заполнен для всех {len(rows)} записей"
        elif mode in ("set_value", "set_values"):
            changes = check.options.get("changes")
            if changes is None:
                changes = [{
                    "record": check.options["record"],
                    "column": check.options["column"],
                    "value": check.options["value"],
                }]
            for change in changes:
                key = change["record"]
                if key not in rows:
                    raise ValueError(f"Запись {key!r} не найдена")
                column = resolve_header(worksheet, change["column"], header_row)
                cell = worksheet.cell(rows[key], column)
                if not values_match(cell.value, change["value"]):
                    raise ValueError(
                        f"{cell.coordinate}: получено {cell.value!r}, ожидалось {change['value']!r}"
                    )
            message = f"Выполнены заданные изменения значений: {len(changes)}"
        else:
            raise ValueError(f"Неподдерживаемый mode: {mode!r}")
        return ok(check, message, artifacts, user_phrase)
    except Exception as error:
        return unavailable(check, f"Запрошенная правка не выполнена: {error}", artifacts, user_phrase)
