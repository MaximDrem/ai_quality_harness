from __future__ import annotations

from example.checks._helpers import ok, unavailable
from example.checks.functional.docx._docx_helpers import (
    heading_block,
    normalize_text,
    section_paragraphs,
    source_and_final,
    structure_of,
)


def run(check, artifacts, user_phrase=None, context=None):
    try:
        source_artifact, final_artifact = source_and_final(artifacts)
        source = structure_of(source_artifact)
        final = structure_of(final_artifact)
        options = check.options
        mode = options.get("mode")
        if mode == "shorten_paragraphs":
            heading = options["section"]
            before = section_paragraphs(source, heading)
            after = section_paragraphs(final, options.get("final_section", heading))
            count = int(options.get("paragraph_count", 3))
            if len(before) < count or len(after) < count:
                raise ValueError("В разделе недостаточно абзацев")
            before = before[:count]
            after = after[:count]
            if any(len(normalize_text(after_item.data["text"])) >= len(normalize_text(before_item.data["text"])) for before_item, after_item in zip(before, after)):
                raise ValueError("Каждый из первых трёх абзацев должен стать короче")
            before_length = sum(len(normalize_text(item.data["text"])) for item in before)
            after_length = sum(len(normalize_text(item.data["text"])) for item in after)
            reduction = 1 - after_length / before_length
            minimum = float(options.get("min_reduction", 0.2))
            maximum = float(options.get("max_reduction", 0.4))
            if not minimum <= reduction <= maximum:
                raise ValueError(f"Сокращение {reduction:.1%} вне диапазона {minimum:.0%}–{maximum:.0%}")
            return ok(check, f"Первые {count} абзаца сокращены на {reduction:.1%} по символам", artifacts, user_phrase)
        if mode == "replace_heading":
            before = heading_block(source, options["old_heading"])
            after = heading_block(final, options["new_heading"])
            if normalize_text(after.data["text"]) != normalize_text(options["new_heading"]):
                raise ValueError("Новый заголовок не совпадает с заданным")
            if before.data["style_id"] != after.data["style_id"]:
                raise ValueError("Изменился стиль заголовка")
            return ok(check, "Заголовок заменён точно, его стиль сохранён", artifacts, user_phrase)
        raise ValueError(f"Неподдерживаемый mode: {mode!r}")
    except Exception as error:
        return unavailable(check, f"Запрошенная правка не выполнена: {error}", artifacts, user_phrase)
