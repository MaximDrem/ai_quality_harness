from __future__ import annotations

from example.checks._helpers import ok, unavailable
from example.checks.functional.docx._docx_helpers import (
    canonical_part,
    heading_block,
    paragraph_signature,
    revision_signature,
    section_paragraphs,
    source_and_final,
    structure_of,
    table_signature,
)


def _allowed_indices(source, final, options):
    mode = options.get("mode")
    if mode == "shorten_paragraphs":
        before = section_paragraphs(source, options["section"])
        after = section_paragraphs(final, options.get("final_section", options["section"]))
        count = int(options.get("paragraph_count", 3))
        return {item.data["index"] for item in before[:count]}, {item.data["index"] for item in after[:count]}
    if mode == "replace_heading":
        return (
            {heading_block(source, options["old_heading"]).data["index"]},
            {heading_block(final, options["new_heading"]).data["index"]},
        )
    raise ValueError(f"Неподдерживаемый mode: {mode!r}")


def _comment_signature(structure):
    return [
        (item["id"], item["author"], item["initials"], item["text"])
        for item in structure.comments
    ]


def run(check, artifacts, user_phrase=None, context=None):
    try:
        source_artifact, final_artifact = source_and_final(artifacts)
        source = structure_of(source_artifact)
        final = structure_of(final_artifact)
        if len(source.blocks) != len(final.blocks):
            raise ValueError(f"Изменилось число блоков: {len(source.blocks)} → {len(final.blocks)}")
        source_allowed, final_allowed = _allowed_indices(source, final, check.options)
        for before, after in zip(source.blocks, final.blocks):
            index = before.data["index"]
            if before.kind != after.kind or index != after.data["index"]:
                raise ValueError(f"Изменился порядок или тип блока {index}")
            allowed = index in source_allowed and index in final_allowed
            if before.kind == "paragraph":
                if paragraph_signature(before, allow_text=allowed) != paragraph_signature(after, allow_text=allowed):
                    raise ValueError(f"Незапрошенное изменение свойств или содержимого абзаца {index}")
            elif table_signature(before) != table_signature(after):
                raise ValueError(f"Изменилась таблица {index}")
        if source.sections != final.sections:
            raise ValueError("Изменились размеры страниц, поля или колонтитулы секций")
        if _comment_signature(source) != _comment_signature(final):
            raise ValueError("Изменились настоящие комментарии Word")
        if source.comment_anchors != final.comment_anchors:
            raise ValueError("Изменились привязки комментариев Word")
        expected_comments = check.options.get("expected_comments")
        if expected_comments is not None and len(final.comments) != int(expected_comments):
            raise ValueError(f"Комментариев Word {len(final.comments)}, ожидалось {expected_comments}")
        if source.media != final.media:
            raise ValueError("Изменились изображения или другие media")
        if revision_signature(source) != revision_signature(final):
            raise ValueError("Изменились прежние ревизии или добавлены новые")
        if source.settings != final.settings:
            raise ValueError("Изменились настройки документа")
        names = {
            "word/styles.xml", "word/numbering.xml", "word/settings.xml",
            "word/footnotes.xml", "word/endnotes.xml", "word/_rels/document.xml.rels",
        }
        for structure in (source, final):
            names.update(name for name in structure.parts if name.startswith(("word/header", "word/footer")))
        for name in sorted(names):
            if canonical_part(source, name) != canonical_part(final, name):
                raise ValueError(f"Изменилась часть {name}")
        return ok(check, "Вне разрешённой области содержимое, оформление и комментарии сохранены", artifacts, user_phrase)
    except Exception as error:
        return unavailable(check, f"Сохранность документа нарушена: {error}", artifacts, user_phrase)
