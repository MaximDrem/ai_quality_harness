from __future__ import annotations

import tempfile

from example.checks._helpers import ok, unavailable
from example.checks.functional.xlsx._xlsx_helpers import (
    close_pair,
    copy_for_mutation,
    formula_error_values,
    is_xlsx,
    load_pair,
    recalculate_file,
    workbook_of,
)
from example.checks.processors.processor_xlsx import normalize_value


def run(check, artifacts, user_phrase=None, context=None):
    try:
        finals = [item for item in artifacts if item.role == "final" and is_xlsx(item)]
        if not finals:
            raise ValueError("Финальный XLSX не найден")
        formula_count = 0
        for artifact in finals:
            if not artifact.path:
                raise ValueError("Нет пути к XLSX")
            workbook = workbook_of(artifact)
            original_cached = getattr(artifact.raw_structure, "cached_values", {})
            errors = formula_error_values(workbook, original_cached)
            formula_count += sum(
                cell.data_type == "f"
                for worksheet in workbook.worksheets
                for row in worksheet.iter_rows()
                for cell in row
            )
            with tempfile.TemporaryDirectory(prefix="xlsx_health_") as directory:
                copied = copy_for_mutation(artifact.path, directory)
                recalculated = recalculate_file(copied, directory)
                formulas, values = load_pair(recalculated)
                try:
                    cached = {
                        worksheet.title: {
                            cell.coordinate: normalize_value(cell.value)
                            for row in worksheet.iter_rows()
                            for cell in row
                            if cell.value is not None
                        }
                        for worksheet in values.worksheets
                    }
                    errors.extend(formula_error_values(formulas, cached))
                finally:
                    close_pair(formulas, values)
            if errors:
                raise ValueError(f"Ошибки формул: {sorted(set(errors))[:12]}")
        return ok(check, f"Формулы вычисляются без ошибок; проверено формул: {formula_count}", artifacts, user_phrase)
    except Exception as error:
        return unavailable(check, f"Проверка вычислимости формул не пройдена: {error}", artifacts, user_phrase)
