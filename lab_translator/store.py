"""store.py: JSON files written atomically, read forgivingly (labt's own; a translator keeps its own store)."""
from __future__ import annotations

import json
import os
from pathlib import Path


def read_json(path, default=None):
    """The file's JSON, or `default` ({} when not given) when it is missing or unreadable."""
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {} if default is None else default


def write_json(path, obj, mode: int | None = None) -> None:
    """Atomic: a temporary file beside it, then replaced (a reader never sees half a file)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
    fd = os.open(str(tmp), flags, mode if mode is not None else 0o666)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=1, default=str)
    for _ in range(5):                    # Windows: a reader holding the old file for a moment
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            import time
            time.sleep(0.05)
    os.replace(tmp, path)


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
