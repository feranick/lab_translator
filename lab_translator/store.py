"""store.py: JSON files written atomically, read forgivingly (labt's own; a translator keeps its own store)."""
from __future__ import annotations

import json
import os
from pathlib import Path


def read_json(path, default=None, busy_s: float = 1.0):
    """The file's JSON, or `default` ({} when not given) when it is missing or unreadable. Windows refuses a read
    while the file is being replaced (PermissionError, a sharing violation): that is not "missing", so the read is
    tried again for up to busy_s (labt's CI on Windows, 2026-12-09: a second session read the first one's record as
    missing while the first rewrote it, and started)."""
    import time
    end = time.monotonic() + busy_s
    while True:
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except PermissionError:
            if time.monotonic() >= end:
                return {} if default is None else default
            time.sleep(0.02)
        except (OSError, ValueError):
            return {} if default is None else default


def write_json(path, obj, mode: int | None = None) -> None:
    """Atomic: a unique temporary file beside it (mkstemp: two threads or processes never share one), then replaced
    (a reader never sees half a file); retried while Windows lets a reader hold the old file for a moment."""
    write_bytes(path, json.dumps(obj, indent=1, default=str).encode("utf-8"), mode)


def write_text(path, text: str, mode: int | None = None) -> None:
    """Atomic, as write_json: any text file another process reads (a state file in live\\)."""
    write_bytes(path, text.encode("utf-8"), mode)


def write_bytes(path, data: bytes, mode: int | None = None) -> None:
    """Atomic, as write_json: any file another process reads, such as a reference shared through live\\ (ftirt's
    background spectrum: a reader in another process must never see half of it)."""
    import tempfile
    import time
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        if mode is not None:
            os.chmod(tmp, mode)
        for i in range(20):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                if i == 19:
                    raise
                time.sleep(0.05)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def append_jsonl(path, row: dict) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, default=str) + "\n")


def tail_jsonl(path, n: int = 50, max_bytes: int = 1 << 20) -> list:
    """The last n JSON lines of a file, reading at most its last max_bytes (ls6t's audit: bounded tails)."""
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - max_bytes))
            data = f.read().decode("utf-8", "replace")
    except OSError:
        return []
    lines = data.splitlines()
    if size > max_bytes:
        lines = lines[1:]                 # the first may be cut
    out = []
    for ln in lines[-n:]:
        try:
            r = json.loads(ln)
            if isinstance(r, dict):
                out.append(r)
        except ValueError:
            pass
    return out
