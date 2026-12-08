from __future__ import annotations

import re
import zipfile
from io import BytesIO
from pathlib import Path

from openpyxl import load_workbook

SPREADSHEET_NAMESPACE = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
SPREADSHEET_ROOTS = {
    "workbook",
    "worksheet",
    "styleSheet",
    "table",
    "sharedStrings",
    "calcChain",
    "comments",
    "dialogsheet",
    "chartsheet",
}


def _normalize_xml_namespace(data: bytes) -> bytes:
    text = data.decode("utf-8")
    match = re.search(r"<([A-Za-z_][\w.-]*)([^>]*)>", text)
    if not match:
        return data
    tag, attributes = match.groups()
    if tag not in SPREADSHEET_ROOTS or re.search(r"(?:^|\s)xmlns\s*=", attributes):
        return data
    replacement = f'<{tag}{attributes} xmlns="{SPREADSHEET_NAMESPACE}">'
    return (text[:match.start()] + replacement + text[match.end():]).encode("utf-8")


def read_xlsx_bytes(path) -> bytes:
    with zipfile.ZipFile(path) as archive:
        changed = False
        entries = []
        for info in archive.infolist():
            data = archive.read(info.filename)
            if info.filename.startswith("xl/") and info.filename.endswith(".xml"):
                normalized = _normalize_xml_namespace(data)
                changed = changed or normalized != data
                data = normalized
            entries.append((info, data))
    if not changed:
        return Path(path).read_bytes()
    output = BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        for info, data in entries:
            archive.writestr(info, data)
    return output.getvalue()


def load_xlsx(path, data_only=False, **kwargs):
    return load_workbook(BytesIO(read_xlsx_bytes(path)), data_only=data_only, **kwargs)
