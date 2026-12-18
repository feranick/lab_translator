"""labt's request machinery (2026.12.10.6): starting the runner, the Windows setup's helpers, the instrument lock,
the request folder with STOP and the heartbeat, the go-ahead. Each was in ls6t, phnt and dsxt before."""
import json
import os
import subprocess
import sys
import textwrap
import threading
import time
from pathlib import Path

import pytest

from lab_translator import goahead, procs, requests as R, winsetup as W
from lab_translator.lock import InstrumentLock

ROOT = Path(__file__).resolve().parents[1]


def wait_for(cond, s=10.0):
    end = time.monotonic() + s
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


# ---- starting the runner
def test_spawn_detached_runs_in_its_own_process_with_its_log(tmp_path):
    how = procs.spawn_detached([sys.executable, "-c", "import os, sys; open('done', 'w').write(str(os.getpid())); "
                                "print('to the log'); sys.stdout.flush()"], tmp_path, pythonpath=ROOT)
    assert how.startswith("detached")
    assert wait_for(lambda: (tmp_path / "done").exists() and (tmp_path / "done").read_text(encoding="utf-8"))
    assert int((tmp_path / "done").read_text(encoding="utf-8")) != os.getpid()
    assert wait_for(lambda: "to the log" in (tmp_path / "runner.log").read_text(encoding="utf-8"))


# ---- the Windows setup's helpers (the registry parts run on Windows only)
def test_path_add_and_remove():
    assert W.path_add(r"C:\a;C:\b", r"C:\c") == (r"C:\a;C:\b;C:\c", True)
    assert W.path_add(r"C:\a;C:\b", "C:\\b\\")[1] is False                      # once, whatever its spelling
    assert W.path_add("", r"C:\c") == (r"C:\c", True)
    assert W.path_remove(r"C:\a;C:\b;C:\c", r"C:\b") == (r"C:\a;C:\c", True)
    assert W.path_remove(r"C:\a", r"C:\z") == (r"C:\a", False)


def test_log_check_and_exit_code(tmp_path, capsys):
    log = W.Log(tmp_path / "setup.log")
    assert W.check_imports(["json", "lab_translator"], log, also=["lab_translator.lock"])
    assert W.exit_code(True, log) == W.DONE
    log.warn("something to read")
    assert W.exit_code(True, log) == W.WARNINGS and W.exit_code(False, log) == W.FAILED
    assert not W.check_imports(["json", "no_such_module_here"], log)
    text = (tmp_path / "setup.log").read_text(encoding="utf-8")
    assert "WARNING: something to read" in text and "FAILED: no_such_module_here" in text


def test_the_claude_app_s_entry_over_ssh(tmp_path, monkeypatch):
    """What ftirt and instront had alike (2026.12.10.22): <tool>-mcp over SSH, or the module with the console Python,
    its path quoted for the SSH server's shell (PowerShell: after &)."""
    py = r"C:\Program Files\demot\python\pythonw.exe"
    assert str(W.console_python(py)).endswith("python.exe") and not str(W.console_python(py)).endswith("pythonw.exe")
    assert W.quote_exe(r"C:\Py\python.exe", "powershell") == r"C:\Py\python.exe"
    assert W.quote_exe(r"C:\P F\python.exe", "C:\\Windows\\System32\\WindowsPowerShell\\v1.0\\powershell.exe") == r'& "C:\P F\python.exe"'
    assert W.quote_exe(r"C:\P F\python.exe", "cmd") == r'"C:\P F\python.exe"'
    e = W.connect_entry("demot", "demot_translator", py, False, target="me@pc.example.org", shell="cmd")
    args = e["mcpServers"]["demot"]["args"]
    assert e["mcpServers"]["demot"]["command"] == "ssh" and "ServerAliveInterval=30" in args
    assert args[-2] == "me@pc.example.org" and args[-1] == r'"C:\Program Files\demot\python\python.exe" -m demot_translator.mcp_server'
    on = W.connect_entry("demot", "demot_translator", py, True, target="me@pc")
    assert on["mcpServers"]["demot"]["args"][-1] == "demot-mcp"
    text = W.connect_text("demot", "demot_translator", on, py, True, needs="Start the bridge first.")
    assert "ssh -T -x -o BatchMode=yes me@pc 'demot instrument'" in text and "Start the bridge first." in text
    assert '"command": "demot-mcp"' in text
    log = W.Log()
    assert W.write_connect(tmp_path / "x", text, log).read_text(encoding="utf-8") == text
    monkeypatch.setattr("socket.getfqdn", lambda: "pc")
    monkeypatch.setattr("socket.gethostname", lambda: "pc-short")
    assert W.this_host() == "pc-short"
    monkeypatch.setattr("socket.getfqdn", lambda: "pc.example.org")
    assert W.this_host() == "pc.example.org"
    assert W.ssh_shell() in ("cmd",) or os.name == "nt"


def test_this_host_bounds_slow_fqdn(monkeypatch):
    """Tier 2: winsetup.this_host() bounds socket.getfqdn() via tls._within so offline LANs / macOS do not stall."""
    release = threading.Event()
    monkeypatch.setattr("socket.gethostname", lambda: "lab-pc")
    monkeypatch.setattr("socket.getfqdn", lambda: (release.wait(5), "late.example.org")[1])
    t0 = time.monotonic()
    try:
        assert W.this_host(limit_s=0.05) == "lab-pc"
        assert time.monotonic() - t0 < 0.5
    finally:
        release.set()


def test_precompile_and_tk(tmp_path, capsys):
    site = tmp_path / "python" / "Lib" / "site-packages"
    (site / "pkg").mkdir(parents=True)
    (site / "pkg" / "m.py").write_text("x = 1\n", encoding="utf-8")
    W.precompile(tmp_path / "python" / "python.exe", W.Log())
    assert list((site / "pkg" / "__pycache__").glob("m.*.pyc"))
    log = W.Log()
    ok = W.check_tk(log, without="confirm at the PC")
    assert ok or (log.warnings and "confirm at the PC" in log.warnings[0])


@pytest.mark.skipif(os.name != "nt", reason="the registry")
def test_read_path_on_windows():
    value, kind = W.read_path(machine=False)
    assert isinstance(value, str) and kind


# ---- the instrument lock
HOLDER = textwrap.dedent("""
    import sys, time
    sys.path.insert(0, {root!r})
    from lab_translator.lock import InstrumentLock
    lk = InstrumentLock({path!r})
    assert lk.take("other-request") is None
    open({ready!r}, "w").write("ready")
    time.sleep(60)
""")


def holder_process(tmp_path, path, ready_name="ready"):
    ready = tmp_path / ready_name
    p = subprocess.Popen([sys.executable, "-c", HOLDER.format(root=str(ROOT), path=str(path), ready=str(ready))])
    assert wait_for(ready.exists, 20), "the other process did not take the lock"
    return p


def test_take_release_and_holder(tmp_path):
    lk = InstrumentLock(tmp_path / "live" / "lock.json")
    assert lk.holder() is None and lk.take("r1") is None
    h = lk.holder()
    assert h["request"] == "r1" and h["pid"] == os.getpid() and h["pid_started"] and h["os_lock"]
    assert lk.take("r1") is None                                    # already its own
    assert lk.take("r2")["request"] == "r1"                         # one request at a time
    assert lk.held_here() == "r1"
    assert not lk.release("r2") and lk.release("r1")
    assert lk.holder() is None and not (tmp_path / "live" / "lock.json").exists()


def test_another_process_holds_it_until_it_ends(tmp_path):
    path = tmp_path / "lock.json"
    p = holder_process(tmp_path, path)
    try:
        lk = InstrumentLock(path)
        assert lk.holder()["request"] == "other-request"
        assert lk.take("mine")["request"] == "other-request"
    finally:
        p.kill()
        p.wait()
    # the process ended (killed: no release): the system freed its lock, its record is no holder
    assert json.loads(path.read_text(encoding="utf-8"))["request"] == "other-request"
    assert wait_for(lambda: InstrumentLock(path).holder() is None)
    lk = InstrumentLock(path)
    assert lk.take("mine") is None
    assert lk.holder()["took_over_from"]["request"] == "other-request"
    lk.release("mine")


def test_a_record_with_a_living_pid_but_no_lock_is_no_holder(tmp_path):
    """The Phenom, 2026-12-10: a record left by a log-off whose pid Windows gave to another process. Whoever gets
    the operating-system lock owns the instrument, whatever the record's pid."""
    path = tmp_path / "lock.json"
    path.write_text(json.dumps({"request": "old", "pid": os.getpid(), "pid_started": procs.started_at(),
                                "since_at": time.time()}), encoding="utf-8")           # a pid alive now (this very process)
    lk = InstrumentLock(path)
    assert lk.holder() is None and lk.take("new") is None
    lk.release("new")


def test_waiting_for_the_lock(tmp_path):
    path = tmp_path / "lock.json"
    p = holder_process(tmp_path, path)
    seen = []

    def queued(holder):
        seen.append(holder["request"])
        if len(seen) == 2:
            p.kill()                                                 # the other request ends while this one waits

    try:
        lk = InstrumentLock(path)
        assert lk.take("mine", wait_s=20, poll_s=0.2, while_waiting=queued) is None
        assert seen[:2] == ["other-request", "other-request"]
        lk.release("mine")

        class Stopped(Exception):
            pass

        p2 = holder_process(tmp_path, path, "ready2")

        def stop(_):
            raise Stopped
        with pytest.raises(Stopped):                                 # a STOP while queued ends the wait
            InstrumentLock(path).take("again", wait_s=20, poll_s=0.1, while_waiting=stop)
        assert InstrumentLock(path).take("again", wait_s=0.3, poll_s=0.1)["request"] == "other-request"
        p2.kill()
        p2.wait()
    finally:
        p.kill()
        p.wait()


# ---- the request folder, STOP, the heartbeat
@pytest.fixture()
def store_(tmp_path):
    return R.RequestStore(lambda: tmp_path / "out", tool="fakt", version="2026.12.10.1")


def test_a_request_folder(store_):
    f = store_.create({"a": {"kind": "image"}, "b": {}}, ["a", "b"], by="the chat", policy={"limits": {}},
                      extra={"mode": "sim"})
    r = R.request(f)
    assert f.name.startswith("run_") and r["tool"] == "fakt" and r["fakt"] == "2026.12.10.1" and r["mode"] == "sim"
    assert r["order"] == ["a", "b"] and r["policy"] == {"limits": {}} and r["user"]
    assert R.studies(f)["a"]["kind"] == "image" and R.state(f)["state"] == "queued" and (f / "a").is_dir()
    assert store_.find(r["id"]) == f and store_.find(f.name) == f and store_.find(str(f)) == f
    assert store_.find("nope") is None
    R.set_state(f, state="running", study="a")
    R.write_result(f, "a", {"ok": True})
    assert R.state(f)["study"] == "a" and R.result(f, "a") == {"ok": True} and not R.finished(f)
    R.set_state(f, state="finished")
    assert R.finished(f)
    g = store_.create({}, [], by="cli")
    assert store_.recent(5)[0] == g and len(store_.recent(5)) == 2


def test_stop_and_the_heartbeat(store_):
    f = store_.create({}, [], by="the chat")
    assert R.cancelled(f) is None
    R.cancel(f, by="STOP in the session window")
    assert R.cancelled(f)["by"] == "STOP in the session window"
    assert not R.runner_alive(f)
    R.heartbeat(f)
    assert R.runner_alive(f)
    hb = json.loads((f / "runner.json").read_text(encoding="utf-8"))
    (f / "runner.json").write_text(json.dumps({**hb, "pid_started": hb["pid_started"] - 3600}), encoding="utf-8")
    assert not R.runner_alive(f)                                      # the pid, but another process
    (f / "runner.json").write_text(json.dumps({**hb, "time": time.time() - 120}), encoding="utf-8")
    assert not R.runner_alive(f)                                      # no heartbeat for too long


# ---- the go-ahead
def test_ask_and_answer(store_):
    f = store_.create({}, [], by="the chat")
    out = {}
    t = threading.Thread(target=lambda: out.update(goahead.ask(f, "May Z move?", wait_s=10, poll_s=0.05)))
    t.start()
    assert wait_for(lambda: goahead.pending(f) is not None)
    q = goahead.pending(f)
    assert q["text"] == "May Z move?"
    assert not goahead.answer(f, "other-id", "yes", by="chat")["ok"]          # a question that is not waiting
    assert not goahead.answer(f, q["id"], "maybe", by="chat")["ok"]
    assert goahead.answer(f, q["id"], "Yes", by="window")["ok"]
    t.join(5)
    assert out["answer"] == "yes" and out["answered_in"] == "the window at the PC" and out["question_id"] == q["id"]
    assert goahead.pending(f) is None and not (f / "question.json").exists()
    assert not goahead.answer(f, q["id"], "no", by="chat")["ok"]              # answered already


def test_stop_or_no_answer_ends_the_wait(store_):
    f = store_.create({}, [], by="the chat")
    assert goahead.ask(f, "May the beam open?", wait_s=0.3, poll_s=0.05)["answer"] == "none"
    out = {}
    t = threading.Thread(target=lambda: out.update(goahead.ask(f, "May Z move?", wait_s=10, poll_s=0.05)))
    t.start()
    assert wait_for(lambda: goahead.pending(f) is not None)
    R.cancel(f, by="STOP")
    t.join(5)
    assert out["answer"] == "stopped"
    g = store_.create({}, [], by="the chat")
    assert goahead.ask(g, "?", wait_s=5, poll_s=0.05, stopped=lambda _: True)["answer"] == "stopped"


def test_who_may_answer_from_the_chat():
    assert "off on this instrument" in goahead.chat_refusal(False, "PC\\a", "PC\\a", True)
    assert goahead.chat_refusal(True, "PC\\a", "pc\\A", True) is None
    assert "another account's" in goahead.chat_refusal(True, "PC\\a", "PC\\b", True)
    assert goahead.chat_refusal(True, "PC\\a", "PC\\b", False) is None        # one person's PC
