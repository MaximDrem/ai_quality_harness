from __future__ import annotations

from example.checks._helpers import ok, unavailable
from example.checks.functional.docx._docx_helpers import (
    find_table,
    normalize_text,
    normalized_row,
    paragraphs,
    section_blocks,
    section_paragraphs,
    structure_of,
)


def run(check, artifacts, user_phrase=None, context=None):
    try:
        structure = structure_of(artifacts[-1])
        options = check.options
        expected_headings = options.get("headings")
        if expected_headings is not None:
            actual = [normalize_text(block.data["text"]) for block in paragraphs(structure) if block.data["heading"]]
            expected = [normalize_text(value) for value in expected_headings]
            if actual != expected:
                raise ValueError(f"Заголовки: ожидалось {expected}, получено {actual}")
        for table_options in options.get("tables", []):
            table = find_table(structure, table_options)
            data = table.data
            expected_header = table_options.get("header")
            if expected_header is not None and normalized_row(data["rows"][0]) != normalized_row(expected_header):
                raise ValueError(f"Таблица {data['index']}: не совпадает заголовок")
            if "rows" in table_options and data["row_count"] != int(table_options["rows"]):
                raise ValueError(f"Таблица {data['index']}: строк {data['row_count']}, ожидалось {table_options['rows']}")
            if "columns" in table_options and data["column_count"] != int(table_options["columns"]):
                raise ValueError(f"Таблица {data['index']}: столбцов {data['column_count']}, ожидалось {table_options['columns']}")
            if "repeat_header" in table_options and data["repeat_header"] != bool(table_options["repeat_header"]):
                raise ValueError(f"Таблица {data['index']}: неверное повторение строки заголовков")
        for heading, expected_count in options.get("list_sections", {}).items():
            content = [block for block in section_blocks(structure, heading) if block.kind == "paragraph" and normalize_text(block.data["text"])]
            if len(content) != int(expected_count):
                raise ValueError(f"Раздел {heading!r}: пунктов {len(content)}, ожидалось {expected_count}")
            invalid = [block.data["text"] for block in content if not block.data["list_item"]]
            if invalid:
                raise ValueError(f"Раздел {heading!r}: пункты не оформлены списком Word: {invalid[:2]}")
        for heading, expected_count in options.get("section_paragraphs", {}).items():
            actual = len(section_paragraphs(structure, heading))
            if actual != int(expected_count):
                raise ValueError(f"Раздел {heading!r}: абзацев {actual}, ожидалось {expected_count}")
        return ok(check, "Структура разделов, списков и таблиц соответствует заданию", artifacts, user_phrase)
    except Exception as error:
        return unavailable(check, f"Структура DOCX не соответствует заданию: {error}", artifacts, user_phrase)
