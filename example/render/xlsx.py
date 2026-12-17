from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import tempfile
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from xml.sax.saxutils import escape

from openpyxl.utils import get_column_letter
from PIL import Image

from example.checks.processors._xlsx_io import load_xlsx
from .office import _clear_render_pngs, _is_blank_png, _pdf_to_pngs

SUBSTITUTE_TARGETS = {
    "liberationsans-regular.ttf": "arial.ttf",
    "liberationsans-bold.ttf": "arialbd.ttf",
    "liberationsans-italic.ttf": "ariali.ttf",
    "liberationsans-bolditalic.ttf": "arialbi.ttf",
    "liberationsansnarrow-regular.ttf": "arialn.ttf",
    "liberationsansnarrow-bold.ttf": "arialnb.ttf",
    "liberationsansnarrow-italic.ttf": "arialni.ttf",
    "liberationsansnarrow-bolditalic.ttf": "arialnbi.ttf",
    "liberationserif-regular.ttf": "times.ttf",
    "liberationserif-bold.ttf": "timesbd.ttf",
    "liberationserif-italic.ttf": "timesi.ttf",
    "liberationserif-bolditalic.ttf": "timesbi.ttf",
    "liberationmono-regular.ttf": "cour.ttf",
    "liberationmono-bold.ttf": "courbd.ttf",
    "liberationmono-italic.ttf": "couri.ttf",
    "liberationmono-bolditalic.ttf": "courbi.ttf",
    "carlito-regular.ttf": "calibri.ttf",
    "carlito-bold.ttf": "calibrib.ttf",
    "carlito-italic.ttf": "calibrii.ttf",
    "carlito-bolditalic.ttf": "calibriz.ttf",
}


def x2t_path() -> Path:
    candidates = [
        os.environ.get("R7_X2T"),
        "/opt/r7-office/desktopeditors/converter/x2t",
        str(Path.home() / ".local/opt/opt/r7-office/desktopeditors/converter/x2t"),
    ]
    for candidate in candidates:
        if candidate and Path(candidate).is_file() and os.access(candidate, os.X_OK):
            return Path(candidate)
    raise RuntimeError("R7 x2t не найден; задайте R7_X2T")


def find_all_fonts(install_path: Path | None = None) -> Path:
    candidates = [
        os.environ.get("R7_ALL_FONTS_JS"),
        str(Path.home() / ".local/share/r7-office/editors/data/fonts/AllFonts.js"),
        str(Path.home() / ".local/share/R7-Office/Editors/data/fonts/AllFonts.js"),
        str(Path.home() / ".config/r7-office/editors/data/fonts/AllFonts.js"),
        str(Path.home() / ".config/R7-Office/Editors/data/fonts/AllFonts.js"),
    ]
    if install_path:
        candidates.append(str(install_path / "editors/sdkjs/common/AllFonts.js"))
    explicit = os.environ.get("R7_ALL_FONTS_JS")
    if explicit:
        path = Path(explicit)
        if path.is_file() and path.stat().st_size > 1024:
            return path
        raise RuntimeError(f"R7_ALL_FONTS_JS не существует или пуст: {explicit}")
    for candidate in candidates[1:]:
        if candidate and Path(candidate).is_file() and Path(candidate).stat().st_size > 1024:
            return Path(candidate)
    raise RuntimeError(
        "R7 AllFonts.js не найден; откройте R7 UI один раз или задайте R7_ALL_FONTS_JS"
    )


def _font_paths(text: str) -> list[str]:
    result = []
    seen = set()
    for match in re.finditer(r'"((?:[^"\\]|\\.)*)"', text):
        value = match.group(1)
        if not re.search(r"\.(ttf|otf|ttc|otc)$", value, re.IGNORECASE) or value in seen:
            continue
        seen.add(value)
        result.append(value)
    return result


def _font_index(directories: list[str]) -> dict[str, str]:
    result = {}
    visited = 0
    for directory in dict.fromkeys(directories):
        if not Path(directory).is_dir():
            continue
        root_depth = len(Path(directory).parts)
        for root, _, files in os.walk(directory):
            if len(Path(root).parts) - root_depth > 3:
                continue
            for filename in files:
                visited += 1
                if visited > 40000:
                    return result
                if not re.search(r"\.(ttf|otf|ttc|otc)$", filename, re.IGNORECASE):
                    continue
                result.setdefault(filename.casefold(), str(Path(root) / filename))
    return result


def sanitized_all_fonts(path: Path) -> tuple[Path, list[str]]:
    text = path.read_text(encoding="utf-8")
    paths = _font_paths(text)
    directories = [str(Path(item).parent) for item in paths]
    directories.extend([
        "/usr/share/fonts",
        "/usr/local/share/fonts",
        str(Path.home() / ".fonts"),
        str(Path.home() / ".local/share/fonts"),
    ])
    index = _font_index(directories)
    rewrites = []
    for source in paths:
        target_name = SUBSTITUTE_TARGETS.get(Path(source).name.casefold())
        target = index.get(target_name) if target_name else None
        if target and target != source:
            rewrites.append((source, target))
    if not rewrites:
        return path, []
    for source, target in rewrites:
        text = text.replace(f'"{source}"', f'"{target}"')
    cache = Path(tempfile.gettempdir()) / "r7-fontlist"
    cache.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
    target = cache / f"AllFonts-{digest}.js"
    if not target.exists():
        temporary = target.with_suffix(f".{os.getpid()}.tmp")
        temporary.write_text(text, encoding="utf-8")
        temporary.replace(target)
    warnings = [
        f"Font substitution: {Path(source).name} -> {Path(target).name}"
        for source, target in rewrites
    ]
    return target, warnings


def _params_xml(source: Path, target: Path, fonts: Path) -> str:
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        "<Settings>\n"
        f"<m_sFileFrom>{escape(str(source))}</m_sFileFrom>\n"
        f"<m_sFileTo>{escape(str(target))}</m_sFileTo>\n"
        f"<m_sAllFontsPath>{escape(str(fonts))}</m_sAllFontsPath>\n"
        "</Settings>\n"
    )


def convert_r7(source, target, warnings: list[str] | None = None) -> Path:
    source_path = Path(source).resolve()
    target_path = Path(target).resolve()
    target_path.parent.mkdir(parents=True, exist_ok=True)
    converter = x2t_path()
    fonts, font_warnings = sanitized_all_fonts(find_all_fonts(converter.parent.parent))
    if warnings is not None:
        for warning in font_warnings:
            if warning not in warnings:
                warnings.append(warning)
    with tempfile.TemporaryDirectory(prefix="r7_x2t_") as directory:
        params = Path(directory) / "params.xml"
        params.write_text(_params_xml(source_path, target_path, fonts), encoding="utf-8")
        result = subprocess.run(
            [str(converter), str(params)],
            cwd=converter.parent,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=300,
            check=False,
        )
    if result.returncode != 0 or not target_path.is_file() or not target_path.stat().st_size:
        details = (result.stderr or result.stdout).strip()
        raise RuntimeError(f"R7 x2t не создал {target_path.suffix}: {details}")
    return target_path


def convert_xlsx(source, target, warnings: list[str] | None = None) -> Path:
    return convert_r7(source, target, warnings)


def _set_attribute(xml: str, tag: str, name: str, value: str) -> str:
    pattern = re.compile(rf"<((?:\w+:)?{tag})\b[^>]*>")
    match = pattern.search(xml)
    if not match:
        return xml
    element = match.group(0)
    if re.search(rf'\b{name}="[^"]*"', element):
        updated = re.sub(rf'\b{name}="[^"]*"', f'{name}="{value}"', element)
    elif element.endswith("/>"):
        updated = element[:-2] + f' {name}="{value}"/>'
    else:
        updated = element[:-1] + f' {name}="{value}">'
    return xml[:match.start()] + updated + xml[match.end():]


def _insert_child_xml(text: str, container: str, child: str) -> str | None:
    self_closing = re.search(rf"<((?:\w+:)?){container}\b[^>]*/>", text)
    if self_closing:
        element = self_closing.group(0)
        prefix = self_closing.group(1)
        updated = element[:-2] + f">{child}</{prefix}{container}>"
        return text[:self_closing.start()] + updated + text[self_closing.end():]
    closing = re.search(rf"</((?:\w+:)?){container}\s*>", text)
    if closing:
        return text[:closing.start()] + child + text[closing.start():]
    return None


def _active_workbook_xml(data: bytes, index: int) -> bytes:
    text = data.decode("utf-8")
    text = _set_attribute(text, "workbookView", "activeTab", str(index))
    if 'activeTab=' not in text:
        sheet_match = re.search(r"<((?:\w+:)?)sheets\b", text)
        if not sheet_match:
            raise ValueError("XLSX: не найден sheets")
        prefix = sheet_match.group(1)
        child = f'<{prefix}workbookView activeTab="{index}"/>'
        updated = _insert_child_xml(text, "bookViews", child)
        if updated is not None:
            return updated.encode("utf-8")
        book_views = f'<{prefix}bookViews>{child}</{prefix}bookViews>'
        text = text[:sheet_match.start()] + book_views + text[sheet_match.start():]
    return text.encode("utf-8")


def _active_worksheet_xml(data: bytes, selected: bool) -> bytes:
    text = data.decode("utf-8")
    if not selected:
        return re.sub(r'\btabSelected="[^"]*"', 'tabSelected="0"', text).encode("utf-8")
    text = _set_attribute(text, "sheetView", "tabSelected", "1")
    if 'tabSelected=' in text:
        return text.encode("utf-8")
    data_match = re.search(r"<((?:\w+:)?)sheetData\b", text)
    if not data_match:
        raise ValueError("XLSX: не найден sheetData")
    prefix = data_match.group(1)
    child = f'<{prefix}sheetView tabSelected="1"/>'
    updated = _insert_child_xml(text, "sheetViews", child)
    if updated is not None:
        return updated.encode("utf-8")
    views = f'<{prefix}sheetViews>{child}</{prefix}sheetViews>'
    return (text[:data_match.start()] + views + text[data_match.start():]).encode("utf-8")


def _worksheet_paths(source: Path, workbook) -> dict[str, int]:
    with zipfile.ZipFile(source) as archive:
        workbook_root = ET.fromstring(archive.read("xl/workbook.xml"))
        relationships_root = ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
    relationships = {
        relationship.attrib["Id"]: relationship.attrib["Target"]
        for relationship in relationships_root
        if relationship.attrib.get("Id") and relationship.attrib.get("Target")
    }
    result = {}
    for index, sheet in enumerate(element for element in workbook_root.iter() if element.tag.rsplit("}", 1)[-1] == "sheet"):
        relationship_id = next(
            (value for key, value in sheet.attrib.items() if key.rsplit("}", 1)[-1] == "id"),
            None,
        )
        target = relationships.get(relationship_id)
        if not target:
            continue
        path = target.lstrip("/") if target.startswith("/") else str(Path("xl") / target)
        result[str(Path(path))] = index
    return result


def _write_active_copy(
    source: Path,
    target: Path,
    workbook,
    selected_index: int,
    suppress_charts: bool = False,
) -> None:
    with zipfile.ZipFile(source) as archive:
        entries = [(info, archive.read(info.filename)) for info in archive.infolist()]
    worksheet_paths = _worksheet_paths(source, workbook)
    with zipfile.ZipFile(target, "w") as output:
        for info, data in entries:
            if info.filename == "xl/workbook.xml":
                data = _active_workbook_xml(data, selected_index)
            elif info.filename in worksheet_paths:
                is_selected = worksheet_paths[info.filename] == selected_index
                data = _active_worksheet_xml(data, is_selected)
                if suppress_charts and is_selected:
                    text = data.decode("utf-8")
                    text = re.sub(r"<(?:\w+:)?drawing\b[^>]*/>", "", text)
                    text = re.sub(r"<(?:\w+:)?drawing\b[^>]*>.*?</(?:\w+:)?drawing>", "", text, flags=re.DOTALL)
                    data = text.encode("utf-8")
            output.writestr(info, data)


def _cached_text(value) -> tuple[str, str | None]:
    if value is None:
        raise ValueError("Формула не вернула значение после пересчёта")
    if isinstance(value, bool):
        return ("1" if value else "0"), "b"
    if isinstance(value, (int, float)):
        return format(value, ".15g"), None
    if isinstance(value, str):
        return escape(value), ("e" if value.startswith("#") else "str")
    raise ValueError(f"Неподдерживаемое значение формулы: {type(value).__name__}")


def _inject_cell_value(xml: str, coordinate: str, value) -> str:
    pattern = re.compile(
        rf'<((?:\w+:)?)c\b(?=[^>]*\br="{re.escape(coordinate)}")[^>]*>.*?</\1c>',
        re.DOTALL,
    )
    match = pattern.search(xml)
    if not match:
        raise ValueError(f"Не найдена XML-ячейка {coordinate}")
    element = match.group(0)
    text, cell_type = _cached_text(value)
    start_end = element.index(">") + 1
    start = element[:start_end]
    if cell_type:
        if re.search(r'\bt="[^"]*"', start):
            start = re.sub(r'\bt="[^"]*"', f't="{cell_type}"', start)
        else:
            start = start[:-1] + f' t="{cell_type}">'
    body = element[start_end:-len(f"</{match.group(1)}c>")]
    body = re.sub(r"<(?:\w+:)?v\b[^>]*>.*?</(?:\w+:)?v>", "", body, flags=re.DOTALL)
    prefix = match.group(1)
    body += f"<{prefix}v>{text}</{prefix}v>"
    updated = start + body + f"</{prefix}c>"
    return xml[:match.start()] + updated + xml[match.end():]


def prepare_render_source(source: Path, directory: Path) -> tuple[Path, int]:
    from example.checks.functional.xlsx._xlsx_helpers import copy_for_mutation, recalculate_file

    formulas = load_xlsx(source, data_only=False)
    cached = load_xlsx(source, data_only=True)
    try:
        missing = [
            (worksheet.title, cell.coordinate)
            for worksheet in formulas.worksheets
            for row in worksheet.iter_rows()
            for cell in row
            if cell.data_type == "f" and cached[worksheet.title][cell.coordinate].value is None
        ]
    finally:
        cached.close()
        formulas.close()
    if not missing:
        return source, 0
    canonical = copy_for_mutation(source, directory / "canonical")
    recalculated = recalculate_file(canonical, directory / "recalculated")
    values = load_xlsx(recalculated, data_only=True)
    original = load_xlsx(source, data_only=False)
    target = directory / "render-with-cache.xlsx"
    try:
        with zipfile.ZipFile(source) as archive:
            entries = [(info, archive.read(info.filename)) for info in archive.infolist()]
        paths = {
            path: original.worksheets[index].title
            for path, index in _worksheet_paths(source, original).items()
        }
        with zipfile.ZipFile(target, "w") as output:
            for info, data in entries:
                sheet_name = paths.get(info.filename)
                if sheet_name:
                    text = data.decode("utf-8")
                    for title, coordinate in missing:
                        if title == sheet_name:
                            text = _inject_cell_value(text, coordinate, values[title][coordinate].value)
                    data = text.encode("utf-8")
                output.writestr(info, data)
    finally:
        original.close()
        values.close()
    return target, len(missing)


def _ordered_tokens_present(tokens, expected) -> bool:
    for start, token in enumerate(tokens):
        if token != expected[0]:
            continue
        window = tokens[start:start + len(expected) + 40]
        cursor = 1
        try:
            for item in expected[1:]:
                cursor = window.index(item, cursor) + 1
        except ValueError:
            continue
        return True
    return False


def _truncated_text_cells(worksheet, pdf_text: str) -> list[str]:
    pages = [
        [token.casefold() for token in re.findall(r"[\w-]+", page, re.UNICODE)]
        for page in pdf_text.split("\f")
    ]
    truncated = []
    for row in worksheet.iter_rows():
        for cell in row:
            if cell.data_type == "f" or not isinstance(cell.value, str):
                continue
            if worksheet.row_dimensions[cell.row].hidden:
                continue
            if worksheet.column_dimensions[get_column_letter(cell.column)].hidden:
                continue
            tokens = [token.casefold() for token in re.findall(r"[\w-]+", cell.value, re.UNICODE)]
            if len(tokens) < 4:
                continue
            prefix = tokens[:4]
            suffix = tokens[-4:]
            complete = False
            partial_pages = []
            for page_index, page_tokens in enumerate(pages, start=1):
                has_prefix = _ordered_tokens_present(page_tokens, prefix)
                has_suffix = _ordered_tokens_present(page_tokens, suffix)
                if has_prefix and has_suffix:
                    complete = True
                if has_prefix != has_suffix:
                    partial_pages.append(page_index)
            if partial_pages or not complete:
                detail = f"страницы {partial_pages}" if partial_pages else "текст не найден"
                truncated.append(f"{cell.coordinate} ({detail}: {' '.join(suffix)})")
    return truncated


def _validate_pdf_text(workbook_path: Path, pdf: Path, sheet_name: str) -> None:
    workbook = load_xlsx(workbook_path, data_only=False)
    try:
        worksheet = workbook[sheet_name]
        tokens = set()
        for row in worksheet.iter_rows():
            for cell in row:
                if cell.data_type == "f" or not isinstance(cell.value, str):
                    continue
                if worksheet.row_dimensions[cell.row].hidden:
                    continue
                if worksheet.column_dimensions[get_column_letter(cell.column)].hidden:
                    continue
                for token in re.findall(r"[\w-]+", cell.value, re.UNICODE):
                    if len(token) >= 3 and any(character.isalpha() for character in token):
                        tokens.add(token)
    finally:
        workbook.close()
    if not tokens:
        return
    result = subprocess.run(
        ["pdftotext", str(pdf), "-"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=120,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(f"pdftotext не прочитал PDF листа {sheet_name}")
    text = result.stdout
    covered = {token for token in tokens if token in text}
    coverage = len(covered) / len(tokens)
    if coverage < 0.8:
        raise RuntimeError(
            f"R7 PDF листа {sheet_name!r} содержит только {len(covered)}/{len(tokens)} текстовых образцов"
        )
    truncated = _truncated_text_cells(worksheet, text)
    if truncated:
        raise RuntimeError(
            f"R7 PDF листа {sheet_name!r} содержит обрезанный текст: {truncated[:10]}"
        )


def _empty_render_page(path: Path) -> bool:
    if _is_blank_png(path):
        return True
    image = Image.open(path).convert("L")
    histogram = image.histogram()
    ink_ratio = sum(histogram[:250]) / (image.width * image.height)
    return ink_ratio < 0.001


def render_xlsx(file_path, output_dir, dpi=150):
    source = Path(file_path).resolve()
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    _clear_render_pngs(output)
    warnings = []
    errors = []
    with tempfile.TemporaryDirectory(prefix="r7_xlsx_render_") as directory:
        temporary = Path(directory)
        workbook = load_xlsx(source, data_only=False)
        selected = [
            (index, worksheet.title)
            for index, worksheet in enumerate(workbook.worksheets)
            if worksheet.sheet_state == "visible"
            and any(cell.value is not None for row in worksheet.iter_rows() for cell in row)
        ]
        if not selected:
            workbook.close()
            return {"correct": False, "photos_path": [], "warnings": ["Нет видимых листов"], "errors": ["Нет видимых данных"], "renderer": "r7"}
        prepared_source, cached_count = prepare_render_source(source, temporary)
        pdfs = []
        try:
            for index, sheet_name in selected:
                chart_count = len(workbook[sheet_name]._charts)
                chart_missing = False
                if chart_count:
                    original_scratch = temporary / f"original-sheet-{index}.xlsx"
                    original_pdf = temporary / f"original-sheet-{index}.pdf"
                    _write_active_copy(source, original_scratch, workbook, index)
                    convert_xlsx(original_scratch, original_pdf, warnings)
                    original_photos = _pdf_to_pngs(
                        original_pdf,
                        temporary / f"original-sheet-{index}-pngs",
                        dpi,
                    )
                    blank = [
                        page_index + 1
                        for page_index, path in enumerate(original_photos)
                        if _empty_render_page(path)
                    ]
                    if blank:
                        chart_missing = True
                        errors.append(
                            f"R7 оригинал, лист {sheet_name!r}: пустые страницы {blank}; графиков: {chart_count}"
                        )
                scratch = temporary / f"sheet-{index}.xlsx"
                pdf = temporary / f"sheet-{index}.pdf"
                _write_active_copy(
                    prepared_source,
                    scratch,
                    workbook,
                    index,
                    suppress_charts=chart_missing,
                )
                convert_xlsx(scratch, pdf, warnings)
                _validate_pdf_text(scratch, pdf, sheet_name)
                sheet_photos = _pdf_to_pngs(pdf, temporary / f"sheet-{index}-pngs", dpi)
                blank = [
                    page_index + 1
                    for page_index, path in enumerate(sheet_photos)
                    if _empty_render_page(path)
                ]
                if blank and not chart_count:
                    errors.append(f"R7 лист {sheet_name!r}: пустые страницы {blank}")
                elif blank and not chart_missing:
                    errors.append(
                        f"R7 обработанная копия, лист {sheet_name!r}: пустые страницы {blank}; графиков: {chart_count}"
                    )
                pdfs.append(pdf)
        finally:
            workbook.close()
        merged = output / "preview.pdf"
        if len(pdfs) == 1:
            shutil.copy2(pdfs[0], merged)
        else:
            merger = shutil.which("pdfunite")
            if not merger:
                raise RuntimeError("pdfunite не найден")
            result = subprocess.run(
                [merger, *map(str, pdfs), str(merged)],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=120,
                check=False,
            )
            if result.returncode != 0 or not merged.is_file():
                raise RuntimeError(f"pdfunite не объединил листы: {(result.stderr or result.stdout).strip()}")
        photos = _pdf_to_pngs(merged, output, dpi)
    return {
        "correct": bool(photos),
        "photos_path": [str(path) for path in photos],
        "warnings": warnings,
        "errors": errors,
        "renderer": "r7",
        "pdf_path": str(merged),
        "sheets": [name for _, name in selected],
        "cached_values_written": cached_count,
    }
