from __future__ import annotations

from pathlib import Path

from .office import _clear_render_pngs, _is_blank_png, _pdf_to_pngs
from .xlsx import convert_r7


def render_docx(file_path, output_dir, dpi=150):
    source = Path(file_path).resolve()
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    _clear_render_pngs(output)
    pdf = output / "preview.pdf"
    if pdf.exists():
        pdf.unlink()
    warnings = []
    errors = []
    photos = []
    pdf_ready = False
    try:
        if not source.is_file():
            raise FileNotFoundError(f"DOCX не найден: {source}")
        convert_r7(source, pdf, warnings)
        if not pdf.is_file() or not pdf.stat().st_size:
            raise RuntimeError("R7 создал пустой PDF")
        pdf_ready = True
    except Exception as exc:
        errors.append(f"R7 DOCX→PDF: {exc}")
    if pdf_ready:
        try:
            photos = list(_pdf_to_pngs(pdf, output, dpi))
            if not photos:
                errors.append("pdftoppm не создал PNG-страницы для DOCX")
        except Exception as exc:
            errors.append(f"DOCX PDF→PNG: {exc}")
    blank_pages = [
        index for index, path in enumerate(photos, start=1) if _is_blank_png(path)
    ]
    if blank_pages:
        errors.append(f"R7 DOCX: пустые страницы {blank_pages}")
    return {
        "correct": bool(photos) and not errors,
        "photos_path": [str(path) for path in photos],
        "warnings": warnings,
        "errors": errors,
        "renderer": "r7",
        "pdf_path": str(pdf) if pdf_ready else None,
    }
