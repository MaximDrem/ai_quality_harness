from __future__ import annotations

from example.checks._helpers import ok, unavailable
from example.checks.functional.docx._docx_helpers import find_table, normalized_row, structure_of


def run(check, artifacts, user_phrase=None, context=None):
    try:
        structure = structure_of(artifacts[-1])
        table = find_table(structure, check.options)
        rows = [normalized_row(row) for row in table.data["rows"]]
        header = check.options.get("header")
        if header is not None:
            if not rows or rows[0] != normalized_row(header):
                raise ValueError("Не совпадает строка заголовков")
            rows = rows[1:]
        expected = [normalized_row(row) for row in check.options.get("expected_rows", [])]
        if check.options.get("exact_rows", True) and len(rows) != len(expected):
            raise ValueError(f"Строк данных {len(rows)}, ожидалось {len(expected)}")
        for index, expected_row in enumerate(expected):
            if index >= len(rows):
                raise ValueError(f"Отсутствует строка {index + 1}")
            if rows[index] != expected_row:
                raise ValueError(f"Строка {index + 1}: ожидалось {expected_row}, получено {rows[index]}")
        return ok(check, f"Таблица содержит все {len(expected)} ожидаемые записи с верными связями", artifacts, user_phrase)
    except Exception as error:
        return unavailable(check, f"Содержимое таблицы не соответствует источнику: {error}", artifacts, user_phrase)
