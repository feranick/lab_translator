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
`check()` is `<tool> view --check`: tkinter loads, a window can be made, and `collect()` answers to the contract.
`layout()` is what the canvas shows, as drawing steps, tested without a display.
"""
from __future__ import annotations

import math
import os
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
RECORD, RAISE = "viewer.json", "viewer_raise"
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


def layout(data: dict | None, w: int, h: int) -> list[tuple]:
    """The canvas as drawing steps: ("rect", x0, y0, x1, y1, colour), ("line", [x, y, ...], colour),
    ("dot", x, y, colour), ("text", x, y, text, anchor, colour). w and h: the canvas's size."""
    d = data or {}
    w, h = max(int(w), 120), max(int(h), 90)
    ser = series_of(d)
    if not ser:
        return [("text", w / 2, h / 2, NO_DATA, "center", GREY)]
    x0, x1 = _range([v for s in ser for v in s["x"]])
    y0, y1 = _range([v for s in ser for v in s["y"]])
    L, R, T, B = 68, 16, 24, 40
    sx, sy = (w - L - R) / (x1 - x0), (h - T - B) / (y1 - y0)

    def px(x):
        return L + (x - x0) * sx

    def py(y):
        return h - B - (y - y0) * sy

    ops: list[tuple] = [("rect", L, T, w - R, h - B, FRAME)]
    for v in ticks(x0, x1, X_TICKS):
        ops.append(("text", px(v), h - B + 6, tick_text(v, x1 - x0), "n", INK))
    for v in ticks(y0, y1, Y_TICKS):
        ops.append(("text", L - 6, py(v), tick_text(v, y1 - y0), "e", INK))
    if d.get("unit"):
        ops.append(("text", L - 6, T - 6, str(d["unit"]), "se", INK))          # by the y axis, at its top
    ops.append(("text", (L + w - R) / 2, h - 4, str(d.get("x_label") or "nm"), "s", INK))
    for i, s in enumerate(ser):
        colour = COLOURS[i % len(COLOURS)]
        step = max(1, math.ceil(len(s["x"]) / MAX_DRAWN))
        idx = list(range(0, len(s["x"]), step))
        if idx[-1] != len(s["x"]) - 1:
            idx.append(len(s["x"]) - 1)                              # the newest point always drawn (live)
        if len(idx) == 1:
            ops.append(("dot", px(s["x"][0]), py(s["y"][0]), colour))
        else:
            pts = []
            for j in idx:
                pts += [px(s["x"][j]), py(s["y"][j])]
            ops.append(("line", pts, colour))
    if len(ser) > 1:                                                 # the names, in the top-right corner
        for i, s in enumerate(ser):
            ops.append(("text", w - R - 6, T + 6 + 15 * i, s["name"], "ne", COLOURS[i % len(COLOURS)]))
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


def _claim(folder) -> None:
    Path(folder).mkdir(parents=True, exist_ok=True)
    store.write_json(_record(folder), {"pid": os.getpid(), "pid_started": procs.started_at(), "time": time.time(),
                                       "version": __version__})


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


def draw(canvas, ops: list[tuple]) -> None:
    canvas.delete("all")
    for op in ops:
        kind = op[0]
        if kind == "rect":
            canvas.create_rectangle(*op[1:5], outline=op[5])
        elif kind == "line":
            canvas.create_line(*op[1], fill=op[2], width=1.5)
        elif kind == "dot":
            canvas.create_oval(op[1] - 3, op[2] - 3, op[1] + 3, op[2] + 3, fill=op[3], outline=op[3])
        elif kind == "text":
            canvas.create_text(op[1], op[2], text=op[3], anchor=op[4], fill=op[5])


class Window:
    """The window: heading, line, canvas; collect() each `every_s` in a thread (one at a time), the canvas redrawn
    when an answer arrives and when the window is resized."""

    def __init__(self, tool: str, collect, folder, title: str = "", every_s: float = EVERY_S):
        import tkinter as tk
        self.tool, self.collect, self.folder, self.every_s = tool, collect, folder, every_s
        self.data, self.error, self.got, self.busy, self.done = None, None, False, False, False
        self.root = root = tk.Tk()
        root.title(title or f"{tool} view")
        root.minsize(520, 340)
        self.head = tk.Label(root, font=("Segoe UI", 14, "bold"), anchor="w", text=NO_DATA)
        self.head.pack(fill="x", padx=14, pady=(8, 0))
        self.line = tk.Label(root, anchor="w", fg="#555", justify="left", wraplength=640)
        self.line.pack(fill="x", padx=14)
        self.canvas = tk.Canvas(root, background="white", highlightthickness=0, width=720, height=420)
        self.canvas.pack(fill="both", expand=True, padx=14, pady=(4, 4))
        tk.Label(root, text=f"{tool} view · labt {__version__} · read only: the data the instrument's requests wrote",
                 fg="#999", anchor="e").pack(fill="x", padx=14, pady=(0, 6))
        self.canvas.bind("<Configure>", lambda e: self.redraw())
        root.protocol("WM_DELETE_WINDOW", self.close)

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

    def redraw(self):
        draw(self.canvas, layout(self.data, self.canvas.winfo_width(), self.canvas.winfo_height()))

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
    """`<tool> view`: the window, one per account and folder (a second brings the first to the front), ended with the
    installer's request (lifecycle). folder: the translator's home for this account (config.home())."""
    if other(folder):
        try:
            store.write_json(Path(folder) / RAISE, {"pid": os.getpid(), "time": time.time()})
        except OSError:
            pass
        say(f"{tool} view", f"{tool} view is already open here: its window was brought to the front.")
        return 1
    if lifecycle is not None:
        lifecycle.watch_exit()
    tcl_env()
    try:
        import tkinter  # noqa: F401
    except ImportError as exc:
        say(f"{tool} view", TK_MISSING.format(tool=tool) + f" ({exc})")
        return 1
    _claim(folder)
    try:
        return Window(tool, collect, folder, title=title, every_s=every_s).run(close_after=close_after)
    except Exception as exc:  # noqa: BLE001
        say(f"{tool} view", f"{tool} view could not start: {type(exc).__name__}: {exc}")
        return 1
    finally:
        _release(folder)
