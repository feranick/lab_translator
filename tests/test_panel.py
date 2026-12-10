"""The browser panel of a session (netpanel's panel): its one-time link made by another process of the PC, and the
query string reaching view() (phnt, 2026-12-09)."""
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
