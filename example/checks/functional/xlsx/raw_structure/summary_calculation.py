from __future__ import annotations

import tempfile
from dataclasses import replace
from pathlib import Path

from example.checks.processors._xlsx_io import load_xlsx
from example.checks._helpers import ok, unavailable
from example.checks.functional.xlsx._xlsx_helpers import (
    close_pair,
    copy_for_mutation,
    expected_summaries,
    file_sha256,
    find_summary,
    header_map,
    load_pair,
    normalized_header,
    recalculate_file,
    resolve_header,
    source_and_final,
    source_sheet,
    values_match,
)


def _totals(expected):
    names = next(iter(expected.values())).keys()
    return {name: sum(values[name] for values in expected.values()) for name in names}


def _compare_summary(layout, expected, values):
    differences = []
    for group, row in layout.group_rows.items():
        for name, column in layout.measure_columns.items():
            cell = layout.worksheet.cell(row, column)
            actual = values[layout.worksheet.title][cell.coordinate].value
            wanted = expected[group][name]
            if not values_match(actual, wanted):
                differences.append(f"{cell.coordinate}: {actual!r} != {wanted!r}")
    if layout.total_row is not None:
        totals = _totals(expected)
        for name, column in layout.measure_columns.items():
            cell = layout.worksheet.cell(layout.total_row, column)
            actual = values[layout.worksheet.title][cell.coordinate].value
            if not values_match(actual, totals[name]):
                differences.append(f"{cell.coordinate}: {actual!r} != {totals[name]!r}")
    if differences:
        raise ValueError("; ".join(differences[:10]))


def _assert_formulas(layout, formulas):
    rows = list(layout.group_rows.values())
    if layout.total_row is not None:
        rows.append(layout.total_row)
    for row in rows:
        for column in layout.measure_columns.values():
            if formulas[layout.worksheet.title].cell(row, column).data_type != "f":
                raise ValueError("После пересчёта формула сводки потеряна")


def _load_recalculated(path, layout, work_dir):
    recalculated = recalculate_file(path, work_dir)
    formulas, values = load_pair(recalculated)
    recalculated_layout = replace(layout, worksheet=formulas[layout.worksheet.title])
    return formulas, values, recalculated_layout


def run(check, artifacts, user_phrase=None, context=None):
    try:
        source, final = source_and_final(artifacts)
        if not final.path or not source.path:
            raise ValueError("Для пересчёта нужны пути источника и финала")
        original = source_sheet(source, check.options)
        expected = expected_summaries(original, check.options)
        layout = find_summary(source, final, check.options)
        source_hash = file_sha256(source.path)
        final_hash = file_sha256(final.path)
        with tempfile.TemporaryDirectory(prefix="xlsx_summary_") as directory:
            baseline = copy_for_mutation(final.path, Path(directory) / "baseline_input")
            formulas, values, baseline_layout = _load_recalculated(
                baseline,
                layout,
                Path(directory) / "baseline_recalc",
            )
            try:
                _compare_summary(baseline_layout, expected, values)
                _assert_formulas(baseline_layout, formulas)
            finally:
                close_pair(formulas, values)

            mutation = copy_for_mutation(final.path, directory)
            workbook = load_xlsx(mutation, data_only=False)
            copied = workbook[layout.source_worksheet.title]
            source_table = layout.source_table
            source_header_row = int(check.options.get("source_header_row") or 1)
            original_headers = header_map(original, source_header_row)
            key_option = check.options.get("key_header") or original.cell(source_header_row, 1).value
            source_key_column = resolve_header(original, key_option, source_header_row)
            key_name = normalized_header(original.cell(source_header_row, source_key_column).value)
            group_name = layout.group_header
            group_column = source_table.columns[group_name]
            source_measure_columns = {}
            for name, header in (check.options.get("source_measures") or {}).items():
                source_column = resolve_header(original, header, source_header_row)
                actual_header = normalized_header(original.cell(source_header_row, source_column).value)
                source_measure_columns[name] = source_table.columns[actual_header]
            key_column = source_table.columns[key_name]
            source_key_column = original_headers[key_name]
            known_keys = {
                original.cell(row, source_key_column).value
                for row in range(source_header_row + 1, original.max_row + 1)
            }
            rows = [
                row
                for row in range(source_table.header_row + 1, copied.max_row + 1)
                if copied.cell(row, key_column).value in known_keys
            ]
            row_count = len(rows)
            first_group = next(iter(expected))
            for row in rows:
                copied.cell(row, group_column).value = first_group
                for column in source_measure_columns.values():
                    value = copied.cell(row, column).value
                    if not isinstance(value, (int, float)) or isinstance(value, bool):
                        raise ValueError("Изменять можно только числовые исходные показатели")
                    copied.cell(row, column).value = value + 1
            workbook.save(mutation)
            workbook.close()
            formulas, values, mutated_layout = _load_recalculated(
                mutation,
                layout,
                Path(directory) / "mutation_recalc",
            )
            try:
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
                _compare_summary(mutated_layout, mutated_expected, values)
                _assert_formulas(mutated_layout, formulas)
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
