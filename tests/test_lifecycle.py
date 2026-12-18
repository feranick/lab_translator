"""labt.lifecycle: the installer's request to end, and the MCP server ending with the connection that started it."""
import os
import subprocess
import sys
import textwrap
import time

import psutil

from lab_translator.lifecycle import Lifecycle


def test_the_exit_request_is_for_processes_started_before_it(tmp_path):
    life = Lifecycle("fake", prefix=str(tmp_path))
    assert life.exit_file() == tmp_path / "fake-exit" and not life.exit_requested()
    life.request_exit()
    assert life.exit_requested(time.time() - 5)            # started before: asked to end
    assert not life.exit_requested(time.time() + 60)       # started after the request: not
    assert not Lifecycle("other", prefix=str(tmp_path)).exit_requested(0)    # another translator's file


def _wait_for(path, s=10):
    for _ in range(int(s * 10)):
        if path.exists() and path.read_text(encoding="utf-8"):
            return path.read_text(encoding="utf-8")
        time.sleep(0.1)
    raise AssertionError(f"{path} never written")


def _ends(pid, s=10):
    try:
        psutil.Process(pid).wait(s)
    except psutil.NoSuchProcess:
        pass
    return not psutil.pid_exists(pid) or psutil.Process(pid).status() == psutil.STATUS_ZOMBIE


def test_a_process_ends_when_the_setup_asks_after_its_put_back(tmp_path):
    ran = tmp_path / "put_back"
    code = textwrap.dedent(f"""
        import pathlib, time
        from lab_translator.lifecycle import Lifecycle
        Lifecycle("fake", prefix={str(tmp_path)!r}).watch_exit(
            every_s=0.1, on_exit=lambda: pathlib.Path({str(ran)!r}).write_text("yes"))
        pathlib.Path({str(tmp_path / "pid")!r}).write_text(str(__import__("os").getpid()))
        time.sleep(60)
    """)
    p = subprocess.Popen([sys.executable, "-c", code])
    pid = int(_wait_for(tmp_path / "pid"))
    time.sleep(1.2)                                         # the request comes after the start, past the 1 s slack
    Lifecycle("fake", prefix=str(tmp_path)).request_exit()
    assert p.wait(10) == 0 and _ends(pid) and ran.read_text(encoding="utf-8") == "yes"


def test_ancestors_and_gone():
    chain = Lifecycle.ancestors()
    assert chain and Lifecycle.gone(chain) is None
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    assert Lifecycle.gone([(p.pid, 0.0)] + chain) == (p.pid, 0.0)


def test_a_child_ends_when_its_parent_does(tmp_path):
    """parent -> child (watching): killing the parent ends the child within a few seconds (dsxt-mcp over SSH)."""
    pidfile = tmp_path / "child.pid"
    child = textwrap.dedent(f"""
        import time, pathlib
        from lab_translator.lifecycle import Lifecycle
        Lifecycle("fake").watch_parents(every_s=0.2)
        pathlib.Path({str(pidfile)!r}).write_text(__import__("os").getpid().__str__())
        time.sleep(60)
    """)
    parent = subprocess.Popen([sys.executable, "-c",
                               f"import subprocess, sys, time; subprocess.Popen([sys.executable, '-c', {child!r}]); "
                               "time.sleep(60)"])
    cpid = int(_wait_for(pidfile))
    assert psutil.pid_exists(cpid)
    parent.kill()
    parent.wait()
    assert _ends(cpid)


def test_no_stderr_under_pythonw(tmp_path, monkeypatch):
    """pythonw has sys.stderr None: ending must not fail on writing its reason."""
    life = Lifecycle("fake", prefix=str(tmp_path))
    ended = []
    monkeypatch.setattr(sys, "stderr", None)
    monkeypatch.setattr(os, "_exit", lambda c: ended.append(c))
    life._end("test")
    assert ended == [0]


def test_prefix_follows_sys_prefix_and_keeps_attribute_override(tmp_path, monkeypatch):
    """Lifecycle(tool) resolves sys.prefix dynamically (dsxt's tests monkeypatch sys.prefix after import), while
    still supporting an explicit prefix= or monkeypatching life.prefix (phnt's tests)."""
    life = Lifecycle("fake")
    fixed = Lifecycle("fake", prefix=str(tmp_path / "fixed"))
    monkeypatch.setattr(sys, "prefix", str(tmp_path / "a"))
    assert life.prefix == tmp_path / "a" and life.exit_file() == tmp_path / "a" / "fake-exit"
    assert fixed.exit_file() == tmp_path / "fixed" / "fake-exit"
    with monkeypatch.context() as m:
        m.setattr(life, "prefix", tmp_path / "b")
        assert life.exit_file() == tmp_path / "b" / "fake-exit"
    assert life.exit_file() == tmp_path / "a" / "fake-exit"
    monkeypatch.setattr(sys, "prefix", str(tmp_path / "c"))
    assert life.exit_file() == tmp_path / "c" / "fake-exit"
