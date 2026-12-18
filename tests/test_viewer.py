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
    assert [o[3] for o in ops if o[0] == "text" and o[4] == "n"] == ["400", "430", "460", "489", "519"]   # 5 on x
    assert [o[3] for o in ops if o[0] == "text" and o[4] == "e"] == ["0.100", "0.160", "0.219"]           # 3 on y
    assert "A" in texts and "nm" in texts                                         # the unit, the x label
    lines = [o for o in ops if o[0] == "line"]
    assert len(lines) == 1 and len(lines[0][1]) == 240 and lines[0][2] == V.COLOURS[0]
    xs, ys = lines[0][1][0::2], lines[0][1][1::2]
    assert min(xs) >= 68 and max(xs) <= 600 - 16 and min(ys) >= 24 and max(ys) <= 400 - 40   # inside the frame
    two = V.layout(TWO, 600, 400)
    names = [o for o in two if o[0] == "text" and o[3] in ("reference", "absorbance detector")]
    assert [n[5] for n in names] == list(V.COLOURS[:2])                           # each name in its colour
    assert not any(o[0] == "text" and o[3] == "A" for o in V.layout(dict(LIVE, unit=""), 600, 400))
    assert [o[0] for o in V.layout(dict(LIVE, series=[{"name": "A", "x": [400], "y": [0.3]}]), 600, 400)].count("dot") == 1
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
        (tmp_path / "tcl" / d / m).write_text("", encoding="utf-8")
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


# ---- the tools, as the plot page's (duettat 2026-12-17: "some commands for zoom, checking on peak position and heights")
X = [400 + 0.5 * i for i in range(801)]
PEAKY = {"title": "sample 1", "unit": "A", "x_label": "nm", "points": 801, "live": False,
         "series": [{"name": "A", "x": X, "y": [0.1 + 0.8 * math.exp(-((v - 520) / 20) ** 2)
                                                + 0.3 * math.exp(-((v - 610) / 12) ** 2) for v in X]},
                    {"name": "blank", "x": X, "y": [0.05 + 1e-4 * (v - 400) for v in X]}]}


def test_the_same_words_as_the_plot_page():
    from lab_translator import plotpage
    for words in (V.HINT, V.RESET, V.CLEAR, V.PEAKS_ABOVE, V.PEAKS_AFTER, V.NO_MARKS, V.ONE_MARK, V.NO_PEAKS):
        assert words in plotpage.PAGE, words
    assert V.sig(0.841731) == "0.841731" and V.sig(520.0) == "520" and V.sig(1.5e-4) == "1.5000e-4"
    assert V.sig(123456.0) == "1.2346e+5" and V.sig(0) == "0"                    # as JavaScript writes them
    assert V.x_text(520, "nm") == "520 nm" and V.x_text(1.5, "time (s)") == "time (s) 1.5"


def test_the_readout_gives_each_series_nearest_point():
    ser = V.shown(V.series_of(PEAKY))
    lines = V.readout(ser, 520.2, "nm", "A")
    assert [t for t, *_ in lines] == ["A: 520 nm  ·  0.9 A", "blank: 520 nm  ·  0.062 A"]
    assert [c for _, c, *_ in lines] == list(V.COLOURS[:2])
    assert V.readout(V.shown(V.series_of(PEAKY), {"blank"}), 399, "nm", "A")[0][0] == "400 nm  ·  0.1 A"   # one: no name
    assert V.nearest({"x": [3, 1, 2], "y": [0, 0, 0]}, 1.2) == 1                          # unsorted x too


def test_marks_and_their_differences():
    ser = V.shown(V.series_of(PEAKY))
    v = V.full_view(ser)
    px, py, _, _ = V.to_px(v, 600, 400)
    a = V.mark_at(ser, v, 600, 400, px(520), py(0.9))
    b = V.mark_at(ser, v, 600, 400, px(610), py(0.4))
    assert (a["series"], a["x"], round(a["y"], 6)) == ("A", 520, 0.9) and b["x"] == 610
    assert V.marks_text([], "nm", "A", True) == ([], V.NO_MARKS)
    assert V.marks_text([a], "nm", "A", True)[1] == V.ONE_MARK
    rows, d = V.marks_text([a, b], "nm", "A", True)
    assert rows == ["#1  A  520  0.9", "#2  A  610  0.4"]
    assert d == "#1 → #2:  Δx 90 nm  ·  Δy -0.5 A  ·  y2/y1 0.444444"
    ops = V.layout(PEAKY, 600, 400, marks=[a, b])
    assert [o[0] for o in ops].count("ring") == 2 and any(o[0] == "text" and o[3] == "#2 610, 0.4" for o in ops)


def test_peaks_above_a_threshold_in_the_shown_range():
    ser = V.shown(V.series_of(PEAKY))
    full = V.full_view(ser)
    assert [(k["x"], round(k["y"], 6)) for k in V.peaks(ser, "0.3", full)] == [(520, 0.9), (610, 0.4)]
    assert [k["x"] for k in V.peaks(ser, 0.3, (560, 700, 0, 1))] == [610]                # only the shown range
    assert V.peaks(ser, "", full) == [] and V.peaks(ser, "x", full) == []
    assert V.peaks_text([], "2", False) == [V.NO_PEAKS] and V.peaks_text([], "", False) == []
    assert V.peaks_text(V.peaks(ser, 0.3, full), "0.3", True)[0] == "A  520  0.9"
    assert [o[0] for o in V.layout(PEAKY, 600, 400, found=V.peaks(ser, 0.3, full))].count("tri") == 2


def test_descending_x_supports_peaks_and_nearest():
    """FTIR (.spa: 4000 -> 400 cm-1) and downward Duetta scans store x descending: nearest() and peaks() work on
    any monotonic series, while non-monotonic series are still skipped by peaks()."""
    desc = dict(PEAKY, series=[{"name": s["name"], "x": list(reversed(s["x"])), "y": list(reversed(s["y"]))}
                               for s in PEAKY["series"]])
    ser = V.shown(V.series_of(desc))
    full = V.full_view(ser)
    assert [(k["x"], round(k["y"], 6)) for k in V.peaks(ser, "0.3", full)] == [(520, 0.9), (610, 0.4)]
    assert [k["x"] for k in V.peaks(ser, 0.3, (560, 700, 0, 1))] == [610]
    lines = V.readout(ser, 520.2, "nm", "A")
    assert [t for t, *_ in lines] == ["A: 520 nm  ·  0.9 A", "blank: 520 nm  ·  0.062 A"]
    raw_desc = {"x": [800.0, 600.0, 400.0], "y": [1.0, 2.0, 3.0]}
    assert V.nearest(raw_desc, 900.0) == 0 and V.nearest(raw_desc, 750.0) == 0
    assert V.nearest(raw_desc, 520.0) == 1 and V.nearest(raw_desc, 300.0) == 2
    non_mono = [{"name": "loop", "x": [1.0, 3.0, 2.0, 4.0], "y": [0.0, 5.0, 1.0, 0.0]}]
    assert V.peaks(non_mono, 0.5, (0, 5, 0, 6)) == []
    assert [o[0] for o in V.layout(desc, 600, 400, found=V.peaks(ser, 0.3, full))].count("tri") == 2


def test_worker_delivers_via_inbox_without_mutating_state():
    """Window._work() only puts results on _inbox so the Tk main thread is the sole writer of data/error/busy."""
    import queue
    w = object.__new__(V.Window)
    w.collect = lambda: LIVE
    w._inbox = queue.SimpleQueue()
    w.data, w.error, w.busy = None, None, True
    w._work()
    assert w.data is None and w.error is None and w.busy is True
    assert w._inbox.get_nowait() == (True, LIVE)

    def boom():
        raise OSError("share gone")
    w.collect = boom
    w._work()
    assert w.error is None and w._inbox.get_nowait() == (False, "OSError: share gone")
    w.collect = lambda: [1, 2]
    w._work()
    ok, msg = w._inbox.get_nowait()
    assert ok is False and "not a dict" in msg


def test_window_caches_parsed_data_and_skips_idle_redraws(tmp_path, monkeypatch):
    """Tier 2: Window parses series/map once per self.data object (even across repeated hover/view calls), invalidates
    on direct w.data reassignment, and skips redraw() on idle ticks when plot data did not change (even with NaN)."""
    import queue

    calls = {"series": 0, "map": 0, "redraw": 0}
    orig_series, orig_map = V.series_of, V.map_of
    monkeypatch.setattr(V, "series_of", lambda d: (calls.__setitem__("series", calls["series"] + 1), orig_series(d))[1])
    monkeypatch.setattr(V, "map_of", lambda d: (calls.__setitem__("map", calls["map"] + 1), orig_map(d))[1])
    monkeypatch.setattr(V.threading, "Thread", lambda *a, **kw: type("T", (), {"start": lambda self: None})())

    class _Lbl:
        def __init__(self):
            self.text = ""

        def configure(self, **kw):
            if "text" in kw:
                self.text = kw["text"]

    class _Root:
        def after(self, ms, fn):
            return None

    w = object.__new__(V.Window)
    w.tool, w.folder, w.every_s = "fakt", tmp_path, 1.0
    w.data, w.error, w.busy, w.done = None, None, True, False
    w._inbox = queue.SimpleQueue()
    w._parsed_for, w._parsed_all, w._parsed_map = object(), [], None
    w._drawn_key, w._suppress_redraw = None, False
    w.zoom, w.hidden, w.mode = None, set(), "series"
    w.head, w.line, w.footer, w.root = _Lbl(), _Lbl(), _Lbl(), _Root()
    w.running, w.footer_text, w.versions_at = {"labt": V.__version__}, "", time.monotonic()
    w.collect = lambda: TWO

    def fake_redraw():
        calls["redraw"] += 1
        w._drawn_key = w._plot_key()
    w.redraw = fake_redraw

    # First arrival draws once; repeated series()/view() calls hit the parsed cache
    w._inbox.put((True, TWO))
    w.tick()
    assert calls["redraw"] == 1 and calls["series"] == 1 and calls["map"] == 1
    for _ in range(5):
        w.series()
        w.view()
    assert calls["series"] == 1 and calls["map"] == 1

    # Same dict object returned again: O(1) skip
    w.busy = True
    w._inbox.put((True, TWO))
    w.tick()
    assert calls["redraw"] == 1 and calls["series"] == 1

    # New dict with identical plot data (including NaN!) and a new timestamp: updates line, skips redraw
    same_plot = dict(TWO, time="12:32:00")
    w.busy = True
    w._inbox.put((True, same_plot))
    w.tick()
    assert calls["redraw"] == 1 and w.line.text.startswith("12:32:00")

    # Different plot data triggers redraw
    changed = dict(TWO, series=[{"name": "reference", "x": [300, 400, 500], "y": [1.0, 2.5, 1.5]}])
    w.busy = True
    w._inbox.put((True, changed))
    w.tick()
    assert calls["redraw"] == 2

    # Direct w.data = map assignment (as tests do) invalidates the cache immediately
    w.data = _map(4)
    assert w.map() is not None and w.map() is w.map()
    prev_map = calls["map"]
    w.view()
    assert calls["map"] == prev_map


def test_zoom_by_a_box_and_by_the_wheel_on_an_axis():
    v = (400, 800, 0, 1)
    w, h = 600, 400
    px, py, _, _ = V.to_px(v, w, h)
    z = V.zoom_box(v, w, h, (px(500), py(0.8)), (px(600), py(0.2)))
    assert [round(a, 6) for a in z] == [500, 600, 0.2, 0.8]
    assert V.zoom_box(v, w, h, (100, 100), (104, 300)) is None                         # a click, not a box
    x_only = V.zoom_wheel(v, w, h, px(600), h - 10, closer=True)                      # under the plot: x
    assert x_only[2:] == (0, 1) and x_only[1] - x_only[0] == pytest.approx(320)
    y_only = V.zoom_wheel(v, w, h, 10, py(0.5), closer=True)                          # left of it: y
    assert y_only[:2] == (400, 800) and y_only[3] - y_only[2] == pytest.approx(0.8)
    both = V.zoom_wheel(v, w, h, px(600), py(0.5), closer=False)
    assert both[1] - both[0] == pytest.approx(500) and both[3] - both[2] == pytest.approx(1.25)


def test_a_zoom_stays_while_a_scan_is_live_and_hidden_series_go():
    """New points arrive within the zoom or outside it; the zoom is the person's until Reset."""
    z = (500, 560, 0, 1)
    grown = dict(PEAKY, live=True)
    ops = V.layout(grown, 600, 400, view=z)
    assert [o[3] for o in ops if o[0] == "text" and o[4] == "n"][0] == "500.0"          # the axes are the zoom's
    line = [o for o in ops if o[0] == "line"][0][1]
    assert len(line) // 2 == 121 + 2                                                   # the points in it, one beyond each side
    only_a = V.layout(PEAKY, 600, 400, hidden={"blank"})
    assert len([o for o in only_a if o[0] == "line"]) == 1
    assert not any(o[0] == "text" and o[3] == "blank" for o in only_a)                 # no legend for one series


@needs_display
def test_the_window_s_tools_with_the_mouse(tmp_path):                 # pragma: no cover - needs a display
    w = V.Window("fakt", lambda: PEAKY, tmp_path, every_s=0.1)
    try:
        w.root.geometry("800x700+0+0")
        w.data = PEAKY
        w.root.update()
        c = w.canvas
        cw, ch = w.size()
        px, py, _, _ = V.to_px(w.view(), cw, ch)

        def click(x, y):
            c.event_generate("<ButtonPress-1>", x=int(x), y=int(y))
            c.event_generate("<ButtonRelease-1>", x=int(x), y=int(y))
            w.root.update()
        c.event_generate("<Motion>", x=int(px(520)), y=int(py(0.5)))
        w.root.update()
        hover = [c.itemcget(i, "text") for i in c.find_withtag("hover") if c.type(i) == "text"]
        assert hover == ["A: 520 nm  ·  0.9 A", "blank: 520 nm  ·  0.062 A"]
        click(px(520), py(0.9))
        time.sleep(V.DOUBLE_S + 0.05)
        click(px(610), py(0.4))
        assert [m["x"] for m in w.marks] == [520, 610] and w.delta.cget("text").startswith("#1 → #2:  Δx 90 nm")
        w.threshold.set("0.3")
        w.root.update()
        assert w.peaks_label.cget("text").splitlines() == ["A  520  0.9", "A  610  0.4"]
        c.event_generate("<ButtonPress-1>", x=int(px(500)), y=int(py(0.8)))
        c.event_generate("<B1-Motion>", x=int(px(560)), y=int(py(0.2)))
        c.event_generate("<ButtonRelease-1>", x=int(px(560)), y=int(py(0.2)))
        w.root.update()
        assert 499 < w.zoom[0] < w.zoom[1] < 561 and w.peaks_label.cget("text").splitlines() == ["A  520  0.9"]
        w.data = dict(PEAKY, live=True)                                   # the next answer: the zoom stays
        w.redraw()
        assert w.zoom is not None
        before = list(w.marks)
        time.sleep(V.DOUBLE_S + 0.05)
        click(px(700), py(0.5))
        click(px(700), py(0.5))                                            # a double click: reset, no new mark
        assert w.zoom is None and w.marks == before
        w.toggle("blank")
        assert [s["name"] for s in w.series()] == ["A"] and len(w.legend.winfo_children()) == 2
        w.clear()
        assert w.marks == [] and w.delta.cget("text") == V.NO_MARKS
        c.event_generate("<Button-4>", x=int(px(600)), y=ch - 10)        # the wheel on the x axis
        w.root.update()
        assert w.zoom is not None and w.zoom[2:] == V.full_view(w.series())[2:]
    finally:
        w.close()


# ---- which installation a window runs (duettat at the Duetta, 2026-12-17: an old window outlived the update)
def test_the_installed_versions_and_the_footer_s_note(tmp_path, monkeypatch):
    import importlib
    import sys
    pkg = tmp_path / "fakepkg"
    pkg.mkdir()
    (pkg / "__init__.py").write_text('__version__ = "2026.01.01.1"\n', encoding="utf-8")
    (pkg / "viewer.py").write_text("def collect():\n    return {}\n", encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    collect = importlib.import_module("fakepkg.viewer").collect
    try:
        running = V.versions_running("fakt", collect)
        assert running == {"labt": V.__version__, "fakt": "2026.01.01.1"}
        assert V.versions_installed("fakt", collect) == running and V.stale_note(running, running) == ""
        (pkg / "__init__.py").write_text('__version__ = "2026.01.02.1"\n', encoding="utf-8")   # the setup updated it
        note = V.stale_note(running, V.versions_installed("fakt", collect))
        assert note == "fakt 2026.01.02.1 is installed: close and reopen this window"
        both = V.stale_note(running, {"labt": "2099.01.01.1", "fakt": "2026.01.02.1"})
        assert both == "labt 2099.01.01.1 and fakt 2026.01.02.1 are installed: close and reopen this window"
        assert V.stale_note(running, {"labt": None, "fakt": None}) == ""                  # unreadable: nothing said
    finally:
        sys.modules.pop("fakepkg.viewer", None)
        sys.modules.pop("fakepkg", None)
    assert V.disk_version(tmp_path / "none.py") is None
    assert V.versions_running("fakt", dict) == {"labt": V.__version__}                    # no translator package


def test_same_installation_by_the_open_window_s_record():
    mine = {"labt": "2026.12.17.7", "duettat": "2026.12.17.10"}
    assert V.same_installation({"versions": dict(mine)}, mine)
    assert not V.same_installation({"versions": {"labt": "2026.12.17.4", "duettat": "2026.12.17.6"}}, mine)
    assert not V.same_installation({"version": "2026.12.17.4"}, mine)                     # a window from before this
    assert V.same_installation({"version": "2026.12.17.7"}, {"labt": "2026.12.17.7"})


class _NoWindow:
    """main()'s window, for tests without a display."""
    opened = []

    def __init__(self, tool, collect, folder, title="", every_s=1.0):
        self.opened.append(folder)

    def run(self, close_after=None):
        return 0


class _NoLife:
    def watch_exit(self):
        pass


def _old_window(tmp_path, versions):
    """Another process standing for a window left open from before an update, and its record."""
    import subprocess
    import sys
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    for _ in range(50):
        if V.procs.started_at(p.pid):
            break
        time.sleep(0.05)
    V.store.write_json(tmp_path / V.RECORD, {"pid": p.pid, "pid_started": V.procs.started_at(p.pid),
                                             "time": time.time(), **versions})
    return p


def test_a_view_from_another_installation_replaces_the_open_one(tmp_path, monkeypatch):
    import sys
    import types
    monkeypatch.setattr(V, "Window", _NoWindow)
    monkeypatch.setattr(V, "REPLACE_WAIT_S", 0.5)
    monkeypatch.setitem(sys.modules, "tkinter", sys.modules.get("tkinter") or types.ModuleType("tkinter"))
    old = _old_window(tmp_path, {"version": "2026.12.17.4"})               # labt 2026.12.17.4's: no "versions"
    try:
        assert V.main("fakt", lambda: {}, tmp_path, lifecycle=_NoLife()) == 0
        assert old.wait(10) is not None and _NoWindow.opened[-1] == tmp_path   # ended (it read no request), then ours
        assert not (tmp_path / V.CLOSE).exists() and not (tmp_path / V.RECORD).exists()
    finally:
        old.kill()


def test_a_view_of_the_same_installation_brings_the_open_one_forward(tmp_path, monkeypatch):
    monkeypatch.setattr(V, "Window", _NoWindow)
    collect = lambda: {}                                                    # noqa: E731
    old = _old_window(tmp_path, {"version": V.__version__, "versions": V.versions_running("fakt", collect)})
    try:
        n = len(_NoWindow.opened)
        assert V.main("fakt", collect, tmp_path, lifecycle=_NoLife()) == 1
        assert old.poll() is None and (tmp_path / V.RAISE).exists() and len(_NoWindow.opened) == n
    finally:
        old.kill()


@needs_display
def test_an_open_window_closes_when_asked_and_says_a_newer_install(tmp_path, monkeypatch):   # pragma: no cover
    monkeypatch.setattr(V, "versions_installed", lambda tool, collect: {"labt": "2099.01.01.1"})
    w = V.Window("fakt", lambda: TWO, tmp_path, every_s=0.1)
    seen = {}

    def ask():
        seen["footer"] = (w.footer.cget("text"), str(w.footer.cget("fg")))
        V.store.write_json(tmp_path / V.CLOSE, {"pid": 1})
    w.root.after(600, ask)
    w.root.after(5000, w.close)                                             # a guard: the test fails, it does not hang
    t0 = time.monotonic()
    w.run()
    assert time.monotonic() - t0 < 3 and not (tmp_path / V.CLOSE).exists()
    assert seen["footer"] == ("labt 2099.01.01.1 is installed: close and reopen this window", "#b00020")


@needs_display
def test_the_setup_s_request_to_end_closes_a_view_window(tmp_path):     # pragma: no cover - needs a display
    """duettat's first proposal (2026-12-17): the setup's end of the translator's processes ends the view window
    too. The end script ends every process of the installation's Python; the window also reads labt's request to end
    (lifecycle), also when the translator gave none."""
    import subprocess
    import sys
    code = ("import sys, time; from lab_translator import viewer as V; from lab_translator.lifecycle import Lifecycle;"
            f"sys.exit(V.main('fakt', lambda: {{}}, {str(tmp_path / 'home')!r}, every_s=0.2,"
            f" lifecycle=Lifecycle('fakt', prefix={str(tmp_path)!r})))")
    p = subprocess.Popen([sys.executable, "-c", code])
    try:
        for _ in range(100):
            if (tmp_path / "home" / V.RECORD).exists():
                break
            time.sleep(0.05)
        assert p.poll() is None, "the window did not open"
        time.sleep(0.3)
        (tmp_path / "fakt-exit").write_text(str(time.time()), encoding="utf-8")     # what <tool>-end.ps1 writes
        assert p.wait(10) == 0
    finally:
        p.kill()


# ---- a map (2026.12.17.8: duettat's EEMs, ls6t's maps), as the plot page's
def _map(rows=None):
    from test_plotpage import EEM, EM, EX
    z = EEM if rows is None else [r if i < rows else [None] * len(EM) for i, r in enumerate(EEM)]
    return {"kind": "map", "title": "sample 1: EEM", "unit": "counts", "x_label": "emission (nm)",
            "y_label": "excitation (nm)", "x": EM, "y": EX, "z": z, "points": 0, "expected": None, "live": False}


def test_a_map_follows_the_contract():
    assert V.problems(_map()) == []                                         # no "series" for a map
    bad = V.problems(dict(_map(), z=[[1, 2]]))
    assert len(bad) == 1 and bad[0].startswith("the map: z has 1 rows")
    assert V.problems(dict(_map(), kind="surface"))[0] == "'kind' is 'surface': \"map\", or none for series"
    assert V.map_of(_map()) is not None and V.map_of(LIVE) is None and V.map_of(dict(_map(), x=[1])) is None


def test_the_map_s_image_colours_and_words():
    from lab_translator import mapdata as M
    d = _map()
    m = V.map_of(d)
    lo, hi = V.map_range(m)
    assert (lo, hi) == M.auto_range(m) and V.map_range(m, "100", "5000") == (100, 5000)
    assert V.map_range(m, "0", "5000", log=True) == M.auto_range(m, log=True)     # 0 cannot start a log scale
    assert V.map_range(m, "x", "") == (lo, hi)
    x, y, pw, ph, ppm = V.map_ppm(m, M.full_view(m), 760, 420, lo, hi)
    head = b"P6 %d %d 255\n" % (pw, ph)
    assert ppm.startswith(head) and len(ppm) == len(head) + 3 * pw * ph
    assert (x, y) == V.map_margins(760)[0::2] and pw == 760 - 76 - 104
    px, py, _, _ = V.to_px(M.full_view(m), 760, 420, V.map_margins(760))

    def pixel(xv, yv):
        k = 3 * (int(py(yv) - y) * pw + int(px(xv) - x))
        return "#" + ppm[len(head) + k:len(head) + k + 3].hex()
    i, j = M.nearest_cell(m, 450, 350)
    assert pixel(450, 350) == M.colour(M.norm(m["z"][i][j], lo, hi))              # the cell's colour
    assert pixel(300, 590) == M.NO_VALUE                                          # no value: grey
    ops = V.map_layout(d, 760, 420, lo=lo, hi=hi, n_contours=8)
    assert ops[0][0] == "ppm" and [o[0] for o in ops].count("line") == len(M.contours(m, M.levels(lo, hi, 8)))
    texts = [o[3] for o in ops if o[0] == "text"]
    assert "emission (nm)" in texts and "excitation (nm)" in texts and "counts" in texts and V.sig(hi) in texts
    assert V.map_readout(d, m, 450, 350) == "emission (nm) 449.75 · excitation (nm) 350 · 9999.31 counts"
    assert V.map_readout(d, m, 300, 590).endswith("no value")
    from lab_translator import plotpage
    for words in (V.COLOUR_SCALE, V.AUTO, V.LOG, V.CONTOURS, V.MAP_HINT, V.RESET):
        assert words in plotpage.PAGE_MAP, words                                   # the plot page's words
    assert V.map_layout({"kind": "map"}, 600, 400)[0][3] == V.NO_DATA


@needs_display
def test_the_window_draws_a_map_with_its_tools(tmp_path):                 # pragma: no cover - needs a display
    from lab_translator import mapdata as M
    state = {"rows": 10}

    def collect():                                                            # a live EEM: a row more each answer
        state["rows"] += 1
        return dict(_map(state["rows"]), live=True)
    w = V.Window("fakt", collect, tmp_path, every_s=0.1)
    try:
        w.root.geometry("860x700+0+0")
        w.data = _map(12)
        w.root.update()
        w.redraw()
        assert w.mode == "map" and not w.cols.winfo_ismapped() and w.map_bar.winfo_ismapped()
        assert any(w.canvas.type(i) == "image" for i in w.canvas.find_all())
        cw, ch = w.size()
        mg = w.margins()
        px, py, _, _ = V.to_px(w.view(), cw, ch, mg)
        w.canvas.event_generate("<Motion>", x=int(px(450)), y=int(py(350)))
        w.root.update()
        hover = [w.canvas.itemcget(i, "text") for i in w.canvas.find_withtag("hover") if w.canvas.type(i) == "text"]
        assert len(hover) == 1 and " · excitation (nm) 350 · " in hover[0] and hover[0].endswith("counts")
        w.canvas.event_generate("<ButtonPress-1>", x=int(px(400)), y=int(py(300)))
        w.canvas.event_generate("<B1-Motion>", x=int(px(500)), y=int(py(330)))
        w.canvas.event_generate("<ButtonRelease-1>", x=int(px(500)), y=int(py(330)))
        w.root.update()
        assert 399 < w.zoom[0] < w.zoom[1] < 501 and 299 < w.zoom[2] < w.zoom[3] < 331
        w.data = _map(20)                                                       # the next rows: the zoom stays
        w.redraw()
        assert w.zoom is not None
        w.auto()
        lo, hi = float(w.lo.get()), float(w.hi.get())
        r = M.auto_range(V.map_of(w.data), w.zoom)
        assert (lo, hi) == (float(V.sig(r[0])), float(V.sig(r[1])))             # Auto: what is shown
        w.log.set(True)
        w._log_changed()
        assert w.lo.get() == "" and w.map_range()[0] > 0
        w.contours.set(True)
        w.redraw()
        assert any(w.canvas.type(i) == "line" for i in w.canvas.find_withtag("plot"))
        w.reset()
        assert w.zoom is None
        w.data = LIVE                                                           # series again: their tools back
        w.redraw()
        w.root.update()
        assert w.mode == "series" and w.cols.winfo_ismapped() and not w.map_bar.winfo_ismapped()
    finally:
        w.close()
