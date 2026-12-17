from __future__ import annotations

from example.checks._helpers import ok, unavailable
from example.checks.functional.docx._docx_helpers import (
    canonical_part,
    named_artifact,
    normalize_text,
    paragraphs,
    structure_of,
    table_format_signature,
    tables,
)


def run(check, artifacts, user_phrase=None, context=None):
    try:
        template = structure_of(named_artifact(artifacts, check.options.get("template_name", "template")))
        final = structure_of(artifacts[-1])
        expected = [normalize_text(block.data["text"]) for block in paragraphs(template) if block.data["heading"]]
        actual = [normalize_text(block.data["text"]) for block in paragraphs(final) if block.data["heading"]]
        if actual != expected:
            raise ValueError(f"Разделы не совпадают с образцом: {actual} != {expected}")
        if template.sections != final.sections:
            raise ValueError("Изменились размер страницы, ориентация, поля или настройки секций")
        for name in ("word/styles.xml", "word/numbering.xml"):
            if canonical_part(template, name) != canonical_part(final, name):
                raise ValueError(f"Оформление образца изменено в {name}")
        before_tables = tables(template)
        after_tables = tables(final)
        if len(before_tables) != len(after_tables):
            raise ValueError("Изменилось число таблиц относительно образца")
        for index, (before, after) in enumerate(zip(before_tables, after_tables)):
            if table_format_signature(before) != table_format_signature(after):
                raise ValueError(f"Изменилось оформление таблицы {index + 1}")
        return ok(check, "Структура, page setup, стили и таблицы соответствуют образцу", artifacts, user_phrase)
    except Exception as error:
        return unavailable(check, f"Соответствие образцу не подтверждено: {error}", artifacts, user_phrase)
