"""labt.compact: long lists in an MCP answer (instront 2026.12.12: readings_compacted)."""
from lab_translator import compact as C


def test_long_lists_are_evenly_spaced_with_the_ends_and_said():
    out = {"request": "r1", "results": {"s": {"force": list(range(1200)), "unit": "kN", "short": [1, 2, 3],
                                               "images": [{"i": i, "pts": list(range(40))} for i in range(31)]}}}
    new = C.answer(out, max_items=30, full_in="/runs/r1")
    f = new["results"]["s"]["force"]
    assert len(f) == 30 and f[0] == 0 and f[-1] == 1199 and f == sorted(f)
    assert new["results"]["s"]["short"] == [1, 2, 3] and new["results"]["s"]["unit"] == "kN"
    assert new["compacted"]["results.s.force"] == {"shown": 30, "of": 1200}
    assert new["compacted"]["results.s.images"] == {"shown": 30, "of": 31}
    assert new["compacted"]["results.s.images[].pts"] == {"shown": 30, "of": 40}
    assert "/runs/r1" in new["compacted_note"] and "never take them as every value" in new["compacted_note"]
    assert out["results"]["s"]["force"] == list(range(1200))                       # the original untouched
    assert C.answer({"ok": True, "x": [1] * 30}) == {"ok": True, "x": [1] * 30}   # nothing cut, nothing said
    assert C.evenly(5, 30) == [0, 1, 2, 3, 4] and C.evenly(100, 2) == [0, 99]
