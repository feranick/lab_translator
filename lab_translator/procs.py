"""procs.py: processes, through psutil (a process whose pid was reused is told apart by its start time)."""
from __future__ import annotations


def pid_alive(pid, started: float | None = None) -> bool:
    """The process runs (and, given its start time, is that same process)."""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    import psutil
    try:
        p = psutil.Process(pid)
        if p.status() == psutil.STATUS_ZOMBIE:
            return False
        return started is None or abs(p.create_time() - float(started)) < 1.0
    except psutil.NoSuchProcess:
        return False
    except psutil.Error:
        return True                       # another account's process: it exists
