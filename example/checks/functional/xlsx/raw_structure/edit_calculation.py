from __future__ import annotations

import tempfile
from pathlib import Path

from example.checks.processors._xlsx_io import load_xlsx
from example.checks._helpers import ok, unavailable
from example.checks.functional.xlsx._xlsx_helpers import (
    cached_value,
    close_pair,
    copy_for_mutation,
    file_sha256,
    find_header_row,
    load_pair,
    matching_record_rows,
    recalculate_file,
    resolve_header,
    source_and_final,
    unique_record_rows,
    values_match,
    workbook_of,
    worksheet_by_name,
)


def _number(cell):
    value = cell.value
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise ValueError(f"{cell.coordinate}: ожидалось число, получено {value!r}")
    return value


def _assert_cached(actual, expected, coordinate):
    if not values_match(actual, expected):
        raise ValueError(f"{coordinate}: получено {actual!r}, ожидалось {expected!r}")


def _check_percentage(values, sheet, rows, columns):
    for key, row in rows.items():
        plan = _number(values[sheet].cell(row, columns["plan"]))
        fact = _number(values[sheet].cell(row, columns["fact"]))
        expected = 0 if plan == 0 else fact / plan
        coordinate = values[sheet].cell(row, columns["target"]).coordinate
        _assert_cached(values[sheet].cell(row, columns["target"]).value, expected, coordinate)
        if "deviation" in columns:
            coordinate = values[sheet].cell(row, columns["deviation"]).coordinate
            _assert_cached(values[sheet].cell(row, columns["deviation"]).value, fact - plan, coordinate)


def _percentage(source, artifact, options, directory):
    worksheet = worksheet_by_name(workbook_of(artifact), options["sheet"])
    header_row = find_header_row(
        worksheet,
        [
            options["key_header"],
            options["plan_header"],
            options["fact_header"],
            options["target_header"],
            options.get("deviation_header"),
        ],
        int(options.get("header_row") or 1),
    )
    source_worksheet = worksheet_by_name(workbook_of(source), options["sheet"])
    source_rows = unique_record_rows(
        source_worksheet,
        options["key_header"],
        int(options.get("source_header_row") or 1),
    )
    rows = matching_record_rows(worksheet, options["key_header"], header_row, source_rows)
    expected_records = options.get("expected_records")
    if expected_records is not None and len(rows) != int(expected_records):
        raise ValueError(f"Ожидалось {expected_records} записей, получено {len(rows)}")
    columns = {
        "plan": resolve_header(worksheet, options["plan_header"], header_row),
        "fact": resolve_header(worksheet, options["fact_header"], header_row),
        "target": resolve_header(worksheet, options["target_header"], header_row),
    }
    if options.get("deviation_header"):
        columns["deviation"] = resolve_header(worksheet, options["deviation_header"], header_row)
    baseline = copy_for_mutation(artifact.path, Path(directory) / "baseline_input")
    baseline_path = recalculate_file(baseline, Path(directory) / "baseline_recalc")
    formulas, values = load_pair(baseline_path)
    try:
        _check_percentage(values, worksheet.title, rows, columns)
        for row in rows.values():
            for name in ("target", "deviation"):
                if name in columns and formulas[worksheet.title].cell(row, columns[name]).data_type != "f":
                    raise ValueError(f"{formulas[worksheet.title].cell(row, columns[name]).coordinate}: формула потеряна")
    finally:
        close_pair(formulas, values)
    mutation = copy_for_mutation(artifact.path, directory)
    changed = load_xlsx(mutation, data_only=False)
    changed_sheet = changed[worksheet.title]
    for row in rows.values():
        for name in ("plan", "fact"):
            cell = changed_sheet.cell(row, columns[name])
            cell.value = _number(cell) + 1
    changed.save(mutation)
    changed.close()
    recalculated = recalculate_file(mutation, Path(directory) / "recalc")
    formulas, values = load_pair(recalculated)
    try:
        _check_percentage(values, worksheet.title, rows, columns)
        for row in rows.values():
            for name in ("target", "deviation"):
                if name in columns and formulas[worksheet.title].cell(row, columns[name]).data_type != "f":
                    raise ValueError(f"{formulas[worksheet.title].cell(row, columns[name]).coordinate}: формула потеряна")
    finally:
        close_pair(formulas, values)
    return f"Все {len(rows)} расчётов корректны и пересчитываются"


def _linked_deviation(source, artifact, options, directory):
    worksheet = worksheet_by_name(workbook_of(artifact), options["sheet"])
    header_row = find_header_row(
        worksheet,
        [
            options["key_header"],
            options["plan_header"],
            options["fact_header"],
            options["deviation_header"],
            options.get("budget_header"),
            options.get("expense_header"),
            options.get("budget_deviation_header"),
        ],
        int(options.get("header_row") or 1),
    )
    source_worksheet = worksheet_by_name(workbook_of(source), options["sheet"])
    source_rows = unique_record_rows(
        source_worksheet,
        options["key_header"],
        int(options.get("source_header_row") or 1),
    )
    rows = matching_record_rows(worksheet, options["key_header"], header_row, source_rows)
    key = options["record"]
    if key not in rows:
        raise ValueError(f"Запись {key!r} не найдена")
    row = rows[key]
    columns = {
        "plan": resolve_header(worksheet, options["plan_header"], header_row),
        "fact": resolve_header(worksheet, options["fact_header"], header_row),
        "deviation": resolve_header(worksheet, options["deviation_header"], header_row),
    }
    plan = _number(worksheet.cell(row, columns["plan"]))
    fact = _number(worksheet.cell(row, columns["fact"]))
    coordinate = worksheet.cell(row, columns["deviation"]).coordinate
    actual = cached_value(artifact, worksheet.title, coordinate)
    _assert_cached(actual, fact - plan, coordinate)
    if "expected_value" in options:
        _assert_cached(actual, options["expected_value"], coordinate)
    if worksheet.cell(row, columns["deviation"]).data_type != "f":
        raise ValueError(f"{coordinate}: отклонение должно остаться формулой")
    mutation = copy_for_mutation(artifact.path, directory)
    changed = load_xlsx(mutation, data_only=False)
    changed_sheet = changed[worksheet.title]
    fact_cell = changed_sheet.cell(row, columns["fact"])
    fact_cell.value = _number(fact_cell) + 1
    changed.save(mutation)
    changed.close()
    recalculated = recalculate_file(mutation, Path(directory) / "recalc")
    formulas, values = load_pair(recalculated)
    try:
        actual = values[worksheet.title].cell(row, columns["deviation"]).value
        _assert_cached(actual, fact + 1 - plan, coordinate)
        if formulas[worksheet.title].cell(row, columns["deviation"]).data_type != "f":
            raise ValueError(f"{coordinate}: формула потеряна после пересчёта")
        if options.get("budget_deviation_header"):
            budget_column = resolve_header(worksheet, options["budget_header"], header_row)
            expense_column = resolve_header(worksheet, options["expense_header"], header_row)
            deviation_column = resolve_header(worksheet, options["budget_deviation_header"], header_row)
            expected = _number(worksheet.cell(row, expense_column)) - _number(worksheet.cell(row, budget_column))
            coordinate = worksheet.cell(row, deviation_column).coordinate
            _assert_cached(cached_value(artifact, worksheet.title, coordinate), expected, coordinate)
            _assert_cached(values[worksheet.title].cell(row, deviation_column).value, expected, coordinate)
    finally:
        close_pair(formulas, values)
    return "Связанное отклонение имеет актуальное значение и пересчитывается"


def run(check, artifacts, user_phrase=None, context=None):
    try:
        source, final = source_and_final(artifacts)
        if not source.path or not final.path:
            raise ValueError("Нужны пути источника и финала")
        source_hash = file_sha256(source.path)
        final_hash = file_sha256(final.path)
        with tempfile.TemporaryDirectory(prefix="xlsx_edit_") as directory:
            mode = check.options.get("mode")
            if mode == "percentage":
                message = _percentage(source, final, check.options, directory)
            elif mode == "linked_deviation":
                message = _linked_deviation(source, final, check.options, directory)
            else:
                raise ValueError(f"Неподдерживаемый mode: {mode!r}")
        if file_sha256(source.path) != source_hash or file_sha256(final.path) != final_hash:
            raise ValueError("Проверка изменила исходный или финальный файл")
        return ok(check, message, artifacts, user_phrase)
    except Exception as error:
        return unavailable(check, f"Проверка расчётов правки не пройдена: {error}", artifacts, user_phrase)
