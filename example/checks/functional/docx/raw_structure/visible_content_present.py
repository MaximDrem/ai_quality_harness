from __future__ import annotations

from example.checks._helpers import ok, unavailable
from example.checks.functional.docx._docx_helpers import normalize_text, structure_of


def run(check, artifacts, user_phrase=None, context=None):
    try:
        for artifact in artifacts:
            structure = structure_of(artifact)
            visible = any(
                normalize_text(block.data.get("text")) if block.kind == "paragraph"
                else any(normalize_text(cell) for row in block.data["rows"] for cell in row)
                for block in structure.blocks
            )
            if not visible:
                raise ValueError(f"{artifact.name}: нет видимого текста или данных")
        return ok(check, "Документ содержит видимые непустые данные", artifacts, user_phrase)
    except Exception as error:
        return unavailable(check, f"Содержимое не подтверждено: {error}", artifacts, user_phrase)
