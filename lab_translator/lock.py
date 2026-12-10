"""lock.py: the instrument lock, one request at a time (labt 2026.12.10.6; before, each translator had its own: ls6t
an exclusive file judged by its runner's heartbeat, phnt an operating-system lock with a record, dsxt a record judged
by its pid and start time).

    from lab_translator.lock import InstrumentLock
    LOCK = InstrumentLock(live_dir / "lock.json")      # a facility PC: in live\\ (every account writes there)
    busy = LOCK.take(request_id)                        # None: taken; else who holds it ({request, user, since...})
    busy = LOCK.take(request_id, wait_s=3600, while_waiting=queued)    # wait for it (ls6t's queue)
    ...
    LOCK.release(request_id)
    LOCK.holder()                                       # who holds it now, or None (FAC's lock_holder)

Two parts: an operating-system lock on `<record>.lock` (filelock: held open until release, freed by the system when
the process ends however it ends, so a log-off or a crash never leaves it held), and the record `<record>` saying who
holds it, for everyone to read. Whoever gets the operating-system lock owns the instrument: a record left by an
earlier holder is stale by definition and replaced (phnt's lock still trusted such a record's pid, which Windows may
give to another process: the Phenom, 2026-12-10). Where the operating-system lock cannot be opened at all, the record
alone decides, by its process's pid and start time (procs.record_alive).
"""
from __future__ import annotations

import os
import socket
import threading
import time
from pathlib import Path

from . import procs, store

_HELD: dict[str, tuple] = {}            # the locks this process holds: os lock path -> (FileLock, request)
_GUARD = threading.Lock()


class InstrumentLock:
    def __init__(self, record):
        self.path = Path(record)
        self.os_path = self.path.with_name(self.path.name + ".lock")

    # ---- who holds it
    def record(self) -> dict:
        return store.read_json(self.path) or {}

    def holder(self) -> dict | None:
        """The holder's record while it holds the instrument, else None (a record its process left is not a
        holder)."""
        rec = self.record()
        if not rec.get("request"):
            return None
        with _GUARD:
            if str(self.os_path) in _HELD:
                return rec                                  # this process holds it
        held = self._os_held()
        if held is None:                                    # the operating-system lock cannot be opened
            return rec if procs.record_alive(rec, "since_at") else None
        return rec if held else None

    def _os_held(self) -> bool | None:
        """Whether another process holds the operating-system lock (None: it cannot be told)."""
        import filelock
        fl = filelock.FileLock(str(self.os_path), timeout=0, thread_local=False)
        try:
            fl.acquire()
        except filelock.Timeout:
            return True
        except OSError:
            return None
        fl.release()
        return False

    # ---- taking and releasing
    def take(self, request: str, extra: dict | None = None, wait_s: float = 0.0, poll_s: float = 1.0,
             while_waiting=None) -> dict | None:
        """None when this request now holds the instrument (or already did); else the holder's record. wait_s: keep
        trying that long, calling while_waiting(holder) between tries (it may raise to give up: a STOP while
        queued)."""
        end = time.monotonic() + max(0.0, wait_s)
        while True:
            busy = self._try(str(request), extra or {})
            if busy is None or time.monotonic() >= end:
                return busy
            if while_waiting is not None:
                while_waiting(busy)
            time.sleep(poll_s)

    def _try(self, request: str, extra: dict) -> dict | None:
        key = str(self.os_path)
        with _GUARD:
            mine = _HELD.get(key)
        if mine:
            return None if mine[1] == request else (self.record() or {"request": mine[1]})
        self.path.parent.mkdir(parents=True, exist_ok=True)
        import filelock
        fl = filelock.FileLock(key, timeout=0, thread_local=False)
        for attempt in range(3):            # a holder() probing it for a moment is not a holder
            try:
                fl.acquire()
                break
            except filelock.Timeout:
                if attempt == 2:
                    return self.holder() or {"request": "?", "note": "another process holds the lock"}
                time.sleep(0.05)
            except OSError:                  # cannot open the lock file: the record alone decides
                fl = None
                rec = self.record()
                if rec.get("request") and rec.get("request") != request and procs.record_alive(rec, "since_at"):
                    return rec
                break
        from .facility import current_user
        rec = {"request": request, "pid": os.getpid(), "pid_started": procs.started_at(),
               "host": socket.gethostname(), "user": current_user(), "since": time.strftime("%Y-%m-%dT%H:%M:%S"),
               "since_at": time.time(), "os_lock": fl is not None, **extra}
        old = self.record()
        if old.get("request") and old.get("request") != request:
            rec["took_over_from"] = {k: old.get(k) for k in ("request", "pid", "user", "since")}
        store.write_json(self.path, rec)
        with _GUARD:
            _HELD[key] = (fl, request)
        return None

    def release(self, request: str) -> bool:
        """Lets go of the instrument if this request holds it; True when it did."""
        key = str(self.os_path)
        with _GUARD:
            mine = _HELD.get(key)
            if not mine or mine[1] != str(request):
                return False
            _HELD.pop(key, None)
        rec = self.record()
        if rec.get("request") == str(request) and rec.get("pid") == os.getpid():
            try:
                self.path.unlink()
            except OSError:
                pass
        if mine[0] is not None:
            mine[0].release()
        return True

    def held_here(self) -> str | None:
        """The request this process holds the instrument for, or None."""
        with _GUARD:
            mine = _HELD.get(str(self.os_path))
        return mine[1] if mine else None
