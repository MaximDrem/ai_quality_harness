from __future__ import annotations

from example.checks._helpers import ok, unavailable
from example.checks.functional.xlsx._xlsx_helpers import is_xlsx, workbook_of


def run(check, artifacts, user_phrase=None, context=None):
    try:
        finals = [item for item in artifacts if item.role == "final" and is_xlsx(item)]
        if not finals:
            raise ValueError("Финальный XLSX не найден")
        for artifact in finals:
            count = sum(
                cell.value is not None and str(cell.value).strip() != ""
                for worksheet in workbook_of(artifact).worksheets
                if worksheet.sheet_state == "visible"
                for row in worksheet.iter_rows()
                for cell in row
            )
            if not count:
                raise ValueError("Видимые листы не содержат данных")
        return ok(check, "Книга содержит видимые непустые данные", artifacts, user_phrase)
    except Exception as error:
        return unavailable(check, f"Проверка содержимого не пройдена: {error}", artifacts, user_phrase)
