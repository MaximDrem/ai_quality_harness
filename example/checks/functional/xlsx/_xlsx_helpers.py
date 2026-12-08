from __future__ import annotations

import hashlib
import math
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Optional, Sequence

from openpyxl import load_workbook

from example.models import Artifact
from example.render import LIBREOFFICE


@dataclass
class SummaryLayout:
    worksheet: Any
    source_worksheet: Any
    group_column: int
    measure_columns: dict[str, int]
    group_rows: dict[Any, int]
    total_row: Optional[int]


def is_xlsx(artifact: Artifact) -> bool:
    return (artifact.artifact_type or Path(artifact.path or "").suffix.lower()) == ".xlsx"


def workbook_of(artifact: Artifact):
    raw = artifact.raw_structure
    if raw is None:
        raise ValueError(f"{artifact.name}: структура XLSX отсутствует")
    return raw.workbook if hasattr(raw, "workbook") else raw


def source_and_final(artifacts: Sequence[Artifact]) -> tuple[Artifact, Artifact]:
    source = next((item for item in artifacts if item.role == "source" and is_xlsx(item)), None)
    final = next((item for item in artifacts if item.role == "final" and is_xlsx(item)), None)
    if source is None or final is None:
        raise ValueError("Нужны исходный и финальный XLSX-артефакты")
    return source, final


def normalized_header(value: Any) -> str:
    return " ".join(str(value or "").split()).casefold()


def header_map(worksheet, row: int = 1) -> dict[str, int]:
    result = {}
    for cell in worksheet[row]:
        name = normalized_header(cell.value)
        if not name:
            continue
        if name in result:
            raise ValueError(f"Лист {worksheet.title!r}: повторный заголовок {cell.value!r}")
        result[name] = cell.column
    return result


def resolve_header(worksheet, expected: Any, row: int = 1) -> int:
    aliases = expected if isinstance(expected, list) else [expected]
    headers = header_map(worksheet, row)
    for alias in aliases:
        column = headers.get(normalized_header(alias))
        if column is not None:
            return column
    raise ValueError(f"Лист {worksheet.title!r}: не найден заголовок {aliases!r}")


def worksheet_by_name(workbook, name: str):
    if not name:
        return None
    if name not in workbook.sheetnames:
        raise ValueError(f"Лист {name!r} не найден")
    return workbook[name]


def source_sheet(artifact: Artifact, options: dict):
    workbook = workbook_of(artifact)
    name = str(options.get("source_sheet") or "")
    if name:
        return worksheet_by_name(workbook, name)
    if len(workbook.worksheets) != 1:
        raise ValueError("В options нужен source_sheet")
    return workbook.worksheets[0]


def find_source_copy(source_worksheet, final_workbook, target_sheet: str = ""):
    if target_sheet:
        return worksheet_by_name(final_workbook, target_sheet)
    expected = [normalized_header(cell.value) for cell in source_worksheet[1] if cell.value is not None]
    matches = []
    for worksheet in final_workbook.worksheets:
        actual = [normalized_header(cell.value) for cell in worksheet[1] if cell.value is not None]
        if actual == expected:
            matches.append(worksheet)
    if len(matches) != 1:
        raise ValueError(f"Ожидался один лист с исходными заголовками, найдено: {len(matches)}")
    return matches[0]


def cached_value(artifact: Artifact, sheet: str, coordinate: str) -> Any:
    raw = artifact.raw_structure
    if hasattr(raw, "cached_values"):
        return raw.cached_values.get(sheet, {}).get(coordinate)
    return workbook_of(artifact)[sheet][coordinate].value


def values_match(actual: Any, expected: Any, tolerance: float = 1e-9) -> bool:
    if actual is None or expected is None:
        return actual is None and expected is None
    if isinstance(actual, bool) or isinstance(expected, bool):
        return actual == expected
    if isinstance(actual, (int, float)) and isinstance(expected, (int, float)):
        return math.isclose(float(actual), float(expected), rel_tol=tolerance, abs_tol=tolerance)
    return actual == expected


def expected_summaries(source_worksheet, options: dict) -> dict[Any, dict[str, float]]:
    group_column = resolve_header(source_worksheet, options["group_header"])
    source_measures = options.get("source_measures") or {}
    measure_columns = {
        name: resolve_header(source_worksheet, header)
        for name, header in source_measures.items()
    }
    result = {}
    for row in range(2, source_worksheet.max_row + 1):
        group = source_worksheet.cell(row, group_column).value
        if group is None or not str(group).strip():
            continue
        values = result.setdefault(group, {"count": 0})
        values["count"] += 1
        for name, column in measure_columns.items():
            value = source_worksheet.cell(row, column).value
            if not isinstance(value, (int, float)) or isinstance(value, bool):
                raise ValueError(f"Источник {source_worksheet.cell(row, column).coordinate}: ожидалось число")
            values[name] = values.get(name, 0) + value
    if not result:
        raise ValueError("В источнике нет записей для сводки")
    return result


def find_summary(source_artifact: Artifact, final_artifact: Artifact, options: dict) -> SummaryLayout:
    source_workbook = workbook_of(source_artifact)
    final_workbook = workbook_of(final_artifact)
    source_worksheet = source_sheet(source_artifact, options)
    final_source = find_source_copy(
        source_worksheet,
        final_workbook,
        str(options.get("target_sheet") or ""),
    )
    group_header = options["group_header"]
    measure_headers = options["measure_headers"]
    candidates = []
    explicit = worksheet_by_name(final_workbook, str(options.get("summary_sheet") or ""))
    for worksheet in ([explicit] if explicit is not None else final_workbook.worksheets):
        try:
            group_column = resolve_header(worksheet, group_header)
            measure_columns = {
                name: resolve_header(worksheet, aliases)
                for name, aliases in measure_headers.items()
            }
        except ValueError:
            continue
        candidates.append((worksheet, group_column, measure_columns))
    if len(candidates) != 1:
        raise ValueError(f"Ожидался один лист сводки, найдено: {len(candidates)}")
    worksheet, group_column, measure_columns = candidates[0]
    total_labels = {normalized_header(value) for value in options.get("total_labels", ["Итого"])}
    group_rows = {}
    total_row = None
    for row in range(2, worksheet.max_row + 1):
        value = worksheet.cell(row, group_column).value
        if value is None or not str(value).strip():
            continue
        if normalized_header(value) in total_labels:
            if total_row is not None:
                raise ValueError("В сводке несколько итоговых строк")
            total_row = row
            continue
        if value in group_rows:
            raise ValueError(f"В сводке повторяется группа {value!r}")
        group_rows[value] = row
    expected_groups = set(expected_summaries(source_worksheet, options))
    actual_groups = set(group_rows)
    if actual_groups != expected_groups:
        missing = sorted(map(str, expected_groups - actual_groups))
        extra = sorted(map(str, actual_groups - expected_groups))
        raise ValueError(f"Группы сводки отличаются: отсутствуют={missing}, лишние={extra}")
    return SummaryLayout(
        worksheet=worksheet,
        source_worksheet=final_source,
        group_column=group_column,
        measure_columns=measure_columns,
        group_rows=group_rows,
        total_row=total_row,
    )


def file_sha256(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def recalculate_file(path: str | Path, work_dir: str | Path) -> Path:
    source = Path(path)
    root = Path(work_dir)
    output_dir = root / "recalculated"
    profile_dir = root / "lo-profile"
    output_dir.mkdir(parents=True, exist_ok=True)
    profile_dir.mkdir(parents=True, exist_ok=True)
    if not Path(LIBREOFFICE).is_file():
        raise RuntimeError(f"LibreOffice не найден: {LIBREOFFICE}")
    result = subprocess.run(
        [
            LIBREOFFICE,
            "--headless",
            f"-env:UserInstallation={profile_dir.resolve().as_uri()}",
            "--convert-to",
            "xlsx",
            "--outdir",
            str(output_dir),
            str(source),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=300,
        check=False,
    )
    output = output_dir / source.name
    if result.returncode != 0 or not output.is_file():
        details = (result.stderr or result.stdout).strip()
        raise RuntimeError(f"LibreOffice не пересчитал XLSX: {details}")
    return output


def copy_for_mutation(path: str | Path, directory: str | Path) -> Path:
    target = Path(directory) / "mutation.xlsx"
    shutil.copy2(path, target)
    return target


def load_pair(path: str | Path):
    formulas = load_workbook(path, data_only=False)
    try:
        values = load_workbook(path, data_only=True)
    except Exception:
        formulas.close()
        raise
    return formulas, values


def close_pair(formulas, values) -> None:
    values.close()
    formulas.close()


def formula_error_values(workbook, cached_values: dict[str, dict[str, Any]]) -> list[str]:
    errors = []
    tokens = ("#REF!", "#DIV/0!", "#VALUE!", "#NAME?", "#N/A", "#NUM!", "#NULL!")
    for worksheet in workbook.worksheets:
        cached_sheet = cached_values.get(worksheet.title, {})
        for row in worksheet.iter_rows():
            for cell in row:
                value = cell.value
                cached = cached_sheet.get(cell.coordinate)
                if cell.data_type == "e" or (
                    isinstance(value, str) and any(token in value.upper() for token in tokens)
                ) or (
                    isinstance(cached, str) and cached.upper() in tokens
                ):
                    errors.append(f"{worksheet.title}!{cell.coordinate}")
    return errors


def unique_record_rows(worksheet, key_header: str) -> dict[Any, int]:
    key_column = resolve_header(worksheet, key_header)
    result = {}
    for row in range(2, worksheet.max_row + 1):
        key = worksheet.cell(row, key_column).value
        if key is None or not str(key).strip():
            continue
        if key in result:
            raise ValueError(f"Повторный идентификатор записи {key!r}")
        result[key] = row
    if not result:
        raise ValueError(f"На листе {worksheet.title!r} нет записей")
    return result


def assert_headers_present(worksheet, headers: Iterable[str]) -> None:
    for header in headers:
        resolve_header(worksheet, header)
