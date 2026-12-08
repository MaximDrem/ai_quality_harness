from __future__ import annotations

from copy import copy

from example.checks._helpers import ok, unavailable
from example.checks.functional.xlsx._xlsx_helpers import is_xlsx, table_regions


def _emphasized(cells, body):
    if all(cell.font.bold for cell in cells):
        return True
    body_fills = [copy(cell.fill) for cell in body]
    return any(all(copy(cell.fill) != body_fill for body_fill in body_fills) for cell in cells)


def run(check, artifacts, user_phrase=None, context=None):
    try:
        finals = [item for item in artifacts if item.role == "final" and is_xlsx(item)]
        invalid = []
        region_count = 0
        for artifact in finals:
            for region in table_regions(artifact, check.options.get("total_labels")):
                if len(region.columns) < 3:
                    continue
                region_count += 1
                worksheet = region.worksheet
                header = [worksheet.cell(region.header_row, column) for column in region.columns]
                body = [worksheet.cell(region.body_rows[0], column) for column in region.columns]
                if not _emphasized(header, body):
                    invalid.append(f"{worksheet.title}!{region.header_row}: заголовки не выделены")
                if region.total_row is not None:
                    total = [worksheet.cell(region.total_row, column) for column in region.columns]
                    if not _emphasized(total, body):
                        invalid.append(f"{worksheet.title}!{region.total_row}: итог не выделен")
        if not finals:
            raise ValueError("Финальный XLSX не найден")
        if invalid:
            raise ValueError("; ".join(invalid[:10]))
        return ok(check, f"Стили табличных областей проверены: {region_count}", artifacts, user_phrase)
    except Exception as error:
        return unavailable(check, f"Проверка стиля таблиц не пройдена: {error}", artifacts, user_phrase)
