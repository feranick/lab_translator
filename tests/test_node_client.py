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
                       capture_output=True, text=True, env=env, timeout=timeout)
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
    st = json.loads((Path(env["HOME"]) / ".labt-client" / "fake" / "session.json").read_text())
    assert st["tool"] == "fake" and st["token"]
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
    out = talk(env, [rpc(2, "tools/call", {"name": "pair", "arguments": {"address": addr, "code": sess.new_code(),
                                                                        "fingerprint": fp}})], name=None)
    assert "tools_through_call" not in result_json(out[2][0])
    out = talk(env, [rpc(3, "tools/call", {"name": "instrument_tools", "arguments": {}})], name=None)
    t = result_json(out[3][0])
    assert t["ok"] and t["tool"] == "fake" and {"study_format", "run_studies"} <= {x["name"] for x in t["tools"]}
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
    p = subprocess.run([NODE, str(JS), "check", parts(sess)[0]], capture_output=True, text=True, env=env, timeout=30)
    r = json.loads(p.stdout)
    assert p.returncode == 0 and r["wrong_fingerprint_refused"] and r["fingerprint"] == parts(sess)[2]


def test_shipped_tools_and_old_pins(env, tmp_path):
    old = Path(env["HOME"]) / ".phnt-client"
    old.mkdir(parents=True)
    (old / "pins.json").write_text(json.dumps({"sem-pc:8773": "AB" * 32}))
    out = talk(env, [rpc(1, "tools/list")], name="phnt")             # phnt releases its own (labt 2026.12.10.1)
    assert json.loads((Path(env["HOME"]) / ".labt-client" / "phnt" / "pins.json").read_text()) == {
        "sem-pc:8773": "AB" * 32}
    out = talk(env, [rpc(1, "tools/list")], name="ls6t")             # labt still carries ls6t's list
    names = [t["name"] for t in out[1][0]["result"]["tools"]]
    assert "laser_check" in names and "study_format" in names


def test_plain_messages(env):
    out = talk(env, [rpc(1, "tools/call", {"name": "pair", "arguments": {"address": "127.0.0.1:1", "code": "K7QM-3XRA",
                                                                        "fingerprint": "9591-194B-40A5-66F9"}})])
    assert "which is this computer" in result_json(out[1][0])["error"]


def test_install_into_a_chat_apps_file(env, tmp_path):
    home = Path(env["HOME"])
    cfg = home / ".gemini" / "settings.json"
    cfg.parent.mkdir(parents=True)
    cfg.write_text(json.dumps({"mcpServers": {"other": {"command": "x"}}}))
    p = subprocess.run([NODE, str(JS), "install", "--name", "dsxt", "--apps", "gemini", "--home", str(home), "--json"],
                       capture_output=True, text=True, env=env, timeout=30)
    r = json.loads(p.stdout)
    assert r["ok"], r
    servers = json.loads(cfg.read_text())["mcpServers"]
    assert set(servers) == {"other", "dsxt"} and servers["dsxt"]["args"][-2:] == ["--name", "dsxt"]
    p = subprocess.run([NODE, str(JS), "uninstall", "--name", "dsxt", "--apps", "gemini", "--home", str(home), "--json"],
                       capture_output=True, text=True, env=env, timeout=30)
    assert set(json.loads(cfg.read_text())["mcpServers"]) == {"other"}
