from __future__ import annotations

import json

from example.checks.functional.xlsx._xlsx_helpers import (
    SummaryNotFoundError,
    find_summary,
    is_xlsx,
    workbook_of,
)
from example.checks.processors.processor_xlsx import normalize_value


def structure_digest(workbook) -> str:
    sheets = []
    for worksheet in workbook.worksheets:
        rows = []
        for row_index in range(1, min(30, worksheet.max_row) + 1):
            cells = {
                cell.coordinate: normalize_value(cell.value)
                for cell in worksheet[row_index]
                if cell.value is not None
            }
            if cells:
                rows.append(cells)
        sheets.append({
            "name": worksheet.title,
            "max_row": worksheet.max_row,
            "max_column": worksheet.max_column,
            "rows": rows,
        })
    return json.dumps({"sheets": sheets}, ensure_ascii=False, allow_nan=False)


async def prepare_xlsx_layouts(case, context) -> None:
    if case.scenario not in ("xlsx_creation", "xlsx_editing"):
        return
    check = next(
        (item for item in case.check_list if item.handler and item.handler.endswith("/summary_structure")),
        None,
    )
    if check is None:
        return
    sources = [item for item in context.items if item.role == "source" and is_xlsx(item)]
    finals = [item for item in context.select(check.artifacts) if item.role == "final" and is_xlsx(item)]
    if len(sources) != 1:
        return
    for final in finals:
        try:
            find_summary(sources[0], final, check.options)
            continue
        except SummaryNotFoundError:
            pass
        except Exception as error:
            final.structure_hints["summary_error"] = str(error)
            continue
        try:
            from example.judge.client import map_xlsx_layout

            result = await map_xlsx_layout(
                structure_digest(workbook_of(final)),
                case.user_phrase,
                check.options,
                case.scenario,
            )
            if not result.found:
                raise ValueError("LLM не нашла итоговую таблицу")
            final.structure_hints["summary"] = result.model_dump()
            find_summary(sources[0], final, check.options, validate_groups=False)
        except Exception as error:
            final.structure_hints.pop("summary", None)
            final.structure_hints["summary_error"] = f"Семантический mapping сводки: {error}"
