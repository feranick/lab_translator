"""labt.plotpage: the interactive plot page per result (duettat's request, 2026-12-17): one self-contained file, the
data whole, nothing from the network; in a real browser (Chrome, offline) where one is installed."""
import math
import shutil

import pytest

from lab_translator import plotpage as P

X = [400 + 0.5 * i for i in range(801)]
A = [0.1 + 0.8 * math.exp(-((v - 520) / 20) ** 2) + 0.3 * math.exp(-((v - 610) / 12) ** 2) for v in X]
SERIES = [{"name": "A", "x": X, "y": A}, {"name": "blank", "x": X, "y": [0.05 + 1e-4 * (v - 400) for v in X]}]
META = {"instrument": "the Duetta", "file": "sample_1.csv", "time": "2026-12-17 13:00"}


def test_the_page_holds_the_data_whole(tmp_path):
    p = P.write(tmp_path / "r" / "sample_1.html", "sample 1", "A", "nm", SERIES, META, tool="duettat")
    assert P.problems(p) == []
    d = P.data_of(p.read_text(encoding="utf-8"))
    assert d["series"][0]["y"] == A and d["series"][1]["name"] == "blank"                  # every digit, every point
    assert d["meta"] == META and d["unit"] == "A" and d["x_label"] == "nm" and "duettat" in d["made_by"]
    assert len(P.PAGE) < 16_000                                                             # the code, without data


def test_gaps_and_odd_text_are_safe(tmp_path):
    p = P.write(tmp_path / "x.html", "a </script><script>alert(1)</script> & <b>", "µA", "nm",
                [{"name": "</script>", "x": [1, 2, 3, 4], "y": [1.0, float("nan"), None, math.inf]}])
    assert P.problems(p) == []
    d = P.data_of(p.read_text(encoding="utf-8"))
    assert d["series"][0]["y"] == [1.0, None, None, None] and d["title"].startswith("a </script>")
    assert "<script>alert(1)" not in p.read_text(encoding="utf-8")


def test_a_changed_number_or_the_network_is_found(tmp_path):
    t = P.html_of("s", "A", "nm", SERIES)
    assert P.problems(t.replace("0.1,", "0.2,", 1)) == ["the data's checksum does not match"]
    assert any("network" in e for e in P.problems(t.replace("<style>", '<link href="https://cdn.example.com/x.css"><style>')))
    assert any("network" in e for e in P.problems(t.replace("draw();\n", "fetch('x');draw();\n")))
    assert P.problems("<html><body>nothing</body></html>") == ["no plot data (script#plotdata)"]


def _chrome():
    try:
        from playwright.sync_api import sync_playwright  # noqa: F401
    except ImportError:
        return None
    return next((c for c in ("google-chrome", "chromium", "chromium-browser") if shutil.which(c)), None)


@pytest.mark.skipif(_chrome() is None, reason="no Playwright and Chrome here")
def test_the_page_works_in_a_browser_with_no_network(tmp_path):     # pragma: no cover - needs a browser
    from playwright.sync_api import sync_playwright
    page = P.write(tmp_path / "p.html", "sample 1", "A", "nm", SERIES, META, tool="duettat")
    bad = tmp_path / "bad.html"
    bad.write_text(page.read_text(encoding="utf-8").replace("0.1,", "0.2,", 1), encoding="utf-8")
    with sync_playwright() as pw:
        b = pw.chromium.launch(executable_path=shutil.which(_chrome()), args=["--no-sandbox"])
        try:
            ctx = b.new_context(offline=True, viewport={"width": 1000, "height": 900})
            reqs, errs = [], []
            ctx.on("request", lambda r: reqs.append(r.url))
            pg = ctx.new_page()
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
            pg.goto(page.as_uri())
            box = pg.locator("#plot").bounding_box()

            def at(x, y):                                  # viewBox units to the screen
                return box["x"] + x * box["width"] / 900, box["y"] + y * box["height"] / 470
            x520 = 78 + (520 - 400) / 400 * 804
            pg.mouse.move(*at(x520, 200))
            assert pg.locator("#read").inner_text().splitlines() == ["A: 520 nm · 0.9 A", "blank: 520 nm · 0.062 A"]
            pg.mouse.click(*at(x520, 60))
            pg.mouse.click(*at(78 + 210 / 400 * 804, 250))
            m = pg.evaluate("plotpage.marks()")
            assert len(m) == 2 and m[1][:2] == ["A", 610]
            assert "Δx" in pg.locator("#delta").inner_text() and "y2/y1" in pg.locator("#delta").inner_text()
            pg.fill("#thr", "0.3")
            assert [p[1] for p in pg.evaluate("plotpage.peaks()")] == [520, 610]          # the two maxima above 0.3
            pg.mouse.move(*at(300, 100))
            pg.mouse.down()
            pg.mouse.move(*at(600, 380))
            pg.mouse.up()
            v = pg.evaluate("plotpage.view()")
            assert 400 < v[0] < v[1] < 800                                                # zoomed to the box
            assert all(v[0] <= p[1] <= v[1] for p in pg.evaluate("plotpage.peaks()"))      # peaks in the shown range
            pg.click("#reset")
            v0 = pg.evaluate("plotpage.view()")
            pg.mouse.move(*at(480, 440))                                                  # on the x axis
            pg.mouse.wheel(0, -100)
            pg.wait_for_timeout(100)
            w = pg.evaluate("plotpage.view()")
            assert w[1] - w[0] < 400 and w[2:] == v0[2:]                                  # x zoomed, y as it was
            pg.mouse.dblclick(*at(480, 200))                                              # a double click resets
            assert pg.evaluate("plotpage.view()") == v0 and len(pg.evaluate("plotpage.marks()")) == 2   # and no mark
            pg.click("#clear")
            pg.click("#reset")
            assert pg.evaluate("plotpage.view()")[:2] == [400, 800]
            pg.locator("#legend span").nth(1).click()                                     # blank hidden
            csv = pg.evaluate("plotpage.csv()").splitlines()
            assert csv[0] == "series,nm,A" and len(csv) == 802 and all(r.startswith('"A",') for r in csv[1:])
            pg.click("#csv")
            assert pg.locator("#csvtext").input_value().splitlines()[1] == f'"A",400,{A[0]}'
            assert not pg.locator("#bad").is_visible()
            pg.click("#clear")
            assert pg.evaluate("plotpage.marks()") == []
            pg.goto(bad.as_uri())
            assert pg.locator("#bad").is_visible() and "differ" in pg.locator("#bad").inner_text()
            assert errs == [] and all(u.startswith("file:") or u.startswith("data:") for u in reqs), (errs, reqs)
        finally:
            b.close()


@pytest.mark.skipif(_chrome() is None, reason="no Playwright and Chrome here")
def test_descending_x_peaks_and_readout_in_a_browser(tmp_path):     # pragma: no cover - needs a browser
    """FTIR (.spa: 4000 -> 400 cm-1) and downward Duetta scans store x descending: peaks and hover must work."""
    from playwright.sync_api import sync_playwright
    desc = [{"name": s["name"], "x": list(reversed(s["x"])), "y": list(reversed(s["y"]))} for s in SERIES]
    page = P.write(tmp_path / "desc.html", "descending", "A", "nm", desc, META)
    with sync_playwright() as pw:
        b = pw.chromium.launch(executable_path=shutil.which(_chrome()), args=["--no-sandbox"])
        try:
            ctx = b.new_context(offline=True, viewport={"width": 1000, "height": 900})
            pg = ctx.new_page()
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto(page.as_uri())
            box = pg.locator("#plot").bounding_box()
            x520 = 78 + (520 - 400) / 400 * 804
            pg.mouse.move(box["x"] + x520 * box["width"] / 900, box["y"] + 200 * box["height"] / 470)
            assert pg.locator("#read").inner_text().splitlines() == ["A: 520 nm · 0.9 A", "blank: 520 nm · 0.062 A"]
            pg.fill("#thr", "0.3")
            assert [p[1] for p in pg.evaluate("plotpage.peaks()")] == [520, 610]
            assert errs == []
        finally:
            b.close()


# ---- get_file's reading (lab_translator.requests.read_output)
def test_a_request_s_file_for_the_chat(tmp_path):
    import os

    from lab_translator import requests as R
    store = R.RequestStore(tmp_path / "out", tool="fakt")
    f = store.create({"s": {"kind": "wait"}}, ["s"], by="test")
    page = P.write(f / "s" / "spectrum.html", "s", "A", "nm", SERIES)
    r = R.read_output(f, "s/spectrum.html")
    assert r["ok"] and r["path"] == "s/spectrum.html" and r["kind"] == "html"
    assert r["text"] == page.read_text(encoding="utf-8")            # UTF-8 on Windows too (its default is cp1252)
    assert r["request"] == f.name[len(R.PREFIX):] and r["bytes"] == page.stat().st_size
    assert R.read_output(f, str(page))["ok"]                                            # absolute, inside
    assert R.read_output(f, "request.json")["kind"] == "json"
    (tmp_path / "secret.json").write_text("{}", encoding="utf-8")
    assert "not in request" in R.read_output(f, "../../secret.json")["errors"][0]
    assert "not in request" in R.read_output(f, str(tmp_path / "secret.json"))["errors"][0]
    (f / "s" / "run.py").write_text("x", encoding="utf-8")
    assert "only .html, .csv, .json" in R.read_output(f, "s/run.py")["errors"][0]
    assert "no file" in R.read_output(f, "s/none.csv")["errors"][0]
    assert "is not a file" in R.read_output(f, "s")["errors"][0]
    (f / "s" / "big.csv").write_text("1\n" * 300_000, encoding="utf-8")
    assert "over the" in R.read_output(f, "s/big.csv")["errors"][0]
    (f / "s" / "bin.csv").write_bytes(b"\xff\xfe\x00")
    assert "not UTF-8" in R.read_output(f, "s/bin.csv")["errors"][0]
    try:
        os.symlink(tmp_path / "secret.json", f / "s" / "link.json")
    except (OSError, NotImplementedError):
        return
    assert "not in request" in R.read_output(f, "s/link.json")["errors"][0]           # a link out: refused


# ---- a map (2026.12.17.8: duettat's EEMs, ls6t's maps)
from lab_translator import mapdata as M  # noqa: E402

EX = [250 + 10 * i for i in range(36)]                     # excitation (y), 36
EM = [260 + 0.75 * k for k in range(743)]                  # emission (x), 743


def _eem(a, b):
    if b <= a + 10:
        return None                                          # masked: the scatter line and below
    return round(1e4 * math.exp(-((a - 350) / 40) ** 2 - ((b - 450) / 30) ** 2)
                 + 3e3 * math.exp(-((a - 280) / 20) ** 2 - ((b - 330) / 15) ** 2), 2)


EEM = [[_eem(a, b) for b in EM] for a in EX]


def test_a_map_is_checked_and_ordered():
    m = M.clean([3, 1, 2], [20, 10], [[3, 1, 2], [6, float("nan"), 5]])
    assert m == {"x": [1.0, 2.0, 3.0], "y": [10.0, 20.0], "z": [[None, 5.0, 6.0], [1.0, 2.0, 3.0]]}
    for bad in (([1, 2], [1], [[1, 2, 3]]), ([1, 1], [1], [[1, 2]]), ([], [1], [[]]), ([1, None], [1], [[1, 2]])):
        with pytest.raises(ValueError):
            M.clean(*bad)
    assert M.edges([1, 2, 4]) == [0.5, 1.5, 3.0, 5.0] and M.edges([7]) == [6.5, 7.5]
    assert M.full_view(m) == (0.5, 3.5, 5.0, 25.0) and M.auto_range(m) == (1.0, 6.0)
    assert M.auto_range(m, log=True) == (1.0, 6.0) and M.auto_range(m, view=(0, 2.5, 0, 15)) == (5.0, 5.0 + 5.0)
    assert M.nearest_cell(m, 2.4, 19) == (1, 1)


def test_the_colour_scale_and_levels():
    assert M.colour(0) == "#440154" and M.colour(1) == "#fde725" and M.colour(0.5) == "#21918c"
    assert M.colour(None) == M.NO_VALUE
    for t in (None, 0, 0.3, 0.5, 0.77, 1):
        assert "#" + M.rgb_bytes(t).hex() == M.colour(t) and bytes(M.rgb(t)) == M.rgb_bytes(t)
    assert M.norm(5, 0, 10) == 0.5 and M.norm(-3, 0, 10) == 0 and M.norm(20, 0, 10) == 1
    assert M.norm(100, 1, 10000, log=True) == 0.5 and M.norm(0, 1, 100, log=True) is None
    assert M.levels(1, 6, 4) == [2, 3, 4, 5] and M.levels(1, 1000, 2, log=True) == pytest.approx([10, 100])


def test_contours_by_marching_squares():
    x = [i * 0.5 for i in range(41)]
    cone = M.clean(x, x, [[math.hypot(a - 10, b - 10) for a in x] for b in x])
    seg = M.contours(cone, [5.0])
    radii = [math.hypot(px - 10, py - 10) for s in seg for px, py in ((s[1], s[2]), (s[3], s[4]))]
    assert len(seg) > 40 and max(abs(r - 5) for r in radii) < 0.02     # a circle of radius 5
    saddle = M.clean([0, 1], [0, 1], [[1, 0], [0, 1]])                               # a and c high, b and d low
    s = M.contours(saddle, [0.5])
    assert len(s) == 2 and {(round(a[1], 2), round(a[2], 2), round(a[3], 2), round(a[4], 2)) for a in s} == \
        {(0.5, 0.0, 1.0, 0.5), (0.5, 1.0, 0.0, 0.5)}                                 # mean 0.5 >= 0.5: a, c joined
    holed = M.clean([0, 1], [0, 1], [[1, None], [0, 1]])
    assert M.contours(holed, [0.5]) == []


def test_a_map_page_holds_its_data_whole(tmp_path):
    p = P.write_map(tmp_path / "eem.html", "sample 1: EEM", "counts", "emission (nm)", "excitation (nm)",
                    EM, EX, EEM, {"instrument": "the Duetta"}, tool="duettat")
    assert P.problems(p) == []
    d = P.data_of(p.read_text(encoding="utf-8"))
    assert d["kind"] == "map" and d["x"] == EM and d["y"] == EX and d["z"] == EEM and d["unit"] == "counts"
    assert p.stat().st_size < 200_000                                   # an EEM of 36 x 743, two decimals: a chat's
    assert len(P.PAGE_MAP) < 16_000
    with pytest.raises(ValueError):
        P.write_map(tmp_path / "bad.html", "t", "", "", "", [1, 2], [1], [[1]])
    t = p.read_text(encoding="utf-8")
    assert P.problems(t.replace('"z":[[', '"z":[[1,', 1))[0] == "the data's checksum does not match"


def test_write_plot_chooses_the_page(tmp_path):
    a = P.write_plot(tmp_path / "a.html", {"kind": "map", "title": "m", "x": [1, 2], "y": [1], "z": [[1, 2]]},
                     meta={"study": "s"})
    b = P.write_plot(tmp_path / "b.html", {"title": "l", "series": SERIES, "meta": {"set": "x"}}, meta={"study": "s"})
    assert P.data_of(a.read_text(encoding="utf-8"))["kind"] == "map"
    db = P.data_of(b.read_text(encoding="utf-8"))
    assert "kind" not in db and db["meta"] == {"study": "s", "set": "x"} and P.problems(b) == []


@pytest.mark.skipif(_chrome() is None, reason="no Playwright and Chrome here")
def test_the_map_page_works_in_a_browser_with_no_network(tmp_path):     # pragma: no cover - needs a browser
    from playwright.sync_api import sync_playwright
    page = P.write_map(tmp_path / "eem.html", "sample 1: EEM", "counts", "emission (nm)", "excitation (nm)",
                       EM, EX, EEM, {"instrument": "the Duetta"})
    bad = tmp_path / "bad.html"
    bad.write_text(page.read_text(encoding="utf-8").replace("9999.31", "9999.32", 1), encoding="utf-8")
    with sync_playwright() as pw:
        b = pw.chromium.launch(executable_path=shutil.which(_chrome()), args=["--no-sandbox"])
        try:
            ctx = b.new_context(offline=True, viewport={"width": 1000, "height": 900})
            reqs, errs = [], []
            ctx.on("request", lambda r: reqs.append(r.url))
            pg = ctx.new_page()
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
            pg.goto(page.as_uri())
            m = M.clean(EM, EX, EEM)
            lo, hi = M.auto_range(m)
            assert pg.evaluate("plotpage.range()") == [lo, hi]
            assert pg.evaluate("plotpage.read(450, 350)") == "emission (nm) 449.75 · excitation (nm) 350 · 9999.31 counts"
            assert pg.evaluate("plotpage.read(300, 590)").endswith("no value")
            for t in (0, 0.3, 0.5, 0.77, 1):                                  # the same colours as labt's Python
                assert pg.evaluate(f"plotpage.colour({t})") == M.colour(t)
            i, j = M.nearest_cell(m, 450, 350)
            assert pg.evaluate("plotpage.pixel(450, 350)") == M.colour(M.norm(m["z"][i][j], lo, hi))   # drawn
            assert pg.evaluate("plotpage.pixel(300, 590)") == M.NO_VALUE                               # grey
            pg.check("#con")
            assert pg.evaluate("plotpage.segments()") == len(M.contours(m, M.levels(lo, hi, 8)))     # as Python's
            box = pg.locator("#plot").bounding_box()

            def at(xv, yv):
                v = pg.evaluate("plotpage.view()")
                return (box["x"] + (84 + (xv - v[0]) / (v[1] - v[0]) * 704) * box["width"] / 900,
                        box["y"] + (468 - (yv - v[2]) / (v[3] - v[2]) * 436) * box["height"] / 520)   # T=32, B=52
            pg.mouse.move(*at(450, 350))
            assert pg.locator("#read").inner_text() == "emission (nm) 449.75 · excitation (nm) 350 · 9999.31 counts"
            pg.mouse.move(*at(400, 300))
            pg.mouse.down()
            pg.mouse.move(*at(500, 400))
            pg.mouse.up()
            v = pg.evaluate("plotpage.view()")
            assert 399 < v[0] < v[1] < 501 and 299 < v[2] < v[3] < 401                         # zoomed to the box
            csv = pg.evaluate("plotpage.csv()").splitlines()
            assert csv[0].startswith('"excitation (nm) \\ emission (nm)",') and len(csv) == 1 + 10
            pg.click("#auto")
            assert pg.evaluate("plotpage.range()")[1] == 9999.31
            pg.check("#log")
            r = pg.evaluate("plotpage.range()")
            assert r[0] > 0 and r == list(M.auto_range(m, log=True))                            # positive values only
            pg.fill("#lo", "100")
            pg.fill("#hi", "5000")
            assert pg.evaluate("plotpage.range()") == [100, 5000]
            pg.mouse.dblclick(*at(450, 350))
            assert pg.evaluate("plotpage.view()") == list(M.full_view(m))                       # the whole map
            pg.click("#csv")
            assert len(pg.locator("#csvtext").input_value().splitlines()) == 37
            assert not pg.locator("#bad").is_visible()
            pg.goto(bad.as_uri())
            assert pg.locator("#bad").is_visible()
            assert errs == [] and all(u.startswith(("file:", "data:")) for u in reqs), (errs, reqs)
        finally:
            b.close()
