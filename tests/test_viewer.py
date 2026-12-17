"""labt.viewer: the view window (duettat's request, 2026-12-17): the contract, what the canvas shows, one window per
account; the window itself when Tk can open one."""
import math
import os
import time

import pytest

from lab_translator import viewer as V

LIVE = {"title": "sample 1: scan (measuring)", "unit": "A", "x_label": "nm", "points": 120, "expected": 401,
        "live": True, "time": "12:30:05", "note": "live A uses the blank's dark",
        "series": [{"name": "A", "x": [400 + i for i in range(120)], "y": [0.1 + 0.001 * i for i in range(120)]}]}
TWO = {"title": "blank", "unit": "µA", "points": 3, "live": False, "time": "12:31:00",
       "file": r"C:\Users\x\duettat_out\spectra\blank_1.csv",
       "series": [{"name": "reference", "x": [300, 400, 500], "y": [1.0, 2.0, 1.5]},
                  {"name": "absorbance detector", "x": [300, 400, 500], "y": [0.5, float("nan"), 0.7]}]}


def test_the_contract_is_checked():
    assert V.problems(LIVE) == [] and V.problems(TWO) == []
    assert V.problems({"title": "no data yet", "series": [], "points": 0, "live": False}) == []
    assert V.problems([]) == ["collect() gave list, not a dict"]
    bad = V.problems({"title": 3, "series": [{"x": [1, 2], "y": [1]}, "s"], "points": True, "expected": "9",
                      "unit": 1})
    assert "'title' is int, not str" in bad and "'points' is bool, not int" in bad and "no 'live'" in bad
    assert "series[0]: 2 x and 1 y" in bad and "series[1] is not a dict" in bad
    assert "'expected' is str, not int or None" in bad and "'unit' is int, not str" in bad
    assert V.problems({"title": "t", "series": "xy", "points": 0, "live": False}) == ["'series' is str, not list"]


def test_series_keep_finite_pairs_only():
    s = V.series_of(TWO)
    assert [x["name"] for x in s] == ["reference", "absorbance detector"]
    assert s[1]["x"] == [300, 500] and s[1]["y"] == [0.5, 0.7]                  # the NaN reading left out
    assert V.series_of({"series": [{"x": [1, None], "y": [math.inf, 2]}, {"x": [], "y": []}]}) == []


def test_the_heading_and_the_line():
    assert V.heading(LIVE) == "sample 1: scan (measuring)" and V.heading({}) == V.NO_DATA
    assert V.status_line(LIVE) == "12:30:05 · 120 of 401 points (measuring) · live A uses the blank's dark"
    assert V.status_line(TWO) == "12:31:00 · 3 points · blank_1.csv"
    assert V.status_line({"live": True, "points": 4}) == "4 points (measuring)"                # no expected
    assert V.status_line(LIVE, "OSError: share gone").startswith("could not read the data: OSError: share gone")


def test_ticks_and_their_numbers():
    assert V.ticks(400, 800, 5) == [400, 500, 600, 700, 800] and V.ticks(0, 1, 3) == [0, 0.5, 1]
    assert V.tick_text(500.0, 400) == "500" and V.tick_text(0.12, 0.2) == "0.120"
    assert V.tick_text(-0.0001, 0.2) == "0" and V.tick_text(12.5, 3) == "12.50"


def test_what_the_canvas_shows():
    assert V.layout({}, 600, 400) == [("text", 300, 200, V.NO_DATA, "center", V.GREY)]
    ops = V.layout(LIVE, 600, 400)
    texts = [o[3] for o in ops if o[0] == "text"]
    assert texts[:5] == ["400", "430", "460", "489", "519"]                      # 5 ticks on x
    assert [t for t in texts[5:8]] == ["0.100", "0.160", "0.219"]                # 3 on y
    assert "A" in texts and "nm" in texts                                         # the unit, the x label
    lines = [o for o in ops if o[0] == "line"]
    assert len(lines) == 1 and len(lines[0][1]) == 240 and lines[0][2] == V.COLOURS[0]
    xs, ys = lines[0][1][0::2], lines[0][1][1::2]
    assert min(xs) >= 68 and max(xs) <= 600 - 16 and min(ys) >= 24 and max(ys) <= 400 - 40   # inside the frame
    two = V.layout(TWO, 600, 400)
    names = [o for o in two if o[0] == "text" and o[3] in ("reference", "absorbance detector")]
    assert [n[5] for n in names] == list(V.COLOURS[:2])                           # each name in its colour
    assert not any(o[0] == "text" and o[3] == "A" for o in V.layout(dict(LIVE, unit=""), 600, 400))
    assert V.layout(dict(LIVE, series=[{"name": "A", "x": [400], "y": [0.3]}]), 600, 400)[-1][0] == "dot"
    flat = V.layout({"series": [{"x": [1, 2, 3], "y": [5, 5, 5]}]}, 600, 400)     # one value: room around it
    assert all(math.isfinite(v) for o in flat if o[0] == "line" for v in o[1])


def test_a_long_series_is_thinned_keeping_the_newest_point():
    n = 10001
    ops = V.layout({"series": [{"x": list(range(n)), "y": [i % 7 for i in range(n)]}]}, 800, 500)
    pts = [o for o in ops if o[0] == "line"][0][1]
    assert len(pts) // 2 <= V.MAX_DRAWN + 1 and pts[-2] == pytest.approx(800 - 16)


def test_one_window_per_account(tmp_path):
    assert V.other(tmp_path) is None
    V._claim(tmp_path)
    assert V.other(tmp_path) is None                                    # this process's own record
    rec = V.store.read_json(tmp_path / V.RECORD)
    V.store.write_json(tmp_path / V.RECORD, dict(rec, pid=os.getppid(), pid_started=V.procs.started_at(os.getppid())))
    assert V.other(tmp_path)["pid"] == os.getppid()                     # another live process: refused, raised
    assert V.main("fakt", dict, tmp_path) == 1 and (tmp_path / V.RAISE).exists()
    assert V._raise_asked(tmp_path) and not (tmp_path / V.RAISE).exists()
    V.store.write_json(tmp_path / V.RECORD, dict(rec, pid=2 ** 22 + 7))
    assert V.other(tmp_path) is None                                    # a window that is gone
    V._claim(tmp_path)
    V._release(tmp_path)
    assert not (tmp_path / V.RECORD).exists()


def test_tcl_env_points_tcl_at_the_setup_s_libraries(tmp_path, monkeypatch):
    for d, m in (("tcl9.0", "init.tcl"), ("tk9.0", "tk.tcl"), ("tcl8.6", "init.tcl")):
        (tmp_path / "tcl" / d).mkdir(parents=True)
        (tmp_path / "tcl" / d / m).write_text("")
    monkeypatch.setattr(V.sys, "prefix", str(tmp_path))
    env = {}
    monkeypatch.setattr(V.os, "environ", env)                          # this test's own: nothing leaks to the next
    V.tcl_env()
    assert env["TCL_LIBRARY"].endswith("tcl9.0") and env["TK_LIBRARY"].endswith("tk9.0")
    env["TCL_LIBRARY"] = "set by the person"
    V.tcl_env()
    assert env["TCL_LIBRARY"] == "set by the person"                   # one already set is kept


needs_display = pytest.mark.skipif(not os.environ.get("DISPLAY") and os.name != "nt", reason="no display")


@needs_display
def test_check_reports_tk_and_the_contract(capsys):                 # pragma: no cover - needs a display
    assert V.check("fakt", lambda: LIVE) == 0 and "ok: `fakt view` can run" in capsys.readouterr().out
    assert V.check("fakt", lambda: {"title": "t"}) == 1 and "does not follow the contract" in capsys.readouterr().out

    def boom():
        raise OSError("share gone")
    assert V.check("fakt", boom) == 1 and "collect() failed: OSError: share gone" in capsys.readouterr().out


@needs_display
def test_the_window_draws_live_and_keeps_the_last_drawing_on_an_error(tmp_path):   # pragma: no cover
    """Points arrive one by one (duettat's scan); a failing collect() keeps the drawing; a slow one never holds the
    window (it runs in a thread)."""
    state = {"n": 0}

    def collect():
        state["n"] += 1
        if state["n"] == 4:
            raise OSError("share gone")
        if state["n"] == 5:
            time.sleep(1.5)                                     # slow: the window goes on meanwhile
        k = min(state["n"], 6)
        return dict(LIVE, points=k, series=[{"name": "A", "x": LIVE["series"][0]["x"][:k],
                                             "y": LIVE["series"][0]["y"][:k]}])
    w = V.Window("fakt", collect, tmp_path, every_s=0.1)
    seen = {"lines": [], "ticks": 0}
    tick = w.tick

    def watch():
        seen["ticks"] += 1
        seen["lines"].append((w.line.cget("text"), len(w.canvas.find_all())))
        tick()
    w.tick = watch
    w.root.after(100, watch)
    w.root.after(2500, w.close)
    w.root.mainloop()
    lines = [t for t, _ in seen["lines"]]
    assert any("3 of 401 points (measuring)" in t for t in lines)
    err = [i for i, t in enumerate(lines) if t.startswith("could not read the data: OSError: share gone")]
    assert err and seen["lines"][err[0]][1] > 1                    # the error shown, the last drawing kept
    assert seen["ticks"] >= 15                                     # the slow collect() did not hold the window


@needs_display
def test_main_opens_and_closes(tmp_path):                         # pragma: no cover - needs a display
    assert V.main("fakt", lambda: TWO, tmp_path, close_after=1.0) == 0
    assert not (tmp_path / V.RECORD).exists()
