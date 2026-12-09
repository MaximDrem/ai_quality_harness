from __future__ import annotations

import hashlib
from copy import copy

from openpyxl.formula.translate import Translator
from openpyxl.utils import get_column_letter, range_boundaries

from example.checks._helpers import ok, unavailable
from example.checks.functional.xlsx._xlsx_helpers import (
    header_map,
    normalized_header,
    resolve_header,
    source_and_final,
    unique_record_rows,
    values_match,
    workbook_of,
    worksheet_by_name,
)
from example.checks.processors.processor_xlsx import normalize_value


def _comment(cell):
    if cell.comment is None:
        return None
    return cell.comment.text, cell.comment.author


def _hyperlink(cell):
    link = cell.hyperlink
    if link is None:
        return None
    return link.target, link.location, link.display, link.tooltip


def _formula_at(source_cell, target_cell):
    if source_cell.value == target_cell.value:
        return True
    try:
        expected = Translator(source_cell.value, origin=source_cell.coordinate).translate_formula(target_cell.coordinate)
    except Exception:
        return False
    return expected == target_cell.value


def _compare_cell(before, after, allow_value=False):
    differences = []
    if not allow_value:
        if before.data_type == "f":
            if after.data_type != "f" or not _formula_at(before, after):
                differences.append("формула")
        else:
            if before.data_type != after.data_type:
                differences.append("тип")
            if not values_match(normalize_value(after.value), normalize_value(before.value)):
                differences.append("значение")
    if before.number_format != after.number_format:
        differences.append("числовой формат")
    for name in ("font", "fill", "border", "alignment", "protection"):
        if copy(getattr(before, name)) != copy(getattr(after, name)):
            differences.append(name)
    if _comment(before) != _comment(after):
        differences.append("комментарий")
    if _hyperlink(before) != _hyperlink(after):
        differences.append("ссылка")
    return differences


def _dimension_rows(worksheet):
    return {
        index: (item.height, item.hidden, item.outlineLevel)
        for index, item in worksheet.row_dimensions.items()
        if item.height is not None or item.hidden or item.outlineLevel
    }


def _dimension_columns(worksheet):
    return {
        name: (item.width, item.hidden, item.outlineLevel)
        for name, item in worksheet.column_dimensions.items()
        if item.width is not None or item.hidden or item.outlineLevel
    }


def _tables(worksheet):
    return [
        (
            table.name,
            table.ref,
            table.tableStyleInfo.name if table.tableStyleInfo else None,
            table.tableStyleInfo.showRowStripes if table.tableStyleInfo else None,
        )
        for table in worksheet.tables.values()
    ]


def _defined_names(workbook):
    return sorted(
        (item.name, item.attr_text, item.hidden, item.localSheetId)
        for item in workbook.defined_names.values()
    )


def _images(worksheet):
    return [
        (hashlib.sha256(image._data()).hexdigest(), image.anchor)
        for image in worksheet._images
    ]


def _conditional_formatting(worksheet):
    return [(str(item.sqref), tuple(item.rules)) for item in worksheet.conditional_formatting]


def _data_validations(worksheet):
    if worksheet.data_validations is None:
        return []
    return list(worksheet.data_validations.dataValidation)


def _workbook_settings(workbook):
    return workbook.calculation, workbook.security, list(workbook.views)


def _sheet_settings(worksheet):
    return (
        worksheet.sheet_state,
        str(worksheet.freeze_panes) if worksheet.freeze_panes else None,
        worksheet.auto_filter.ref,
        sorted(str(item) for item in worksheet.merged_cells.ranges),
        str(worksheet.print_area) if worksheet.print_area else None,
        worksheet.print_title_rows,
        worksheet.page_margins,
        worksheet.page_setup,
        worksheet.print_options,
        worksheet.sheet_properties,
        worksheet.sheet_format,
        worksheet.protection,
        worksheet.sheet_view,
        _dimension_rows(worksheet),
        _images(worksheet),
        list(worksheet._charts),
        _conditional_formatting(worksheet),
        _data_validations(worksheet),
    )


def _compare_settings(before, after, label, added_column=None):
    if before.sheet_state != after.sheet_state:
        raise ValueError(f"{label}: sheet_state {before.sheet_state} -> {after.sheet_state}")
    if _sheet_settings(before) != _sheet_settings(after):
        raise ValueError(f"{label}: изменены настройки листа или печати")
    if added_column is None:
        if _tables(before) != _tables(after):
            raise ValueError(f"{label}: изменены таблицы")
        return
    source_tables = _tables(before)
    final_tables = _tables(after)
    if len(source_tables) != len(final_tables):
        raise ValueError(f"{label}: изменено число таблиц")
    for source_table, final_table in zip(source_tables, final_tables):
        if source_table[0] != final_table[0] or source_table[2:] != final_table[2:]:
            raise ValueError(f"{label}: изменены свойства таблицы")
        if source_table[1] == final_table[1]:
            continue
        source_range = range_boundaries(source_table[1])
        final_range = range_boundaries(final_table[1])
        if final_range != (source_range[0], source_range[1], added_column, source_range[3]):
            raise ValueError(f"{label}: диапазон таблицы изменён за пределами добавленного столбца")


def _compare_whole_sheet(before, after):
    _compare_settings(before, after, before.title)
    if _dimension_columns(before) != _dimension_columns(after):
        raise ValueError(f"{before.title}: изменены размеры или видимость столбцов")
    if before.max_row != after.max_row or before.max_column != after.max_column:
        raise ValueError(f"{before.title}: изменён используемый диапазон")
    for row in range(1, before.max_row + 1):
        for column in range(1, before.max_column + 1):
            source = before.cell(row, column)
            final = after.cell(row, column)
            differences = _compare_cell(source, final)
            if differences:
                raise ValueError(f"{before.title}!{source.coordinate}: {differences}")


def _allowed_changes(options, before, source_header_row):
    changes = options.get("changes")
    if changes is None and options.get("mode") in ("set_value", "set_values"):
        changes = [{
            "record": options.get("record"),
            "column": options.get("column"),
            "value": options.get("value"),
        }]
    allowed = set()
    for change in changes or []:
        column = resolve_header(before, change["column"], source_header_row)
        header = normalized_header(before.cell(source_header_row, column).value)
        allowed.add((change["record"], header))
    return allowed


def _compare_edited_sheet(before, after, options):
    source_header_row = int(options.get("source_header_row") or 1)
    final_header_row = int(options.get("header_row") or source_header_row)
    source_headers = header_map(before, source_header_row)
    final_headers = header_map(after, final_header_row)
    mode = options.get("mode")
    added_column = (
        resolve_header(after, options["target_header"], final_header_row)
        if mode == "add_column"
        else None
    )
    added = (
        normalized_header(after.cell(final_header_row, added_column).value)
        if added_column is not None
        else None
    )
    _compare_settings(before, after, before.title, added_column=added_column)
    expected_final = set(source_headers) | ({added} if added else set())
    if set(final_headers) != expected_final:
        raise ValueError(f"{before.title}: набор заголовков отличается от разрешённого")
    source_order = list(source_headers)
    final_original_order = [name for name in final_headers if name != added]
    if final_original_order != source_order:
        raise ValueError(f"{before.title}: изменён порядок исходных столбцов")
    source_rows = unique_record_rows(before, options["key_header"], source_header_row)
    final_rows = unique_record_rows(after, options["key_header"], final_header_row)
    if list(source_rows) != list(final_rows):
        raise ValueError(f"{before.title}: изменён набор или порядок записей")
    allowed = _allowed_changes(options, before, source_header_row)
    key_column = resolve_header(before, options["key_header"], source_header_row)
    row_shift = final_header_row - source_header_row
    for source_row in range(1, before.max_row + 1):
        key = before.cell(source_row, key_column).value
        for source_column in range(1, before.max_column + 1):
            header = normalized_header(before.cell(source_header_row, source_column).value)
            final_column = final_headers.get(header, source_column)
            source = before.cell(source_row, source_column)
            final = after.cell(source_row + row_shift, final_column)
            allow_value = (key, header) in allowed
            differences = _compare_cell(source, final, allow_value=allow_value)
            if differences:
                raise ValueError(f"{before.title}!{source.coordinate}: {differences}")
    expected_rows = before.max_row + row_shift
    expected_columns = before.max_column + (1 if added else 0)
    if after.max_row != expected_rows or after.max_column != expected_columns:
        raise ValueError(f"{before.title}: обнаружены незапрошенные строки или столбцы")
    source_dimensions = _dimension_columns(before)
    final_dimensions = _dimension_columns(after)
    for name, signature in source_dimensions.items():
        index = before[f"{name}{source_header_row}"].column
        header = normalized_header(before.cell(source_header_row, index).value)
        final_index = final_headers.get(header, index)
        if not header and final_index == added_column:
            continue
        final_name = get_column_letter(final_index)
        if final_dimensions.get(final_name) != signature:
            raise ValueError(f"{before.title}: изменён размер или видимость столбца {name}")


def run(check, artifacts, user_phrase=None, context=None):
    try:
        source, final = source_and_final(artifacts)
        original = workbook_of(source)
        result = workbook_of(final)
        if original.sheetnames != result.sheetnames:
            raise ValueError("Названия, число или порядок листов изменились")
        if _defined_names(original) != _defined_names(result):
            raise ValueError("Именованные диапазоны изменились")
        if _workbook_settings(original) != _workbook_settings(result):
            raise ValueError("Настройки расчёта, безопасности или представления книги изменились")
        edited_name = check.options["sheet"]
        worksheet_by_name(original, edited_name)
        worksheet_by_name(result, edited_name)
        for name in original.sheetnames:
            before = original[name]
            after = result[name]
            if name == edited_name:
                _compare_edited_sheet(before, after, check.options)
            else:
                _compare_whole_sheet(before, after)
        return ok(check, "Вне разрешённой области данные, формулы и оформление сохранены", artifacts, user_phrase)
    except Exception as error:
        return unavailable(check, f"Сохранность книги нарушена: {error}", artifacts, user_phrase)
