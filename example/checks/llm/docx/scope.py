from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from example.checks.functional.docx._docx_helpers import section_text, structure_of


def _get(value: Any, key: str, default: Any = None) -> Any:
    if isinstance(value, Mapping):
        return value.get(key, default)
    return getattr(value, key, default)


def _text(data: Any) -> str:
    value = _get(data, "text", "")
    return "" if value is None else str(value)


def _is_heading(data: Any) -> bool:
    if bool(_get(data, "heading", False)):
        return True
    if _get(data, "outline_level", "") not in ("", None):
        return True
    style_id = str(_get(data, "style_id", "") or "").casefold()
    style_name = str(_get(data, "style_name", "") or "").casefold()
    return any(
        value.startswith(prefix)
        for value in (style_id, style_name)
        for prefix in ("heading", "заголовок")
    )


def _section_paragraph(structure: Any, heading: str, paragraph_index: int) -> str:
    blocks = _get(structure, "blocks")
    if blocks is None:
        raise ValueError("В raw_structure DOCX отсутствует blocks")
    found = False
    current_index = 0
    for block in blocks:
        if _get(block, "kind") != "paragraph":
            continue
        data = _get(block, "data", {}) or {}
        text = _text(data)
        if _is_heading(data):
            if found:
                break
            if text == heading:
                found = True
            continue
        if not found:
            continue
        if current_index == paragraph_index:
            return text
        current_index += 1
    if not found:
        raise ValueError(f"Раздел DOCX не найден: {heading!r}")
    raise ValueError(
        f"В разделе DOCX {heading!r} отсутствует абзац с индексом {paragraph_index}"
    )


def _artifact_by_role(selected: list[Any], role: str) -> Any:
    artifact = next((item for item in selected if _get(item, "role") == role), None)
    if artifact is None:
        raise ValueError(f"Для paragraph_pair не выбран артефакт с ролью {role!r}")
    return artifact


def _paragraph_pair(selected: list[Any], options: dict) -> tuple[str, str]:
    heading = options.get("heading")
    paragraph_index = options.get("paragraph_index")
    if not isinstance(heading, str) or not heading:
        raise ValueError("Для paragraph_pair нужен непустой heading")
    if isinstance(paragraph_index, bool) or not isinstance(paragraph_index, int):
        raise ValueError("Для paragraph_pair нужен целочисленный paragraph_index")
    if paragraph_index < 0:
        raise ValueError("paragraph_index не может быть отрицательным")
    source = _artifact_by_role(selected, "source")
    final = _artifact_by_role(selected, "final")
    source_structure = _get(source, "raw_structure")
    final_structure = _get(final, "raw_structure")
    if source_structure is None or final_structure is None:
        raise ValueError("Для paragraph_pair нужны raw_structure у source и final")
    source_text = _section_paragraph(source_structure, heading, paragraph_index)
    final_text = _section_paragraph(final_structure, heading, paragraph_index)
    text = f"SOURCE:\n{source_text}\n\nFINAL:\n{final_text}"
    source_label = f"scope=paragraph_pair; heading={heading}; paragraph_index={paragraph_index}"
    return text, source_label


def _whole_documents(selected: list[Any]) -> tuple[str, str]:
    if not selected:
        raise ValueError("Для whole_documents не выбраны артефакты")
    chunks = []
    for artifact in selected:
        name = str(_get(artifact, "name", "") or "")
        text = _get(artifact, "text", "")
        chunks.append(f"--- {name} ---\n{'' if text is None else text}")
    return "\n\n".join(chunks), f"scope=whole_documents; artifacts={len(selected)}"


def _aliases(value) -> list[str]:
    return [value] if isinstance(value, str) else list(value)


def _section_from_artifact(artifact, aliases, required=True):
    for heading in aliases:
        try:
            return heading, section_text(structure_of(artifact), heading)
        except ValueError:
            continue
    if required:
        raise ValueError(f"{artifact.name}: ни один раздел не найден: {aliases}")
    return None


def _section_pairs(artifacts, options):
    if len(artifacts) < 2:
        raise ValueError("section_pairs требует source и финальный document")
    final = artifacts[-1]
    blocks = []
    for pair in options.get("section_pairs", []):
        source_aliases = _aliases(pair["source"])
        final_aliases = _aliases(pair["document"])
        source_matches = []
        for artifact in artifacts[:-1]:
            match = _section_from_artifact(artifact, source_aliases, required=False)
            if match:
                source_matches.append((artifact.name, *match))
        if not source_matches:
            raise ValueError(f"Разделы source не найдены: {source_aliases}")
        final_heading, final_text = _section_from_artifact(final, final_aliases)
        for source_name, source_heading, source_text in source_matches:
            blocks.append(f"=== source {source_name}: {source_heading} ===\n{source_text}")
        blocks.append(f"=== document: {final_heading} ===\n{final_text}")
    if not blocks:
        raise ValueError("section_pairs не содержит проверяемых разделов")
    return (
        "\n\n".join(blocks),
        "Только парные разделы исходных и финальных DOCX; состав исходных данных указан в заголовках.",
    )


def build_scoped_input(selected: list[Any], options: dict) -> tuple[str, str]:
    scope = options.get("scope")
    if scope == "section_pairs":
        return _section_pairs(selected, options)
    if scope == "paragraph_pair":
        return _paragraph_pair(selected, options)
    if scope == "whole_documents":
        return _whole_documents(selected)
    raise ValueError(f"Неподдерживаемый scope DOCX judge: {scope!r}")
