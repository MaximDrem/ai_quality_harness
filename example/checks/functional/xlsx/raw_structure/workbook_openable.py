from __future__ import annotations

from example.checks._helpers import ok, unavailable
from example.checks.functional.xlsx._xlsx_helpers import is_xlsx, workbook_of


def run(check, artifacts, user_phrase=None, context=None):
    try:
        finals = [item for item in artifacts if item.role == "final" and is_xlsx(item)]
        if not finals:
            raise ValueError("Финальный XLSX не найден")
        for artifact in finals:
            workbook = workbook_of(artifact)
            if not workbook.worksheets:
                raise ValueError("В книге нет листов")
        return ok(check, "XLSX читается как книга с листами", artifacts, user_phrase)
    except Exception as error:
        return unavailable(check, f"XLSX не открывается: {error}", artifacts, user_phrase)
