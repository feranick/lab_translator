"""compact.py: long lists in an MCP answer cut to evenly spaced items, with what was cut and where the rest is.

A chat pays for every number it is sent. A spectrum, a force curve or a list of images put whole into run_studies' or
study_status' answer fills its context and says little more than 30 evenly spaced items would (instront 2026.12.12:
at most 30 readings in the answer, `readings_compacted`, the full data in the request's results). Every translator
that returns series needs the same, so labt does it for them; the full data stays in the request's folder (each
study's result.json) and in the CLI's answer at the PC.

    out = compact.answer(api.study_status(req), full_in=str(folder))
    # {..., "results": {"s": {"force_kN": [30 of 1200 values]}},
    #  "compacted": {"results.s.force_kN": {"shown": 30, "of": 1200}}, "compacted_note": "..."}
"""
from __future__ import annotations

MAX_ITEMS = 30


def evenly(n: int, k: int) -> list[int]:
    """k indices of 0..n-1, evenly spaced, the first and the last among them."""
    if n <= k:
        return list(range(n))
    if k <= 1:
        return [0]
    return sorted({round(i * (n - 1) / (k - 1)) for i in range(k)})


def compact(obj, max_items: int = MAX_ITEMS, path: str = "", cut: dict | None = None):
    """(obj with every list longer than max_items cut to evenly spaced items, {path: {shown, of}})."""
    cut = {} if cut is None else cut
    if isinstance(obj, dict):
        return {k: compact(v, max_items, f"{path}.{k}" if path else str(k), cut)[0] for k, v in obj.items()}, cut
    if isinstance(obj, (list, tuple)):
        items = list(obj)
        if len(items) > max_items:
            idx = evenly(len(items), max_items)
            cut[path or "(answer)"] = {"shown": len(idx), "of": len(items)}
            items = [items[i] for i in idx]
        return [compact(v, max_items, f"{path}[]", cut)[0] for v in items], cut
    return obj, cut


def answer(out: dict, max_items: int = MAX_ITEMS, full_in: str | None = None) -> dict:
    """An MCP answer with its long lists compacted; `compacted` and `compacted_note` say which, and where the rest is."""
    if not isinstance(out, dict):
        return out
    new, cut = compact(out, max_items)
    if cut:
        new["compacted"] = cut
        new["compacted_note"] = (
            f"lists longer than {max_items} items are shown as {max_items} evenly spaced items, the first and the last "
            "among them (compacted: each list's path, shown and of): never take them as every value. The full data: "
            + (f"each study's result.json in {full_in} on the instrument PC" if full_in else
               "the request's results on the instrument PC") + ".")
    return new
