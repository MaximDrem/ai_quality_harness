from __future__ import annotations

from example.checks._helpers import ok, unavailable
from example.checks.functional.docx._docx_helpers import (
    find_table,
    header_matches,
    match_sections,
    matched_section_title,
    normalize_text,
    section_blocks,
    section_paragraphs,
    structure_of,
    table_rows_without_optional_number,
)


def run(check, artifacts, user_phrase=None, context=None):
    try:
        structure = structure_of(artifacts[-1])
        options = check.options
        matched = match_sections(structure, options)
        shared_table_options = {
            key: options[key] for key in ("allow_number_column", "header_aliases") if key in options
        }
        for table_options in options.get("tables", []):
            table_options = {**shared_table_options, **table_options}
            table = find_table(structure, table_options)
            data = table.data
            expected_header = table_options.get("header")
            if expected_header is not None and not header_matches(data["rows"][0], expected_header, table_options):
                raise ValueError(f"Таблица {data['index']}: не совпадает заголовок")
            if "rows" in table_options and data["row_count"] != int(table_options["rows"]):
                raise ValueError(f"Таблица {data['index']}: строк {data['row_count']}, ожидалось {table_options['rows']}")
            if "min_rows" in table_options and data["row_count"] < int(table_options["min_rows"]):
                raise ValueError(f"Таблица {data['index']}: строк {data['row_count']}, минимум {table_options['min_rows']}")
            rows = table_rows_without_optional_number(table, table_options)
            columns = max((len(row) for row in rows), default=0)
            if "columns" in table_options and columns != int(table_options["columns"]):
                raise ValueError(f"Таблица {data['index']}: столбцов {columns}, ожидалось {table_options['columns']}")
            if "repeat_header" in table_options and data["repeat_header"] != bool(table_options["repeat_header"]):
                raise ValueError(f"Таблица {data['index']}: неверное повторение строки заголовков")
        for heading, expected_count in options.get("list_sections", {}).items():
            actual_heading = matched_section_title(matched, heading)
            content = [
                block for block in section_blocks(structure, actual_heading)
                if block.kind == "paragraph" and normalize_text(block.data["text"]) and block.data["list_item"]
            ]
            if len(content) != int(expected_count):
                raise ValueError(f"Раздел {heading!r}: пунктов списка Word {len(content)}, ожидалось {expected_count}")
        for heading, expected_count in options.get("item_sections", {}).items():
            actual_heading = matched_section_title(matched, heading)
            blocks = section_blocks(structure, actual_heading)
            list_count = sum(
                1 for block in blocks
                if block.kind == "paragraph" and normalize_text(block.data["text"]) and block.data["list_item"]
            )
            table_count = sum(max(0, len(block.data["rows"]) - 1) for block in blocks if block.kind == "table")
            if list_count and table_count:
                raise ValueError(f"Раздел {heading!r}: пункты продублированы списком и таблицей")
            actual = list_count or table_count
            if actual != int(expected_count):
                raise ValueError(f"Раздел {heading!r}: нативных пунктов {actual}, ожидалось {expected_count}")
        for heading, expected_count in options.get("section_paragraphs", {}).items():
            actual_heading = matched_section_title(matched, heading)
            actual = len(section_paragraphs(structure, actual_heading))
            if actual != int(expected_count):
                raise ValueError(f"Раздел {heading!r}: абзацев {actual}, ожидалось {expected_count}")
        return ok(check, "Структура разделов, списков и таблиц соответствует заданию", artifacts, user_phrase)
    except Exception as error:
        return unavailable(check, f"Структура DOCX не соответствует заданию: {error}", artifacts, user_phrase)
