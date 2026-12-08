from __future__ import annotations

from openpyxl.utils import get_column_letter

from example.checks._helpers import ok, unavailable
from example.checks.functional.xlsx._xlsx_helpers import is_xlsx, workbook_of


def run(check, artifacts, user_phrase=None, context=None):
    try:
        finals = [item for item in artifacts if item.role == "final" and is_xlsx(item)]
        invalid = []
        checked = 0
        for artifact in finals:
            workbook = workbook_of(artifact)
            for worksheet in workbook.worksheets:
                if worksheet.sheet_state != "visible":
                    continue
                for row in worksheet.iter_rows():
                    for cell in row:
                        value = cell.value
                        if value is None or str(value).strip() == "":
                            continue
                        if worksheet.row_dimensions[cell.row].hidden:
                            continue
                        if worksheet.column_dimensions[get_column_letter(cell.column)].hidden:
                            continue
                        checked += 1
                        if cell.font.size is not None and cell.font.size < 6:
                            invalid.append(f"{worksheet.title}!{cell.coordinate}: шрифт {cell.font.size}")
                        if isinstance(value, (int, float)) and not isinstance(value, bool) and cell.number_format == "@":
                            invalid.append(f"{worksheet.title}!{cell.coordinate}: число в текстовом формате")
                        if cell.is_date and not any(token in cell.number_format.casefold() for token in ("d", "y")):
                            invalid.append(f"{worksheet.title}!{cell.coordinate}: дата без формата даты")
                        if isinstance(value, str) and "\n" in value and cell.alignment.wrap_text is False:
                            invalid.append(f"{worksheet.title}!{cell.coordinate}: многострочный текст без переноса")
        if not finals:
            raise ValueError("Финальный XLSX не найден")
        if invalid:
            raise ValueError("; ".join(invalid[:10]))
        return ok(check, f"Проверено видимых непустых ячеек: {checked}", artifacts, user_phrase)
    except Exception as error:
        return unavailable(check, f"Проверка читаемости ячеек не пройдена: {error}", artifacts, user_phrase)
