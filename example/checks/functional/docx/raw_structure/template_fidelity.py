from __future__ import annotations

from example.checks._helpers import ok, unavailable
from example.checks.functional.docx._docx_helpers import (
    canonical_part,
    named_artifact,
    match_sections,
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
        template_headings = [block for block in paragraphs(template) if block.data["heading"]]
        expected = [normalize_text(block.data["text"]) for block in template_headings]
        matched = match_sections(final, {"headings": expected})
        for before, (_, after) in zip(template_headings, matched):
            if before.data["style_id"] != after.data["style_id"]:
                raise ValueError(f"Изменился стиль раздела {after.data['text']!r}")
        template_front = [block for block in paragraphs(template) if block.data["index"] < template_headings[0].data["index"] and normalize_text(block.data["text"])]
        final_front = [block for block in paragraphs(final) if block.data["index"] < matched[0][1].data["index"] and normalize_text(block.data["text"])]
        for before, after in zip(template_front, final_front):
            if before.data["style_id"] != after.data["style_id"]:
                raise ValueError("Изменился стиль названия или подзаголовка документа")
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
