from __future__ import annotations

import hashlib
import math
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Optional, Sequence

from example.checks.processors._xlsx_io import load_xlsx
from example.models import Artifact
from example.render import LIBREOFFICE


class SummaryNotFoundError(ValueError):
    pass


@dataclass
class TableLocation:
    worksheet: Any
    header_row: int
    columns: dict[str, int]


@dataclass
class TableRegion:
    worksheet: Any
    header_row: int
    columns: list[int]
    body_rows: list[int]
    total_row: Optional[int]


@dataclass
class SummaryLayout:
    worksheet: Any
    source_table: TableLocation
    header_row: int
    group_header: str
    group_column: int
    measure_columns: dict[str, int]
    group_rows: dict[Any, int]
    total_row: Optional[int]

    @property
    def source_worksheet(self):
        return self.source_table.worksheet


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


def find_header_row(worksheet, required: Sequence[Any], preferred_row: int = 1, search_rows: int = 30) -> int:
    expected = [item for item in required if item not in (None, "")]
    candidates = []
    for row in range(1, min(search_rows, worksheet.max_row) + 1):
        try:
            for item in expected:
                resolve_header(worksheet, item, row)
        except ValueError:
            continue
        candidates.append(row)
    if preferred_row in candidates:
        return preferred_row
    if len(candidates) == 1:
        return candidates[0]
    if not candidates:
        raise ValueError(f"Лист {worksheet.title!r}: строка заголовков не найдена")
    raise ValueError(f"Лист {worksheet.title!r}: неоднозначные строки заголовков {candidates}")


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


def find_source_table(
    source_worksheet,
    final_workbook,
    target_sheet: str = "",
    source_header_row: int = 1,
) -> TableLocation:
    expected = header_map(source_worksheet, source_header_row)
    explicit = worksheet_by_name(final_workbook, target_sheet)
    exact = []
    partial = []
    for worksheet in ([explicit] if explicit is not None else final_workbook.worksheets):
        for row in range(1, min(30, worksheet.max_row) + 1):
            try:
                actual = header_map(worksheet, row)
            except ValueError:
                continue
            common = set(expected) & set(actual)
            if len(common) == len(expected):
                exact.append(TableLocation(worksheet, row, {name: actual[name] for name in expected}))
            elif len(common) >= max(3, math.ceil(len(expected) * 0.75)):
                partial.append(TableLocation(worksheet, row, {name: actual[name] for name in common}))
    matches = exact or partial
    if len(matches) != 1:
        raise ValueError(f"Ожидался один лист с исходными заголовками, найдено: {len(matches)}")
    return matches[0]


def find_source_copy(source_worksheet, final_workbook, target_sheet: str = "", source_header_row: int = 1):
    return find_source_table(source_worksheet, final_workbook, target_sheet, source_header_row).worksheet


def cached_value(artifact: Artifact, sheet: str, coordinate: str) -> Any:
    raw = artifact.raw_structure
    if hasattr(raw, "cached_values"):
        return raw.cached_values.get(sheet, {}).get(coordinate)
    return workbook_of(artifact)[sheet][coordinate].value


def table_regions(artifact: Artifact, total_labels: Optional[Iterable[str]] = None) -> list[TableRegion]:
    regions = []
    labels = {normalized_header(value) for value in (total_labels or ("Итого", "Итог", "Итоги", "Всего"))}
    for worksheet in workbook_of(artifact).worksheets:
        if worksheet.sheet_state != "visible":
            continue
        row = 1
        while row <= min(50, worksheet.max_row):
            header_cells = [cell for cell in worksheet[row] if cell.value is not None]
            columns = [cell.column for cell in header_cells]
            if (
                len(columns) < 2
                or any(not isinstance(cell.value, str) for cell in header_cells)
                or columns != list(range(columns[0], columns[-1] + 1))
            ):
                row += 1
                continue
            body = []
            total = None
            cursor = row + 1
            while cursor <= worksheet.max_row:
                if any(worksheet.cell(cursor, column).value is not None for column in columns):
                    first_value = worksheet.cell(cursor, columns[0]).value
                    if body and normalized_header(first_value) in labels:
                        total = cursor
                        break
                    body.append(cursor)
                    cursor += 1
                    continue
                next_row = None
                for candidate in range(cursor + 1, worksheet.max_row + 1):
                    if any(worksheet.cell(candidate, column).value is not None for column in columns):
                        next_row = candidate
                        break
                if next_row is not None and body:
                    first_value = worksheet.cell(next_row, columns[0]).value
                    if normalized_header(first_value) in labels:
                        total = next_row
                break
            if len(body) >= 2:
                regions.append(TableRegion(worksheet, row, columns, body, total))
                last_row = max([*body, total or 0])
                row = max(row + 1, last_row + 1)
            else:
                row += 1
    return regions


def values_match(actual: Any, expected: Any, tolerance: float = 1e-9) -> bool:
    if actual is None or expected is None:
        return actual is None and expected is None
    if isinstance(actual, bool) or isinstance(expected, bool):
        return actual == expected
    if isinstance(actual, (int, float)) and isinstance(expected, (int, float)):
        return math.isclose(float(actual), float(expected), rel_tol=tolerance, abs_tol=tolerance)
    return actual == expected


def expected_summaries(source_worksheet, options: dict) -> dict[Any, dict[str, float]]:
    header_row = int(options.get("source_header_row") or 1)
    group_column = resolve_header(source_worksheet, options["group_header"], header_row)
    source_measures = options.get("source_measures") or {}
    measure_columns = {
        name: resolve_header(source_worksheet, header, header_row)
        for name, header in source_measures.items()
    }
    result = {}
    for row in range(header_row + 1, source_worksheet.max_row + 1):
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


def _hinted_summary(final_artifact: Artifact, final_workbook):
    hint = getattr(final_artifact, "structure_hints", {}).get("summary")
    if not hint:
        return None
    worksheet = worksheet_by_name(final_workbook, str(hint["sheet"]))
    header_row = int(hint["header_row"])
    if header_row < 1 or header_row > worksheet.max_row:
        raise ValueError("LLM вернул некорректную строку заголовков сводки")
    return (
        worksheet,
        header_row,
        int(hint["group_column"]),
        {name: int(hint[f"{name}_column"]) for name in ("count", "requests", "successful")},
        hint,
    )


def find_summary(
    source_artifact: Artifact,
    final_artifact: Artifact,
    options: dict,
    validate_groups: bool = True,
) -> SummaryLayout:
    final_workbook = workbook_of(final_artifact)
    source_worksheet = source_sheet(source_artifact, options)
    source_header_row = int(options.get("source_header_row") or 1)
    source_group_column = resolve_header(source_worksheet, options["group_header"], source_header_row)
    group_header = normalized_header(source_worksheet.cell(source_header_row, source_group_column).value)
    final_source = find_source_table(
        source_worksheet,
        final_workbook,
        str(options.get("target_sheet") or ""),
        source_header_row,
    )
    candidates = []
    explicit = worksheet_by_name(final_workbook, str(options.get("summary_sheet") or ""))
    for worksheet in ([explicit] if explicit is not None else final_workbook.worksheets):
        for header_row in range(1, min(30, worksheet.max_row) + 1):
            try:
                group_column = resolve_header(worksheet, options["group_header"], header_row)
                measure_columns = {
                    name: resolve_header(worksheet, aliases, header_row)
                    for name, aliases in options["measure_headers"].items()
                }
            except ValueError:
                continue
            candidates.append((worksheet, header_row, group_column, measure_columns, None))
    if not candidates:
        hinted = _hinted_summary(final_artifact, final_workbook)
        if hinted is not None:
            candidates.append(hinted)
    if not candidates:
        detail = getattr(final_artifact, "structure_hints", {}).get("summary_error")
        suffix = f"; {detail}" if detail else ""
        raise SummaryNotFoundError(f"Ожидался один лист сводки, найдено: 0{suffix}")
    if len(candidates) != 1:
        raise ValueError(f"Ожидался один лист сводки, найдено: {len(candidates)}")
    worksheet, header_row, group_column, measure_columns, hint = candidates[0]
    if worksheet.title == final_source.worksheet.title:
        raise ValueError("Сводка и исходные строки должны находиться на разных листах")
    for column in [group_column, *measure_columns.values()]:
        if column < 1 or column > worksheet.max_column or worksheet.cell(header_row, column).value is None:
            raise ValueError("Координаты сводки не указывают на существующие заголовки")
    total_labels = {normalized_header(value) for value in options.get("total_labels", ["Итого"])}
    group_rows = {}
    total_row = None
    separated = False
    for row in range(header_row + 1, worksheet.max_row + 1):
        cell = worksheet.cell(row, group_column)
        value = cached_value(final_artifact, worksheet.title, cell.coordinate) if cell.data_type == "f" else cell.value
        if value is None or not str(value).strip():
            if group_rows:
                separated = True
            continue
        if normalized_header(value) in total_labels:
            total_row = row
            break
        if separated:
            break
        if value in group_rows:
            raise ValueError(f"В сводке повторяется группа {value!r}")
        group_rows[value] = row
    if validate_groups:
        expected_groups = set(expected_summaries(source_worksheet, options))
        actual_groups = set(group_rows)
        if actual_groups != expected_groups:
            missing = sorted(map(str, expected_groups - actual_groups))
            extra = sorted(map(str, actual_groups - expected_groups))
            raise ValueError(f"Группы сводки отличаются: отсутствуют={missing}, лишние={extra}")
    if hint and hint.get("total_row") not in (None, 0) and int(hint["total_row"]) != total_row:
        raise ValueError("LLM вернул некорректную итоговую строку")
    return SummaryLayout(
        worksheet=worksheet,
        source_table=final_source,
        header_row=header_row,
        group_header=group_header,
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


def _libreoffice_path() -> str:
    return (
        os.environ.get("LIBREOFFICE_PATH")
        or os.environ.get("LIBREOFFICE")
        or shutil.which("libreoffice")
        or LIBREOFFICE
    )


def recalculate_file(path: str | Path, work_dir: str | Path) -> Path:
    source = Path(path)
    output_dir = Path(work_dir) / "recalculated"
    profile_dir = Path(work_dir) / "lo-profile"
    output_dir.mkdir(parents=True, exist_ok=True)
    profile_dir.mkdir(parents=True, exist_ok=True)
    libreoffice = _libreoffice_path()
    if not Path(libreoffice).is_file():
        raise RuntimeError(f"LibreOffice не найден: {libreoffice}")
    result = subprocess.run(
        [
            libreoffice,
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
    target.parent.mkdir(parents=True, exist_ok=True)
    workbook = load_xlsx(path, data_only=False)
    try:
        workbook.save(target)
    finally:
        workbook.close()
    return target


def load_pair(path: str | Path):
    formulas = load_xlsx(path, data_only=False)
    try:
        values = load_xlsx(path, data_only=True)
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


def unique_record_rows(worksheet, key_header: Any, header_row: int = 1) -> dict[Any, int]:
    key_column = resolve_header(worksheet, key_header, header_row)
    result = {}
    for row in range(header_row + 1, worksheet.max_row + 1):
        key = worksheet.cell(row, key_column).value
        if key is None or not str(key).strip():
            continue
        if key in result:
            raise ValueError(f"Повторный идентификатор записи {key!r}")
        result[key] = row
    if not result:
        raise ValueError(f"На листе {worksheet.title!r} нет записей")
    return result


def matching_record_rows(worksheet, key_header: Any, header_row: int, expected_keys: Iterable[Any]) -> dict[Any, int]:
    expected = set(expected_keys)
    key_column = resolve_header(worksheet, key_header, header_row)
    result = {}
    for row in range(header_row + 1, worksheet.max_row + 1):
        key = worksheet.cell(row, key_column).value
        if key not in expected:
            continue
        if key in result:
            raise ValueError(f"Повторный идентификатор записи {key!r}")
        result[key] = row
    missing = expected - set(result)
    if missing:
        raise ValueError(f"Не найдены записи источника: {sorted(map(str, missing))[:10]}")
    if not result:
        raise ValueError(f"На листе {worksheet.title!r} нет записей источника")
    return result


def assert_headers_present(worksheet, headers: Iterable[str]) -> None:
    for header in headers:
        resolve_header(worksheet, header)
