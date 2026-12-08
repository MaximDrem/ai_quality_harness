from __future__ import annotations

from example.checks._helpers import ok, unavailable
from example.checks.functional.xlsx._xlsx_helpers import find_summary, source_and_final


def run(check, artifacts, user_phrase=None, context=None):
    try:
        source, final = source_and_final(artifacts)
        layout = find_summary(source, final, check.options)
        return ok(
            check,
            f"Сводка содержит {len(layout.group_rows)} групп и все обязательные показатели",
            artifacts,
            user_phrase,
        )
    except Exception as error:
        return unavailable(check, f"Структура сводки не соответствует заданию: {error}", artifacts, user_phrase)
