"""bridge.py: the desktop-session bridge and its client (labt 2026.12.10.21, from dsxt's bridge, for ftirt and
instront), and winsetup's way to start it in the desktop session."""
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from lab_translator import bridge as B
from lab_translator import winsetup as W

ROOT = Path(__file__).resolve().parents[1]


def _verbs(gate: threading.Event | None = None):
    def status(ctx):
        return {"reading": 42.0, "args": ctx.args}

    def fails(ctx):
        ctx.done = ["opened the dialog"]            # what it did before failing: in the error's answer
        raise RuntimeError("the instrument said no")

    def slow(ctx):
        (gate or threading.Event()).wait(ctx.args.get("hold_s", 1.0))
        return {"slow": True}

    def collect(ctx):
        return {"collected": ctx.args.get("title"), "remaining_s": round(ctx.remaining(), 1)}

    return {"status": B.Verb(status, 5), "fails": B.Verb(fails, 5), "slow": B.Verb(slow, 30),
            "collect": B.Verb(collect, 60, tier=2)}


@pytest.fixture()
def served(tmp_path):
    b = B.Bridge("fakt", _verbs(), tmp_path / "bridge", version="1.0", info=lambda: {"reachable": True,
                                                                                     "why": "the fake answers"})
    b.serve_in_background(poll=0.02)
    c = B.Client("fakt", tmp_path / "bridge", start_hint="Start > fakt > fakt session, at the PC")
    for _ in range(100):
        if c.alive()[0]:
            break
        time.sleep(0.02)
    yield b, c
    b.stop_and_wait()


def test_a_call_is_answered_and_the_heartbeat_says_how_things_are(served):
    b, c = served
    out = c.call("status", {"x": 1})
    assert out["reading"] == 42.0 and out["args"] == {"x": 1} and "seconds" in out["_bridge"]
    out = c.call("collect", {"title": "sample"}, timeout_s=10)
    assert out["collected"] == "sample" and 0 < out["remaining_s"] <= 9.5        # its deadline: 95 % of the timeout
    b.heartbeat()                                                     # written once a second: now, for the test
    hb = c.heartbeat()
    assert hb["tool"] == "fakt" and hb["version"] == "1.0" and hb["state"] == "idle" and hb["handled"] == 2
    assert hb["instrument"] == {"reachable": True, "why": "the fake answers"}
    log = (b.dir / "bridge.log").read_text(encoding="utf-8")
    assert " status ok " in log and " collect ok " in log
    assert not list(b.dir.glob("cmd_*")) and not list(b.dir.glob("res_*"))           # nothing left behind


def test_refusals_and_errors_are_answers(served):
    b, c = served
    with pytest.raises(B.BridgeError, match="unknown verb 'jump': this bridge does status, fails, slow, collect"):
        c.call("jump")
    with pytest.raises(B.BridgeError, match="the instrument said no") as e:
        c.call("fails")
    assert e.value.answer["did"] == ["opened the dialog"] and "RuntimeError" in e.value.answer["trace"]
    old = B.Client("fakt", b.dir, protocol=99)
    with pytest.raises(B.BridgeError, match="protocol 99 .* update fakt on both sides"):
        old.call("status")
    b.tiers = {0, 1}                                                                  # a bridge limited to reads and sets
    with pytest.raises(B.BridgeError, match="collect is tier 2"):
        c.call("collect")
    assert c.call("status")["reading"] == 42.0                                        # and it serves on


def test_no_bridge_says_how_to_start_it(tmp_path):
    c = B.Client("fakt", tmp_path / "none", start_hint="Start > fakt > fakt session, at the PC")
    with pytest.raises(B.BridgeError, match="has never run with this folder.*Start > fakt > fakt session"):
        c.call("status")
    b = B.Bridge("fakt", _verbs(), tmp_path / "none")
    b.serve_in_background(poll=0.02)
    time.sleep(0.2)
    b.stop_and_wait()
    assert c.heartbeat()["state"] == "stopped"
    with pytest.raises(B.BridgeError, match="was stopped .* ago: Start > fakt"):
        c.call("status")


def test_alive_by_age_and_by_a_busy_verbs_allowance(tmp_path):
    c = B.Client("fakt", tmp_path)
    now = time.time()
    assert c.alive({"present": True, "age_s": 1, "state": "idle"})[0]
    assert not c.alive({"present": True, "age_s": 30, "state": "idle"})[0]
    busy = {"present": True, "age_s": 30, "state": "busy", "verb": "collect", "since": now - 30, "allowance_s": 600}
    assert c.alive(busy) == (True, "busy with collect (within its allowance)")
    assert not c.alive({**busy, "since": now - 700})[0]


def test_one_bridge_per_folder(served):
    b, _ = served
    second = B.Bridge("fakt", _verbs(), b.dir)
    assert second.other_bridge()["instance"] == b.instance
    lines = []
    assert B.main_serve(second, out=lines.append) == 1 and "Another fakt bridge" in lines[0]


def test_a_slow_answer_is_waited_for_when_asked(served, tmp_path):
    b, c = served
    with pytest.raises(B.BridgeError, match="no answer to slow within 0 s; the bridge took the command"):
        c.call("slow", {"hold_s": 0.6}, timeout_s=0.3)
    time.sleep(0.6)                                                       # let that one finish
    out = c.call("slow", {"hold_s": 0.6}, timeout_s=0.3, late_s=3)
    assert out["slow"] and out["_bridge"]["late_answer"]


def test_end_when_free_waits_for_the_request(served):
    b, c = served
    holding = {"on": True}
    t = threading.Timer(0.5, lambda: holding.update(on=False))
    t.start()
    t0 = time.time()
    assert b.end_when_free(lambda: holding["on"], timeout=5, poll=0.05)
    assert time.time() - t0 >= 0.45 and c.heartbeat()["state"] == "stopped"


def test_end_when_free_gives_up_after_its_timeout(tmp_path):
    b = B.Bridge("fakt", _verbs(), tmp_path / "b")
    b.serve_in_background(poll=0.02)
    assert b.end_when_free(lambda: True, timeout=0.3, poll=0.05) is False
    assert b.stopped.is_set()


SERVER = r'''
import sys, time
from lab_translator import bridge as B
def status(ctx):
    return {"pid_of_bridge": __import__("os").getpid(), "args": ctx.args}
b = B.Bridge("fakt", {"status": B.Verb(status, 5)}, sys.argv[1], version="2.0", mode="sim")
b.serve_in_background(poll=0.02)
time.sleep(float(sys.argv[2]))
b.stop_and_wait()
'''


def test_a_bridge_in_another_process(tmp_path):
    folder = tmp_path / "bridge"
    p = subprocess.Popen([sys.executable, "-c", SERVER, str(folder), "20"], cwd=str(ROOT))
    try:
        c = B.Client("fakt", folder)
        for _ in range(200):
            if c.alive()[0]:
                break
            time.sleep(0.05)
        out = c.call("status", {"n": 1}, timeout_s=10)
        assert out["pid_of_bridge"] == p.pid and out["args"] == {"n": 1}
        assert c.heartbeat()["mode"] == "sim" and c.heartbeat()["pid"] == p.pid
    finally:
        p.terminate()
        p.wait(10)


def test_the_task_that_starts_a_bridge_in_the_desktop_session():
    s = W.desktop_task_script("ftirt bridge", r"C:\Program Files\ftirt\python\pythonw.exe",
                              "-m ftir_translator.cli bridge", start=True)
    assert "New-ScheduledTaskPrincipal -UserId $me -LogonType Interactive" in s           # the desktop session
    assert "-ExecutionTimeLimit ([TimeSpan]::Zero)" in s and "-MultipleInstances IgnoreNew" in s
    assert "-Execute 'C:\\Program Files\\ftirt\\python\\pythonw.exe'" in s
    assert "Start-ScheduledTask -TaskName 'ftirt bridge'" in s and "-AtLogOn" not in s
    s = W.desktop_task_script("it's", "x.exe", at_logon=True, user=r"PC\someone")
    assert "-TaskName 'it''s'" in s and "$me = 'PC\\someone'" in s                       # quoted for PowerShell
    assert "New-ScheduledTaskTrigger -AtLogOn -User $me" in s and "Start-ScheduledTask" not in s
    if sys.platform != "win32":
        assert W.run_powershell("'hello'") == (False, "Windows only")


# ---- the bridge in the session window (labt 2026.12.10.23)
def test_a_host_serves_the_bridge_in_a_thread_one_at_a_time(tmp_path):
    held = {"by": None}
    h = B.Host(B.Bridge("fakt", _verbs(), tmp_path / "bridge", kind="session"), holding=lambda: held["by"])
    assert h.start(poll=0.02) and h.serving()
    c = B.Client("fakt", tmp_path / "bridge")
    assert c.call("status", {"x": 1}, timeout_s=5)["reading"] == 42.0
    assert c.heartbeat()["kind"] == "session"
    second = B.Host(B.Bridge("fakt", _verbs(), tmp_path / "bridge", kind="session"))
    assert second.other()["kind"] == "session" and not second.start() and "already serves" in second.error
    second.ask_other_to_raise()
    assert h.raise_asked() and not h.raise_asked()          # once
    held["by"] = "r1"                                       # a request holds the instrument: ending waits for it
    t0 = time.time()
    threading.Timer(0.4, lambda: held.update(by=None)).start()
    assert h.end_when_free(timeout=5) and time.time() - t0 >= 0.3
    assert not h.serving() and c.heartbeat()["state"] == "stopped"
    assert second.start(poll=0.02)                          # free again
    second.stop()


def test_a_host_never_started_stops_at_once(tmp_path):
    h = B.Host(B.Bridge("fakt", _verbs(), tmp_path / "bridge"))
    assert h.stop() and h.end_when_free() and not h.serving()


# ---- the software's dialogs (labt 2026.12.12.4; ftirt: "Smart Accessory Change" at every OMNIC start)
def test_a_dialog_refuses_the_verbs_that_change_and_names_it(tmp_path):
    open_ = {"now": ["Smart Accessory Change"]}
    b = B.Bridge("fakt", _verbs(), tmp_path / "bridge", dialogs=lambda: open_["now"])
    b.heartbeat()
    b.serve_in_background(poll=0.02)
    c = B.Client("fakt", tmp_path / "bridge")
    try:
        assert c.call("status", {}, timeout_s=5)["reading"] == 42.0           # a read still answers
        with pytest.raises(B.BridgeError) as e:
            c.call("collect", {}, timeout_s=5)
        assert "'Smart Accessory Change'" in str(e.value) and "close it at the PC" in str(e.value)
        open_["now"] = []
        assert c.call("collect", {}, timeout_s=5)
    finally:
        b.stop_and_wait()


def test_dialogs_check_runs_under_io_lock_while_busy(tmp_path):
    """Tier 1: Bridge.handle() checks dialogs() for tier >= 1 verbs while busy and holding _io, so it never races
    with watch_once() on single-client APIs and the heartbeat reports busy + allowance_s."""
    seen, overlap, active = {"states": [], "locked": []}, [], threading.Event()
    open_ = {"now": ["Modal"]}

    def watch():
        if active.is_set():
            overlap.append("watch-during-dialogs")
        active.set()
        try:
            time.sleep(0.03)
            return {"reachable": True}
        finally:
            active.clear()

    def dialogs():
        if active.is_set():
            overlap.append("dialogs-during-watch")
        active.set()
        try:
            with b._lock:
                seen["states"].append((b.state, b.verb, b.allowance))
            got = b._io.acquire(blocking=False)
            seen["locked"].append(not got)
            if got:
                b._io.release()
            time.sleep(0.15)
            return list(open_["now"])
        finally:
            active.clear()

    b = B.Bridge("fakt", _verbs(), tmp_path / "bridge", dialogs=dialogs, watch=watch, every_s=0.02)
    b.heartbeat()
    b.serve_in_background(poll=0.02)
    c = B.Client("fakt", tmp_path / "bridge")
    try:
        time.sleep(0.08)
        with pytest.raises(B.BridgeError, match="'Modal'"):
            c.call("collect", {}, timeout_s=5)
        open_["now"] = []
        assert c.call("collect", {}, timeout_s=5)["collected"] is None
        assert not overlap, overlap
        assert all(st == "busy" and v == "collect" and al >= 60 for st, v, al in seen["states"]), seen["states"]
        assert all(seen["locked"]), seen["locked"]
        assert b.state == "idle"
    finally:
        b.stop_and_wait()


# ---- the watcher and publish (labt 2026.12.12.4; instront's Watch, its C3)
def test_the_watcher_reads_while_idle_never_during_a_verb_and_a_verb_publishes(tmp_path):
    calls, gate, during = [], threading.Event(), {}

    def watch():
        calls.append(time.time())
        return {"force": len(calls), "unit": "KiloNewtons"}

    def read(ctx):
        during["n"] = len(calls)
        ctx.publish({"force": 99.5, "unit": "KiloNewtons"})
        gate.wait(1.0)                                       # a verb that holds the instrument a while
        during["after"] = len(calls)
        return {"read": True}

    b = B.Bridge("fakt", {"read": B.Verb(read, 10)}, tmp_path / "bridge", watch=watch, every_s=0.05,
                 info=lambda: {"reachable": True, "force": -1})
    b.heartbeat()
    b.serve_in_background(poll=0.02)
    c = B.Client("fakt", tmp_path / "bridge")
    try:
        until = time.time() + 5
        while len(calls) < 3 and time.time() < until:
            time.sleep(0.02)
        hb = b.heartbeat()
        assert hb["instrument"]["force"] >= 1 and hb["instrument"]["as_of_how"] == "watched"   # the watcher's, over info's
        assert hb["instrument"]["reachable"] is True                                         # info's other keys kept
        t = threading.Thread(target=lambda: c.call("read", {}, timeout_s=5))
        t.start()
        while "n" not in during and time.time() < until:
            time.sleep(0.01)
        time.sleep(0.2)
        mid = c.heartbeat()
        assert mid["state"] == "busy" and mid["instrument"]["force"] == 99.5
        assert mid["instrument"]["as_of_how"] == "published"
        gate.set()
        t.join(5)
        assert during["after"] == during["n"]                # no reading while the verb held the instrument
    finally:
        b.stop_and_wait()


def test_a_failing_or_slow_watcher_never_ends_the_bridge_nor_stalls_the_heartbeat(tmp_path):
    slow = threading.Event()

    def watch():
        if not slow.is_set():
            raise ConnectionError("the software is not running")
        time.sleep(1.5)
        return {"reachable": True}

    b = B.Bridge("fakt", _verbs(), tmp_path / "bridge", watch=watch, every_s=0.05)
    b.heartbeat()
    b.serve_in_background(poll=0.02)
    c = B.Client("fakt", tmp_path / "bridge")
    try:
        end = time.time() + 5
        while not (c.heartbeat().get("instrument") or {}).get("code") and time.time() < end:
            time.sleep(0.05)
        inst = c.heartbeat()["instrument"]
        assert inst["reachable"] is False and inst["code"] == "ConnectionError" and "not running" in inst["why"]
        slow.set()
        time.sleep(0.2)
        t0 = c.heartbeat()["time"]
        time.sleep(1.2)                                      # the watcher is inside its slow reading
        assert c.heartbeat()["time"] > t0 and c.alive()[0]   # the heartbeat went on
        assert c.call("status", {}, timeout_s=5)["reading"] == 42.0
    finally:
        b.stop_and_wait()


def test_a_clock_jump_cuts_no_call_short(tmp_path, monkeypatch):
    """instront and ftirt, 2026-12-12: durations and deadlines on time.monotonic(): Windows' time sync moves
    time.time(), which cut a wait short or stretched it."""
    real = time.time
    gate = threading.Event()

    def held(ctx):
        monkeypatch.setattr(time, "time", lambda: real() + 3600)        # the clock jumps an hour mid-call
        gate.wait(0.6)
        return {"remaining_ok": ctx.remaining() > 1}

    b = B.Bridge("fakt", {"held": B.Verb(held, 10)}, tmp_path / "bridge")
    b.heartbeat()
    b.serve_in_background(poll=0.02)
    try:
        r = B.Client("fakt", tmp_path / "bridge").call("held", {}, timeout_s=5, require_alive=False)
        assert r["remaining_ok"] and r["_bridge"]["seconds"] < 3
    finally:
        monkeypatch.setattr(time, "time", real)
        b.stop_and_wait()


def test_a_host_releases_what_its_bridge_held_once_after_the_last_reading(tmp_path):
    """instront 2026.12.12.6: Bluehill's API takes one client at a time; the bridge's link held it after the bridge
    stopped. on_end runs once, after any reading in progress, and the watcher reads nothing after it."""
    log, reading = [], threading.Event()

    def watch():
        reading.set()
        time.sleep(0.3)
        log.append("read")
        return {"reachable": True}

    h = B.Host(B.Bridge("fakt", _verbs(), tmp_path / "bridge", watch=watch, every_s=0.05),
               on_end=lambda: log.append("closed"))
    assert h.start(poll=0.02)
    reading.wait(5)
    assert h.end_when_free() and h.stop()                    # ended twice: closed once
    n = len(log)
    time.sleep(0.4)
    assert log[-1] == "closed" and log.count("closed") == 1 and len(log) == n     # nothing read after it


def test_the_task_s_folder_is_made_before_the_task(monkeypatch, tmp_path):
    """instront 2026.12.14.1: `bridge start` over SSH failed with 0x8007010B ("The directory name is invalid") until
    the account's tool folder was made by hand: the task's -WorkingDirectory did not exist yet."""
    sent = []
    monkeypatch.setattr(W, "run_powershell", lambda script, timeout_s=60.0: (sent.append(script), (True, "Ready"))[1])
    exe = tmp_path / "install" / "bin" / "pythonw.exe"
    exe.parent.mkdir(parents=True)
    exe.write_text("", encoding="utf-8")
    home = tmp_path / "Users" / "someone" / "instront"
    assert not home.exists()
    assert W.start_in_desktop("instront bridge", exe, "-m instron_translator.cli bridge", workdir=home)
    assert home.is_dir() and f"-WorkingDirectory {W._ps(home)}" in sent[-1]
    other = tmp_path / "Users" / "other" / "instront"
    assert W.register_at_logon("instront session", exe, "", workdir=other) and other.is_dir()
    assert f"-WorkingDirectory {W._ps(other)}" in sent[-1]
    blocked = tmp_path / "a_file"
    blocked.write_text("", encoding="utf-8")                                   # a folder cannot be made under a file
    log = W.Log()
    assert W.start_in_desktop("instront bridge", exe, "", workdir=blocked / "instront", log=log)
    assert f"-WorkingDirectory {W._ps(exe.parent)}" in sent[-1]           # the install folder instead
    assert W.task_workdir(blocked / "x", tmp_path / "nowhere" / "x.exe", log) is None
    assert "-WorkingDirectory" not in W.desktop_task_script("t", "x.exe", workdir=W.task_workdir(None, "x.exe"))


def test_an_installed_setup_on_the_path_connects_as_tool_mcp(tmp_path):
    """duettat 2026-12-16: `<tool> connect` from the installed setup printed the full python.exe form; the installer's
    connect.txt and the other translators' entries say `<tool>-mcp`. installed_on_path says when the short form works."""
    inst = tmp_path / "Program Files" / "demot"
    (inst / "python").mkdir(parents=True)
    (inst / "bin").mkdir()
    py = inst / "python" / "python.exe"
    py.write_text("", encoding="utf-8")
    (inst / "bin" / "demot-mcp.cmd").write_text("", encoding="utf-8")
    on = os.pathsep.join(["/usr/bin", str(inst / "bin")])
    assert W.installed_on_path("demot", py, path=on)
    assert W.installed_on_path("demot", inst / "python" / "pythonw.exe", path=on)        # the window's Python
    assert not W.installed_on_path("demot", py, path="/usr/bin")                         # bin not on the PATH
    assert not W.installed_on_path("other", py, path=on)                                 # not this tool's setup
    assert not W.installed_on_path("demot", tmp_path / "venv" / "bin" / "python", path=on)   # a pip install
    assert W.remote_command("demot", "demot_translator", py, True) == "demot-mcp"


def test_client_seq_unique_when_clock_frozen_across_threads(served, monkeypatch):
    """phnt 2026-12-22: on Windows, main thread (move_stage) and watchdog thread (status) in the same PID hit the same
    time.time_ns() tick, generating identical cmd_<seq>.json / res_<seq>.json and swapping responses."""
    _, c = served
    monkeypatch.setattr(B.time, "time_ns", lambda: 1797951804000000000)
    errors: list[Exception] = []
    results: list[tuple[str, dict]] = []
    lock = threading.Lock()

    def worker(i: int):
        try:
            for j in range(10):
                if (i + j) % 2 == 0:
                    r = c.call("status", {"i": i, "j": j}, timeout_s=10)
                    assert r["reading"] == 42.0 and r["args"] == {"i": i, "j": j}
                    with lock:
                        results.append(("status", r))
                else:
                    tag = f"t{i}_{j}"
                    r = c.call("collect", {"title": tag}, timeout_s=10)
                    assert r["collected"] == tag
                    with lock:
                        results.append(("collect", r))
        except Exception as e:  # noqa: BLE001
            with lock:
                errors.append(e)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=20)
    assert not errors, errors
    assert len(results) == 60


def test_client_answer_rejects_mismatched_verb(tmp_path):
    """Defense in depth: _answer refuses a response file whose verb disagrees with the caller's verb."""
    c = B.Client("fakt", tmp_path)
    p = tmp_path / "res_123.json"
    B.store.write_json(p, {"protocol": 1, "seq": "123", "verb": "status", "ok": True, "result": {"reading": 1}})
    with pytest.raises(B.BridgeError, match="answered 'status' for 'collect'"):
        c._answer(p, "collect")
