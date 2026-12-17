from __future__ import annotations

from example.checks._helpers import ok, unavailable
from example.checks.functional.docx._docx_helpers import structure_of


def run(check, artifacts, user_phrase=None, context=None):
    try:
        for artifact in artifacts:
            structure = structure_of(artifact)
            if "word/document.xml" not in structure.parts or not structure.blocks:
                raise ValueError(f"{artifact.name}: документ не содержит основную часть")
        return ok(check, "DOCX читается как корректный OOXML-пакет", artifacts, user_phrase)
    except Exception as error:
        return unavailable(check, f"DOCX не открывается: {error}", artifacts, user_phrase)
