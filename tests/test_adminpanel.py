"""labt.adminpanel: who may see and change, the changes, the end of a session, the page over HTTP, the SSH feed."""
import http.client
import io
import json
import threading

import pytest

from lab_translator import adminpanel as A
from lab_translator import facility as F
from lab_translator import sessions


@pytest.fixture()
def local(fac):
    return A.Local(fac)


def test_who(local, monkeypatch):
    assert local.who()["write"]
    monkeypatch.setenv("FAKE_ACCESS", "user")
    w = local.who()
    assert not w["ok"] and "FAKE_ACCESS=user" in w["why"]


def test_state_shows_the_instruments_limits_and_kinds(local):
    s = local.state()
    assert s["labels"]["z_range_um_max"] == ["largest 3D range", "um"] and s["kinds"] == ["image", "focus", "efi",
                                                                                         "series"]
    assert s["instrument_max"]["z_range_um_max"] == 3000 and s["usage_columns"] == ["beam_on_s"]
    assert s["users"][0]["admin"] and s["tool"] == "fake"


def test_changes_are_saved_and_logged(local, fac):
    assert local.act("set_limits", {"limits": {"z_range_um_max": 1000, "series_count_max": ""}})["ok"]
    assert fac.load_policy()[0]["limits"] == {"z_range_um_max": 1000}
    assert local.act("set_user", {"user": "PC\\ann", "row": {"allowed": True, "kinds": ["image"],
                                                              "limits": {"z_range_um_max": 200, "kv_max": ""}}})["ok"]
    row = fac.load_policy()[0]["users"]["PC\\ann"]
    assert row == {"allowed": True, "kinds": ["image"], "limits": {"z_range_um_max": 200}}
    assert local.act("remove_user", {"user": "pc\\ANN"})["ok"] and "PC\\ann" not in fac.load_policy()[0]["users"]
    with pytest.raises(ValueError, match="above the instrument's own"):
        local.act("set_limits", {"limits": {"z_range_um_max": 9000}})
    assert [c["change"][:6].lower() for c in fac.policy_log(3)] == ["user p", "user p", "limits"]


def test_read_only_admin_cannot_change(local, fac, monkeypatch):
    monkeypatch.setattr(F.Facility, "is_windows_admin", lambda self: False)
    w = local.who()
    assert w["ok"] and not w["write"]
    with pytest.raises(A.Refused):
        local.act("set_admins", {"admins": []})


def test_end_session_from_the_page(local, fac, inst):
    inst.reach_check = None
    s = sessions.Session(fac, serve=False)
    try:
        assert local.state()["session"]["id"] == s.id
        assert local.act("end_session", {"stop_request": False})["ok"]
        assert s.tick().startswith("ended by the admin")
        assert "ended the session of" in fac.policy_log(1)[0]["change"]
    finally:
        if not s.ended:
            s.end("test")


def test_csv(local, fac):
    fac.record_usage({"type": "request", "start": "2026-12-09 10:00:00", "kinds": ["image"], "beam_on_s": 3})
    csv = local.csv().splitlines()
    assert csv[0].startswith("type,user,request") and "beam_on_s" in csv[0] and "image" in csv[1]


def test_the_page_over_http(local):
    httpd = A.make_server(local, "fake", "the Fake")
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    port = httpd.server_address[1]
    try:
        def call(method, path, body=None, headers=None):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
            c.request(method, path, body=body, headers=headers or {})
            r = c.getresponse()
            return r.status, r.read()
        st, page = call("GET", f"/?k={httpd.key}")
        assert st == 200 and b"fake admin: the Fake" in page and b'"X-Fake":"1"' in page and b"__" not in page[:200]
        assert call("GET", "/state?k=nope")[0] == 403
        st, body = call("GET", f"/state?k={httpd.key}")
        assert st == 200 and json.loads(body)["who"]["write"]
        ok = {"Content-Type": "application/json", "X-Fake": "1"}
        st, body = call("POST", f"/act?k={httpd.key}", json.dumps({"change": "set_admins", "args": {
            "admins": [F.current_user(), "PC\\boss"]}}), ok)
        assert st == 200 and json.loads(body)["ok"]
        assert call("POST", f"/act?k={httpd.key}", "{}", {"Content-Type": "application/json"})[0] == 403
        st, body = call("GET", f"/usage.csv?k={httpd.key}&since=2026-01-01")
        assert st == 200 and body.startswith(b"type,user")
        assert call("GET", f"/state?k={httpd.key}&since=yesterday")[0] == 400
    finally:
        httpd.shutdown()


def test_the_ssh_feed(local):
    inp = io.StringIO("\n".join(json.dumps(q) for q in (
        {"id": 1, "op": "state"}, {"id": 2, "op": "act", "change": "nope", "args": {}}, {"id": 3, "op": "csv"})) + "\n")
    out = io.StringIO()
    A.feed(local, inp, out)
    ans = [json.loads(x) for x in out.getvalue().splitlines()]
    assert ans[0]["ok"] and ans[0]["result"]["where"] == "the PC, over SSH"
    assert not ans[1]["ok"] and "unknown change" in ans[1]["error"]
    assert ans[2]["result"].startswith("type,")


def test_main_closes_ssh_and_server_on_interrupt(fac, monkeypatch):
    closed = []

    class FakeSsh:
        def __init__(self, dest, remote):
            pass

        def close(self):
            closed.append("ssh")

    class FakeHttpd:
        url = "http://127.0.0.1:9999/?k=test"

        def serve_forever(self, poll_interval=0.5):
            raise KeyboardInterrupt

        def server_close(self):
            closed.append("httpd")

    monkeypatch.setattr(A, "Ssh", FakeSsh)
    monkeypatch.setattr(A, "make_server", lambda src, t, title, port: FakeHttpd())
    assert A.main(fac, ssh="user@pc", open_browser=False) == 0
    assert closed == ["httpd", "ssh"]
