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


def test_the_address_users_reach_this_pc_at(local, fac):
    """instront 2026-12-12: the PC's full name did not route from users' computers, only its IP; nothing set the
    session line's address. Set on the page ("For users"), kept in the policy, listed in the certificate."""
    from lab_translator import tls
    assert local.state()["for_users"] is None                # no certificate yet (admin init makes it)
    tls.ensure_cert(fac.tls_dir(), "fake")
    fu = local.state()["for_users"]
    assert fu["given"] == "" and fu["host"] == fu["auto"] == tls.line_host()
    with pytest.raises(ValueError, match="not a host name or an IP"):
        local.act("set_address", {"address": "https://10.53.7.131:8999"})
    r = local.act("set_address", {"address": "10.53.7.131"})
    assert r["ok"] and "made again" in r["change"]
    assert fac.load_policy()[0]["address"] == "10.53.7.131" and fac.address() == "10.53.7.131"
    fu = local.state()["for_users"]
    assert fu["address"] == "10.53.7.131:8999" and fu["given"] == "10.53.7.131" and fu["in_cert"]
    pem = next(fac.tls_dir().glob("fake-cert.pem")).read_bytes()
    assert "10.53.7.131" in tls.cert_info(pem)["ips"] and fu["fingerprint"] == tls.short_fingerprint(
        tls.fingerprint_of(pem))
    s = sessions.Session(fac, serve=False)                  # the session's line: the admin's address
    try:
        assert s.line_host() == "10.53.7.131" and s.to_dict()["line_host"] == "10.53.7.131"
        assert s.fingerprint == tls.fingerprint_of(pem)      # the certificate already listed it: not made again
    finally:
        s.end("test")
    assert local.act("set_address", {"address": ""})["ok"] and "address" not in fac.load_policy()[0]
    assert fac.address() is None and local.state()["for_users"]["host"] == tls.line_host()


def test_for_users_says_when_the_certificate_should_be_made_again(local, fac, monkeypatch):
    """labt 2026.12.19.5: a user's session serves a certificate it cannot renew; the page shows its end and says when
    it should be made again, and Save makes it (a new fingerprint)."""
    from lab_translator import tls
    monkeypatch.setattr(tls, "firewall_status", lambda port, names, programs: None)
    monkeypatch.setattr(tls, "firewall_rule_present", lambda port, names: None)
    nm = tls.names()
    d = fac.tls_dir()
    d.mkdir(parents=True, exist_ok=True)
    tls.make_cert(d / "fake-cert.pem", d / "fake-key.pem", nm["dns"], nm["ips"], "fake")      # 820 days
    fu = local.state()["for_users"]
    assert fu["not_after"] and fu["renew"] == ""
    tls.make_cert(d / "fake-cert.pem", d / "fake-key.pem", nm["dns"], nm["ips"], "fake", days=10)
    old = tls.fingerprint_of((d / "fake-cert.pem").read_bytes())
    local._for_users_cache = None
    fu = local.state()["for_users"]
    assert fu["renew"].startswith("it ends") and fu["fingerprint_full"] == old
    r = local.act("set_address", {"address": ""})                     # Save, the address as it is
    assert r["ok"] and "every user pairs again" in r["change"]
    fu = local.state()["for_users"]
    assert fu["renew"] == "" and fu["fingerprint_full"] != old


def test_for_users_says_what_the_firewall_stops(local, fac, monkeypatch):
    """innot's tester (labt 2026.12.18.2): the rule was there, for domain and private networks, and the PC's network
    is Public: the page said nothing. It now says what stops users' chats, with the commands that fix it."""
    from lab_translator import tls
    tls.ensure_cert(fac.tls_dir(), "fake")
    progs = [r"D:\fake\python\pythonw.exe", r"D:\fake\python\python.exe"]
    seen = []
    monkeypatch.setattr(tls, "setup_programs", lambda: progs)

    def status(port, names, programs):
        seen.append((port, names, programs))
        return {"rule": True, "profiles": ["Domain", "Private"], "current": ["Public"], "covers": False, "blocked": []}
    monkeypatch.setattr(tls, "firewall_status", status)
    fu = local.state()["for_users"]
    assert seen == [(fac.inst.port, ("fake session",), progs)]
    assert fu["firewall"] is False and "this PC is on a Public network" in fu["firewall_note"]
    assert fu["firewall_command"] == tls.firewall_command("fake session", seen[0][0], progs)
    assert "profile=any" in fu["firewall_command"] and 'program="D:\\fake\\python\\pythonw.exe"' in fu[
        "firewall_command"]
    local._for_users_cache = None
    monkeypatch.setattr(tls, "firewall_status", lambda port, names, programs: None)   # netsh's words unread
    monkeypatch.setattr(tls, "firewall_rule_present", lambda port, names: None)
    assert local.state()["for_users"]["firewall"] is None


def test_a_bad_address_in_the_policy_is_an_error(fac):
    pol, _ = fac.load_policy()
    assert fac.check_policy({**pol, "address": "pc lab"}, fac.inst.profile())[0].startswith("address: ")
    assert fac.check_policy({**pol, "address": "fe80::1"}, fac.inst.profile()) == []
    assert F.address_problem("x:8999") and not F.address_problem("brkrspc-instron.mit.edu")


def test_every_account_that_starts_a_session_is_seen_at_once(local, fac, inst, monkeypatch):
    """labt 2026.12.15.4: the PC's log-on is the check (IT, and the lab manager who trained them), so the defaults can
    let accounts in; an account is recorded when its session starts, allowed or refused, before any request or the
    session's end, and the admin page shows it as new until the accounts are marked reviewed."""
    inst.reach_check = None
    me = F.current_user()
    assert local.act("set_admins", {"admins": []})["ok"]                # a user here, not a listed admin
    monkeypatch.setenv("FAKE_ACCESS", "user")
    with pytest.raises(sessions.Refused, match="not allowed"):        # the defaults' allowed: off, as made
        sessions.Session(fac, serve=False)
    rec = json.loads(fac.seen_path(me).read_text(encoding="utf-8"))
    assert rec["refused"] == 1 and rec["sessions"] == 0 and "not allowed" in rec["last_refused"]["why"]
    monkeypatch.delenv("FAKE_ACCESS")
    assert local.act("set_defaults", {"defaults": {"allowed": True, "kinds": ["image", "focus"]}})["ok"]
    monkeypatch.setenv("FAKE_ACCESS", "user")
    s = sessions.Session(fac, serve=False)                               # allowed by the defaults
    try:
        monkeypatch.delenv("FAKE_ACCESS")
        u = next(x for x in local.state()["users"] if F.norm(x["user"]) == F.norm(me))
        assert u["new"] and u["sessions"] == 1 and u["refused"] == 1 and u["first_seen"] and not u["own"], u
        assert u["requests"] == 0 and u["effective"]["allowed"]          # no request, no session's end yet
    finally:
        s.end("test")
    assert local.act("mark_reviewed", {})["ok"] and local.state()["users_reviewed"]
    assert not next(x for x in local.state()["users"] if F.norm(x["user"]) == F.norm(me))["new"]
    assert fac.policy_log(1)[0]["change"] == "accounts marked reviewed"


def test_an_own_row_from_the_defaults(local, fac):
    """The page's "Own row" for an account on the defaults: its row starts as a copy of them, to be edited."""
    assert local.act("set_defaults", {"defaults": {"allowed": True, "kinds": ["image"], "session_hours_max": 2}})["ok"]
    assert local.act("row_from_defaults", {"user": "PC\\cat"})["ok"]
    assert fac.load_policy()[0]["users"]["PC\\cat"] == {"allowed": True, "kinds": ["image"], "session_hours_max": 2}
    with pytest.raises(ValueError, match="has its own row already"):
        local.act("row_from_defaults", {"user": "pc\\CAT"})
    assert "from the defaults" in fac.policy_log(1)[0]["change"]
