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


def _answer():
    return {"results": {"s": {"force_kN": [float(i) for i in range(500)],
                              "rows": [[i * 0.1, float(i)] for i in range(200)],
                              "curve": [{"t_s": i / 10, "F_kN": float(i)} for i in range(200)],
                              "table": [{"specimen": f"S{i}", "max_kN": float(i)} for i in range(40)],
                              "peaks": [float(i) for i in range(50)],
                              "images": [f"img_{i}.png" for i in range(60)]}}}


def test_tables_kept_whole_by_name_or_by_path():
    """instront 2026.12.12: its results table was cut; it took its tables out before compact and put them back."""
    new = C.answer(_answer(), keep=("table", "results.*.peaks"))
    s = new["results"]["s"]
    assert len(s["table"]) == 40 and len(s["peaks"]) == 50                        # whole
    assert len(s["force_kN"]) == 30 and len(s["images"]) == 30                    # the rest as before
    assert set(new["compacted"]) == {"results.s.force_kN", "results.s.rows", "results.s.curve", "results.s.images"}
    assert "anything not in compacted is whole" in new["compacted_note"]
    assert len(C.answer(_answer(), keep="table")["results"]["s"]["table"]) == 40   # one name
    assert len(C.answer(_answer(), keep=("*.peaks",))["results"]["s"]["peaks"]) == 30   # * is one part, no more
    deep = C.answer({"a": {"table": {"rows": list(range(99))}}}, keep=("table",))
    assert len(deep["a"]["table"]["rows"]) == 99 and "compacted" not in deep        # all below a kept key


def test_only_series_cut():
    new = C.answer(_answer(), cut="series")
    s = new["results"]["s"]
    assert len(s["force_kN"]) == 30 and len(s["rows"]) == 30 and len(s["curve"]) == 30
    assert s["curve"][-1] == {"t_s": 19.9, "F_kN": 199.0}                         # the last reading kept
    assert len(s["table"]) == 40 and len(s["images"]) == 60                       # strings among them: not series
    assert new["compacted_note"].startswith("series longer than 30")
    nested = C.answer({"images": [{"name": f"i{k}", "profile": list(range(90))} for k in range(40)]}, cut="series")
    assert len(nested["images"]) == 40 and all(len(i["profile"]) == 30 for i in nested["images"])
    assert C.is_series([1, None, 2.5]) and not C.is_series([None, None]) and not C.is_series([True, False])
    try:
        C.answer(_answer(), cut="tables")
    except ValueError as e:
        assert "all, series" in str(e)
    else:
        raise AssertionError("an unknown cut was taken")


def test_the_reporting_note():
    """labt 2026.12.16.1 (duettat C3): one fixed note, then a translator's own line."""
    from lab_translator import reporting
    assert "no link between two values" in reporting.NOTE and "no cause" in reporting.NOTE
    assert reporting.note() == reporting.NOTE == reporting.note("  ")
    assert reporting.note("Detectors by the software's names.") == reporting.NOTE + " Detectors by the software's names."
