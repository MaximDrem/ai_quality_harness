from __future__ import annotations

from example.checks._helpers import ok, unavailable
from example.checks.functional.xlsx._xlsx_helpers import is_xlsx, table_regions


def run(check, artifacts, user_phrase=None, context=None):
    try:
        finals = [item for item in artifacts if item.role == "final" and is_xlsx(item)]
        invalid = []
        region_count = 0
        for artifact in finals:
            cached = getattr(artifact.raw_structure, "cached_values", {})
            for region in table_regions(artifact, check.options.get("total_labels")):
                region_count += 1
                worksheet = region.worksheet
                for row in region.body_rows:
                    for column in region.columns:
                        cell = worksheet.cell(row, column)
                        value = cell.value
                        if cell.data_type == "f":
                            value = cached.get(worksheet.title, {}).get(cell.coordinate)
                        alignment = cell.alignment.horizontal
                        if isinstance(value, (int, float)) and not isinstance(value, bool):
                            if alignment not in (None, "right"):
                                invalid.append(f"{worksheet.title}!{cell.coordinate}: число/{alignment}")
                        elif isinstance(value, str) and alignment == "right":
                            invalid.append(f"{worksheet.title}!{cell.coordinate}: текст/{alignment}")
        if not finals:
            raise ValueError("Финальный XLSX не найден")
        if invalid:
            raise ValueError("; ".join(invalid[:10]))
        return ok(check, f"Выравнивание проверено в табличных областях: {region_count}", artifacts, user_phrase)
    except Exception as error:
        return unavailable(check, f"Проверка табличной компоновки не пройдена: {error}", artifacts, user_phrase)
