"""mapdata.py: a map, z over a grid of x and y (duettat's EEMs, excitation x emission; ls6t's maps), for the plot
page's map (lab_translator.plotpage.write_map) and the view window (lab_translator.viewer): checked and ordered,
its cells' edges, the colour scale (viridis; linear or log), the contour levels and lines, the cell under a point.
labt 2026.12.17.8 (duettat's request, 2026-12-17: "an EEM would read much better as a heat-map or contour plot").

A map is {"x": [nx], "y": [ny], "z": [ny rows of nx]}: z[i][j] is the value at x[j], y[i]. None (or NaN, inf) is a
cell with no value (not measured yet, or masked: an EEM's scatter lines). x and y are the cells' centres, in any
order (ordered here), each value once.
"""
from __future__ import annotations

import math

# viridis at 9 evenly spaced points; the page's script holds the same table
VIRIDIS = ("#440154", "#472d7b", "#3b528b", "#2c728e", "#21918c", "#28ae80", "#5ec962", "#addc30", "#fde725")
NO_VALUE = "#eeeeee"
_VIRIDIS_RGB = tuple((int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16)) for h in VIRIDIS)
_NO_VALUE_RGB = (int(NO_VALUE[1:3], 16), int(NO_VALUE[3:5], 16), int(NO_VALUE[5:7], 16))
_NO_VALUE_BYTES = bytes(_NO_VALUE_RGB)
DEFAULT_LEVELS = 8


def _num(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def clean(x, y, z) -> dict:
    """The map with x and y ascending (z's columns and rows with them), finite numbers or None. ValueError when the
    shapes do not agree, an axis has no value, a value of x or y is not a finite number, or one comes twice."""
    xs, ys = [_num(v) for v in (x or [])], [_num(v) for v in (y or [])]
    if not xs or not ys:
        raise ValueError("a map needs at least one x and one y")
    if None in xs or None in ys:
        raise ValueError("a map's x and y are finite numbers (z may have gaps)")
    if len(set(xs)) != len(xs) or len(set(ys)) != len(ys):
        raise ValueError("a map's x and y each hold every value once")
    rows = list(z or [])
    if len(rows) != len(ys) or any(len(r or []) != len(xs) for r in rows):
        raise ValueError(f"z has {len(rows)} rows of {sorted({len(r or []) for r in rows})} values: a map of "
                         f"{len(ys)} y and {len(xs)} x needs {len(ys)} rows of {len(xs)}")
    jx = sorted(range(len(xs)), key=xs.__getitem__)
    iy = sorted(range(len(ys)), key=ys.__getitem__)
    return {"x": [xs[j] for j in jx], "y": [ys[i] for i in iy],
            "z": [[_num(rows[i][j]) for j in jx] for i in iy]}


def edges(c: list[float]) -> list[float]:
    """The cells' edges for ascending centres c (len(c) + 1): halfway between neighbours, half a step beyond the ends
    (one value: +-0.5)."""
    if len(c) == 1:
        return [c[0] - 0.5, c[0] + 0.5]
    mid = [(a + b) / 2 for a, b in zip(c, c[1:])]
    return [c[0] - (c[1] - c[0]) / 2] + mid + [c[-1] + (c[-1] - c[-2]) / 2]


def values(m: dict, view: tuple | None = None, log: bool = False) -> list[float]:
    """The map's values (in view's x and y range when given; positive ones only on a log scale)."""
    out = []
    for i, yv in enumerate(m["y"]):
        if view and not view[2] <= yv <= view[3]:
            continue
        for j, xv in enumerate(m["x"]):
            v = m["z"][i][j]
            if v is None or (log and v <= 0) or (view and not view[0] <= xv <= view[1]):
                continue
            out.append(v)
    return out


def auto_range(m: dict, view: tuple | None = None, log: bool = False) -> tuple[float, float] | None:
    """The colour scale's range: the lowest and highest value shown (None without any)."""
    v = values(m, view, log)
    if not v:
        return None
    lo, hi = min(v), max(v)
    if hi == lo:
        hi = lo * 10 if log else lo + (abs(lo) or 1.0)
    return lo, hi


def norm(v: float, lo: float, hi: float, log: bool = False) -> float | None:
    """v's place on the colour scale, 0 to 1, clamped (None: no colour: no value, or not positive on a log scale)."""
    if v is None or (log and (v <= 0 or lo <= 0)):
        return None
    if log:
        v, lo, hi = math.log10(v), math.log10(lo), math.log10(hi)
    t = (v - lo) / (hi - lo) if hi != lo else 0.5
    return min(1.0, max(0.0, t))


def rgb(t: float | None) -> tuple[int, int, int]:
    """viridis at t (0 to 1) as (r, g, b) bytes; NO_VALUE for None."""
    if t is None:
        return _NO_VALUE_RGB
    p = t * (len(_VIRIDIS_RGB) - 1)
    k = min(int(p), len(_VIRIDIS_RGB) - 2)
    f = p - k
    a, b = _VIRIDIS_RGB[k], _VIRIDIS_RGB[k + 1]
    u = 1.0 - f
    return (round(a[0] * u + b[0] * f), round(a[1] * u + b[1] * f), round(a[2] * u + b[2] * f))


def rgb_bytes(t: float | None) -> bytes:
    """viridis at t (0 to 1) as 3 raw RGB bytes (for PPM images); NO_VALUE for None."""
    return _NO_VALUE_BYTES if t is None else bytes(rgb(t))


def colour(t: float | None) -> str:
    """viridis at t (0 to 1), as #rrggbb; NO_VALUE for None."""
    if t is None:
        return NO_VALUE
    r, g, b = rgb(t)
    return f"#{r:02x}{g:02x}{b:02x}"


def levels(lo: float, hi: float, n: int = DEFAULT_LEVELS, log: bool = False) -> list[float]:
    """n contour levels evenly inside (lo, hi) (in log10 on a log scale)."""
    n = max(1, min(int(n), 50))
    if log:
        if lo <= 0 or hi <= 0:
            return []
        a, b = math.log10(lo), math.log10(hi)
        return [10 ** (a + (b - a) * k / (n + 1)) for k in range(1, n + 1)]
    return [lo + (hi - lo) * k / (n + 1) for k in range(1, n + 1)]


def contours(m: dict, lv: list[float]) -> list[tuple]:
    """The contour lines of the map at levels lv, by marching squares on the cells' centres: segments
    (level, x1, y1, x2, y2). A square with a missing corner draws nothing; a saddle is split by its centre's mean."""
    x, y, z = m["x"], m["y"], m["z"]
    out = []
    for i in range(len(y) - 1):
        for j in range(len(x) - 1):
            a, b, c, d = z[i][j], z[i][j + 1], z[i + 1][j + 1], z[i + 1][j]      # corners: bottom-left, then round
            if a is None or b is None or c is None or d is None:
                continue
            lo, hi = min(a, b, c, d), max(a, b, c, d)
            for L in lv:
                if lo == hi or not lo <= L <= hi:
                    continue
                pts = []
                for (p, q, vp, vq) in (((x[j], y[i]), (x[j + 1], y[i]), a, b),
                                       ((x[j + 1], y[i]), (x[j + 1], y[i + 1]), b, c),
                                       ((x[j + 1], y[i + 1]), (x[j], y[i + 1]), c, d),
                                       ((x[j], y[i + 1]), (x[j], y[i]), d, a)):
                    if (vp < L) != (vq < L):
                        f = (L - vp) / (vq - vp)
                        pts.append((p[0] + (q[0] - p[0]) * f, p[1] + (q[1] - p[1]) * f))
                if len(pts) == 2:
                    out.append((L, pts[0][0], pts[0][1], pts[1][0], pts[1][1]))
                elif len(pts) == 4:                  # a saddle: the centre's mean joins a and c, or b and d
                    if ((a + b + c + d) / 4 >= L) == (a >= L):   # a and c joined: the lines cut off b and d
                        out += [(L, *pts[0], *pts[1]), (L, *pts[2], *pts[3])]
                    else:                                         # b and d joined: they cut off a and c
                        out += [(L, *pts[3], *pts[0]), (L, *pts[1], *pts[2])]
    return out


def nearest_cell(m: dict, xv: float, yv: float) -> tuple[int, int]:
    """(i, j): the cell whose centre is nearest to (xv, yv), by each axis."""
    import bisect

    def near(c, v):
        k = bisect.bisect_left(c, v)
        if k <= 0:
            return 0
        if k >= len(c):
            return len(c) - 1
        return k if c[k] - v < v - c[k - 1] else k - 1
    return near(m["y"], yv), near(m["x"], xv)


def full_view(m: dict) -> tuple:
    """(x0, x1, y0, y1): the whole map, to its cells' outer edges."""
    ex, ey = edges(m["x"]), edges(m["y"])
    return ex[0], ex[-1], ey[0], ey[-1]
