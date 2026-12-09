from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any, Dict

from openpyxl.workbook import Workbook

from ._xlsx_io import load_xlsx
from ._office import OfficeProcessor
from ._office_xml import value_text


@dataclass
class XlsxStructure:
    workbook: Workbook
    cached_values: Dict[str, Dict[str, Any]]


def normalize_value(value: Any) -> Any:
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, timedelta):
        return str(value)
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    return value


class Processor(OfficeProcessor):
    extensions = {".xlsx"}

    def build_rendered_photos(self, artifact) -> list[str]:
        from example.render.xlsx import render_xlsx

        output_dir = Path(artifact.render_dir) if artifact.render_dir else Path(artifact.path).parent / "render_artifact"
        result = render_xlsx(artifact.path, output_dir)
        artifact.render_backend = "r7"
        artifact.render_warnings = list(result.get("warnings", []))
        artifact.render_errors = list(result.get("errors", []))
        return list(result.get("photos_path", [])) if result.get("correct") else []

    def build_text(self, artifact) -> str:
        workbook = load_xlsx(artifact.path, data_only=True)
        try:
            lines = []
            for worksheet in workbook.worksheets:
                lines.append(f"=== Лист: {worksheet.title} ===")
                for row in worksheet.iter_rows(values_only=True):
                    values = [value_text(cell) for cell in row if cell is not None and str(cell).strip()]
                    if values:
                        lines.append(" | ".join(values))
            return "\n".join(lines)
        finally:
            workbook.close()

    def build_raw_structure(self, artifact) -> XlsxStructure:
        workbook = load_xlsx(artifact.path, data_only=False)
        try:
            cached = load_xlsx(artifact.path, data_only=True)
        except Exception:
            workbook.close()
            raise
        try:
            cached_values = {}
            for worksheet in workbook.worksheets:
                cached_sheet = cached[worksheet.title]
                values = {}
                for row in worksheet.iter_rows():
                    for cell in row:
                        if cell.value is not None:
                            values[cell.coordinate] = normalize_value(cached_sheet[cell.coordinate].value)
                cached_values[worksheet.title] = values
            return XlsxStructure(workbook=workbook, cached_values=cached_values)
        finally:
            cached.close()

    def serialize_raw_structure(self, raw_structure) -> str:
        if raw_structure is None:
            return ""
        workbook = raw_structure.workbook
        sheets = []
        for worksheet in workbook.worksheets:
            cells = []
            cached_sheet = raw_structure.cached_values.get(worksheet.title, {})
            for row in worksheet.iter_rows():
                for cell in row:
                    if cell.value is None:
                        continue
                    item = {
                        "coordinate": cell.coordinate,
                        "value": normalize_value(cell.value),
                        "cached_value": cached_sheet.get(cell.coordinate),
                        "data_type": cell.data_type,
                        "number_format": cell.number_format,
                    }
                    cells.append(item)
            sheets.append({
                "name": worksheet.title,
                "state": worksheet.sheet_state,
                "dimensions": worksheet.calculate_dimension(),
                "freeze_panes": str(worksheet.freeze_panes) if worksheet.freeze_panes else None,
                "auto_filter": worksheet.auto_filter.ref,
                "merged_cells": [str(item) for item in worksheet.merged_cells.ranges],
                "print_area": str(worksheet.print_area) if worksheet.print_area else None,
                "print_title_rows": worksheet.print_title_rows,
                "tables": [
                    {"name": table.name, "ref": table.ref}
                    for table in worksheet.tables.values()
                ],
                "row_dimensions": [
                    {"index": index, "height": item.height, "hidden": item.hidden}
                    for index, item in worksheet.row_dimensions.items()
                    if item.height is not None or item.hidden
                ],
                "column_dimensions": [
                    {"name": name, "width": item.width, "hidden": item.hidden}
                    for name, item in worksheet.column_dimensions.items()
                    if item.width is not None or item.hidden
                ],
                "cells": cells,
            })
        defined_names = [
            {
                "name": item.name,
                "value": item.attr_text,
                "hidden": item.hidden,
            }
            for item in workbook.defined_names.values()
        ]
        return json.dumps(
            {"sheets": sheets, "defined_names": defined_names},
            ensure_ascii=False,
            allow_nan=False,
        )
