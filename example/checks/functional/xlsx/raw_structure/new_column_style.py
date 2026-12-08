from __future__ import annotations

from copy import copy

from openpyxl.utils import get_column_letter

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
        target = resolve_header(worksheet, check.options["target_header"])
        reference = resolve_header(worksheet, check.options.get("reference_header") or "Отклонение бюджета")
        rows = [1, *unique_record_rows(worksheet, check.options.get("key_header", "Код")).values()]
        invalid = []
        for row in rows:
            before = worksheet.cell(row, reference)
            after = worksheet.cell(row, target)
            for name in ("font", "fill", "border", "alignment", "protection"):
                if copy(getattr(before, name)) != copy(getattr(after, name)):
                    invalid.append(f"{after.coordinate}: {name}")
        width = worksheet.column_dimensions[get_column_letter(target)].width or 13.0
        if width < 8:
            invalid.append("недостаточная ширина нового столбца")
        if invalid:
            raise ValueError(f"Новый столбец отличается от стиля таблицы: {invalid[:10]}")
        return ok(check, "Новый столбец соответствует исходному стилю таблицы", artifacts, user_phrase)
    except Exception as error:
        return unavailable(check, f"Проверка стиля нового столбца не пройдена: {error}", artifacts, user_phrase)
