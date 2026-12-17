"""viewer.py: the view window, the instrument's data drawn live, beside the session window (`<tool> view`, Start >
<tool> > <tool> view). duettat's request (2026-12-17), for every translator: as ls6t's status window draws its latest
Raman spectrum (`ls6t ui`), duettat its absorbance spectrum point by point while it is measured, phnt, ftirt and
instront their own data. The window is labt's; the data is the translator's.

Top to bottom: a heading (the data's title), one line under it (when, how many points, whether it is being measured,
the translator's note, the file), a canvas. Each second the window calls the translator's `collect()` and draws what
it returns: axes from the data (5 ticks on x, 3 on y), each series a line in its own colour (a single point a dot),
with its name in the corner when there are several, the unit by the y axis, the x label under the x axis; "no data
yet" without series. A `collect()` that raises: its message on the line, the last drawing kept.

**The contract**, `collect() -> dict`:

    {"title": str, "unit": str (y), "x_label": str (default "nm"),
     "series": [{"name": str, "x": [float], "y": [float]}, ...],
     "points": int, "expected": int | None, "live": bool, "time": "HH:MM:SS", "note": str?, "file": str?}

"live" with "expected": the line says "n of N points (measuring)". **collect() reads files only**, never the
instrument or its software (as the session window's `Panel.view()`): the data a request writes, a record the bridge
keeps. It runs in the view window's own process, never the session window's, and in a thread of its own there, so a
slow `collect()` slows neither the session nor the window's redrawing.

One window per account and folder (`<folder>/viewer.json`): a second `<tool> view` brings the first to the front.
The plot page's tools (lab_translator.plotpage; 2026.12.17.5, duettat's request), with the same behaviour and words:
a readout of the nearest point per series on a crosshair; zoom (drag a box; the wheel on an axis zooms it, in the plot
both) and Reset zoom (or a double click), a zoom kept while a scan is live until Reset; marks (a click marks the
nearest point; the last two give Δx, Δy and y2/y1; Clear marks); peaks (the local maxima above a threshold typed in,
in the shown range: a list, not a fit); the series toggled from the legend. All of it on what collect() gave: read
only, as the rest.

`check()` is `<tool> view --check`: tkinter loads, a window can be made, and `collect()` answers to the contract.
`layout()` is what the canvas shows, as drawing steps, tested without a display.
"""
from __future__ import annotations

import math
import os
import re
import sys
import threading
import time
from pathlib import Path

from . import __version__, procs, store

EVERY_S = 1.0
MAX_DRAWN = 2000                     # points drawn per series (every n-th beyond that)
X_TICKS, Y_TICKS = 5, 3
COLOURS = ("#1f5fbf", "#c62828", "#2e7d32", "#8e24aa", "#ef6c00", "#00838f")
INK, FRAME, GREY = "#444", "#bbb", "#888"
RECORD, RAISE, CLOSE = "viewer.json", "viewer_raise", "viewer_close"
REPLACE_WAIT_S = 4.0                 # a window asked to close (another installation's) has this long before it is ended
VERSION_EVERY_S = 5.0                # how often an open window looks at the versions installed
NO_DATA = "no data yet"


# ==================================================================== the data: the contract, checked and cleaned
def _num(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def series_of(data: dict) -> list[dict]:
    """The series to draw: [{"name", "x", "y"}] with x and y paired, finite numbers only (a NaN, an inf or a missing
    reading left out), series with no point left out."""
    out = []
    for i, s in enumerate((data or {}).get("series") or []):
        if not isinstance(s, dict):
            continue
        xs, ys = [], []
        for a, b in zip(s.get("x") or [], s.get("y") or []):
            a, b = _num(a), _num(b)
            if a is not None and b is not None:
                xs.append(a)
                ys.append(b)
        if xs:
            out.append({"name": str(s.get("name") or f"series {i + 1}"), "x": xs, "y": ys})
    return out


def problems(data) -> list[str]:
    """What in collect()'s answer does not follow the contract (empty when it does): for the translator's tests and
    `<tool> view --check`."""
    if not isinstance(data, dict):
        return [f"collect() gave {type(data).__name__}, not a dict"]
    out = []
    for k, kind in (("title", str), ("series", list), ("points", int), ("live", bool)):
        if k not in data:
            out.append(f"no {k!r}")
        elif not isinstance(data[k], kind) or (kind is int and isinstance(data[k], bool)):
            out.append(f"{k!r} is {type(data[k]).__name__}, not {kind.__name__}")
    for k in ("unit", "x_label", "time", "note", "file"):
        if data.get(k) is not None and not isinstance(data[k], str):
            out.append(f"{k!r} is {type(data[k]).__name__}, not str")
    if data.get("expected") is not None and (not isinstance(data["expected"], int) or isinstance(data["expected"], bool)):
        out.append(f"'expected' is {type(data['expected']).__name__}, not int or None")
    for i, s in enumerate(data["series"] if isinstance(data.get("series"), list) else []):
        if not isinstance(s, dict):
            out.append(f"series[{i}] is not a dict")
            continue
        for k in ("x", "y"):
            if not isinstance(s.get(k), (list, tuple)):
                out.append(f"series[{i}] has no list {k!r}")
        if isinstance(s.get("x"), (list, tuple)) and isinstance(s.get("y"), (list, tuple)) \
                and len(s["x"]) != len(s["y"]):
            out.append(f"series[{i}]: {len(s['x'])} x and {len(s['y'])} y")
    return out


# ==================================================================== what the window shows (no display needed)
def heading(data: dict | None) -> str:
    return str((data or {}).get("title") or NO_DATA)


def status_line(data: dict | None, error: str | None = None) -> str:
    """The line under the heading: the error when collect() failed, else when, how many points, the note, the file."""
    if error:
        return f"could not read the data: {error} (the last drawing is kept)"
    d = data or {}
    parts = []
    if d.get("time"):
        parts.append(str(d["time"]))
    n, exp = d.get("points"), d.get("expected")
    if d.get("live"):
        parts.append(f"{n or 0} of {exp} points (measuring)" if exp else f"{n or 0} points (measuring)")
    elif n:
        parts.append(f"{n} points")
    if d.get("note"):
        parts.append(str(d["note"]))
    if d.get("file"):
        parts.append(str(d["file"]).replace("\\", "/").rstrip("/").rsplit("/", 1)[-1])   # a Windows path too
    return " · ".join(parts)


def ticks(lo: float, hi: float, n: int) -> list[float]:
    """n values from lo to hi, evenly spaced, both ends included."""
    if n < 2 or hi == lo:
        return [lo]
    return [lo + k * (hi - lo) / (n - 1) for k in range(n)]


def tick_text(v: float, span: float) -> str:
    """A tick's number with as many decimals as the axis's span needs (400 nm: 0; 0.12 A: 3), no "-0"."""
    span = abs(span) or abs(v) or 1.0
    nd = max(0, min(6, 2 - int(math.floor(math.log10(span)))))
    t = f"{v:.{nd}f}"
    return "0" if t.strip("-0.") == "" else t


def _range(vals: list[float]) -> tuple[float, float]:
    lo, hi = min(vals), max(vals)
    if hi == lo:                                   # one value: a little room around it
        pad = abs(lo) * 0.05 or 0.5
        lo, hi = lo - pad, hi + pad
    return lo, hi


# ==================================================================== the tools: the plot page's, on the canvas
# The same behaviour and words as lab_translator.plotpage (duettat 2026-12-17, Nicola: "some commands for zoom,
# checking on peak position and heights"), so a person who learnt one knows the other: a readout of the nearest point
# per series on a crosshair; zoom (drag a box; the wheel on an axis zooms it, in the plot both) and Reset (or a double
# click); marks (a click marks the nearest point; the last two give Δx, Δy and y2/y1; Clear); peaks above a threshold
# (a list, not a fit); the series toggled from the legend. A zoom stays while a scan is live, until Reset.
L, R, T, B = 68, 16, 24, 40                  # the plot's margins on the canvas
HINT = ("Hover: the nearest point of each series. Click: mark the nearest point. Drag: zoom to a box. "
        "Wheel on an axis: zoom it.")
RESET, CLEAR = "Reset zoom", "Clear marks"
PEAKS_ABOVE, PEAKS_AFTER = "Local maxima above", "in the shown range: a list, not a fit."
NO_MARKS, ONE_MARK, NO_PEAKS = "none: click the plot", "one more mark gives Δx, Δy and y2/y1", "none above it here"
MAX_PEAKS = 50
CLICK_PX, DOUBLE_S = 6, 0.4


def sig(v: float) -> str:
    """A value as the plot page writes it: 6 significant digits, exponential beyond 1e5 or under 1e-3."""
    if v == 0:
        return "0"
    if abs(v) >= 1e5 or abs(v) < 1e-3:
        m, e = f"{v:.4e}".split("e")
        return f"{m}e{int(e):+d}"
    return f"{v:.6g}"


def x_text(v: float, x_label: str) -> str:
    """x with its label: "520 nm" for a short unit, else "time (s) 1.5" (the plot page's)."""
    if x_label and len(x_label) <= 4 and " " not in x_label:
        return f"{sig(v)} {x_label}"
    return f"{x_label + ' ' if x_label else ''}{sig(v)}"


def shown(ser: list[dict], hidden=()) -> list[dict]:
    """The series not hidden from the legend, each with its colour (by its place among all, as the page)."""
    return [dict(s, colour=COLOURS[i % len(COLOURS)]) for i, s in enumerate(ser) if s["name"] not in hidden]


def full_view(ser: list[dict]) -> tuple | None:
    """(x0, x1, y0, y1) of every point shown, or None without any."""
    if not ser:
        return None
    x0, x1 = _range([v for s in ser for v in s["x"]])
    y0, y1 = _range([v for s in ser for v in s["y"]])
    return x0, x1, y0, y1


def to_px(view: tuple, w: int, h: int):
    """The view's transform: (px(x), py(y), ix(px), iy(py))."""
    x0, x1, y0, y1 = view
    sx, sy = (w - L - R) / (x1 - x0), (h - T - B) / (y1 - y0)
    return (lambda x: L + (x - x0) * sx, lambda y: h - B - (y - y0) * sy,
            lambda p: x0 + (p - L) / sx, lambda p: y0 + (h - B - p) / sy)


def in_plot(qx: float, qy: float, w: int, h: int) -> bool:
    return L <= qx <= w - R and T <= qy <= h - B


def nearest(s: dict, x: float) -> int:
    """The index of the point of series s nearest to x."""
    xs = s["x"]
    if all(xs[i] <= xs[i + 1] for i in range(len(xs) - 1)):
        import bisect
        j = bisect.bisect_left(xs, x)
        if j <= 0:
            return 0
        if j >= len(xs):
            return len(xs) - 1
        return j if xs[j] - x < x - xs[j - 1] else j - 1
    return min(range(len(xs)), key=lambda i: abs(xs[i] - x))


def readout(ser: list[dict], x: float, x_label: str, unit: str) -> list[tuple]:
    """The hover's lines: (text, colour, x, y) of each shown series' nearest point."""
    out = []
    for s in ser:
        j = nearest(s, x)
        name = f"{s['name']}: " if len(ser) > 1 else ""
        out.append((f"{name}{x_text(s['x'][j], x_label)}  ·  {sig(s['y'][j])}{' ' + unit if unit else ''}",
                    s.get("colour", INK), s["x"][j], s["y"][j]))
    return out


def mark_at(ser: list[dict], view: tuple, w: int, h: int, qx: float, qy: float) -> dict | None:
    """The point nearest to the click on the canvas, among the shown points in the view's x range."""
    px, py, _, _ = to_px(view, w, h)
    best = None
    for s in ser:
        for x, y in zip(s["x"], s["y"]):
            if view[0] <= x <= view[1]:
                d = (px(x) - qx) ** 2 + (py(y) - qy) ** 2
                if best is None or d < best[0]:
                    best = (d, {"series": s["name"], "colour": s.get("colour", INK), "x": x, "y": y})
    return best[1] if best else None


def marks_text(marks: list[dict], x_label: str, unit: str, many: bool) -> tuple[list[str], str]:
    """The marks' rows and the line under them (the plot page's words)."""
    rows = [f"#{i + 1}  {m['series'] + '  ' if many else ''}{sig(m['x'])}  {sig(m['y'])}" for i, m in enumerate(marks)]
    if len(marks) >= 2:
        a, b = marks[-2], marks[-1]
        d = (f"#{len(marks) - 1} → #{len(marks)}:  Δx {sig(b['x'] - a['x'])}{' ' + x_label if x_label else ''}"
             f"  ·  Δy {sig(b['y'] - a['y'])}{' ' + unit if unit else ''}"
             + (f"  ·  y2/y1 {sig(b['y'] / a['y'])}" if a["y"] != 0 else ""))
    else:
        d = ONE_MARK if marks else NO_MARKS
    return rows, d


def peaks(ser: list[dict], threshold, view: tuple | None) -> list[dict]:
    """The local maxima at or above threshold in the view's x range, the highest first (at most MAX_PEAKS): a list,
    not a fit. Series whose x does not rise are left out (as the page)."""
    try:
        t = float(threshold)
    except (TypeError, ValueError):
        return []
    if not math.isfinite(t) or view is None:
        return []
    out = []
    for s in ser:
        xs, ys = s["x"], s["y"]
        if any(xs[i] > xs[i + 1] for i in range(len(xs) - 1)):
            continue
        for j in range(1, len(xs) - 1):
            if ys[j] >= t and ys[j] > ys[j - 1] and ys[j] >= ys[j + 1] and view[0] <= xs[j] <= view[1]:
                out.append({"series": s["name"], "colour": s.get("colour", INK), "x": xs[j], "y": ys[j]})
    return sorted(out, key=lambda k: -k["y"])[:MAX_PEAKS]


def peaks_text(found: list[dict], threshold, many: bool) -> list[str]:
    if not found:
        return [NO_PEAKS] if str(threshold or "").strip() else []
    return [f"{k['series'] + '  ' if many else ''}{sig(k['x'])}  {sig(k['y'])}" for k in found]


def zoom_box(view: tuple, w: int, h: int, a: tuple, b: tuple) -> tuple | None:
    """The view of a box dragged from a to b (canvas pixels), or None for a box too small (a click)."""
    if abs(a[0] - b[0]) <= CLICK_PX or abs(a[1] - b[1]) <= CLICK_PX:
        return None
    _, _, ix, iy = to_px(view, w, h)
    return (ix(min(a[0], b[0])), ix(max(a[0], b[0])), iy(max(a[1], b[1])), iy(min(a[1], b[1])))


def zoom_wheel(view: tuple, w: int, h: int, qx: float, qy: float, closer: bool) -> tuple:
    """The wheel at (qx, qy): on the x axis (under the plot) x only, on the y axis (left of it) y only, in the plot
    both; about the point under the mouse."""
    f = 0.8 if closer else 1.25
    _, _, ix, iy = to_px(view, w, h)
    cx, cy = ix(min(max(qx, L), w - R)), iy(min(max(qy, T), h - B))
    x0, x1, y0, y1 = view
    if qx >= L:
        x0, x1 = cx - (cx - x0) * f, cx + (x1 - cx) * f
    if qy <= h - B:
        y0, y1 = cy - (cy - y0) * f, cy + (y1 - cy) * f
    return x0, x1, y0, y1


def layout(data: dict | None, w: int, h: int, view: tuple | None = None, hidden=(), marks=(),
           found=()) -> list[tuple]:
    """The canvas as drawing steps: ("rect", x0, y0, x1, y1, outline, fill), ("line", [x, y, ...], colour),
    ("dot", x, y, colour), ("ring", x, y, colour), ("tri", x, y, colour), ("text", x, y, text, anchor, colour).
    view: a zoom (x0, x1, y0, y1), else the whole of the shown series; hidden: series names; marks and found
    (peaks): as mark_at and peaks give them. w and h: the canvas's size."""
    d = data or {}
    w, h = max(int(w), 120), max(int(h), 90)
    ser = series_of(d)
    if not ser:
        return [("text", w / 2, h / 2, NO_DATA, "center", GREY)]
    on = shown(ser, hidden)
    view = view or full_view(on) or full_view(shown(ser))
    x0, x1, y0, y1 = view
    px, py, _, _ = to_px(view, w, h)
    ops: list[tuple] = []
    for s in on:
        n = len(s["x"])
        inside = [j for j in range(n) if x0 <= s["x"][j] <= x1]
        if inside:                                                   # one point beyond each side: the line reaches
            lo, hi = max(inside[0] - 1, 0), min(inside[-1] + 1, n - 1)   # the frame
        else:
            lo, hi = 0, n - 1
        step = max(1, math.ceil((hi - lo + 1) / MAX_DRAWN))
        idx = list(range(lo, hi + 1, step))
        if idx[-1] != hi:
            idx.append(hi)                                           # the newest point always drawn (live)
        if len(idx) == 1:
            ops.append(("dot", px(s["x"][idx[0]]), py(s["y"][idx[0]]), s["colour"]))
        else:
            pts = []
            for j in idx:
                pts += [px(s["x"][j]), py(s["y"][j])]
            ops.append(("line", pts, s["colour"]))
    for k in found:
        ops.append(("tri", px(k["x"]), py(k["y"]) - 4, k["colour"]))
    for i, m in enumerate(marks):
        ops.append(("ring", px(m["x"]), py(m["y"]), "#000"))
        ops.append(("text", px(m["x"]) + 7, py(m["y"]) - 7, f"#{i + 1} {sig(m['x'])}, {sig(m['y'])}", "sw", "#000"))
    # what lies outside the plot is covered (Tk's canvas does not clip): zoomed lines stop at the frame
    ops += [("rect", 0, 0, w, T, "", "white"), ("rect", 0, h - B, w, h, "", "white"),
            ("rect", 0, 0, L, h, "", "white"), ("rect", w - R, 0, w, h, "", "white"),
            ("rect", L, T, w - R, h - B, FRAME, "")]
    for v in ticks(x0, x1, X_TICKS):
        ops.append(("text", px(v), h - B + 6, tick_text(v, x1 - x0), "n", INK))
    for v in ticks(y0, y1, Y_TICKS):
        ops.append(("text", L - 6, py(v), tick_text(v, y1 - y0), "e", INK))
    if d.get("unit"):
        ops.append(("text", L - 6, T - 6, str(d["unit"]), "se", INK))          # by the y axis, at its top
    ops.append(("text", (L + w - R) / 2, h - 4, str(d.get("x_label") or "nm"), "s", INK))
    if len(on) > 1:                                                  # the names, in the top-right corner
        for i, s in enumerate(on):
            ops.append(("text", w - R - 6, T + 6 + 15 * i, s["name"], "ne", s["colour"]))
    return ops


# ==================================================================== one window per account and folder
def _record(folder) -> Path:
    return Path(folder) / RECORD


def other(folder) -> dict | None:
    """A view window already open for this folder (its record, its process alive), or None."""
    rec = store.read_json(_record(folder))
    if rec and rec.get("pid") != os.getpid() and procs.record_alive(rec, "time"):
        return rec
    return None


def _claim(folder, versions: dict | None = None) -> None:
    Path(folder).mkdir(parents=True, exist_ok=True)
    store.write_json(_record(folder), {"pid": os.getpid(), "pid_started": procs.started_at(), "time": time.time(),
                                       "version": __version__, "versions": versions or {"labt": __version__}})


def _release(folder) -> None:
    try:
        if store.read_json(_record(folder)).get("pid") == os.getpid():
            _record(folder).unlink()
    except OSError:
        pass


def _raise_asked(folder) -> bool:
    p = Path(folder) / RAISE
    if not p.exists():
        return False
    try:
        p.unlink()
    except OSError:
        pass
    return True


# ==================================================================== which installation a window runs
# duettat at the Duetta (2026-12-17): after the setup's update, `duettat view` brought forward the window left open
# from before, still labt 2026.12.17.4's, without the tools 2026.12.17.5 added. A window knows the versions it loaded
# and reads the installed ones from their files: the footer says when they differ, and a `<tool> view` from another
# installation replaces it (asked to close; a window from before this knew nothing of that and is ended).
_VERSION = re.compile(r"""^__version__\s*=\s*["']([^"']+)["']""", re.M)


def disk_version(init_py) -> str | None:
    """__version__ as a package's __init__.py on disk says it now (None when it cannot be read)."""
    try:
        m = _VERSION.search(Path(init_py).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, TypeError):
        return None
    return m.group(1) if m else None


def _translator(collect):
    mod = getattr(collect, "__module__", None) or ""
    return sys.modules.get(mod.split(".")[0]) if mod else None


def versions_running(tool: str, collect) -> dict:
    """What this process loaded: labt's version and the translator's (the package collect() comes from)."""
    out = {"labt": __version__}
    pkg = _translator(collect)
    if pkg is not None and getattr(pkg, "__version__", None):
        out[tool] = str(pkg.__version__)
    return out


def versions_installed(tool: str, collect) -> dict:
    """The same, as the files installed now say (an update replaces them under a running window)."""
    from . import __file__ as labt_init
    out = {"labt": disk_version(labt_init)}
    pkg = _translator(collect)
    if pkg is not None and getattr(pkg, "__file__", None):
        out[tool] = disk_version(pkg.__file__)
    return out


def stale_note(running: dict, installed: dict) -> str:
    """"labt X is installed: close and reopen this window" when what is installed differs from what runs; else ""."""
    newer = [f"{k} {v}" for k, v in installed.items() if v and running.get(k) and v != running[k]]
    if not newer:
        return ""
    return f"{' and '.join(newer)} {'is' if len(newer) == 1 else 'are'} installed: close and reopen this window"


def same_installation(rec: dict, running: dict) -> bool:
    """The open window (its record) runs what this process runs. A record from before 2026.12.17.7 has labt's
    version only."""
    if "versions" in rec:
        return rec["versions"] == running
    return rec.get("version") == running.get("labt") and set(running) == {"labt"}


def _close_asked(folder) -> bool:
    p = Path(folder) / CLOSE
    if not p.exists():
        return False
    try:
        p.unlink()
    except OSError:
        pass
    return True


def replace(folder, rec: dict, wait_s: float = REPLACE_WAIT_S) -> bool:
    """The open window of another installation closed: asked (it closes at its next second), else ended (a window
    from before 2026.12.17.7 does not read the request; it is this account's, read only: only its zoom and marks
    are lost). True when it is gone."""
    try:
        store.write_json(Path(folder) / CLOSE, {"pid": os.getpid(), "for": rec.get("pid"), "time": time.time()})
    except OSError:
        pass
    end = time.monotonic() + wait_s
    while time.monotonic() < end:
        if other(folder) is None:
            break
        time.sleep(0.1)
    if other(folder) is not None:
        try:
            import psutil
            p = psutil.Process(int(rec["pid"]))
            p.terminate()
            p.wait(5)
        except Exception:  # noqa: BLE001 - another account's, or gone meanwhile: decided below
            pass
    try:
        (Path(folder) / CLOSE).unlink()
    except OSError:
        pass
    return other(folder) is None


# ==================================================================== Tk
def tcl_env() -> None:
    """The installer's Python is python.org's embeddable build with Tcl/Tk added beside it (python\\tcl): Tcl is told
    where its libraries are when it would not find them by itself (ls6t's _tcl_env; Tcl/Tk 8.6 or 9.0)."""
    base = Path(sys.prefix) / "tcl"
    for var, prefix, marker in (("TCL_LIBRARY", "tcl", "init.tcl"), ("TK_LIBRARY", "tk", "tk.tcl")):
        found = [d for d in sorted(base.glob(prefix + "[89].*")) if d.is_dir() and (d / marker).exists()]
        if not os.environ.get(var) and found:
            os.environ[var] = str(found[-1])


def say(title: str, msg: str) -> None:
    """Printed, or without a console (the Start menu's shortcut runs pythonw) a message box: a shortcut that fails
    silently would just seem broken."""
    if sys.stdout is not None:
        print(msg)
        return
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, msg, title, 0x10)
    except Exception:  # noqa: BLE001
        pass


def draw(canvas, ops: list[tuple], tag: str = "plot") -> None:
    canvas.delete(tag)
    for op in ops:
        kind = op[0]
        if kind == "rect":
            canvas.create_rectangle(*op[1:5], outline=op[5], fill=op[6] if len(op) > 6 else "", tags=tag)
        elif kind == "line":
            canvas.create_line(*op[1], fill=op[2], width=1.5, tags=tag)
        elif kind == "dot":
            canvas.create_oval(op[1] - 3, op[2] - 3, op[1] + 3, op[2] + 3, fill=op[3], outline=op[3], tags=tag)
        elif kind == "ring":
            canvas.create_oval(op[1] - 4.5, op[2] - 4.5, op[1] + 4.5, op[2] + 4.5, outline=op[3], width=1.5, tags=tag)
        elif kind == "tri":
            canvas.create_polygon(op[1], op[2], op[1] - 4, op[2] - 7, op[1] + 4, op[2] - 7, fill=op[3], tags=tag)
        elif kind == "text":
            canvas.create_text(op[1], op[2], text=op[3], anchor=op[4], fill=op[5], tags=tag)


class Window:
    """The window: heading, line, the tools (legend, Reset zoom, Clear marks, the peaks' threshold), canvas, the
    marks and peaks; collect() each `every_s` in a thread (one at a time), the canvas redrawn when an answer arrives,
    when the window is resized and at each use of a tool. A zoom, the marks and hidden series stay across answers
    (a live scan's new points arrive in the zoom or outside it) until Reset or Clear."""

    def __init__(self, tool: str, collect, folder, title: str = "", every_s: float = EVERY_S):
        import tkinter as tk
        self.tk, self.tool, self.collect, self.folder, self.every_s = tk, tool, collect, folder, every_s
        self.data, self.error, self.got, self.busy, self.done = None, None, False, False, False
        self.zoom, self.hidden, self.marks, self.drag, self.last_click = None, set(), [], None, None
        self.root = root = tk.Tk()
        root.title(title or f"{tool} view")
        root.minsize(560, 420)
        self.head = tk.Label(root, font=("Segoe UI", 14, "bold"), anchor="w", text=NO_DATA)
        self.head.pack(fill="x", padx=14, pady=(8, 0))
        self.line = tk.Label(root, anchor="w", fg="#555", justify="left", wraplength=640)
        self.line.pack(fill="x", padx=14)
        bar = tk.Frame(root)
        bar.pack(fill="x", padx=14, pady=(4, 0))
        self.legend = tk.Frame(bar)
        self.legend.pack(side="left")
        self.legend_key = None
        tk.Button(bar, text=RESET, command=self.reset).pack(side="left", padx=(12, 4))
        tk.Button(bar, text=CLEAR, command=self.clear).pack(side="left")
        self.threshold = tk.StringVar()
        self.threshold.trace_add("write", lambda *a: self.redraw())
        self.canvas = tk.Canvas(root, background="white", highlightthickness=0, width=720, height=400,
                                cursor="crosshair")
        self.canvas.pack(fill="both", expand=True, padx=14, pady=(4, 0))
        tk.Label(root, text=HINT, fg="#777", anchor="w").pack(fill="x", padx=14)
        cols = tk.Frame(root)
        cols.pack(fill="x", padx=14, pady=(2, 0))
        mk = tk.Frame(cols)
        mk.pack(side="left", anchor="n", padx=(0, 30))
        tk.Label(mk, text="Marks", font=("Segoe UI", 10, "bold"), anchor="w").pack(fill="x")
        self.marks_label = tk.Label(mk, anchor="w", justify="left", font=("Consolas", 9))
        self.marks_label.pack(fill="x")
        self.delta = tk.Label(mk, anchor="w", justify="left", fg="#555")
        self.delta.pack(fill="x")
        pk = tk.Frame(cols)
        pk.pack(side="left", anchor="n")
        tk.Label(pk, text="Peaks", font=("Segoe UI", 10, "bold"), anchor="w").pack(fill="x")
        row = tk.Frame(pk)
        row.pack(fill="x")
        tk.Label(row, text=PEAKS_ABOVE, fg="#555").pack(side="left")
        tk.Entry(row, textvariable=self.threshold, width=9).pack(side="left", padx=4)
        tk.Label(row, text=PEAKS_AFTER, fg="#555").pack(side="left")
        self.peaks_label = tk.Label(pk, anchor="w", justify="left", font=("Consolas", 9))
        self.peaks_label.pack(fill="x")
        self.running = versions_running(tool, collect)
        self.footer_text = (f"{tool} view · " + " · ".join(f"{k} {v}" for k, v in self.running.items() if k != "labt")
                            + (" · " if len(self.running) > 1 else "") + f"labt {__version__} · read only: the data "
                            "the instrument's requests wrote")
        self.footer = tk.Label(root, text=self.footer_text, fg="#999", anchor="e")
        self.footer.pack(fill="x", padx=14, pady=(0, 6))
        self.versions_at = 0.0
        c = self.canvas
        c.bind("<Configure>", lambda e: self.redraw())
        c.bind("<Motion>", self._motion)
        c.bind("<Leave>", lambda e: c.delete("hover"))
        c.bind("<ButtonPress-1>", self._press)
        c.bind("<B1-Motion>", self._drag_to)
        c.bind("<ButtonRelease-1>", self._release)
        c.bind("<MouseWheel>", lambda e: self._wheel(e, e.delta > 0))        # Windows, macOS
        c.bind("<Button-4>", lambda e: self._wheel(e, True))                 # X11
        c.bind("<Button-5>", lambda e: self._wheel(e, False))
        root.protocol("WM_DELETE_WINDOW", self.close)

    # ---- what is drawn
    def size(self) -> tuple[int, int]:
        return max(self.canvas.winfo_width(), 120), max(self.canvas.winfo_height(), 90)

    def series(self) -> list[dict]:
        return shown(series_of(self.data or {}), self.hidden)

    def view(self) -> tuple | None:
        return self.zoom or full_view(self.series()) or full_view(shown(series_of(self.data or {})))

    def redraw(self):
        if self.done:
            return
        w, h = self.size()
        ser, v = self.series(), self.view()
        found = peaks(ser, self.threshold.get(), v)
        self.canvas.delete("hover")                  # drawn for the canvas as it was: gone until the mouse moves
        draw(self.canvas, layout(self.data, w, h, view=v, hidden=self.hidden, marks=self.marks, found=found))
        d = self.data or {}
        many = len(series_of(d)) > 1
        rows, delta = marks_text(self.marks, str(d.get("x_label") or "nm"), str(d.get("unit") or ""), many)
        self.marks_label.configure(text="\n".join(rows))
        self.delta.configure(text=delta)
        self.peaks_label.configure(text="\n".join(peaks_text(found, self.threshold.get(), many)))
        self._legend()

    def _legend(self):
        all_ = shown(series_of(self.data or {}))
        key = tuple((s["name"], s["name"] in self.hidden) for s in all_)
        if key == self.legend_key:
            return
        self.legend_key = key
        for wdg in self.legend.winfo_children():
            wdg.destroy()
        for s in all_:
            off = s["name"] in self.hidden
            lb = self.tk.Label(self.legend, text=f"— {s['name']}", fg="#bbb" if off else s["colour"], cursor="hand2",
                               font=("Segoe UI", 10, "overstrike" if off else "normal"))
            lb.pack(side="left", padx=(0, 10))
            lb.bind("<Button-1>", lambda e, n=s["name"]: self.toggle(n))

    # ---- the tools
    def toggle(self, name: str):
        self.hidden ^= {name}
        self.redraw()

    def reset(self):
        self.zoom = None
        self.redraw()

    def clear(self):
        self.marks = []
        self.redraw()

    def _motion(self, e):
        c = self.canvas
        c.delete("hover")
        w, h = self.size()
        v = self.view()
        if self.drag is not None or v is None or not in_plot(e.x, e.y, w, h):
            return
        d = self.data or {}
        px, py, ix, _ = to_px(v, w, h)
        lines = readout(self.series(), ix(e.x), str(d.get("x_label") or "nm"), str(d.get("unit") or ""))
        if not lines:
            return
        c.create_line(e.x, T, e.x, h - B, fill="#999", dash=(3, 3), tags="hover")
        for _, colour, x, y in lines:
            if v[2] <= y <= v[3]:
                c.create_oval(px(x) - 3.5, py(y) - 3.5, px(x) + 3.5, py(y) + 3.5, fill=colour, outline=colour,
                              tags="hover")
        right = e.x + 14 + 260 < w
        y0 = max(2, e.y - 12 - 15 * len(lines))
        items = [c.create_text(e.x + 14 if right else e.x - 14, y0 + 15 * i, text=t, fill=colour,
                               anchor="nw" if right else "ne", tags="hover") for i, (t, colour, _, _) in enumerate(lines)]
        x1, y1, x2, y2 = c.bbox(*items)
        bg = c.create_rectangle(x1 - 5, y1 - 3, x2 + 5, y2 + 3, fill="white", outline="#bbb", tags="hover")
        c.tag_lower(bg, items[0])

    def _press(self, e):
        w, h = self.size()
        self.drag = (e.x, e.y) if in_plot(e.x, e.y, w, h) and self.view() else None
        self.canvas.delete("hover")

    def _drag_to(self, e):
        if self.drag is None:
            return
        self.canvas.delete("box")
        self.canvas.create_rectangle(*self.drag, e.x, e.y, outline="#1f5fbf", dash=(4, 3), tags="box")

    def _release(self, e):
        a, self.drag = self.drag, None
        self.canvas.delete("box")
        if a is None:
            return
        w, h = self.size()
        v = self.view()
        box = zoom_box(v, w, h, a, (e.x, e.y))
        if box:
            self.zoom = box
            self.redraw()
            return
        if abs(e.x - a[0]) > CLICK_PX or abs(e.y - a[1]) > CLICK_PX:
            return
        now, last = time.monotonic(), self.last_click
        self.last_click = {"t": now, "at": a, "marked": False}
        if last and now - last["t"] < DOUBLE_S and abs(last["at"][0] - a[0]) < CLICK_PX \
                and abs(last["at"][1] - a[1]) < CLICK_PX:            # a double click resets, and marks nothing
            if last["marked"] and self.marks:
                self.marks.pop()
            self.last_click = None
            self.reset()
            return
        m = mark_at(self.series(), v, w, h, *a)
        if m:
            self.marks.append(m)
            self.last_click["marked"] = True
            self.redraw()

    def _wheel(self, e, closer: bool):
        v = self.view()
        if v is None:
            return
        w, h = self.size()
        self.zoom = zoom_wheel(v, w, h, e.x, e.y, closer)
        self.redraw()

    # ---- collect() each second
    def _work(self):
        try:
            d = self.collect()
            if not isinstance(d, dict):
                raise TypeError(f"collect() gave {type(d).__name__}, not a dict")
            self.data, self.error = d, None
        except Exception as e:  # noqa: BLE001 - the line says what failed, the last drawing stays
            self.error = f"{type(e).__name__}: {e}"
        finally:
            self.got, self.busy = True, False

    def tick(self):
        if self.done:
            return
        if self.got:
            self.got = False
            self.head.configure(text=heading(self.data))
            self.line.configure(text=status_line(self.data, self.error))
            if self.error is None:
                self.redraw()
        if not self.busy:
            self.busy = True
            threading.Thread(target=self._work, name=f"{self.tool}-view-collect", daemon=True).start()
        if _close_asked(self.folder):                # a `<tool> view` of another installation replaces this one
            self.close()
            return
        if time.monotonic() - self.versions_at >= VERSION_EVERY_S:
            self.versions_at = time.monotonic()
            note = stale_note(self.running, versions_installed(self.tool, self.collect))
            self.footer.configure(text=note or self.footer_text, fg="#b00020" if note else "#999")
        if _raise_asked(self.folder):
            self.root.deiconify()
            self.root.lift()
            self.root.attributes("-topmost", True)
            self.root.after(500, lambda: self.root.attributes("-topmost", False))
        self.root.after(int(self.every_s * 1000), self.tick)

    def close(self):
        if not self.done:
            self.done = True
            self.root.destroy()

    def run(self, close_after: float | None = None) -> int:
        if close_after:
            self.root.after(int(close_after * 1000), self.close)
        self.tick()
        self.root.mainloop()
        return 0


TK_MISSING = ("{tool} view needs tkinter, which this Python does not have. The installer's Python has it: update "
              "{tool}. Elsewhere: a python.org Python (its tkinter is included); on Linux, apt install python3-tk.")


def check(tool: str, collect=None) -> int:
    """`<tool> view --check`: tkinter loads, Tcl and Tk find their libraries, a window can be made (and destroyed at
    once), and collect() answers to the contract. Prints what it found; 0 when all of it works."""
    tcl_env()
    ok = True
    try:
        import tkinter
    except ImportError as exc:
        print(TK_MISSING.format(tool=tool) + f" ({exc})")
        return 1
    print(f"python {sys.executable} {sys.version.split()[0]}; tkinter {tkinter.__file__}")
    try:
        t = tkinter.Tcl()
        print(f"Tcl {t.eval('info patchlevel')} at {t.eval('info library')}")
        r = tkinter.Tk()
        r.withdraw()
        print(f"Tk {r.eval('info patchlevel')}: a window was made and destroyed")
        r.destroy()
    except Exception as exc:  # noqa: BLE001
        print(f"tkinter is there but Tcl/Tk failed: {type(exc).__name__}: {exc}")
        ok = False
    if collect is not None:
        try:
            d = collect()
            bad = problems(d)
            if bad:
                print("collect() does not follow the contract: " + "; ".join(bad))
                ok = False
            else:
                ser = series_of(d)
                print(f"collect(): {heading(d)!r}, {len(ser)} series, {sum(len(s['x']) for s in ser)} points drawn"
                      + (f"; {status_line(d)}" if status_line(d) else ""))
        except Exception as exc:  # noqa: BLE001
            print(f"collect() failed: {type(exc).__name__}: {exc}")
            ok = False
    if ok:
        print(f"ok: `{tool} view` can run")
    return 0 if ok else 1


def main(tool: str, collect, folder, title: str = "", every_s: float = EVERY_S, lifecycle=None,
         close_after: float | None = None) -> int:
    """`<tool> view`: the window, one per account and folder: a second brings the first to the front, or, when the
    first runs another installation (an update since it opened), closes it and opens. Ended with the setup's request
    (lifecycle; labt's own for the tool when none is given). folder: the translator's home for this account
    (config.home())."""
    running = versions_running(tool, collect)
    rec = other(folder)
    if rec and not same_installation(rec, running):
        if not replace(folder, rec):
            say(f"{tool} view", f"{tool} view is open here from another installation (pid {rec.get('pid')}) and "
                                "could not be closed: close it, then open this one again.")
            return 1
    elif rec:
        try:
            store.write_json(Path(folder) / RAISE, {"pid": os.getpid(), "time": time.time()})
        except OSError:
            pass
        say(f"{tool} view", f"{tool} view is already open here: its window was brought to the front.")
        return 1
    if lifecycle is None:                            # the setup's request to end, whatever the translator passed
        from .lifecycle import Lifecycle
        lifecycle = Lifecycle(tool)
    lifecycle.watch_exit()
    tcl_env()
    try:
        import tkinter  # noqa: F401
    except ImportError as exc:
        say(f"{tool} view", TK_MISSING.format(tool=tool) + f" ({exc})")
        return 1
    _claim(folder, running)
    try:
        return Window(tool, collect, folder, title=title, every_s=every_s).run(close_after=close_after)
    except Exception as exc:  # noqa: BLE001
        say(f"{tool} view", f"{tool} view could not start: {type(exc).__name__}: {exc}")
        return 1
    finally:
        _release(folder)
