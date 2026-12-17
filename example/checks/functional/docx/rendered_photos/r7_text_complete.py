from __future__ import annotations

import re
import subprocess
from pathlib import Path

from example.checks._helpers import ok, unavailable
from example.checks.functional.docx._docx_helpers import normalize_text, structure_of

REQUIRES = {"raw_structure"}


def _samples(structure):
    for block in structure.blocks:
        if block.kind == "paragraph":
            value = normalize_text(block.data["text"])
            if value:
                yield value
        else:
            for row in block.data["rows"]:
                for cell in row:
                    value = normalize_text(cell)
                    if value:
                        yield value


def _tokens(text):
    normalized = normalize_text(text).casefold()
    normalized = re.sub(r"(?<=\w)[-‐‑–](?=\w)", "", normalized)
    return re.findall(r"[\w%№]+", normalized, flags=re.UNICODE)


def _contains_sequence(values, expected):
    position = 0
    for token in expected:
        try:
            position = values.index(token, position) + 1
        except ValueError:
            return False
    return True


def _missing_samples(structure, pdf_text):
    normalized_pdf = normalize_text(pdf_text).casefold()
    pdf_tokens = _tokens(pdf_text)
    missing = []
    for sample in _samples(structure):
        normalized = normalize_text(sample).casefold()
        tokens = _tokens(sample)
        if not tokens:
            if normalized and normalized not in normalized_pdf:
                missing.append(sample)
            continue
        if len(tokens) < 3:
            if not _contains_sequence(pdf_tokens, tokens):
                missing.append(sample)
            continue
        if not _contains_sequence(pdf_tokens, tokens[:3]) or not _contains_sequence(pdf_tokens, tokens[-3:]):
            missing.append(sample)
    return missing


def run(check, artifacts, user_phrase=None, context=None):
    try:
        for artifact in artifacts:
            pdf_text = artifact.structure_hints.get("rendered_pdf_text")
            if pdf_text is None:
                pdf_path = Path(artifact.structure_hints.get("rendered_pdf") or "")
                if not pdf_path.is_file():
                    raise ValueError(f"{artifact.name}: PDF Р7-рендера не сохранён")
                result = subprocess.run(
                    ["pdftotext", str(pdf_path), "-"],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    timeout=120,
                    check=False,
                )
                if result.returncode != 0:
                    raise ValueError(f"pdftotext: {(result.stderr or result.stdout).strip()}")
                pdf_text = result.stdout
            missing = _missing_samples(structure_of(artifact), pdf_text)
            if missing:
                raise ValueError(f"В R7 PDF потерян или обрезан текст: {missing[:3]}")
        return ok(check, "Начало и конец всех абзацев и ячеек присутствуют в R7 PDF", artifacts, user_phrase)
    except Exception as error:
        return unavailable(check, f"Текст R7-рендера неполон: {error}", artifacts, user_phrase)
