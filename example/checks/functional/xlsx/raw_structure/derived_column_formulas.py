from __future__ import annotations

from example.checks._helpers import ok, unavailable
from example.checks.functional.xlsx._xlsx_helpers import (
    resolve_header,
    source_and_final,
    unique_record_rows,
    workbook_of,
    worksheet_by_name,
)


def run(check, artifacts, user_phrase=None, context=None):
    try:
        _, final = source_and_final(artifacts)
        worksheet = worksheet_by_name(workbook_of(final), check.options["sheet"])
        header_row = int(check.options.get("header_row") or 1)
        rows = unique_record_rows(worksheet, check.options["key_header"], header_row)
        expected_records = check.options.get("expected_records")
        if expected_records is not None and len(rows) != int(expected_records):
            raise ValueError(f"Ожидалось {expected_records} записей, получено {len(rows)}")
        column = resolve_header(worksheet, check.options["target_header"], header_row)
        invalid = []
        for row in rows.values():
            cell = worksheet.cell(row, column)
            if cell.data_type != "f":
                invalid.append(cell.coordinate)
                continue
            decimals = check.options.get("percent_decimals")
            if decimals is not None:
                marker = "." + "0" * int(decimals)
                if "%" not in cell.number_format or marker not in cell.number_format:
                    invalid.append(f"{cell.coordinate} (формат {cell.number_format!r})")
        if invalid:
            raise ValueError(f"Нужны формулы с процентным форматом: {invalid[:10]}")
        return ok(check, f"Все {len(rows)} ячеек нового столбца содержат формулы", artifacts, user_phrase)
    except Exception as error:
        return unavailable(check, f"Формулы добавленного столбца не прошли проверку: {error}", artifacts, user_phrase)
