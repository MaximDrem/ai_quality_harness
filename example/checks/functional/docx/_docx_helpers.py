from __future__ import annotations

import copy
import hashlib
import re
from pathlib import Path

from lxml import etree

from example.checks.processors._docx_structure import DocxStructure, NS, qn


def structure_of(artifact) -> DocxStructure:
    value = artifact.raw_structure
    if not isinstance(value, DocxStructure):
        raise ValueError(f"{artifact.name}: DOCX raw_structure недоступна")
    return value


def source_and_final(artifacts):
    sources = [item for item in artifacts if item.role == "source"]
    finals = [item for item in artifacts if item.role == "final"]
    if len(sources) != 1 or not finals:
        raise ValueError("Нужны один исходный и один финальный DOCX")
    return sources[0], finals[-1]


def named_artifact(artifacts, name: str):
    for artifact in artifacts:
        if artifact.name == name:
            return artifact
    raise ValueError(f"Артефакт {name!r} не найден")


def normalize_text(value) -> str:
    text = str(value or "").replace("\u00a0", " ").replace("\u202f", " ")
    return re.sub(r"\s+", " ", text).strip()


def normalized_row(row) -> list[str]:
    return [normalize_text(cell) for cell in row]


def paragraphs(structure: DocxStructure):
    return [block for block in structure.blocks if block.kind == "paragraph"]


def tables(structure: DocxStructure):
    return [block for block in structure.blocks if block.kind == "table"]


def heading_block(structure: DocxStructure, heading: str):
    expected = normalize_text(heading)
    matches = [
        block for block in paragraphs(structure)
        if block.data["heading"] and normalize_text(block.data["text"]) == expected
    ]
    if len(matches) != 1:
        raise ValueError(f"Заголовок {heading!r}: найдено совпадений {len(matches)}")
    return matches[0]


def section_blocks(structure: DocxStructure, heading: str, include_heading: bool = False):
    start = heading_block(structure, heading).data["index"]
    result = []
    sequence = structure.blocks[start:] if include_heading else structure.blocks[start + 1:]
    for position, block in enumerate(sequence):
        if block.kind == "paragraph" and block.data["heading"] and (include_heading is False or position > 0):
            break
        result.append(block)
    return result


def section_paragraphs(structure: DocxStructure, heading: str):
    return [block for block in section_blocks(structure, heading) if block.kind == "paragraph" and normalize_text(block.data["text"])]


def section_text(structure: DocxStructure, heading: str) -> str:
    chunks = []
    for block in section_blocks(structure, heading):
        if block.kind == "paragraph":
            chunks.append(block.data["text"])
        else:
            chunks.extend(" | ".join(row) for row in block.data["rows"])
    return "\n".join(chunks)


def find_table(structure: DocxStructure, options):
    candidates = tables(structure)
    if "table_index" in options:
        index = int(options["table_index"])
        if index >= len(candidates):
            raise ValueError(f"Таблица с индексом {index} не найдена")
        return candidates[index]
    expected_header = options.get("header")
    if expected_header:
        expected = normalized_row(expected_header)
        matches = [table for table in candidates if table.data["rows"] and normalized_row(table.data["rows"][0]) == expected]
        if len(matches) != 1:
            raise ValueError(f"Таблица с заголовком {expected}: найдено {len(matches)}")
        return matches[0]
    if len(candidates) != 1:
        raise ValueError(f"Нужно указать таблицу: найдено {len(candidates)}")
    return candidates[0]


def _strip_volatile(element):
    for node in element.iter():
        for key in list(node.attrib):
            name = key.rsplit("}", 1)[-1]
            if name.startswith("rsid") or name in {"paraId", "textId"}:
                del node.attrib[key]
        if node.tag == qn("t") and node.text:
            node.text = node.text.replace("\u00a0", " ").replace("\u202f", " ")
    return element


def canonical_xml(element, mask_text: bool = False, strip_text_runs: bool = False) -> str:
    copied = copy.deepcopy(element)
    _strip_volatile(copied)
    if strip_text_runs:
        keep = {
            qn("commentReference"), qn("drawing"), qn("object"), qn("pict"),
            qn("footnoteReference"), qn("endnoteReference"),
        }
        for run in list(copied.xpath(".//w:r", namespaces=NS)):
            if any(node.tag in keep for node in run.iter()):
                for text in run.xpath(".//w:t", namespaces=NS):
                    text.text = ""
                continue
            parent = run.getparent()
            if parent is not None:
                parent.remove(run)
    elif mask_text:
        for text in copied.xpath(".//w:t|.//w:delText", namespaces=NS):
            text.text = ""
    return etree.tostring(copied, method="c14n", with_comments=False).decode("utf-8")


def canonical_part(structure: DocxStructure, name: str, mask_text: bool = False) -> str:
    root = structure.parts.get(name)
    return "" if root is None else canonical_xml(root, mask_text=mask_text)


def paragraph_signature(block, allow_text: bool = False) -> str:
    return canonical_xml(block.element, strip_text_runs=allow_text)


def table_signature(block, allow_text: bool = False) -> str:
    return canonical_xml(block.element, mask_text=allow_text)


def table_format_signature(block) -> str:
    copied = copy.deepcopy(block.element)
    rows = copied.xpath("./w:tr", namespaces=NS)
    for row in rows[1:]:
        copied.remove(row)
    return canonical_xml(copied, mask_text=True)


def file_sha256(path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def revision_signature(structure: DocxStructure):
    return [
        (item["kind"], item["id"], item["author"], normalize_text(item["text"]))
        for item in structure.revisions["items"]
    ]
