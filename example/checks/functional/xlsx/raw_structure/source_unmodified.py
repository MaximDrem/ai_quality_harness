from __future__ import annotations

from pathlib import Path

from example.checks._helpers import ok, unavailable
from example.checks.functional.xlsx._xlsx_helpers import file_sha256, source_and_final


def run(check, artifacts, user_phrase=None, context=None):
    try:
        source, final = source_and_final(artifacts)
        if not source.path or not final.path:
            raise ValueError("Нужны пути исходного и финального файлов")
        if Path(source.path).resolve() == Path(final.path).resolve():
            raise ValueError("Финальный артефакт совпадает с исходным файлом")
        if not source.initial_sha256:
            raise ValueError("Начальный SHA-256 источника не зафиксирован")
        if file_sha256(source.path) != source.initial_sha256:
            raise ValueError("SHA-256 исходного файла изменился")
        return ok(check, "Исходный файл не изменён, результат сохранён отдельно", artifacts, user_phrase)
    except Exception as error:
        return unavailable(check, f"Сохранность исходника не подтверждена: {error}", artifacts, user_phrase)
