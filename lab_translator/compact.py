"""compact.py: long lists in an MCP answer cut to evenly spaced items, with what was cut and where the rest is.

A chat pays for every number it is sent. A spectrum, a force curve or a list of images put whole into run_studies' or
study_status' answer fills its context and says little more than 30 evenly spaced items would (instront 2026.12.12:
at most 30 readings in the answer, `readings_compacted`, the full data in the request's results). Every translator
that returns series needs the same, so labt does it for them; the full data stays in the request's folder (each
study's result.json) and in the CLI's answer at the PC.

    out = compact.answer(api.study_status(req), full_in=str(folder))
    # {..., "results": {"s": {"force_kN": [30 of 1200 values]}},
    #  "compacted": {"results.s.force_kN": {"shown": 30, "of": 1200}}, "compacted_note": "..."}

A table is not a series: every row of it counts, and 30 of them would be a different table (instront 2026.12.12: its
results table cut, so it took its tables out before compact and put them back). Two ways to leave them whole:

    compact.answer(out, keep=("table", "results.*.peaks"))   # a key's name, anywhere; or a dotted path (* one part)
    compact.answer(out, cut="series")                        # only series: lists of numbers, of rows of numbers
                                                             # ([t, F, x]) or of records of numbers ({"t": .., "F": ..})
"""
from __future__ import annotations

from fnmatch import fnmatchcase

MAX_ITEMS = 30
CUTS = ("all", "series")


def evenly(n: int, k: int) -> list[int]:
    """k indices of 0..n-1, evenly spaced, the first and the last among them."""
    if n <= k:
        return list(range(n))
    if k <= 1:
        return [0]
    return sorted({round(i * (n - 1) / (k - 1)) for i in range(k)})


def _number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def is_series(items) -> bool:
    """Numbers (None among them: a missing reading), rows of numbers, or records whose values are all numbers."""
    items = list(items)
    if not items:
        return False
    if all(_number(v) or v is None for v in items):
        return any(_number(v) for v in items)
    if all(isinstance(v, (list, tuple)) and v and all(_number(x) or x is None for x in v) for v in items):
        return True
    return all(isinstance(v, dict) and v and all(_number(x) or x is None for x in v.values()) for v in items)


def _kept(path: str, key: str, keep) -> bool:
    """A pattern with no dot is a key's name, anywhere; one with dots is the whole path (`*` any one part)."""
    for pat in keep:
        if "." in pat:
            if fnmatchcase(path, pat) and path.count(".") == pat.count("."):
                return True
        elif fnmatchcase(key, pat):
            return True
    return False


def compact(obj, max_items: int = MAX_ITEMS, path: str = "", cut: dict | None = None, keep=(), only: str = "all"):
    """(obj with every list longer than max_items cut to evenly spaced items, {path: {shown, of}}). Keys matching
    `keep` stay whole, all below them; with only="series", lists that are not series (is_series) are not cut, though
    the series inside them are."""
    if only not in CUTS:
        raise ValueError(f"cut: one of {', '.join(CUTS)}, not {only!r}")
    cut = {} if cut is None else cut
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            p = f"{path}.{k}" if path else str(k)
            out[k] = v if keep and _kept(p, str(k), keep) else compact(v, max_items, p, cut, keep, only)[0]
        return out, cut
    if isinstance(obj, (list, tuple)):
        items = list(obj)
        if len(items) > max_items and (only == "all" or is_series(items)):
            idx = evenly(len(items), max_items)
            cut[path or "(answer)"] = {"shown": len(idx), "of": len(items)}
            items = [items[i] for i in idx]
        return [compact(v, max_items, f"{path}[]", cut, keep, only)[0] for v in items], cut
    return obj, cut


def answer(out: dict, max_items: int = MAX_ITEMS, full_in: str | None = None, keep=(), cut: str = "all") -> dict:
    """An MCP answer with its long lists compacted; `compacted` and `compacted_note` say which, and where the rest is.
    keep: names or dotted paths left whole (tables); cut: "all" long lists, or only "series"."""
    if not isinstance(out, dict):
        return out
    keep = (keep,) if isinstance(keep, str) else tuple(keep or ())
    new, done = compact(out, max_items, keep=keep, only=cut)
    if done:
        new["compacted"] = done
        new["compacted_note"] = (
            f"{'series' if cut == 'series' else 'lists'} longer than {max_items} items are shown as {max_items} evenly "
            "spaced items, the first and the last among them (compacted: each list's path, shown and of): never take "
            "them as every value; anything not in compacted is whole. The full data: "
            + (f"each study's result.json in {full_in} on the instrument PC" if full_in else
               "the request's results on the instrument PC") + ".")
    return new
