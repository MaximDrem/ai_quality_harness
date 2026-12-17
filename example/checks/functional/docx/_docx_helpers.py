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


def section_specs(options):
    values = options.get("sections") or options.get("headings") or []
    result = []
    for value in values:
        if isinstance(value, str):
            result.append({"title": value, "aliases": [value]})
        else:
            aliases = [value.get("title", "")] + list(value.get("aliases", []))
            result.append({"title": value.get("title", ""), "aliases": aliases})
    return result


def match_sections(structure: DocxStructure, options):
    specs = section_specs(options)
    if not specs:
        return []
    headings = [block for block in paragraphs(structure) if block.data["heading"]]
    matched = []
    start = 0
    for spec in specs:
        aliases = {normalize_text(value).casefold() for value in spec["aliases"]}
        candidates = [
            block for block in headings
            if block.data["index"] >= start and normalize_text(block.data["text"]).casefold() in aliases
        ]
        if len(candidates) != 1:
            raise ValueError(f"Раздел {spec['title']!r}: найдено {len(candidates)}")
        block = candidates[0]
        matched.append((spec, block))
        start = block.data["index"] + 1
    first_index = matched[0][1].data["index"]
    used = {id(block) for _, block in matched}
    extra = [block.data["text"] for block in headings if block.data["index"] > first_index and id(block) not in used]
    if extra and not options.get("allow_extra_sections"):
        raise ValueError(f"Дополнительные смысловые разделы: {extra}")
    titles = [block for block in headings if block.data["index"] < first_index and id(block) not in used]
    maximum = int(options.get("max_title_headings", 1))
    if not options.get("allow_extra_sections") and len(titles) > maximum:
        raise ValueError(f"Заголовков перед первым разделом {len(titles)}, допустимо {maximum}")
    return matched


def matched_section_title(matched, requested):
    expected = normalize_text(requested).casefold()
    for spec, block in matched:
        if any(normalize_text(value).casefold() == expected for value in spec["aliases"]):
            return block.data["text"]
    return requested


def header_matches(actual, expected, options):
    actual_values = normalized_row(actual)
    expected_values = normalized_row(expected)
    allow_number = bool(options.get("allow_number_column"))
    if allow_number and actual_values and actual_values[0].casefold() == "№":
        actual_values = actual_values[1:]
    if len(actual_values) != len(expected_values):
        return False
    aliases = options.get("header_aliases", {})
    for index, expected_value in enumerate(expected_values):
        accepted = {expected_value.casefold()}
        accepted.update(normalize_text(value).casefold() for value in aliases.get(expected_value, []))
        if actual_values[index].casefold() not in accepted:
            return False
    return True


def table_rows_without_optional_number(table, options):
    rows = [normalized_row(row) for row in table.data["rows"]]
    if not options.get("allow_number_column") or not rows or not rows[0] or rows[0][0].casefold() != "№":
        return rows
    return [row[1:] for row in rows]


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
        matches = [
            table for table in candidates
            if table.data["rows"] and header_matches(table.data["rows"][0], expected_header, options)
        ]
        if len(matches) != 1:
            raise ValueError(f"Таблица с заголовком {normalized_row(expected_header)}: найдено {len(matches)}")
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


def _mask_text_node(node):
    node.text = ""
    node.attrib.pop("{http://www.w3.org/XML/1998/namespace}space", None)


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
                    _mask_text_node(text)
                continue
            parent = run.getparent()
            if parent is not None:
                parent.remove(run)
    elif mask_text:
        for text in copied.xpath(".//w:t|.//w:delText", namespaces=NS):
            _mask_text_node(text)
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
