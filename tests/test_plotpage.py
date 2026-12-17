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
