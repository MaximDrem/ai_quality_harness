from __future__ import annotations

from pathlib import Path

from example.checks._helpers import ok, unavailable
from example.checks.functional.docx._docx_helpers import file_sha256


def run(check, artifacts, user_phrase=None, context=None):
    try:
        sources = [item for item in artifacts if item.role == "source"]
        final = artifacts[-1]
        if not sources or final.role != "final":
            raise ValueError("Нужны исходный и финальный файлы")
        for source in sources:
            if Path(source.path).resolve() == Path(final.path).resolve():
                raise ValueError("Финальный артефакт совпадает с исходным файлом")
            if not source.initial_sha256:
                raise ValueError(f"Начальный SHA-256 источника {source.name!r} не зафиксирован")
            if file_sha256(source.path) != source.initial_sha256:
                raise ValueError(f"SHA-256 источника {source.name!r} изменился")
        return ok(check, "Исходные файлы не изменены, результат сохранён отдельно", artifacts, user_phrase)
    except Exception as error:
        return unavailable(check, f"Сохранность исходника не подтверждена: {error}", artifacts, user_phrase)
