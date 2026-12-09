from __future__ import annotations

from example.checks._helpers import ok, unavailable


def run(check, artifacts, user_phrase=None, context=None):
    seconds = getattr(context, "agent_time_sec", None) if context is not None else None
    if seconds is None or seconds <= 0:
        return unavailable(check, "Время выполнения агентом не зафиксировано", artifacts, user_phrase)
    limit = float(check.options["max_seconds"])
    if seconds > limit:
        return unavailable(
            check,
            f"Время {seconds:.3f} с превышает лимит {limit:g} с",
            artifacts,
            user_phrase,
        )
    return ok(check, f"Время {seconds:.3f} с не превышает лимит {limit:g} с", artifacts, user_phrase)
