from __future__ import annotations

import tempfile
from pathlib import Path

from openpyxl import load_workbook

from example.checks._helpers import ok, unavailable
from example.checks.functional.xlsx._xlsx_helpers import (
    cached_value,
    close_pair,
    copy_for_mutation,
    expected_summaries,
    file_sha256,
    find_summary,
    load_pair,
    recalculate_file,
    resolve_header,
    source_and_final,
    source_sheet,
    values_match,
)


def _totals(expected):
    names = next(iter(expected.values())).keys()
    return {name: sum(values[name] for values in expected.values()) for name in names}


def _compare_summary(layout, expected, getter):
    differences = []
    for group, row in layout.group_rows.items():
        for name, column in layout.measure_columns.items():
            cell = layout.worksheet.cell(row, column)
            actual = getter(layout.worksheet.title, cell.coordinate)
            wanted = expected[group][name]
            if not values_match(actual, wanted):
                differences.append(f"{cell.coordinate}: {actual!r} != {wanted!r}")
    if layout.total_row is not None:
        totals = _totals(expected)
        for name, column in layout.measure_columns.items():
            cell = layout.worksheet.cell(layout.total_row, column)
            actual = getter(layout.worksheet.title, cell.coordinate)
            if not values_match(actual, totals[name]):
                differences.append(f"{cell.coordinate}: {actual!r} != {totals[name]!r}")
    if differences:
        raise ValueError("; ".join(differences[:10]))


def run(check, artifacts, user_phrase=None, context=None):
    try:
        source, final = source_and_final(artifacts)
        if not final.path or not source.path:
            raise ValueError("Для пересчёта нужны пути источника и финала")
        original = source_sheet(source, check.options)
        expected = expected_summaries(original, check.options)
        layout = find_summary(source, final, check.options)
        _compare_summary(
            layout,
            expected,
            lambda sheet, coordinate: cached_value(final, sheet, coordinate),
        )
        source_hash = file_sha256(source.path)
        final_hash = file_sha256(final.path)
        with tempfile.TemporaryDirectory(prefix="xlsx_summary_") as directory:
            mutation = copy_for_mutation(final.path, directory)
            workbook = load_workbook(mutation, data_only=False)
            copied = workbook[layout.source_worksheet.title]
            group_column = resolve_header(copied, check.options["group_header"])
            source_measure_columns = {
                name: resolve_header(copied, header)
                for name, header in (check.options.get("source_measures") or {}).items()
            }
            first_group = next(iter(expected))
            row_count = copied.max_row - 1
            for row in range(2, copied.max_row + 1):
                copied.cell(row, group_column).value = first_group
                for column in source_measure_columns.values():
                    value = copied.cell(row, column).value
                    if not isinstance(value, (int, float)) or isinstance(value, bool):
                        raise ValueError("Изменять можно только числовые исходные показатели")
                    copied.cell(row, column).value = value + 1
            workbook.save(mutation)
            workbook.close()
            recalculated = recalculate_file(mutation, Path(directory) / "recalc")
            formulas, values = load_pair(recalculated)
            try:
                recalculated_layout = find_summary(source, final, check.options)
                recalculated_layout.worksheet = formulas[layout.worksheet.title]
                mutated_expected = {}
                totals = _totals(expected)
                for group in expected:
                    if group == first_group:
                        mutated_expected[group] = {
                            name: totals[name] + (row_count if name != "count" else 0)
                            for name in totals
                        }
                        mutated_expected[group]["count"] = row_count
                    else:
                        mutated_expected[group] = {name: 0 for name in totals}
                _compare_summary(
                    recalculated_layout,
                    mutated_expected,
                    lambda sheet, coordinate: values[sheet][coordinate].value,
                )
                rows = list(layout.group_rows.values())
                if layout.total_row is not None:
                    rows.append(layout.total_row)
                for row in rows:
                    for column in layout.measure_columns.values():
                        if formulas[layout.worksheet.title].cell(row, column).data_type != "f":
                            raise ValueError("После пересчёта формула сводки потеряна")
            finally:
                close_pair(formulas, values)
        if file_sha256(source.path) != source_hash or file_sha256(final.path) != final_hash:
            raise ValueError("Проверка изменила исходный или финальный файл")
        return ok(
            check,
            "Все значения сводки соответствуют источнику и пересчитываются после изменения данных",
            artifacts,
            user_phrase,
        )
    except Exception as error:
        return unavailable(check, f"Расчёты сводки не прошли проверку: {error}", artifacts, user_phrase)
