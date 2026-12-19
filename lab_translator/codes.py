"""codes.py: one-time codes, for pairing a chat with a session and for a link to the network panel.

  * 8 characters from an alphabet without look-alikes (no I, L, O, 0, 1); shown as K7QM-3XRA; typed back in any
    case, with or without the dash or spaces;
  * valid 5 minutes, one use, at most 5 wrong tries (then void: a new code is needed); a new code replaces the
    previous one;
  * only the code's SHA-256 is kept, compared in constant time.

Two places to keep it: in this process (the session window makes and takes its own codes: phnt), or in a file shared
between processes under a lock file (the MCP server makes a panel code that the panel process takes: ls6t's
pairing.json). `Codes(path)` is the file one, `Codes()` the in-process one; the same rules in both.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from contextlib import contextmanager
from pathlib import Path

ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"        # no I, L, O, 0, 1
LENGTH = 8
TTL_S = 300
MAX_WRONG = 5


def norm(code) -> str:
    """What the person typed, as the code: letters and digits only, upper case."""
    return "".join(ch for ch in str(code or "").upper() if ch.isalnum())


def shown(code: str) -> str:
    """K7QM3XRA -> K7QM-3XRA."""
    return f"{code[:4]}-{code[4:]}" if len(code) == LENGTH else code


def _sha(code: str) -> str:
    return hashlib.sha256(norm(code).encode("utf-8")).hexdigest()


class Codes:
    """The current one-time code: new(), redeem(given), state()."""

    def __init__(self, path: Path | None = None, ttl_s: float = TTL_S, max_wrong: int = MAX_WRONG):
        self.path = Path(path) if path else None
        self.ttl_s, self.max_wrong = ttl_s, max_wrong
        self._mem: dict = {}
        self._lock = threading.Lock()

    # ---- where the record is kept
    def _read(self) -> dict:
        if self.path is None:
            return dict(self._mem)
        from .store import read_json                  # a busy file (Windows, being replaced) is read again
        d = read_json(self.path)
        return d if isinstance(d, dict) else {}

    def _write(self, d: dict) -> None:
        if self.path is None:
            self._mem = dict(d)
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + f".{os.getpid()}.tmp")
        fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(d, f)
        os.replace(tmp, self.path)

    @contextmanager
    def _locked(self, wait_s: float = 5.0):
        """In-process: a lock. Shared file: also a lock file beside it (a stale one, older than 10 s, is taken)."""
        with self._lock:
            if self.path is None:
                yield
                return
            lk = self.path.with_name(self.path.name + ".lock")
            lk.parent.mkdir(parents=True, exist_ok=True)
            t0 = time.monotonic()
            while True:
                try:
                    os.close(os.open(str(lk), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
                    break
                except FileExistsError:
                    try:
                        if time.time() - lk.stat().st_mtime > 10:
                            lk.unlink()
                            continue
                    except OSError:
                        pass
                    if time.monotonic() - t0 > wait_s:
                        raise TimeoutError(f"{self.path.name} is locked") from None
                    time.sleep(0.02)
            try:
                yield
            finally:
                try:
                    lk.unlink()
                except OSError:
                    pass

    # ---- the rules
    def new(self, now: float | None = None) -> str:
        """A new code (it replaces the previous one); returned once, only its hash kept."""
        now = time.time() if now is None else now
        code = "".join(secrets.choice(ALPHABET) for _ in range(LENGTH))
        with self._locked():
            self._write({"sha256": _sha(code), "created": now, "expires": now + self.ttl_s, "used": False,
                         "wrong": 0})
        return code

    def redeem(self, given, now: float | None = None) -> tuple[bool, str]:
        """(True, "ok") once for the current code within its time; else (False, why): none, used, void (too many
        wrong tries), expired, wrong. A wrong one costs a try."""
        now = time.time() if now is None else now
        with self._locked():
            d = self._read()
            if not d.get("sha256"):
                return False, "none"
            if d.get("used"):
                return False, "used"
            if int(d.get("wrong") or 0) >= self.max_wrong:
                return False, "void"
            if now > float(d.get("expires") or 0):
                return False, "expired"
            if hmac.compare_digest(_sha(given), str(d["sha256"])):
                d["used"], d["used_at"] = True, now
                self._write(d)
                return True, "ok"
            d["wrong"] = int(d.get("wrong") or 0) + 1
            self._write(d)
            return False, "void" if d["wrong"] >= self.max_wrong else "wrong"

    def state(self, now: float | None = None) -> dict:
        """{live, left_s, why}: for the window's 'time left' and New code."""
        now = time.time() if now is None else now
        d = self._read()
        if not d.get("sha256"):
            return {"live": False, "left_s": 0, "why": "none"}
        left = float(d.get("expires") or 0) - now
        why = ("used" if d.get("used") else "void" if int(d.get("wrong") or 0) >= self.max_wrong
               else "expired" if left <= 0 else "live")
        return {"live": why == "live", "left_s": max(0, round(left)) if why == "live" else 0, "why": why}

    def clear(self) -> None:
        with self._locked():
            self._write({})


REASONS = {"none": "no code is waiting: make a new one in the session window",
           "used": "that code was used already: make a new one in the session window",
           "void": "too many wrong tries: make a new code in the session window",
           "expired": "that code has expired (5 minutes): make a new one in the session window",
           "wrong": "that is not the code in the session window"}
