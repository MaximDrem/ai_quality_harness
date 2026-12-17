from __future__ import annotations

import hashlib
import json
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from lxml import etree

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NS = {"w": W}


def qn(name: str) -> str:
    return f"{{{W}}}{name}"


def local_name(value: str) -> str:
    return value.rsplit("}", 1)[-1]


def attributes(element) -> dict[str, str]:
    if element is None:
        return {}
    return {local_name(key): value for key, value in element.attrib.items()}


def first(element, path: str):
    return element.find(path, NS) if element is not None else None


def enabled(element) -> bool:
    if element is None:
        return False
    return element.get(qn("val"), "true").casefold() not in {"0", "false", "off", "none"}


def _deleted(node) -> bool:
    current = node
    while current is not None:
        if current.tag in {qn("del"), qn("moveFrom")}:
            return True
        current = current.getparent()
    return False


def visible_text(element) -> str:
    chunks = []
    for node in element.iter():
        if _deleted(node):
            continue
        if node.tag == qn("t"):
            chunks.append(node.text or "")
        elif node.tag == qn("tab"):
            chunks.append("\t")
        elif node.tag in {qn("br"), qn("cr")}:
            chunks.append("\n")
        elif node.tag == qn("noBreakHyphen"):
            chunks.append("-")
    return "".join(chunks)


@dataclass
class DocxBlock:
    kind: str
    data: dict[str, Any]
    element: Any = field(repr=False)


@dataclass
class DocxStructure:
    path: str
    parts: dict[str, Any]
    package_files: list[str]
    blocks: list[DocxBlock]
    styles: dict[str, dict[str, Any]]
    comments: list[dict[str, Any]]
    comment_anchors: list[dict[str, Any]]
    sections: list[dict[str, Any]]
    media: dict[str, str]
    settings: dict[str, Any]
    revisions: dict[str, Any]
    headers_footers: dict[str, str]
    text: str


def _run_data(run) -> dict[str, Any]:
    properties = first(run, "w:rPr")
    fonts = first(properties, "w:rFonts")
    color = first(properties, "w:color")
    size = first(properties, "w:sz")
    underline = first(properties, "w:u")
    return {
        "text": visible_text(run),
        "bold": enabled(first(properties, "w:b")),
        "italic": enabled(first(properties, "w:i")),
        "size_half_points": size.get(qn("val")) if size is not None else "",
        "fonts": attributes(fonts),
        "color": color.get(qn("val"), "") if color is not None else "",
        "underline": underline.get(qn("val"), "") if underline is not None else "",
    }


def _paragraph_data(paragraph, styles: dict[str, dict[str, Any]], index: int) -> dict[str, Any]:
    properties = first(paragraph, "w:pPr")
    style_node = first(properties, "w:pStyle")
    style_id = style_node.get(qn("val"), "") if style_node is not None else ""
    style = styles.get(style_id, {})
    number = first(properties, "w:numPr")
    number_id_node = first(number, "w:numId")
    level_node = first(number, "w:ilvl")
    number_id = number_id_node.get(qn("val"), "") if number_id_node is not None else style.get("num_id", "")
    level = level_node.get(qn("val"), "") if level_node is not None else style.get("ilvl", "")
    outline = first(properties, "w:outlineLvl")
    outline_level = outline.get(qn("val"), "") if outline is not None else style.get("outline_level", "")
    style_name = style.get("name", "")
    heading = bool(
        re.fullmatch(r"Heading[1-9]", style_id)
        or style_name.casefold().startswith("heading")
        or outline_level != ""
    )
    list_item = bool(
        (number_id and number_id != "0")
        or style_id.casefold().startswith("list")
        or style_name.casefold().startswith("list")
    )
    return {
        "index": index,
        "kind": "paragraph",
        "text": visible_text(paragraph),
        "style_id": style_id,
        "style_name": style_name,
        "based_on": style.get("based_on", ""),
        "num_id": number_id,
        "ilvl": level,
        "outline_level": outline_level,
        "heading": heading,
        "list_item": list_item,
        "runs": [_run_data(run) for run in paragraph.xpath(".//w:r", namespaces=NS) if not _deleted(run)],
    }


def _table_data(table, index: int) -> dict[str, Any]:
    properties = first(table, "w:tblPr")
    style = first(properties, "w:tblStyle")
    width = first(properties, "w:tblW")
    layout = first(properties, "w:tblLayout")
    justification = first(properties, "w:jc")
    grid = [column.get(qn("w"), "") for column in table.xpath("./w:tblGrid/w:gridCol", namespaces=NS)]
    rows = []
    row_headers = []
    row_cells = []
    for row in table.xpath("./w:tr", namespaces=NS):
        row_headers.append(enabled(first(row, "w:trPr/w:tblHeader")))
        cells = []
        for cell in row.xpath("./w:tc", namespaces=NS):
            paragraphs = [visible_text(paragraph) for paragraph in cell.xpath(".//w:p", namespaces=NS)]
            cells.append("\n".join(value for value in paragraphs if value))
        rows.append(cells)
        row_cells.append(cells)
    borders = {}
    border_root = first(properties, "w:tblBorders")
    if border_root is not None:
        for border in border_root:
            borders[local_name(border.tag)] = attributes(border)
    return {
        "index": index,
        "kind": "table",
        "style_id": style.get(qn("val"), "") if style is not None else "",
        "width": attributes(width),
        "layout": layout.get(qn("type"), "") if layout is not None else "",
        "alignment": justification.get(qn("val"), "") if justification is not None else "",
        "grid": grid,
        "borders": borders,
        "rows": rows,
        "row_count": len(rows),
        "column_count": max((len(row) for row in rows), default=0),
        "row_headers": row_headers,
        "repeat_header": bool(row_headers and row_headers[0]),
        "cells": row_cells,
    }


def _styles(parts: dict[str, Any]) -> dict[str, dict[str, Any]]:
    root = parts.get("word/styles.xml")
    result = {}
    if root is None:
        return result
    for style in root.xpath("//w:style", namespaces=NS):
        style_id = style.get(qn("styleId"), "")
        name = first(style, "w:name")
        based_on = first(style, "w:basedOn")
        number = first(style, "w:pPr/w:numPr")
        number_id = first(number, "w:numId")
        level = first(number, "w:ilvl")
        outline = first(style, "w:pPr/w:outlineLvl")
        result[style_id] = {
            "type": style.get(qn("type"), ""),
            "name": name.get(qn("val"), "") if name is not None else "",
            "based_on": based_on.get(qn("val"), "") if based_on is not None else "",
            "num_id": number_id.get(qn("val"), "") if number_id is not None else "",
            "ilvl": level.get(qn("val"), "") if level is not None else "",
            "outline_level": outline.get(qn("val"), "") if outline is not None else "",
        }
    return result


def _comments(parts: dict[str, Any]) -> list[dict[str, Any]]:
    root = parts.get("word/comments.xml")
    if root is None:
        return []
    return [
        {
            "id": comment.get(qn("id"), ""),
            "author": comment.get(qn("author"), ""),
            "initials": comment.get(qn("initials"), ""),
            "date": comment.get(qn("date"), ""),
            "text": visible_text(comment),
        }
        for comment in root.xpath("//w:comment", namespaces=NS)
    ]


def _comment_anchors(document, blocks: list[DocxBlock]) -> list[dict[str, Any]]:
    block_by_paragraph = {
        id(block.element): block.data["index"]
        for block in blocks
        if block.kind == "paragraph"
    }
    result = []
    for node in document.xpath("//w:commentRangeStart|//w:commentRangeEnd|//w:commentReference", namespaces=NS):
        paragraph = next((item for item in node.iterancestors(qn("p"))), None)
        result.append({
            "kind": local_name(node.tag),
            "id": node.get(qn("id"), ""),
            "block_index": block_by_paragraph.get(id(paragraph)),
        })
    return result


def _sections(document) -> list[dict[str, Any]]:
    result = []
    for section in document.xpath("//w:sectPr", namespaces=NS):
        result.append({
            "page_size": attributes(first(section, "w:pgSz")),
            "margins": attributes(first(section, "w:pgMar")),
            "columns": attributes(first(section, "w:cols")),
            "header_references": [attributes(item) for item in section.xpath("./w:headerReference", namespaces=NS)],
            "footer_references": [attributes(item) for item in section.xpath("./w:footerReference", namespaces=NS)],
        })
    return result


def _revisions(document, settings_root) -> dict[str, Any]:
    items = []
    for kind in ("ins", "del", "moveFrom", "moveTo"):
        for node in document.xpath(f"//w:{kind}", namespaces=NS):
            items.append({
                "kind": kind,
                "id": node.get(qn("id"), ""),
                "author": node.get(qn("author"), ""),
                "date": node.get(qn("date"), ""),
                "text": visible_text(node),
            })
    return {
        "items": items,
        "counts": {kind: sum(item["kind"] == kind for item in items) for kind in ("ins", "del", "moveFrom", "moveTo")},
        "track_changes": enabled(first(settings_root, "w:trackChanges")),
    }


def read_docx(path) -> DocxStructure:
    source = Path(path)
    with zipfile.ZipFile(source) as package:
        broken = package.testzip()
        if broken:
            raise ValueError(f"Повреждённая ZIP-запись: {broken}")
        names = package.namelist()
        required = {"[Content_Types].xml", "_rels/.rels", "word/document.xml"}
        missing = sorted(required - set(names))
        if missing:
            raise ValueError(f"Отсутствуют обязательные части DOCX: {missing}")
        parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, recover=False)
        parts = {}
        for name in names:
            if not name.endswith((".xml", ".rels")):
                continue
            parts[name] = etree.fromstring(package.read(name), parser=parser)
        media = {
            name: hashlib.sha256(package.read(name)).hexdigest()
            for name in names
            if name.startswith("word/media/") and not name.endswith("/")
        }
    document = parts["word/document.xml"]
    body = document.find("w:body", NS)
    if body is None:
        raise ValueError("В word/document.xml отсутствует w:body")
    styles = _styles(parts)
    blocks = []
    text_lines = []
    for child in body:
        if child.tag == qn("p"):
            data = _paragraph_data(child, styles, len(blocks))
            blocks.append(DocxBlock("paragraph", data, child))
            if data["text"]:
                text_lines.append(data["text"])
        elif child.tag == qn("tbl"):
            data = _table_data(child, len(blocks))
            blocks.append(DocxBlock("table", data, child))
            text_lines.extend(" | ".join(row) for row in data["rows"])
    settings_root = parts.get("word/settings.xml")
    headers_footers = {
        name: visible_text(root)
        for name, root in parts.items()
        if re.fullmatch(r"word/(?:header|footer)\d+\.xml", name)
    }
    return DocxStructure(
        path=str(source),
        parts=parts,
        package_files=sorted(names),
        blocks=blocks,
        styles=styles,
        comments=_comments(parts),
        comment_anchors=_comment_anchors(document, blocks),
        sections=_sections(document),
        media=media,
        settings={
            "track_changes": enabled(first(settings_root, "w:trackChanges")),
            "even_and_odd_headers": enabled(first(settings_root, "w:evenAndOddHeaders")),
        },
        revisions=_revisions(document, settings_root),
        headers_footers=headers_footers,
        text="\n".join(text_lines),
    )


def serialize_docx(structure: DocxStructure) -> str:
    value = {
        "blocks": [block.data for block in structure.blocks],
        "styles": structure.styles,
        "comments": structure.comments,
        "comment_anchors": structure.comment_anchors,
        "sections": structure.sections,
        "media": structure.media,
        "settings": structure.settings,
        "revisions": structure.revisions,
        "headers_footers": structure.headers_footers,
        "package_files": structure.package_files,
    }
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True)
