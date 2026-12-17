"""Процессор DOCX: OOXML-структура, текст и R7-рендер."""

from __future__ import annotations

from pathlib import Path

from ._docx_structure import DocxStructure, read_docx, serialize_docx
from ._office import OfficeProcessor


class Processor(OfficeProcessor):
    extensions = {".docx"}

    def _structure(self, artifact) -> DocxStructure:
        cached = artifact.structure_hints.get("docx_structure")
        if cached is None or cached.path != str(Path(artifact.path)):
            cached = read_docx(artifact.path)
            artifact.structure_hints["docx_structure"] = cached
        return cached

    def build_text(self, artifact) -> str:
        return self._structure(artifact).text

    def build_raw_structure(self, artifact) -> DocxStructure:
        return self._structure(artifact)

    def serialize_raw_structure(self, raw_structure) -> str:
        return "" if raw_structure is None else serialize_docx(raw_structure)

    def build_rendered_photos(self, artifact) -> list[str]:
        from example.render.docx import render_docx

        output_dir = Path(artifact.render_dir) if artifact.render_dir else Path(artifact.path).parent / "render_artifact"
        result = render_docx(artifact.path, output_dir)
        artifact.render_backend = "r7"
        artifact.render_warnings = list(result.get("warnings", []))
        artifact.render_errors = list(result.get("errors", []))
        if result.get("pdf_path"):
            artifact.structure_hints["rendered_pdf"] = result["pdf_path"]
        return list(result.get("photos_path", [])) if result.get("correct") else []
