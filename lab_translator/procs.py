"""procs.py: processes, through psutil (a process whose pid was reused is told apart by its start time), and the
runner of a request started in its own process (spawn_detached)."""
from __future__ import annotations


def started_at(pid=None) -> float | None:
    """A process's start time (psutil's create_time; this process's by default), or None when it cannot be told."""
    import os
    import psutil
    try:
        return float(psutil.Process(int(pid) if pid is not None else os.getpid()).create_time())
    except (psutil.Error, TypeError, ValueError, OSError):
        return None


def pid_alive(pid, started: float | None = None) -> bool:
    """The process runs (and, given its start time, is that same process: a pid that Windows gave to a process started
    later is not). A process that cannot be inspected (another account's, SYSTEM's) counts as running, unless its
    start time tells it apart."""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    import psutil
    try:
        p = psutil.Process(pid)
    except psutil.NoSuchProcess:
        return False
    except psutil.Error:
        return True
    if started is not None:
        try:
            if abs(p.create_time() - float(started)) >= 1.0:
                return False
        except psutil.NoSuchProcess:
            return False
        except (psutil.Error, TypeError, ValueError):
            pass                          # its start time cannot be read: decided below
    try:
        return p.status() != psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:
        return False
    except psutil.Error:
        return True                       # another account's process: it exists


def record_alive(rec: dict, at_key: str = "started_at") -> bool:
    """A record's process (its 'pid') still runs: the same process by 'pid_started' when the record has it (labt
    2026.12.10.3), else, for an older record, not a process started after the record was made (rec[at_key], epoch
    seconds): after a log-off Windows soon gives the pid to another process (the Phenom, 10 Dec: the account's own
    session, ended by a log-off, refused its next one)."""
    pid = rec.get("pid")
    if rec.get("pid_started") is not None:
        return pid_alive(pid, rec["pid_started"])
    if not pid_alive(pid):
        return False
    try:
        made = float(rec.get(at_key))
    except (TypeError, ValueError):
        return True
    t = started_at(pid)
    return t is None or t <= made + 2.0


def spawn_detached(cmd: list, folder, log_name: str = "runner.log", pythonpath=None) -> str:
    """Starts cmd in its own process, detached, so it outlives the call that started it (an MCP server's tool, an SSH
    session when Windows allows): stdin closed, stdout and stderr appended to folder/log_name, its working folder the
    request's. pythonpath: put first on PYTHONPATH (the translator's package's parent, so a source checkout works).
    On Windows it is started outside the chat app's job when Windows allows (the job would end it with the MCP
    server), else inside it, without a window. Returns how, in words. (The same 22 lines were in ls6t, phnt and
    dsxt: labt 2026.12.10.6.)"""
    import os
    import subprocess
    from pathlib import Path
    folder = Path(folder)
    env = dict(os.environ)
    if pythonpath:
        env["PYTHONPATH"] = str(pythonpath) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    log = open(folder / log_name, "ab")
    kw = dict(stdin=subprocess.DEVNULL, stdout=log, stderr=log, close_fds=True, cwd=str(folder), env=env)
    try:
        if os.name == "nt":
            detached, group, breakaway, nowin = 0x00000008, 0x00000200, 0x01000000, 0x08000000
            try:
                subprocess.Popen([str(c) for c in cmd], creationflags=detached | group | breakaway, **kw)
                return "detached (outside the app's job)"
            except OSError:
                subprocess.Popen([str(c) for c in cmd], creationflags=detached | group | nowin, **kw)
                return "detached, inside the app's job: it ends if the app's connection ends"
        subprocess.Popen([str(c) for c in cmd], start_new_session=True, **kw)
        return "detached (own session)"
    finally:
        log.close()
