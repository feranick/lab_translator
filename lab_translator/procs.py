"""procs.py: processes, through psutil (a process whose pid was reused is told apart by its start time)."""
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
