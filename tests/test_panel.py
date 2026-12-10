"""The browser panel of a session (netpanel's panel): its one-time link made by another process of the PC, and the
query string reaching view() (phnt, 2026-12-09); the page's POST body reaching stop/answer and the panel's answer
reaching the page (ls6t, 2026-12-09)."""
import http.client
import json
import ssl
from urllib.parse import urlsplit

import pytest

from lab_translator import codes, sessions


class Panel:
    def __init__(self):
        self.queries = []

    def page(self):
        return "<!doctype html><title>panel</title>"

    def view(self, query):
        self.queries.append(query)
        return {"picture": None if query.get("have") == "k1" else "PNG...", "key": "k1"}

    def stop(self, request):
        pass

    def answer(self, request, yes):
        pass


@pytest.fixture()
def psess(fac, inst, monkeypatch):
    inst.port = 0
    monkeypatch.setattr(sessions, "END_ANSWER_S", 0.1)
    p = Panel()
    s = sessions.Session(fac, network_host="127.0.0.1", panel=p)
    s.serve_in_background()
    yield s, p
    s.end("test over")
    s.close(wait=False)


def get(port, path, cookie=None):
    ctx = ssl.create_default_context()
    ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
    c = http.client.HTTPSConnection("127.0.0.1", port, timeout=10, context=ctx)
    h = {"Host": f"127.0.0.1:{port}"}
    if cookie:
        h["Cookie"] = cookie
    c.request("GET", path, headers=h)
    r = c.getresponse()
    body = r.read()
    return r.status, dict(r.getheaders()), body


def test_a_link_from_another_process_opens_the_sessions_panel(psess, fac):
    """phnt: the chat reaches phnt over SSH, outside the session's process; its panel_access must make a code the
    session's server accepts (the codes in live\\, shared)."""
    s, p = psess
    codes_seen_by_the_session = s.server.codes
    link = sessions.panel_link(fac)                         # as another process would: only the facility
    assert link["ok"] and link["fingerprint"] == s.fingerprint
    assert isinstance(codes_seen_by_the_session, codes.Codes)
    st, h, _ = get(s.port, urlsplit(link["link"]).path + "?" + urlsplit(link["link"]).query)
    assert st == 303 and "Set-Cookie" in h
    cookie = h["Set-Cookie"].split(";")[0]
    st, _, body = get(s.port, "/view?have=k1", cookie)
    assert st == 200 and json.loads(body)["picture"] is None and p.queries[-1] == {"have": "k1"}
    st, _, body = get(s.port, "/view", cookie)
    assert json.loads(body)["picture"] == "PNG..." and p.queries[-1] == {}
    st, _, _ = get(s.port, urlsplit(link["link"]).path + "?" + urlsplit(link["link"]).query)
    assert st == 403                                         # one use
    assert s.panel_link()["ok"]


def test_a_panel_without_a_query_argument_still_works(fac, inst, monkeypatch):
    class Old(Panel):
        def view(self):
            return {"old": True}
    inst.port = 0
    monkeypatch.setattr(sessions, "END_ANSWER_S", 0.1)
    s = sessions.Session(fac, network_host="127.0.0.1", panel=Old())
    s.serve_in_background()
    try:
        link = s.panel_link()
        st, h, _ = get(s.port, "/?" + urlsplit(link["link"]).query)
        st, _, body = get(s.port, "/view?have=x", h["Set-Cookie"].split(";")[0])
        assert st == 200 and json.loads(body) == {"old": True}
    finally:
        s.end("test over")
        s.close(wait=False)


def test_no_facility_folder_no_link(inst):
    """phnt (2026-12-09): panel_link raised a TypeError on a PC without a facility folder."""
    from lab_translator import facility as F
    r = sessions.panel_link(F.Facility(inst))                # init never ran: no facility folder
    assert r["ok"] is False and "no facility folder" in r["error"] and "fake admin init" in r["error"]


def post(port, path, cookie, body, tool):
    ctx = ssl.create_default_context()
    ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
    c = http.client.HTTPSConnection("127.0.0.1", port, timeout=10, context=ctx)
    raw = json.dumps(body).encode()
    c.request("POST", path, body=raw, headers={
        "Host": f"127.0.0.1:{port}", "Cookie": cookie, f"X-{tool}": "1", "Origin": f"https://127.0.0.1:{port}",
        "Content-Type": "application/json", "Content-Length": str(len(raw))})
    r = c.getresponse()
    return r.status, json.loads(r.read() or b"null")


def _served(fac, inst, monkeypatch, panel):
    inst.port = 0
    monkeypatch.setattr(sessions, "END_ANSWER_S", 0.1)
    s = sessions.Session(fac, network_host="127.0.0.1", panel=panel)
    s.serve_in_background()
    _, h, _ = get(s.port, "/?" + urlsplit(s.panel_link()["link"]).query)
    return s, h["Set-Cookie"].split(";")[0]


def test_the_page_body_reaches_answer_and_the_panels_answer_reaches_the_page(fac, inst, monkeypatch):
    """ls6t (item 8): a click answers only the question it was for (its seq), and the page learns why it did not."""
    class Seq(Panel):
        waiting, answered, stopped = 7, [], []

        def answer(self, request, yes, body=None):
            if (body or {}).get("boom"):
                raise RuntimeError("the bridge is gone")
            if (body or {}).get("seq") != self.waiting:
                return {"ok": False, "error": "the question changed: look again"}
            self.answered.append((request, yes))
            return {"ok": True, "answered": "yes" if yes else "no"}

        def stop(self, request, body=None):
            self.stopped.append((request, (body or {}).get("why")))
    p = Seq()
    s, cookie = _served(fac, inst, monkeypatch, p)
    try:
        st, r = post(s.port, "/answer", cookie, {"request": "r1", "yes": True, "seq": 6}, inst.tool)
        assert st == 200 and r == {"ok": False, "error": "the question changed: look again"} and p.answered == []
        st, r = post(s.port, "/answer", cookie, {"request": "r1", "yes": True, "seq": 7}, inst.tool)
        assert r == {"ok": True, "answered": "yes"} and p.answered == [("r1", True)]
        st, r = post(s.port, "/stop", cookie, {"request": "r1", "why": "page"}, inst.tool)
        assert r == {"ok": True} and p.stopped == [("r1", "page")]          # None returned: ok as before
        st, r = post(s.port, "/answer", cookie, {"request": "r1", "yes": True, "boom": 1}, inst.tool)
        assert st == 200 and r == {"ok": False, "error": "RuntimeError: the bridge is gone"}
    finally:
        s.end("test over")
        s.close(wait=False)


def test_a_panel_with_the_old_stop_and_answer_still_works(fac, inst, monkeypatch):
    class Old(Panel):
        calls = []

        def answer(self, request, yes):
            self.calls.append(("answer", request, yes))

        def stop(self, request):
            self.calls.append(("stop", request))
    p = Old()
    s, cookie = _served(fac, inst, monkeypatch, p)
    try:
        assert post(s.port, "/answer", cookie, {"request": "r1", "yes": False, "seq": 3}, inst.tool) == (200, {"ok": True})
        assert post(s.port, "/stop", cookie, {"request": "r1"}, inst.tool) == (200, {"ok": True})
        assert p.calls == [("answer", "r1", False), ("stop", "r1")]
    finally:
        s.end("test over")
        s.close(wait=False)


def test_takes_counts_the_positional_arguments():
    from lab_translator import netpanel
    assert netpanel._takes(lambda a, b, c=None: 0, 3) and netpanel._takes(lambda *a: 0, 3)
    assert not netpanel._takes(lambda a, b: 0, 3)
