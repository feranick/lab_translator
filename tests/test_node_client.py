"""The Node client (lab_translator/client_kit/index.js) through the same cases as the Python one, against a real session."""
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest


NODE = shutil.which("node")


def parts(s):
    return s.line().split(" ")

JS = Path(__file__).resolve().parents[1] / "lab_translator" / "client_kit" / "index.js"
pytestmark = pytest.mark.skipif(NODE is None, reason="no Node.js")


@pytest.fixture()
def env(tmp_path):
    e = {**os.environ, "HOME": str(tmp_path / "userhome"), "USERPROFILE": str(tmp_path / "userhome")}
    e.pop("LABT_CLIENT_DIR", None)
    return e


def talk(env, msgs, name="fake", timeout=30):
    """Send JSON-RPC lines to the client on stdin; its answers by id (and notifications under None)."""
    p = subprocess.run([NODE, str(JS)] + (["--name", name] if name else []), input="\n".join(json.dumps(m) for m in msgs) + "\n",
                       capture_output=True, text=True, env=env, timeout=timeout, encoding="utf-8")
    out = {}
    for line in p.stdout.splitlines():
        if line.strip():
            m = json.loads(line)
            out.setdefault(m.get("id"), []).append(m)
    return out


def rpc(i, method, params=None):
    return {"jsonrpc": "2.0", "id": i, "method": method, "params": params or {}}


def result_json(r):
    return json.loads(r["result"]["content"][0]["text"])


def test_pair_list_and_call(env, sess):
    addr, code, fp = parts(sess)
    out = talk(env, [rpc(1, "initialize", {"protocolVersion": "2025-06-18"}), rpc(2, "tools/list"),
                     rpc(3, "tools/call", {"name": "pair", "arguments": {"address": addr, "code": code,
                                                                        "fingerprint": fp}})])
    assert out[1][0]["result"]["serverInfo"]["name"] == "labt-client-fake"
    assert [t["name"] for t in out[2][0]["result"]["tools"]][:2] == ["pair", "check_connection"]
    r = result_json(out[3][0])
    assert r["ok"] and r["instrument_name"] == "FAKE-1" and "token" not in r
    st = json.loads((Path(env["HOME"]) / ".labt-client" / "fake" / "session.json").read_text(encoding="utf-8"))
    assert st["current"] == "fake" and st["sessions"]["fake"]["token"]
    out = talk(env, [rpc(4, "tools/list"), rpc(5, "tools/call", {"name": "run_studies",
                                                                 "arguments": {"studies": {}}})])
    assert {"study_format", "run_studies"} <= {t["name"] for t in out[4][0]["result"]["tools"]}
    assert result_json(out[5][0])["request"] == "r1"


def test_a_wrong_fingerprint_sends_nothing(env, sess):
    addr, code, fp = parts(sess)
    wrong = ("0" if fp[0] != "0" else "1") + fp[1:]
    out = talk(env, [rpc(1, "tools/call", {"name": "pair", "arguments": {"address": addr, "code": code,
                                                                        "fingerprint": wrong}})])
    r = result_json(out[1][0])
    assert not r["ok"] and "the code was NOT sent" in r["error"]
    assert sess.codes._read().get("wrong", 0) == 0


def test_another_instruments_entry_refuses_before_the_code(env, sess):
    addr, code, fp = parts(sess)
    out = talk(env, [rpc(1, "tools/call", {"name": "pair", "arguments": {"address": addr, "code": code,
                                                                        "fingerprint": fp}})], name="phnt")
    r = result_json(out[1][0])
    assert not r["ok"] and "the code was NOT sent" in r["error"] and "labt-client-fake.mcpb" in r["error"]
    assert not sess.token_hash and sess.codes.state()["live"]


def test_the_entry_for_any_instrument_needs_no_restart(env, sess):
    """2026-12-10: after pairing with another instrument than the app listed, its tools through instrument_tools and
    call (Claude desktop reads a server's tools only when it starts)."""
    addr, code, fp = parts(sess)
    out = talk(env, [rpc(1, "initialize", {"protocolVersion": "2025-06-18"}), rpc(2, "tools/list")], name=None)
    assert "instrument_tools" in out[1][0]["result"]["instructions"]
    assert [t["name"] for t in out[2][0]["result"]["tools"]][:4] == ["pair", "check_connection", "instrument_tools", "call"]
    out = talk(env, [rpc(1, "tools/call", {"name": "pair", "arguments": {"address": addr, "code": code,
                                                                        "fingerprint": fp}})], name=None)
    r = result_json(out[1][0])
    assert r["ok"] and r["tools_through_call"] and "no restart is needed" in r["note"]
    talk(env, [rpc(9, "tools/list")], name=None)                     # the app lists the tools again (a restart)
    out = talk(env, [rpc(2, "tools/call", {"name": "pair", "arguments": {"address": addr, "code": sess.new_code(),
                                                                        "fingerprint": fp}})], name=None)
    assert "tools_through_call" not in result_json(out[2][0])         # listed by name now: nothing to say
    out = talk(env, [rpc(3, "tools/call", {"name": "instrument_tools", "arguments": {}})], name=None)
    t = result_json(out[3][0])
    assert t["ok"] and t["instrument"] == "fake" and {"study_format", "run_studies"} <= {x["name"] for x in t["tools"]}
    out = talk(env, [rpc(4, "tools/call", {"name": "call", "arguments": {"tool": "run_studies",
                                                                        "arguments": {"studies": {"a": {}}}}})], name=None)
    assert result_json(out[4][0])["request"] == "r1"
    out = talk(env, [rpc(5, "tools/call", {"name": "call", "arguments": {"tool": "call"}})], name=None)
    assert out[5][0]["result"]["isError"]


def test_labts_program_with_a_name_keeps_call(env):
    """labt's program run as one instrument's entry (--name) may meet that instrument's tools for the first time at
    pairing: it keeps instrument_tools and call. An instrument's own build has none (test_build)."""
    out = talk(env, [rpc(1, "tools/list")], name="fake")
    assert {"instrument_tools", "call"} <= {t["name"] for t in out[1][0]["result"]["tools"]}
def test_check_from_a_terminal(env, sess):
    p = subprocess.run([NODE, str(JS), "check", parts(sess)[0]], capture_output=True, text=True, env=env, timeout=30, encoding="utf-8")
    r = json.loads(p.stdout)
    assert p.returncode == 0 and r["wrong_fingerprint_refused"] and r["fingerprint"] == parts(sess)[2]


def test_shipped_tools_and_old_pins(env, tmp_path):
    old = Path(env["HOME"]) / ".phnt-client"
    old.mkdir(parents=True)
    (old / "pins.json").write_text(json.dumps({"sem-pc:8773": "AB" * 32}), encoding="utf-8")
    out = talk(env, [rpc(1, "tools/list")], name="phnt")             # phnt releases its own (labt 2026.12.10.1)
    assert json.loads((Path(env["HOME"]) / ".labt-client" / "phnt" / "pins.json").read_text(encoding="utf-8")) == {
        "sem-pc:8773": "AB" * 32}
    # an instrument's list before pairing: built into its own client (test_build), none shipped by labt


def test_plain_messages(env):
    out = talk(env, [rpc(1, "tools/call", {"name": "pair", "arguments": {"address": "127.0.0.1:1", "code": "K7QM-3XRA",
                                                                        "fingerprint": "9591-194B-40A5-66F9"}})])
    assert "which is this computer" in result_json(out[1][0])["error"]


def test_install_into_a_chat_apps_file(env, tmp_path):
    home = Path(env["HOME"])
    cfg = home / ".gemini" / "settings.json"
    cfg.parent.mkdir(parents=True)
    cfg.write_text(json.dumps({"mcpServers": {"other": {"command": "x"}}}), encoding="utf-8")
    p = subprocess.run([NODE, str(JS), "install", "--name", "dsxt", "--apps", "gemini", "--home", str(home), "--json"],
                       capture_output=True, text=True, env=env, timeout=30, encoding="utf-8")
    r = json.loads(p.stdout)
    assert r["ok"], r
    servers = json.loads(cfg.read_text(encoding="utf-8"))["mcpServers"]
    assert set(servers) == {"other", "dsxt"} and servers["dsxt"]["args"][-2:] == ["--name", "dsxt"]
    p = subprocess.run([NODE, str(JS), "uninstall", "--name", "dsxt", "--apps", "gemini", "--home", str(home), "--json"],
                       capture_output=True, text=True, env=env, timeout=30, encoding="utf-8")
    assert set(json.loads(cfg.read_text(encoding="utf-8"))["mcpServers"]) == {"other"}


def test_one_chat_two_instruments(env, sess, sess2):
    """2026-12-10: paired with the DSX, then the SEM, then back to the DSX in the same chat: the first pairing was
    gone. Now the entry for any instrument keeps both: tools by name go to the instrument the app listed, call and
    instrument_tools to the one named."""
    a1, c1, f1 = parts(sess)
    a2, c2, f2 = parts(sess2)
    pair = lambda i, a, c, f: rpc(i, "tools/call", {"name": "pair", "arguments": {"address": a, "code": c,  # noqa: E731
                                                                                "fingerprint": f}})
    assert result_json(talk(env, [pair(1, a1, c1, f1)], name=None)[1][0])["ok"]
    talk(env, [rpc(2, "tools/list")], name=None)                       # the app (re)starts: it lists fake's tools
    r = result_json(talk(env, [pair(3, a2, c2, f2)], name=None)[3][0])
    assert r["ok"] and r["tools_through_call"] and "Still paired: fake" in r["note"]
    assert {x["instrument"] for x in r["paired"]} == {"fake", "other"}
    # by name: fake (the app listed fake's tools); call: whichever is named, else the one paired last (other)
    out = talk(env, [rpc(4, "tools/call", {"name": "run_studies", "arguments": {"studies": {}}})], name=None)
    assert result_json(out[4][0])["request"] == "r1"
    call = lambda i, args: rpc(i, "tools/call", {"name": "call", "arguments": args})  # noqa: E731
    out = talk(env, [call(5, {"tool": "run_studies", "arguments": {"studies": {}}, "instrument": "fake"})], name=None)
    assert result_json(out[5][0])["request"] == "r1"
    out = talk(env, [call(6, {"tool": "run_studies", "arguments": {"studies": {}}, "instrument": "OTHER-1"})], name=None)
    assert result_json(out[6][0])["request"] == "o1"                   # by its instrument name too
    out = talk(env, [call(7, {"tool": "run_studies", "arguments": {"studies": {}}})], name=None)
    assert result_json(out[7][0])["request"] == "o1"                   # none: the one paired last
    out = talk(env, [call(8, {"tool": "other_format", "instrument": "nope"})], name=None)
    assert out[8][0]["result"]["isError"] and "paired: fake, other" in result_json(out[8][0])["error"]
    t = result_json(talk(env, [rpc(9, "tools/call", {"name": "instrument_tools",
                                                     "arguments": {"instrument": "other"}})], name=None)[9][0])
    assert t["instrument"] == "other" and {x["name"] for x in t["tools"]} == {"other_format", "run_studies", "confirm"}
    # one session ends: only its pairing goes
    sess2.end("test: the other's session ended")
    out = talk(env, [call(10, {"tool": "run_studies", "arguments": {"studies": {}}, "instrument": "other"})], name=None)
    assert out[10][0]["result"]["isError"]
    out = talk(env, [call(11, {"tool": "run_studies", "arguments": {"studies": {}}, "instrument": "fake"})], name=None)
    assert result_json(out[11][0])["request"] == "r1"


def test_a_requests_tools_follow_its_instrument(env, sess, sess2):
    """2026-12-10, at the DSX: two instruments paired, the app listing the Phenom's tools; the chat's "yes" to the
    DSX's go-ahead (confirm, by name) went to the Phenom. A request's tools now go to the instrument that started it."""
    a1, c1, f1 = parts(sess)
    a2, c2, f2 = parts(sess2)
    pair = lambda i, a, c, f: rpc(i, "tools/call", {"name": "pair", "arguments": {"address": a, "code": c,  # noqa: E731
                                                                                "fingerprint": f}})
    by_name = lambda i, n, a: rpc(i, "tools/call", {"name": n, "arguments": a})  # noqa: E731
    assert result_json(talk(env, [pair(1, a1, c1, f1)], name=None)[1][0])["ok"]
    talk(env, [rpc(2, "tools/list")], name=None)                       # the app lists fake's tools
    assert result_json(talk(env, [pair(3, a2, c2, f2)], name=None)[3][0])["ok"]
    out = talk(env, [by_name(4, "call", {"tool": "run_studies", "arguments": {"studies": {}}, "instrument": "other"})],
               name=None)
    assert result_json(out[4][0])["request"] == "o1"
    out = talk(env, [by_name(5, "confirm", {"request": "o1", "answer": "yes"})], name=None)
    assert result_json(out[5][0])["by"] == "other"                     # by name, yet to the request's instrument
    out = talk(env, [by_name(6, "call", {"tool": "confirm", "arguments": {"request": "o1", "answer": "yes"}})], name=None)
    assert result_json(out[6][0])["by"] == "other"
    out = talk(env, [by_name(7, "confirm", {"request": "o7", "answer": "yes"})], name=None)
    assert out[7][0]["result"]["isError"]                              # not known here, two paired: refused, sent nowhere
    assert "several instruments are paired (fake, other)" in result_json(out[7][0])["error"]
    out = talk(env, [by_name(71, "call", {"tool": "confirm", "arguments": {"request": "o7", "answer": "yes"}})], name=None)
    assert out[71][0]["result"]["isError"] and "several instruments are paired" in result_json(out[71][0])["error"]
    out = talk(env, [by_name(72, "confirm", {"request": "o7", "answer": "yes", "instrument": "fake"})], name=None)
    assert result_json(out[72][0])["ok"] is False                      # named wrong: fake refuses, which teaches nothing
    out = talk(env, [by_name(8, "confirm", {"request": "o7", "answer": "yes", "instrument": "other"})], name=None)
    assert result_json(out[8][0])["by"] == "other"                     # named: there
    book = json.loads((Path(env["HOME"]) / ".labt-client" / "default" / "session.json").read_text(encoding="utf-8"))
    assert book["requests"] == {"o1": "other", "o7": "other"}          # the refusals taught nothing
    tools = {t["name"]: t for t in talk(env, [rpc(9, "tools/list")], name=None)[9][0]["result"]["tools"]}
    assert "instrument" in tools["confirm"]["inputSchema"]["properties"]
    assert "instrument" not in tools["run_studies"]["inputSchema"]["properties"]
    sess2.end("test: the other's session ended")                       # its owner gone: refused, never elsewhere
    out = talk(env, [by_name(10, "confirm", {"request": "o1", "answer": "yes"})], name=None)
    assert out[10][0]["result"]["isError"] and "fake" not in result_json(out[10][0]).get("by", "")
    talk(env, [by_name(11, "confirm", {"request": "o1", "answer": "yes"})], name=None)    # its pairing dropped
    out = talk(env, [by_name(12, "confirm", {"request": "r5", "answer": "yes"})], name=None)
    assert result_json(out[12][0])["by"] == "fake"                     # one paired: that one


def test_an_old_single_pairing_is_kept(env, sess):
    """session.json from labt-client before 2026.12.10.2 (one pairing): still paired after the update."""
    addr, code, fp = parts(sess)
    assert result_json(talk(env, [rpc(1, "tools/call", {"name": "pair", "arguments": {
        "address": addr, "code": code, "fingerprint": fp}})], name=None)[1][0])["ok"]
    p = Path(env["HOME"]) / ".labt-client" / "default" / "session.json"
    book = json.loads(p.read_text(encoding="utf-8"))
    p.write_text(json.dumps(book["sessions"]["fake"]), encoding="utf-8")                  # the old format: one pairing
    out = talk(env, [rpc(2, "tools/call", {"name": "run_studies", "arguments": {"studies": {}}})], name=None)
    assert result_json(out[2][0])["request"] == "r1"
