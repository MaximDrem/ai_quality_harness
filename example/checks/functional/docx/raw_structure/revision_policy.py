from __future__ import annotations

from example.checks._helpers import ok, unavailable
from example.checks.functional.docx._docx_helpers import revision_signature, structure_of


def run(check, artifacts, user_phrase=None, context=None):
    try:
        final = structure_of(artifacts[-1])
        sources = [item for item in artifacts[:-1] if item.role == "source"]
        if sources:
            source = structure_of(sources[0])
            if revision_signature(source) != revision_signature(final):
                raise ValueError("Существующие ревизии изменились или добавлены новые")
            if final.settings["track_changes"] != source.settings["track_changes"]:
                raise ValueError("Изменилась настройка trackChanges")
        elif final.revisions["items"] or final.settings["track_changes"]:
            raise ValueError("Новый документ содержит ревизии или включён trackChanges")
        return ok(check, "Новые отслеживаемые исправления отсутствуют, прежние ревизии сохранены", artifacts, user_phrase)
    except Exception as error:
        return unavailable(check, f"Политика ревизий нарушена: {error}", artifacts, user_phrase)
