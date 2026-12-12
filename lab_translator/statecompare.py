"""statecompare.py: what changed on the instrument between two readings of its whole readable state.

A translator's runner reads the instrument's state (`Instrument.snapshot()`: every setting and state its software
shows) before a request and again after it, once the set-up was put back. Whatever still differs is reported with
the request (and in the session window's last steps), whoever changed it: ftirt's two worst bugs were side effects
of OMNIC's own stop (its Collect window left open, the next spectrum went into it; a stopped alignment left the range
at 5500), which a runner that checks only what it set itself never sees (ftirt's notes for labt, 2026-12-12).

    changes(before, after, ignore=("time", "live.*"))    -> {"range": [4000, 5500], "windows.collect": [False, True]}
"""
from __future__ import annotations

import fnmatch
import math


def flatten(d, prefix: str = "") -> dict:
    """{"a": {"b": 1}} -> {"a.b": 1}; lists and other values as they are."""
    out: dict = {}
    if isinstance(d, dict):
        for k, v in d.items():
            key = f"{prefix}.{k}" if prefix else str(k)
            if isinstance(v, dict) and v:
                out.update(flatten(v, key))
            else:
                out[key] = v
    elif prefix:
        out[prefix] = d
    return out


def _same(a, b, rel: float, abs_: float) -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return type(a) is type(b) and a == b            # True is not 1: a flag that became a number changed
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        if isinstance(a, float) and isinstance(b, float) and math.isnan(a) and math.isnan(b):
            return True
        return math.isclose(float(a), float(b), rel_tol=rel, abs_tol=abs_)
    return a == b


def changes(before: dict, after: dict, ignore=(), rel: float = 1e-9, abs_: float = 1e-9) -> dict:
    """{key: [before, after]} for every key (dotted, nested dicts flattened) whose value differs, or that is in one
    reading only (None for the other). ignore: key patterns (fnmatch) that change by themselves: readings, clocks."""
    b, a = flatten(before or {}), flatten(after or {})
    out = {}
    for k in sorted(set(b) | set(a)):
        if any(fnmatch.fnmatchcase(k, pat) for pat in ignore):
            continue
        if k not in a or k not in b or not _same(b[k], a[k], rel, abs_):
            out[k] = [b.get(k), a.get(k)]
    return out


def said(diff: dict, limit: int = 8) -> str:
    """One line for a person: 'range 4000 -> 5500; windows.collect False -> True'."""
    parts = [f"{k} {v[0]!r} -> {v[1]!r}" for k, v in list(diff.items())[:limit]]
    more = len(diff) - limit
    return "; ".join(parts) + (f"; and {more} more" if more > 0 else "")
