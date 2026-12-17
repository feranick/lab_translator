"""requests.py: a request's folder and the small files in it, STOP, and the runner's heartbeat (labt 2026.12.10.6;
from dsxt's, which ls6t's and phnt's match under other names).

    <out>/run_<YYYYmmdd_HHMMSS_mmm>_<hex>/
        request.json     who, when, which translator, the order; a facility user's policy and session (once)
        studies.json     the studies as asked (once)
        state.json       progress and the end (one writer: the runner)
        runner.json      the runner's heartbeat: pid, its start time, when (the runner)
        question.json    the go-ahead's question while one is open (labt's goahead)
        answer.json      its answer (the window or panel at the PC, the command line, the chat when allowed)
        cancel.json      STOP: who and when (anyone)
        runner.log       the runner's output (procs.spawn_detached)
        <study>/         its files and result.json (the runner)

One writer per file: state.json is the runner's only; a STOP or an answer is its own file, so nothing a person does
is lost in the runner's next write.

    from lab_translator.requests import RequestStore
    import lab_translator.requests as R
    STORE = RequestStore(config.out_dir, tool="dsxt", version=__version__)    # out_dir: a path or a function
    f = STORE.create(studies, order, by="the chat", policy=..., session=..., extra={"mode": config.mode()})
    R.set_state(f, state="running", study=name)    R.write_result(f, name, {...})
    R.cancel(f, by="STOP in the session window")   R.cancelled(f)  (the runner checks between steps)
    R.heartbeat(f)  (the runner, every few seconds)   R.runner_alive(f)
"""
from __future__ import annotations

import os
import secrets
import socket
import time
from pathlib import Path

from . import procs, store

FINISHED = ("finished", "stopped", "failed", "refused")
PREFIX = "run_"
HEARTBEAT_STALE_S = 30.0


def new_id() -> str:
    """YYYYmmdd_HHMMSS_mmm_<hex>: sorts by time to the millisecond (two requests in one second still sort right)."""
    t = time.time()
    return time.strftime("%Y%m%d_%H%M%S", time.localtime(t)) + f"_{int(t * 1000) % 1000:03d}_" + secrets.token_hex(2)


class RequestStore:
    """The requests of one translator: where they are, making one, finding one, the recent ones."""

    def __init__(self, out_dir, tool: str, version: str = ""):
        self._out = out_dir
        self.tool, self.version = tool, version

    def out_dir(self) -> Path:
        return Path(self._out() if callable(self._out) else self._out)

    def folder_of(self, req_id: str) -> Path:
        return self.out_dir() / f"{PREFIX}{req_id}"

    def find(self, request) -> Path | None:
        """A request by its id, its folder's name or its folder."""
        r = str(request)
        for p in (Path(r), self.folder_of(r), self.out_dir() / r):
            if (p / "request.json").exists():
                return p
        return None

    def create(self, studies: dict, order: list, by: str, policy: dict | None = None, access: str = "single",
               session: dict | None = None, extra: dict | None = None) -> Path:
        """A new request's folder: request.json, studies.json, state.json queued, a folder per study. policy: a
        facility user's limits, kept for the whole run (a lowered limit applies from the next request)."""
        from .facility import current_user
        req_id = new_id()
        f = self.folder_of(req_id)
        f.mkdir(parents=True)
        store.write_json(f / "request.json", {
            "id": req_id, "by": by, "user": current_user(), "host": socket.gethostname(), "created": time.time(),
            "tool": self.tool, self.tool: self.version, "order": list(order), "access": access,
            **({"policy": policy} if policy else {}), **({"session": session} if session else {}), **(extra or {})})
        store.write_json(f / "studies.json", studies)
        store.write_json(f / "state.json", {"state": "queued", "updated": time.time()})
        for name in order:
            (f / name).mkdir(exist_ok=True)
        return f

    def recent(self, n: int = 10) -> list[Path]:
        """The newest requests first (for jobs)."""
        try:
            names = sorted((e.name for e in os.scandir(self.out_dir()) if e.name.startswith(PREFIX) and e.is_dir()),
                           reverse=True)
        except OSError:
            return []
        return [self.out_dir() / x for x in names[:n]]


# ---- one request's files
def request(f) -> dict:
    return store.read_json(Path(f) / "request.json")


def studies(f) -> dict:
    return store.read_json(Path(f) / "studies.json")


def state(f) -> dict:
    return store.read_json(Path(f) / "state.json")


def set_state(f, **changes) -> dict:
    """The runner's only: state.json with these changes (and when)."""
    st = {**state(f), **changes, "updated": time.time()}
    store.write_json(Path(f) / "state.json", st)
    return st


def finished(f) -> bool:
    return state(f).get("state") in FINISHED


def result(f, study: str) -> dict:
    return store.read_json(Path(f) / study / "result.json")


def write_result(f, study: str, res: dict) -> None:
    (Path(f) / study).mkdir(parents=True, exist_ok=True)
    store.write_json(Path(f) / study / "result.json", res)


# ---- a result's file, for the chat (get_file: a plot page, a CSV, a JSON; labt 2026.12.17.3)
OUTPUT_KINDS = (".html", ".csv", ".json")
OUTPUT_MAX_BYTES = 512 * 1024        # what a chat can carry: a plot page of a few thousand points


def read_output(f, path, max_bytes: int = OUTPUT_MAX_BYTES, kinds=OUTPUT_KINDS) -> dict:
    """A file of request folder f, as text: {ok, path (relative to f), kind, bytes, text}, or {ok: False, errors}.
    Only a file under f (a path that leaves it, through ".." or a link, is refused), of one of kinds, at most
    max_bytes, in UTF-8. path: as a result names it (relative to f, or absolute inside f)."""
    f = Path(f)
    try:
        base = f.resolve(strict=True)
        p = Path(str(path or ""))
        p = (p if p.is_absolute() else f / p).resolve(strict=True)
    except (OSError, RuntimeError):
        return {"ok": False, "errors": [f"no file {str(path)!r} in request {f.name}"]}
    try:
        rel = p.relative_to(base)
    except ValueError:
        return {"ok": False, "errors": [f"{str(path)!r} is not in request {f.name}'s folder: only its own files"]}
    if not p.is_file():
        return {"ok": False, "errors": [f"{rel.as_posix()!r} is not a file in request {f.name}"]}
    if p.suffix.lower() not in kinds:
        return {"ok": False, "errors": [f"{rel.as_posix()}: only {', '.join(kinds)} files are given to the chat"]}
    size = p.stat().st_size
    if size > max_bytes:
        return {"ok": False, "errors": [f"{rel.as_posix()} is {size} bytes, over the {max_bytes} a chat is given: "
                                        "open it on the instrument PC"]}
    try:
        text = p.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return {"ok": False, "errors": [f"{rel.as_posix()} is not UTF-8 text"]}
    return {"ok": True, "request": f.name[len(PREFIX):] if f.name.startswith(PREFIX) else f.name,
            "path": rel.as_posix(), "kind": p.suffix.lower()[1:], "bytes": size, "text": text}


# ---- STOP
def cancel(f, by: str) -> dict:
    """STOP for this request: its own file, no question in front of it. The runner stops between steps and stops
    the instrument at once where it can (the translator's part)."""
    from .facility import current_user
    c = {"by": by, "time": time.time(), "user": current_user(), "pid": os.getpid()}
    store.write_json(Path(f) / "cancel.json", c)
    return c


def cancelled(f) -> dict | None:
    """Who stopped it and when, or None."""
    return store.read_json(Path(f) / "cancel.json") or None


# ---- the runner's heartbeat
def heartbeat(f) -> None:
    """The runner's: written every few seconds while it runs (runner_alive reads it)."""
    store.write_json(Path(f) / "runner.json", {"pid": os.getpid(), "pid_started": procs.started_at(),
                                               "time": time.time()})


def runner_alive(f, stale_s: float = HEARTBEAT_STALE_S) -> bool:
    """The request's runner still runs: a recent heartbeat from a process that is still the same process."""
    hb = store.read_json(Path(f) / "runner.json")
    if not hb.get("pid"):
        return False
    try:
        fresh = time.time() - float(hb.get("time") or 0) < stale_s
    except (TypeError, ValueError):
        fresh = False
    return fresh and procs.pid_alive(hb.get("pid"), hb.get("pid_started"))
