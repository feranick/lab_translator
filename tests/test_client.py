"""labt-client against a real labt session over HTTPS on 127.0.0.1 (the fake instrument)."""
import io
import json
import threading
import time

import pytest

from lab_translator import client as C


@pytest.fixture()
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "userhome"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "userhome"))       # Windows' home folder
    monkeypatch.delenv("LABT_CLIENT_DIR", raising=False)
    monkeypatch.setattr(C, "NAME", "fake")
    return tmp_path / "userhome"


def parts(s):
    addr, code, fp = s.line().split(" ")
    return addr, code, fp


def test_pair_then_forward(home, sess):
    cl = C.Client()
    names = [t["name"] for t in cl.tools()]
    assert names[:2] == ["pair", "check_connection"]
    assert json.loads(cl.call("run_studies", {"studies": {}})["content"][0]["text"])["error"].startswith("pair first")
    addr, code, fp = parts(sess)
    out = cl.pair(addr, code.lower(), fp)
    assert out["ok"] and out["instrument_name"] == "FAKE-1" and out["tool"] == "fake" and "token" not in out
    assert cl.paired() and (home / ".labt-client" / "fake" / "session.json").exists()
    assert {"study_format", "run_studies"} <= {t["name"] for t in cl.tools()}
    r = cl.call("run_studies", {"studies": {"a": {}}})
    assert json.loads(r["content"][0]["text"])["request"] == "r1"
    assert C.Client().paired()                                  # an app restart keeps the token


def test_a_wrong_fingerprint_sends_nothing(home, sess):
    addr, code, fp = parts(sess)
    wrong = ("0" if fp[0] != "0" else "1") + fp[1:]
    out = C.Client().pair(addr, code, wrong)
    assert not out["ok"] and "the code was NOT sent" in out["error"]
    assert sess.codes.state()["live"] and sess.codes._read().get("wrong", 0) == 0     # nothing reached the PC


def test_another_instruments_entry_refuses_before_the_code(home, sess, monkeypatch):
    """2026-12-09: the Phenom's extension paired with the DSX's session (and showed the Phenom's tools)."""
    monkeypatch.setattr(C, "NAME", "phnt")
    addr, code, fp = parts(sess)
    out = C.Client().pair(addr, code, fp)
    assert not out["ok"] and "the code was NOT sent" in out["error"] and "labt-client-fake.mcpb" in out["error"]
    assert sess.codes.state()["live"] and not sess.token_hash                  # the code still unused
    monkeypatch.setattr(C, "NAME", "fake-2")                                    # a second entry for the same kind
    assert C.Client().pair(addr, code, fp)["ok"]


def test_the_entry_for_any_instrument_needs_no_restart(home, sess, monkeypatch):
    """2026-12-09: Claude desktop showed the new instrument's tools only after a restart. 2026-12-10: no restart:
    the new instrument's tools through instrument_tools and call until the app lists them by name."""
    monkeypatch.setattr(C, "NAME", None)
    addr, code, fp = parts(sess)
    out = C.Client().pair(addr, code, fp)
    assert out["ok"] and out["tools_through_call"] and "no restart is needed" in out["note"]
    C.Client().tools()                                                # the app lists the tools again (a restart)
    out = C.Client().pair(addr, sess.new_code(), fp)                 # listed by name now: nothing to say
    assert out["ok"] and "tools_through_call" not in out
    cl = C.Client()
    cl.book["listed"] = "phnt"                                        # the app listed the Phenom's tools
    out = cl.pair(addr, sess.new_code(), fp)
    assert out["tools_through_call"] and "the tools of another instrument (phnt)" in out["note"]
    monkeypatch.setattr(C, "NAME", "fake")                            # an instrument's own entry: never
    assert "tools_through_call" not in C.Client().pair(addr, sess.new_code(), fp)


def test_the_instruments_tools_through_call(home, sess, monkeypatch):
    """The app listed another instrument's tools (it read them at start): the chat sees and runs this one's anyway."""
    monkeypatch.setattr(C, "NAME", None)
    cl = C.Client()
    names = [t["name"] for t in cl.tools()]
    assert names[:4] == ["pair", "check_connection", "instrument_tools", "call"]
    body = lambda r: json.loads(r["content"][0]["text"])  # noqa: E731
    assert body(cl.call("call", {"tool": "study_format"}))["error"].startswith("pair first")
    addr, code, fp = parts(sess)
    assert cl.pair(addr, code, fp)["ok"]
    t = body(cl.call("instrument_tools", {}))
    assert t["ok"] and t["instrument"] == "fake" and {"study_format", "run_studies"} <= {x["name"] for x in t["tools"]}
    assert not {"pair", "call", "instrument_tools"} & {x["name"] for x in t["tools"]}
    one = body(cl.call("instrument_tools", {"name": "run_studies"}))
    assert [x["name"] for x in one["tools"]] == ["run_studies"] and "inputSchema" in one["tools"][0]
    assert not body(cl.call("instrument_tools", {"name": "nope"}))["ok"]
    r = cl.call("call", {"tool": "run_studies", "arguments": {"studies": {"a": {}}}})
    assert body(r)["request"] == "r1"                                 # the same as run_studies by name
    r = cl.call("call", {"tool": "run_studies", "arguments": '{"studies": {"b": {}}}'})
    assert body(r)["ok"]                                              # arguments as JSON text too
    for bad in ({"tool": "call"}, {"tool": ""}, {"tool": "run_studies", "arguments": [1]}):
        assert cl.call("call", bad)["isError"]


def test_check_connection(home, sess):
    r = C.Client().check(parts(sess)[0])
    assert r["ok"] and r["wrong_fingerprint_refused"] and r["fingerprint"] == parts(sess)[2]


def test_a_changed_certificate_is_refused(home, sess):
    cl = C.Client()
    addr, code, fp = parts(sess)
    assert cl.pair(addr, code, fp)["ok"]
    cl.pins[C._pin_key(addr)] = "AB" * 32
    r = cl.call("study_format", {})
    assert r["isError"] and "changed since this computer last paired" in r["content"][0]["text"]


def test_the_end_drops_the_token(home, sess):
    cl = C.Client()
    addr, code, fp = parts(sess)
    assert cl.pair(addr, code, fp)["ok"]
    sess.end("ended at the Fake")
    r = cl.call("study_format", {})
    assert r["isError"] and "ended at the Fake" in r["content"][0]["text"]
    assert not cl.paired() and cl.state.get("tool") == "fake"          # the instrument stays known


def test_wrong_and_used_codes_say_why(home, sess):
    addr, code, fp = parts(sess)
    out = C.Client().pair(addr, "AAAA-AAAA", fp)
    assert not out["ok"] and "not the code" in out["error"]
    assert C.Client().pair(addr, code, fp)["ok"]
    out = C.Client().pair(addr, code, fp)
    assert not out["ok"] and "used already" in out["error"]


def test_a_newer_session_asks_for_an_update(home, sess, monkeypatch):
    monkeypatch.setattr(C, "LABT_PROTOCOL", 0)
    addr, code, fp = parts(sess)
    out = C.Client().pair(addr, code, fp)
    assert not out["ok"] and "update labt-client" in out["error"]


@pytest.mark.parametrize("address,why", [("not an address:x", "not an address"),
                                          ("127.0.0.1:1", "which is this computer")])
def test_plain_messages(home, address, why):
    out = C.Client().pair(address, "K7QM-3XRA", "9591-194B-40A5-66F9")
    assert not out["ok"] and why in out["error"]


def test_shipped_tools_before_the_first_pairing(home, monkeypatch):
    # labt ships no instrument's list since 2026.12.10.5: the mechanism, with a list of its own (a source tree's)
    shipped = home.parent / "client_tools"
    shipped.mkdir()
    (shipped / "fake.json").write_text(json.dumps([{"name": "study_format"}, {"name": "laser_check"}]), encoding="utf-8")
    monkeypatch.setattr(C, "SHIPPED", shipped)
    monkeypatch.setattr(C, "NAME", "fake")
    names = [t["name"] for t in C.Client().tools()]
    assert names[:2] == ["pair", "check_connection"] and "study_format" in names and "laser_check" in names


def test_pins_of_phnts_own_client_are_kept(home, monkeypatch):
    old = home / ".phnt-client"
    old.mkdir(parents=True)
    (old / "pins.json").write_text(json.dumps({"sem-pc:8773": "AB" * 32}), encoding="utf-8")
    monkeypatch.setattr(C, "NAME", "phnt")
    assert C.Client().pins == {"sem-pc:8773": "AB" * 32}


def test_stdio(home, sess):
    addr, code, fp = parts(sess)
    msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
             "params": {"name": "pair", "arguments": {"address": addr, "code": code, "fingerprint": fp}}}]
    out = io.StringIO()
    th = threading.Thread(target=C.serve, args=(io.StringIO("\n".join(json.dumps(m) for m in msgs) + "\n"), out))
    th.start()
    th.join(10)
    for _ in range(100):
        lines = [json.loads(x) for x in out.getvalue().splitlines() if x.strip()]
        if sum(1 for x in lines if "id" in x) >= 2:
            break
        time.sleep(0.05)
    by_id = {x.get("id"): x for x in lines if "id" in x}
    assert by_id[1]["result"]["serverInfo"]["name"] == "labt-client-fake"
    assert json.loads(by_id[2]["result"]["content"][0]["text"])["ok"]
    assert any(x.get("method") == "notifications/tools/list_changed" for x in lines)


def test_main_usage():
    assert C.main(["--name", "bad name"]) == 2 and C.main(["what"]) == 2


def test_one_chat_two_instruments(home, sess, sess2, monkeypatch):
    """2026-12-10: the DSX, then the SEM, then the DSX again in one chat: the first pairing had gone. The entry for any
    instrument keeps both now."""
    monkeypatch.setattr(C, "NAME", None)
    body = lambda r: json.loads(r["content"][0]["text"])  # noqa: E731
    cl = C.Client()
    assert cl.pair(*parts(sess))["ok"]
    cl.tools()                                                         # the app lists fake's tools
    out = cl.pair(*parts(sess2))
    assert out["ok"] and out["tools_through_call"] and "Still paired: fake" in out["note"]
    assert {x["instrument"] for x in out["paired"]} == {"fake", "other"}
    assert body(cl.call("run_studies", {"studies": {}}))["request"] == "r1"          # by name: the listed one
    assert body(cl.call("call", {"tool": "run_studies", "arguments": {"studies": {}}, "instrument": "other"}))["request"] == "o1"
    assert body(cl.call("call", {"tool": "run_studies", "arguments": {"studies": {}}, "instrument": "FAKE-1"}))["request"] == "r1"
    assert body(cl.call("call", {"tool": "run_studies", "arguments": {"studies": {}}}))["request"] == "o1"   # the last paired
    assert "paired: fake, other" in body(cl.call("call", {"tool": "x", "instrument": "nope"}))["error"]
    t = body(cl.call("instrument_tools", {"instrument": "other"}))
    assert {x["name"] for x in t["tools"]} == {"other_format", "run_studies", "confirm"}
    assert C.Client().paired("fake") and C.Client().paired("other")                 # kept across a restart
    sess2.end("test: the other's session ended")
    assert cl.call("call", {"tool": "run_studies", "arguments": {"studies": {}}, "instrument": "other"})["isError"]
    assert body(cl.call("call", {"tool": "run_studies", "arguments": {"studies": {}}, "instrument": "fake"}))["request"] == "r1"
    assert C.Client().paired("fake") and not C.Client().paired("other")


def test_a_requests_tools_follow_its_instrument(home, sess, sess2, monkeypatch):
    """2026-12-10, at the DSX: two instruments paired, the app listing the Phenom's tools; the chat's "yes" to the
    DSX's go-ahead (confirm, by name) went to the Phenom. A request's tools now go to the instrument that started it."""
    monkeypatch.setattr(C, "NAME", None)
    body = lambda r: json.loads(r["content"][0]["text"])  # noqa: E731
    cl = C.Client()
    assert cl.pair(*parts(sess))["ok"]
    cl.tools()                                                         # the app lists fake's tools
    assert cl.pair(*parts(sess2))["ok"]
    r = body(cl.call("call", {"tool": "run_studies", "arguments": {"studies": {}}, "instrument": "other"}))
    assert r["request"] == "o1"
    out = body(cl.call("confirm", {"request": "o1", "answer": "yes"}))   # by name; the app listed fake's tools
    assert out["ok"] and out["by"] == "other"
    out = body(cl.call("call", {"tool": "confirm", "arguments": {"request": "o1", "answer": "yes"}}))
    assert out["by"] == "other"
    for a in ({"request": "r9", "answer": "no"}, {"request": "o7", "answer": "yes"}):        # not known here, two paired:
        out = cl.call("confirm", a)                                                       # refused, sent nowhere
        assert out["isError"] and "several instruments are paired (fake, other)" in body(out)["error"]
        assert "by" not in body(out) and "instrument: fake or other" in body(out)["error"]
    out = cl.call("call", {"tool": "confirm", "arguments": {"request": "r9", "answer": "no"}})   # call without instrument
    assert out["isError"] and "several instruments are paired" in body(out)["error"]
    out = body(cl.call("confirm", {"request": "o7", "answer": "yes", "instrument": "fake"}))   # named wrong: fake refuses
    assert out["ok"] is False and C.Client().owner({"request": "o7"}) is None                  # ... which teaches nothing
    out = body(cl.call("confirm", {"request": "o7", "answer": "yes", "instrument": "other"}))   # named
    assert out["by"] == "other" and "instrument" not in out
    assert C.Client().owner({"request": "o7"}) == "other"                # learned, and kept across a restart
    t = {x["name"]: x for x in cl.tools()}
    assert "instrument" in t["confirm"]["inputSchema"]["properties"]      # the tools that take a request
    assert "instrument" not in t["run_studies"]["inputSchema"]["properties"]
    sess2.end("test: the other's session ended")                          # its owner gone: refused, never elsewhere
    out = cl.call("confirm", {"request": "o1", "answer": "yes"})
    assert out["isError"] and "session ended" in body(out)["error"]       # the other's own answer
    out = cl.call("confirm", {"request": "o1", "answer": "yes"})
    assert out["isError"] and "other: not paired" in body(out)["error"]   # and from then on: not paired
    assert body(cl.call("confirm", {"request": "r5", "answer": "yes"}))["by"] == "fake"   # one paired: that one


def test_an_instruments_own_entry_keeps_one_pairing(home, sess, sess2, monkeypatch):
    monkeypatch.setattr(C, "NAME", "fake")
    cl = C.Client()
    assert cl.pair(*parts(sess))["ok"]
    out = cl.pair(parts(sess)[0], sess.new_code(), parts(sess)[2])
    assert out["ok"] and "paired" not in out and list(cl.book["sessions"]) == ["fake"]
