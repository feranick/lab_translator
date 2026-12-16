"""reporting.py: the fixed reporting note in every `instrument` and `study_status` answer (labt 2026.12.16.1).

duettat's C3 test (2026-12-16): three new chats in the Claude app called `instrument` and reported every value
correctly under the translator's names, and each also linked two values of its own accord ("the detectors read 0 µA,
which is what you'd expect with the shutters closed"), although the MCP server's instructions and the tool's own
description both said to report each value by itself. That clause was true and hedged; the same habit could present
a guessed cause of an error as the translator's. Instructions and descriptions had not stopped it, so the note now
travels in the answer itself, beside the values it is about.

    out["reporting"] = reporting.note(S.REPORTING)      # the template's api.instrument() and api.study_status()
"""
from __future__ import annotations

NOTE = ("Report these values as returned, each by itself, under its own name and unit. This answer does not say why "
        "any value is what it is: give no cause, no link between two values, no 'as expected' or 'normal', and no "
        "step in the instrument's software that this answer does not give.")


def note(extra: str = "") -> str:
    """labt's note, then the translator's own line (`studies.REPORTING`), if it has one."""
    extra = (extra or "").strip()
    return f"{NOTE} {extra}" if extra else NOTE
