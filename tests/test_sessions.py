"""labt.sessions: a session over real HTTPS on 127.0.0.1 with the fake instrument: refusals, pairing, the token,
tools, the end (window, admin, longest session held by a request, grace), the usage line."""
import json
import os
import ssl
import time
import urllib.error
import urllib.request

import pytest

from lab_translator import facility as F
from lab_translator import netpanel, sessions, store


def allow(fac, **row):
    pol, _ = fac.load_policy()
    pol["users"][F.current_user()] = {"allowed": True, **row}
    fac.save_policy(pol, "test")


@pytest.fixture()
def wired(fac, inst, monkeypatch):
    """The fake instrument's session needs: tools, a lock, cancel."""
    calls = {"cancel": [], "holder": None}

    def study_format() -> dict:
        """The format."""
        return {"kinds": ["image"]}

    def run_studies(studies: dict) -> dict:
        """Runs."""
        return {"ok": True, "request": "r1", "n": len(studies)}

    def get_image(request: str) -> dict:
        """An image."""
        return {"_image": b"\x89PNG", "text": f"of {request}"}

    inst.tools = sessions.FunctionTools({"study_format": study_format, "run_studies": run_studies,
                                         "get_image": get_image})
    inst.instructions = "fake session"
    inst.instrument_name = lambda: "FAKE-1"
    inst.lock_holder = lambda: calls["holder"]
    inst.cancel = lambda request, by: calls["cancel"].append((request, by))
    inst.reach_check = lambda: {"ok": True}
    inst.port = 0
    monkeypatch.setattr(sessions, "END_ANSWER_S", 0.2)
    return calls


@pytest.fixture()
def session(fac, wired):
    s = sessions.Session(fac, network_host="127.0.0.1")
    s.serve_in_background()
    yield s
    if not s.ended:
        s.end("test over")
    s.close(wait=False)


def post(s, body, token=None, raw=False):
    ctx = ssl.create_default_context()
    ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
    h = {"Content-Type": "application/json", "Host": f"127.0.0.1:{s.port}"}
    if token:
        h["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(f"https://127.0.0.1:{s.port}/mcp", data=json.dumps(body).encode(), headers=h)
    try:
        with urllib.request.urlopen(req, context=ctx, timeout=10) as r:
            return r.status, _body(r.read())
    except urllib.error.HTTPError as e:
        return e.code, _body(e.read())


def _body(b):
    try:
        return json.loads(b or b"null")
    except ValueError:
        return b.decode()


def rpc(s, method, params=None, token=None, mid=1):
    return post(s, {"jsonrpc": "2.0", "id": mid, "method": method, "params": params or {}}, token)


def call(s, name, args, token=None):
    st, r = rpc(s, "tools/call", {"name": name, "arguments": args}, token)
    assert st == 200, r
    res = r["result"]
    t = res["content"][0].get("text", "")
    return res.get("isError", False), (json.loads(t) if t[:1] == "{" else t), res


def test_the_line_and_the_certificate(session):
    line = session.line()
    addr, code, fp = line.split(" ")
    assert addr == f"127.0.0.1:{session.port}" and len(code) == 9 and code[4] == "-"
    assert netpanel.peer_fingerprint("127.0.0.1", session.port).replace(":", "").startswith(fp.replace("-", ""))


def test_pair_then_tools(session):
    st, r = rpc(session, "initialize", {"protocolVersion": "2025-06-18"})
    assert r["result"]["serverInfo"]["name"] == "fake-session" and r["result"]["instructions"] == "fake session"
    names = [t["name"] for t in rpc(session, "tools/list")[1]["result"]["tools"]]
    assert names[0] == "pair" and {"study_format", "run_studies", "get_image"} <= set(names)
    err, out, _ = call(session, "run_studies", {"studies": {}})
    assert err and "pair first" in out
    assert call(session, "study_format", {})[1] == {"kinds": ["image"]}          # open before pairing
    err, out, _ = call(session, "pair", {"code": "AAAA-AAAA"})
    assert err and "not the code" in out and "4 tries left" in out
    err, out, _ = call(session, "pair", {"code": session.code.lower()})
    assert not err and out["instrument_name"] == "FAKE-1" and out["user"] == F.current_user()
    tok = out["token"]
    assert call(session, "run_studies", {"studies": {"a": {}}}, tok)[1]["n"] == 1
    _, _, res = call(session, "get_image", {"request": "r1"}, tok)
    assert res["content"][0]["type"] == "image" and res["content"][1]["text"] == "of r1"
    rec = store.read_json(session.files.session_path())
    assert rec["paired"] and tok not in json.dumps(rec)


def test_a_used_code_and_a_new_pairing_replaces_the_token(session):
    first = session.code
    tok1 = call(session, "pair", {"code": first})[1]["token"]
    err, out, _ = call(session, "pair", {"code": first})
    assert err and "used already" in out
    session.new_code()
    tok2 = call(session, "pair", {"code": session.code})[1]["token"]
    st, r = rpc(session, "tools/list", token=tok1)
    assert st == 401 and "another chat paired" in r["error"]["message"]
    assert rpc(session, "tools/list", token=tok2)[0] == 200


def test_bad_requests(session):
    assert post(session, [1])[0] == 400
    assert post(session, {"jsonrpc": "2.0", "method": "x"})[0] == 202            # a notification
    assert rpc(session, "nope")[1]["error"]["code"] == -32601


def test_one_session_at_a_time(session, fac):
    # this account's own session, still open: said as such (the Phenom, 10 Dec: "WIN\\ferralis has the Phenom ... ask
    # them" to WIN\\ferralis)
    with pytest.raises(sessions.Refused, match="your own session on the Fake is still open"):
        sessions.Session(fac, serve=False)
    # another account's: who has it
    rec = store.read_json(session.files.session_path())
    store.write_json(session.files.session_path(), {**rec, "user": "PC\\bob", "display": "PC\\bob"})
    with pytest.raises(sessions.Refused, match="PC\\\\bob has the Fake"):
        sessions.Session(fac, serve=False)
    store.write_json(session.files.session_path(), rec)


def test_a_session_whose_pid_another_process_took_is_gone(fac, wired):
    """The Phenom, 10 Dec: a session ended by a log-off kept its record; after the next log-in Windows had given its pid
    to another process, which counted as the session still running, and the account's next session was refused. A
    record now keeps its process's start time; a pid with another start time is another process."""
    from lab_translator import procs
    s = sessions.Session(fac, serve=False)
    for _ in range(100):
        if s.reach is not None:
            break
        time.sleep(0.02)
    time.sleep(0.05)
    rec = s.to_dict()
    assert rec["pid"] == os.getpid() and rec["pid_started"] == pytest.approx(procs.started_at(), abs=0.01)
    assert procs.record_alive(rec)
    sessions._ACTIVE = None
    # the same pid, a process started an hour before this one: not the session's process
    store.write_json(s.files.session_path(), {**rec, "pid_started": rec["pid_started"] - 3600})
    assert s.files.current() is None
    assert store.read_json(s.files.session_path())["ended"].startswith("ended without closing")
    assert fac.read_usage()[0]["outcome"].startswith("ended without closing")
    # an older record (no pid_started): a process started after the record was made is not its process
    old = {k: v for k, v in rec.items() if k != "pid_started"}
    assert not procs.record_alive({**old, "started_at": procs.started_at() - 3600})
    assert procs.record_alive({**old, "started_at": time.time()})
    # and a new session starts
    s2 = sessions.Session(fac, serve=False)
    assert s2.previous and s2.previous["pid_started"] is not None
    s2.end("test over")


def test_a_pid_is_told_apart_by_its_start_time():
    from lab_translator import procs
    t = procs.started_at()
    assert t and procs.pid_alive(os.getpid(), t) and not procs.pid_alive(os.getpid(), t - 10)
    assert not procs.pid_alive(2 ** 22 + 12345) and procs.started_at(2 ** 22 + 12345) is None
    assert not procs.record_alive({"pid": None})


def test_a_user_not_allowed_or_another_accounts_request(fac, wired, monkeypatch):
    monkeypatch.setenv("FAKE_ACCESS", "user")
    with pytest.raises(sessions.Refused, match="not allowed to run the Fake"):
        sessions.Session(fac, serve=False)
    monkeypatch.delenv("FAKE_ACCESS")
    wired["holder"] = {"user": "PC\\bob", "request": "r9", "since": "10:00"}
    with pytest.raises(sessions.Refused, match="bob's request is running"):
        sessions.Session(fac, serve=False)


def test_the_end_revokes_and_answers_with_the_reason(session, fac):
    tok = call(session, "pair", {"code": session.code})[1]["token"]
    session.end("ended at the Fake")
    st, r = rpc(session, "tools/list", token=tok)
    assert st == 401 and "ended at the Fake" in r["error"]["message"]
    rec = store.read_json(session.files.session_path())
    assert rec["ended"] == "ended at the Fake" and not rec["paired"]
    assert session.files.current() is None
    assert session.files.ended_info(sid=session.id)["how"] == "ended at the Fake"
    rows = fac.read_usage()
    assert rows[0]["type"] == "session" and rows[0]["outcome"] == "ended at the Fake"


def test_the_admin_ends_it_and_may_stop_the_request(session, wired):
    wired["holder"] = {"user": F.current_user(), "request": "r1"}
    assert session.files.request_end("PC\\admin", stop_request=True)["ok"]
    assert session.tick().startswith("ended by the admin PC\\admin")
    assert wired["cancel"] and wired["cancel"][0][0] == "r1"


def test_an_end_request_for_another_session_is_ignored(session):
    store.write_json(session.files.end_path(), {"pid": os.getpid(), "id": "someone-else", "time": time.time(),
                                                "by": "x"})
    assert session.tick() is None


def test_longest_session_held_by_a_request_then_grace(session, wired):
    t = session.expires + 1
    wired["holder"] = {"user": F.current_user(), "request": "r1"}
    assert session.tick(now=t) is None and session._held
    wired["holder"] = None
    assert session.tick(now=t + 10) is None and session.grace_until == pytest.approx(t + 10 + sessions.GRACE_S)
    assert "time to fetch" in session.until_text()
    assert session.tick(now=t + 10 + sessions.GRACE_S + 1) == "the longest session for this account ended"


def test_check_request_without_unsupervised(fac, wired, monkeypatch):
    allow(fac, session_hours_max=1)
    monkeypatch.setenv("FAKE_ACCESS", "user")
    s = sessions.Session(fac, serve=False)
    try:
        assert s.hours == 1 and not s.unsupervised
        assert s.check_request(30) is None
        assert "not allowed unsupervised runs" in s.check_request(90)
    finally:
        s.end("test")


def test_a_session_left_by_a_gone_process_is_cleared(fac, wired):
    s = sessions.Session(fac, serve=False)
    for _ in range(100):                     # the background reach check writes the record once more
        if s.reach is not None:
            break
        time.sleep(0.02)
    time.sleep(0.05)
    rec = s.to_dict()
    sessions._ACTIVE = None
    store.write_json(s.files.session_path(), {**rec, "pid": 999999})
    assert s.files.current() is None
    assert store.read_json(s.files.session_path())["ended"].startswith("ended without closing")
    assert fac.read_usage()[0]["outcome"].startswith("ended without closing")


def test_a_session_usage_sums_the_instruments_columns(fac, wired):
    s = sessions.Session(fac, serve=False)
    start = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(s.started + 1))
    fac.record_usage({"type": "request", "start": start, "beam_on_s": 12.5})
    fac.record_usage({"type": "request", "start": start, "beam_on_s": 2.5})
    time.sleep(1.1)
    s.end("done")
    row = next(r for r in fac.read_usage() if r["type"] == "session")
    assert row["beam_on_s"] == 15.0


def test_a_foreign_host_and_get_mcp(session):
    ctx = ssl.create_default_context()
    ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
    req = urllib.request.Request(f"https://127.0.0.1:{session.port}/mcp", headers={"Host": "evil.example"})
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(req, context=ctx, timeout=10)
    assert e.value.code == 403
    req = urllib.request.Request(f"https://127.0.0.1:{session.port}/mcp")
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(req, context=ctx, timeout=10)
    assert e.value.code == 405


def test_the_reach_check_is_done_again_until_the_instrument_answers(fac, inst, wired, monkeypatch):
    """instront 2026-12-12: a facility window's red "cannot be reached" was checked once, before the window's own
    bridge started, and stayed. It is checked again while it fails (every REACH_RETRY_S), and at once on
    recheck_reach() (the window's bridge just started); once it answers, the warning is gone."""
    reachable = {"now": False, "n": 0}

    def check():
        reachable["n"] += 1
        return {"ok": True} if reachable["now"] else {"ok": False, "error": "the bridge has never run"}
    inst.reach_check = check
    monkeypatch.setattr(sessions, "REACH_RETRY_S", 0.2)
    s = sessions.Session(fac, serve=False)
    try:
        for _ in range(100):
            if s.reach is not None:
                break
            time.sleep(0.02)
        assert s.reach == {"ok": False, "error": "the bridge has never run"}
        time.sleep(0.5)
        assert reachable["n"] >= 2                                    # tried again while it fails
        reachable["now"] = True
        for _ in range(100):
            if s.reach.get("ok"):
                break
            time.sleep(0.02)
        for _ in range(100):                                          # the record follows
            if store.read_json(s.files.session_path()).get("instrument_reached") == {"ok": True}:
                break
            time.sleep(0.02)
        assert s.reach == {"ok": True} and store.read_json(s.files.session_path())["instrument_reached"] == {"ok": True}
        n = reachable["n"]
        time.sleep(0.5)
        assert reachable["n"] == n                                    # answered: no more checks
        monkeypatch.setattr(sessions, "REACH_RETRY_S", 60)
        reachable["now"] = False
        s.recheck_reach()                                             # at once, and again while it fails
        for _ in range(100):
            if not s.reach.get("ok"):
                break
            time.sleep(0.02)
        assert not s.reach["ok"]
        reachable["now"] = True
        s.recheck_reach()
        for _ in range(100):
            if s.reach.get("ok"):
                break
            time.sleep(0.02)
        assert s.reach["ok"]                                          # no 60 s wait: woken
    finally:
        s.end("test")
