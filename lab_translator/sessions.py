"""sessions.py: a facility session: one Windows account's chat drives the instrument (`<tool> session`, Start >
<tool> > <tool> session). The merge of ls6t's (2026-12-01, user mode step 2) and phnt's (2026-12-03, with its fixes).

  * It reads the facility policy: an account not allowed, a missing or invalid policy, another account's session or
    running request: refused, saying who has the instrument and until when (and their contact).
  * It serves, on the session port with the PC's certificate (netpanel), /mcp: MCP over Streamable HTTP (JSON
    responses, POST only) with the translator's own user tools (a ToolSet: `MCPTools` wraps the translator's MCP
    server, so a new tool needs no change here or in the client) and labt's `pair`.
  * Its window (sessionui) shows the line to type in the chat: the PC's address, a one-time code (codes: 8
    characters, 5 minutes, one use, 5 wrong tries) and the first 16 hex digits of the certificate's SHA-256; the
    client checks the certificate against them before it sends the code.
  * pair(code) returns a token (32 random bytes; only its SHA-256 kept); the client sends it as `Authorization:
    Bearer` on every call; a new pairing replaces the previous token (one chat at a time); a bad token gets 401.
    Before pairing only `pair` and the translator's open tools (study_format) answer.
  * It ends at End session, from the admin page (session_end.json, a file of its own in the facility folder where
    only admins write: ls6t lost end requests written into session.json), at the account's longest session, or when
    its process ends (a log-off: the next look at session.json clears it). The token is revoked at once. While the
    account's request runs, the longest session does not end it: it ends when the request ends plus 30 minutes to
    fetch the results. A running request is never stopped by the end, unless the admin asks.
  * Without unsupervised runs a request must end within the session (`check_request`, which the translator calls
    before it starts one).
  * After the end, the port answers every call with the reason for a few seconds (a definite 401, not a timeout).
  * live\\session.json is the one file it writes: rewritten at the end saying how it ended; the next session keeps
    that as "previous" (for a request still running). A session has an id of its own (phnt 2026.12.03.18: two
    sessions within one millisecond were taken for one by their start times).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import inspect
import json
import os
import secrets
import socket
import threading
import time
import typing

from . import PROTOCOL, __version__, codes, procs, store, tls
from .facility import ASK, Facility, norm

DEFAULT_SESSION_H = 4.0
ADMIN_SESSION_H = 12.0
GRACE_S = 30 * 60.0
END_ANSWER_S = 8.0
PANEL_CODES = "panel_codes.json"
# The longest a translator's tool may take to answer in a session (its waits: wait_s, polling): labt-client gives up
# on a call after 70 s (client.TIMEOUT_S), and /mcp answers with JSON only, so progress notices a tool sends
# (ctx.report_progress) do not reach the chat. A translator caps its waits to this when sessions.active() is set
# (ls6t 2026-12-09: its tools wait up to ~90 s over SSH); labt does not interrupt a tool.
TOOL_WAIT_S = 40.0
WRITE_EVERY_S = 10.0
PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
OPEN = ("pair", "study_format")

_ACTIVE: "Session | None" = None


def active() -> "Session | None":
    """The session running in this process (the translator checks a new request against its end)."""
    return _ACTIVE


class Refused(Exception):
    pass


def _hm(t: float) -> str:
    return time.strftime("%H:%M", time.localtime(t))


def _iso(t: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t))


# ---------------------------------------------------------------- tools
class FunctionTools:
    """A ToolSet from plain functions: the schema from each signature and type hints, the description from its
    docstring (phnt's session tools). {name: function}."""
    _JSON = {str: "string", int: "integer", float: "number", bool: "boolean", dict: "object", list: "array"}

    def __init__(self, funcs: dict):
        self.funcs = dict(funcs)

    def list(self) -> list:
        out = []
        for name, fn in self.funcs.items():
            hints = typing.get_type_hints(fn)
            props, req = {}, []
            for p in inspect.signature(fn).parameters.values():
                props[p.name] = {"type": self._JSON.get(hints.get(p.name, str), "string")}
                if p.default is inspect.Parameter.empty:
                    req.append(p.name)
            out.append({"name": name, "description": " ".join((fn.__doc__ or "").split()),
                        "inputSchema": {"type": "object", "properties": props, "required": req,
                                        "additionalProperties": False}})
        return out

    def call(self, name: str, args: dict) -> dict:
        fn = self.funcs.get(name)
        if fn is None:
            return text(f"no tool {name!r}", error=True)
        params = inspect.signature(fn).parameters
        unknown = [k for k in args if k not in params]
        if unknown:
            return text(f"{name}: unknown arguments {', '.join(unknown)} (allowed: {', '.join(params)})", error=True)
        try:
            out = fn(**args)
        except Refused as e:
            return text(str(e), error=True)
        except Exception as e:  # noqa: BLE001 - a sentence, never a stack trace
            return text(f"{type(e).__name__}: {e}", error=True)
        if isinstance(out, dict) and "_image" in out:
            content = [{"type": "image", "data": base64.b64encode(out["_image"]).decode(), "mimeType": "image/png"}]
            if out.get("text"):
                content.append({"type": "text", "text": out["text"]})
            return {"content": content}
        return text(json.dumps(out, default=str), error=isinstance(out, dict) and out.get("ok") is False)


class MCPTools:
    """A ToolSet over the translator's own MCP server (mcp 1.x FastMCP or 2.x MCPServer), limited to `names` (the
    user-mode tools): the same tools, descriptions and schemas as over SSH."""

    def __init__(self, server, names=None):
        self.server, self.names = server, (tuple(names) if names else None)

    @staticmethod
    def _wire(obj) -> dict:
        if hasattr(obj, "model_dump"):
            return obj.model_dump(by_alias=True, mode="json", exclude_none=True)
        return dict(obj)

    def list(self) -> list:
        import asyncio
        tools = [self._wire(t) for t in asyncio.run(self.server.list_tools())]
        for t in tools:             # the same text on every Python: 3.13 strips a docstring's common indentation,
            if isinstance(t.get("description"), str):           # 3.12 keeps it (phnt, 2026-12-09)
                t["description"] = inspect.cleandoc(t["description"])
        return [t for t in tools if self.names is None or t["name"] in self.names]

    def call(self, name: str, args: dict) -> dict:
        import asyncio
        if self.names is not None and name not in self.names:
            return text(f"no tool {name!r} in a facility session", error=True)
        try:
            r = asyncio.run(self.server.call_tool(name, args))
        except Exception as e:  # noqa: BLE001 - the server's own error, as a sentence
            return text(str(e) or type(e).__name__, error=True)
        if isinstance(r, tuple):                    # 1.x: (content, structured)
            r = r[0]
        if isinstance(r, (list, tuple)):            # 1.x: a list of content blocks
            return {"content": [self._wire(c) for c in r]}
        d = self._wire(r)                           # 2.x: CallToolResult
        return {k: v for k, v in d.items() if k in ("content", "isError", "structuredContent")}


def text(t: str, error: bool = False) -> dict:
    return {"content": [{"type": "text", "text": t}], **({"isError": True} if error else {})}


def _ok(mid, result) -> bytes:
    return json.dumps({"jsonrpc": "2.0", "id": mid, "result": result}, default=str).encode("utf-8")


def _err(mid, code: int, message: str) -> bytes:
    return json.dumps({"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}}).encode("utf-8")


PAIR_TOOL = {"name": "pair", "description": (
    "Pair this chat with the facility session the person started at the instrument: code is the one-time code from "
    "the line the session window shows (8 characters; dashes and case do not matter). The client checks the PC's "
    "certificate against the line's fingerprint before it sends this. Only with the person's own line."),
    "inputSchema": {"type": "object", "properties": {"code": {"type": "string"}}, "required": ["code"],
                    "additionalProperties": False}}


# ---------------------------------------------------------------- the session's file
class Files:
    """Where a session's records are, for a Facility."""

    def __init__(self, fac: Facility):
        self.fac = fac

    def session_path(self):
        return self.fac.live_dir() / "session.json"

    def end_path(self):
        return self.fac.folder() / "session_end.json"

    def panel_codes_path(self):
        """The browser panel's one-time codes, shared by the session's server and any process of the PC that makes
        a link (the MCP server over SSH: phnt 2026-12-09). Only the codes' hashes are kept."""
        return self.fac.live_dir() / PANEL_CODES

    def current(self) -> dict | None:
        """The session running on this PC (session.json, its process alive), or None. One left by a process that
        is gone (a log-off) is cleared, with its usage line."""
        if not self.fac.active():
            return None
        d = store.read_json(self.session_path())
        if not d or d.get("ended"):
            return None
        if procs.record_alive(d):           # the same process (labt 2026.12.10.3: not a reused pid)
            return d
        how, t = "ended without closing (a log-off, or its process was ended)", time.time()
        self.usage(d, how, t)
        store.write_json(self.session_path(), {**d, "ended": how, "ended_at": t, "paired": False, "request": None})
        return None

    def ended_info(self, started_at=None, sid: str | None = None) -> dict | None:
        """How the session (by its id; by its start time for an older record) ended: {how, ended_at}; None while it
        runs; {} when no longer recorded (more than one session since)."""
        d = store.read_json(self.session_path())
        for rec in (d, d.get("previous") or {}):
            same = (bool(sid) and rec.get("id") == sid) if (sid or rec.get("id")) else (
                rec and abs(float(rec.get("started_at") or 0) - float(started_at or 0)) < 1e-3)
            if same:
                if rec.get("ended"):
                    return {"how": rec["ended"], "ended_at": rec.get("ended_at")}
                return None if procs.record_alive(rec) else {"how": "ended without closing"}
        return {}

    def usage(self, d: dict, outcome: str, end_t: float) -> None:
        """The session's usage line; the translator's usage columns summed over its requests."""
        start, end = _iso(d.get("started_at") or end_t), _iso(end_t)
        row = {"type": "session", "user": d.get("user"), "start": start, "end": end,
               "minutes": round((end_t - (d.get("started_at") or end_t)) / 60.0, 2),
               "requests": d.get("requests", 0), "outcome": outcome}
        cols = self.fac.inst.usage_columns
        if cols:
            try:
                rows = [r for r in self.fac.read_usage(start[:10], end[:10], d.get("user"))
                        if r.get("type") == "request" and start <= str(r.get("start") or "") <= end]
            except Exception:  # noqa: BLE001 - a record only
                rows = []
            for c in cols:
                vals = [float(r[c]) for r in rows if isinstance(r.get(c), (int, float))]
                row[c] = round(sum(vals), 1) if vals else None
        self.fac.record_usage(row)

    def request_end(self, by: str, stop_request: bool = False) -> dict:
        """The admin page: end the session running now (an admin writes session_end.json for its pid)."""
        cur = self.current()
        if not cur:
            return {"ok": False, "error": "no session runs"}
        store.write_json(self.end_path(), {"pid": cur.get("pid"), "id": cur.get("id"), "time": time.time(),
                                           "by": by, "stop_request": bool(stop_request)})
        return {"ok": True, "ending": cur.get("user")}


# ---------------------------------------------------------------- the session
REACH_RETRY_S = 10.0                    # the reach check again, while the instrument cannot be reached


class Session:
    def __init__(self, fac: Facility, port: int | None = None, network_host: str | None = None, panel=None,
                 serve: bool = True):
        self.fac, self.inst, self.files = fac, fac.inst, Files(fac)
        t = self.inst.tool
        acc = fac.access()
        if not acc["facility"]:
            raise Refused(f"this PC has no facility folder: an admin makes it with `{t} admin init`")
        self.user, self.mode = acc["user"], acc["mode"]
        try:
            eff = self._admit()
        except Refused as e:                          # tried and refused: the admin page shows it (2026.12.15.4)
            fac.record_seen(self.user, refused=str(e), mode=self.mode)
            raise
        fac.record_seen(self.user, mode=self.mode)     # every account that starts a session, at once
        self._setup(eff, port, network_host, panel, serve)

    def _admit(self) -> dict:
        """Who may start a session now: the policy (the account allowed), and nobody else's session or request."""
        fac, title, t = self.fac, self.inst.title, self.inst.tool
        prof = self.inst.profile()
        pol, why = fac.load_policy(prof)
        if pol is None:
            raise Refused(f"the facility policy: {'; '.join(why)}: {ASK}")
        eff = fac.effective(pol, self.user, prof)
        if self.mode == "user" and not eff.get("allowed"):
            raise Refused(f"the account {self.user} is not allowed to run {title} through {t}: {ASK}")
        cur = self.files.current()
        if cur and norm(cur.get("user") or "") == norm(self.user):
            raise Refused(f"your own session on {title} is still open (since {_hm(cur['started_at'])}, until "
                          f"{cur.get('until')}; process {cur.get('pid')}): use its window, or end it there "
                          f"(End session) or from the admin page, then start this again")
        if cur:
            raise Refused(f"{cur.get('display') or cur.get('user')} has {title} (a session since "
                          f"{_hm(cur['started_at'])}, until {cur.get('until')}"
                          + (f"; contact {cur['contact']}" if cur.get("contact") else "")
                          + f"): ask them, or {ASK.removeprefix('ask ')}")
        h = self.other_holder()
        if h:
            raise Refused(f"{h['user']}'s request is running on {title} (since {h.get('since')}): wait for it to "
                          f"end, or ask them or {ASK.removeprefix('ask ')}")
        return eff

    def _setup(self, eff: dict, port, network_host, panel, serve: bool) -> None:
        fac, t = self.fac, self.inst.tool
        hours = float(eff.get("session_hours_max") or DEFAULT_SESSION_H)
        if self.mode == "admin":
            hours = max(hours, ADMIN_SESSION_H)
        self.hours = hours
        self.unsupervised = self.mode == "admin" or bool(eff.get("unsupervised"))
        self.contact = (eff.get("email") or "") if self.mode == "user" else ""
        self.display = eff.get("name") or self.user
        self.id = secrets.token_hex(8)
        self.started = time.time()
        self.pid_started = procs.started_at()        # tells this process apart from a later one given its pid
        self.expires = self.started + hours * 3600.0
        self.grace_until = None
        self._held = False
        self.requests, self.request = 0, None
        self.token_hash, self.paired_at = None, None
        self.ended, self.ended_at = None, None
        self.lock = threading.Lock()
        self.codes = codes.Codes()
        self._last_write = 0.0
        network_host = network_host or fac.address()      # the admin page's "For users" address, if set
        self.network_host = network_host
        self.port = port or self.inst.port
        old = store.read_json(self.files.session_path())
        self.previous = ({k: old.get(k) for k in ("id", "user", "started_at", "ended", "ended_at", "pid",
                                                    "pid_started")}
                         if old.get("started_at") else None)
        self.server = None
        if serve:
            from . import netpanel
            self.server = netpanel.make_server(t, fac.tls_dir(), fac.live_dir(), self.port, mcp=self, panel=panel,
                                               code_file=self.files.panel_codes_path(), link_host=network_host)
            self.port = self.server.port
            self.fingerprint = self.server.cert["fingerprint"]
        else:
            self.fingerprint = tls.ensure_cert(fac.tls_dir(), t, extra=[network_host] if network_host
                                               else None)["fingerprint"]
        self.reach = None
        self._reach_now = threading.Event()
        self.code = self.codes.new()
        global _ACTIVE
        _ACTIVE = self
        self.write()
        self._reach_thread = threading.Thread(target=self._check_reach, daemon=True)
        self._reach_thread.start()

    def _reach_once(self) -> dict | None:
        try:
            r = self.inst.reach_check()
        except Exception as e:  # noqa: BLE001
            r = {"ok": False, "error": f"{type(e).__name__}: {e}"}
        changed = r != self.reach
        self.reach = r
        if changed and not self.ended:
            self.write()
        return r

    def _check_reach(self):
        """Can this account reach the instrument? (phnt 2026-12-04: the instrument's software open in another
        account would otherwise show only at the first request.) The window shows it; pair tells the chat. Checked
        again every REACH_RETRY_S while it cannot, in this thread (never the window's), until it can or the session
        ends: instront 2026-12-12, a facility window's red "cannot be reached" stayed after the window's own bridge
        had started a moment later, and so would the instrument's software opened after the session."""
        if not self.inst.reach_check:
            return
        while not self.ended:
            r = self._reach_once()
            if r and r.get("ok"):
                return
            self._reach_now.wait(REACH_RETRY_S)
            self._reach_now.clear()

    def recheck_reach(self) -> None:
        """Check again now (the window's own bridge just started): the checking thread wakes, or a new one starts
        (and goes on checking while the instrument cannot be reached)."""
        if not self.inst.reach_check or self.ended:
            return
        if self._reach_thread.is_alive():
            self._reach_now.set()
        else:
            self._reach_thread = threading.Thread(target=self._check_reach, daemon=True)
            self._reach_thread.start()

    # ---- who holds the instrument
    def holder(self) -> dict | None:
        return self.inst.lock_holder() if self.inst.lock_holder else None

    def other_holder(self) -> dict | None:
        h = self.holder()
        return h if h and h.get("user") and norm(h["user"]) != norm(self.user) else None

    def own_running(self) -> dict | None:
        h = self.holder()
        return h if h and norm(h.get("user")) == norm(self.user) else None

    # ---- the line and the code
    def panel_link(self) -> dict:
        """The browser panel's one-time link (as the module's panel_link)."""
        return panel_link(self.fac)

    def new_code(self) -> str:
        with self.lock:
            self.code = self.codes.new()
            return self.code

    def code_state(self) -> dict:
        return self.codes.state()

    def line_host(self) -> str:
        return tls.line_host(None, self.network_host)

    def line(self) -> str:
        host = tls.url_host(self.line_host())
        addr = host if self.port == 443 else f"{host}:{self.port}"
        return f"{addr} {codes.shown(self.code or '--------')} {tls.short_fingerprint(self.fingerprint)}"

    def until_text(self) -> str:
        if self.grace_until:
            return f"{_hm(self.grace_until)} (your request ended; time to fetch its results)"
        return _hm(self.expires)

    # ---- pairing and the token
    def pair(self, code) -> dict:
        tok = None
        with self.lock:
            if self.ended:
                raise Refused(f"the session has ended ({self.ended})")
            ok, why = self.codes.redeem(code)
            if ok:
                tok = secrets.token_urlsafe(32)
                self.token_hash = hashlib.sha256(tok.encode()).hexdigest()     # only its hash is kept
                self.paired_at = time.time()
        if not ok:
            time.sleep(0.5 + secrets.randbelow(500) / 1000.0)    # slows guessing; outside the lock
            left = codes.MAX_WRONG - int(self.codes._read().get("wrong") or 0)
            msg = codes.REASONS.get(why, why)
            if why == "wrong" and left > 0:
                msg += f" ({left} tries left for it): give the line exactly as the session window shows it"
            raise Refused(msg)
        self.write()
        name = self.inst.instrument_name() if self.inst.instrument_name else self.inst.title
        out = {"ok": True, "token": tok, "protocol": PROTOCOL, "tool": self.inst.tool, "instrument_name": name,
               "user": self.user, "mode": self.mode, "until": _hm(self.expires), "unsupervised": self.unsupervised,
               "next": "call study_format (the kinds and limits for this account), then work as usual"}
        if self.reach and not self.reach.get("ok"):
            out["instrument"] = f"{self.reach.get('note') or 'the instrument cannot be reached'} ({self.reach.get('error')})"
            out["next"] = "tell the person this first: " + out["next"]
        if self.inst.interrupted:
            try:
                cut = self.inst.interrupted() or []
            except Exception:  # noqa: BLE001
                cut = []
            if cut:
                out["interrupted"] = cut
                out["next"] += ("; tell the person that these requests were cut short (study_status shows which "
                                "studies are done)")
        return out

    def token_ok(self, tok: str | None) -> bool:
        if not tok or not self.token_hash or self.ended:
            return False
        return hmac.compare_digest(hashlib.sha256(tok.encode()).hexdigest(), self.token_hash)

    # ---- the record
    def to_dict(self) -> dict:
        return {"id": self.id, "tool": self.inst.tool, "user": self.user, "display": self.display, "mode": self.mode,
                "pid": os.getpid(), "pid_started": self.pid_started, "host": socket.gethostname(),
                "started": _iso(self.started),
                "started_at": self.started, "expires": _iso(self.expires), "expires_at": self.expires,
                "until": self.until_text(), "paired": bool(self.token_hash),
                "paired_at": _iso(self.paired_at) if self.paired_at else None, "request": self.request,
                "requests": self.requests, "unsupervised": self.unsupervised, "contact": self.contact,
                "port": self.port, "line_host": self.line_host(), "fingerprint": self.fingerprint,
                "labt": __version__, "instrument_reached": self.reach, "ended": self.ended,
                "ended_at": self.ended_at, "previous": self.previous}

    def write(self):
        self._last_write = time.time()
        store.write_json(self.files.session_path(), self.to_dict())

    def note_request(self, request: str):
        """The translator started a request in this session."""
        self.requests += 1
        self.request = request
        self.write()

    def check_request(self, estimate_min: float) -> str | None:
        """Without unsupervised runs a request must end within the session: the reason it cannot, or None."""
        if self.unsupervised:
            return None
        left = (self.expires - time.time()) / 60.0
        if estimate_min > left:
            return (f"the request takes about {estimate_min:g} min and the session ends in {max(left, 0):.0f} min "
                    f"({_hm(self.expires)}); {self.user} is not allowed unsupervised runs: shorten it, or {ASK}")
        return None

    def tick(self, now: float | None = None) -> str | None:
        """Once a second: the admin's end, the longest session (held by a running request, then a grace), the
        record kept fresh. Returns the reason when it ends."""
        if self.ended:
            return self.ended
        e = store.read_json(self.files.end_path())
        if e and int(e.get("pid") or 0) == os.getpid() and float(e.get("time") or 0) >= self.started - 1 and \
                (not e.get("id") or e.get("id") == self.id):
            return self.end(f"ended by the admin {e.get('by')}", stop_request=bool(e.get("stop_request")),
                            by=f"the admin {e.get('by')}")
        now = time.time() if now is None else now
        if now >= self.expires:
            if self.own_running():
                self._held, self.grace_until = True, None           # held open by the running request
            else:
                if self.grace_until is None:                        # its request ended: 30 min to fetch the results
                    self.grace_until = (now + GRACE_S) if self._held else now
                    self._held = False
                    self.write()
                if now >= self.grace_until:
                    return self.end("the longest session for this account ended")
        if now - self._last_write >= WRITE_EVERY_S:
            self.write()
        return None

    def end(self, reason: str, stop_request: bool = False, by: str = "the session") -> str:
        """Revoke the token and the code, write the usage line, and leave session.json to the next session. A running
        request runs on (unless stop_request: the admin page's box)."""
        with self.lock:
            if self.ended:
                return self.ended
            self.ended, self.ended_at = reason, time.time()
            self._reach_now.set()                   # the reach check, if it waits, ends now
            self.token_hash, self.code = None, None
            self.codes.clear()
        if stop_request and self.inst.cancel:
            h = self.own_running()
            if h:
                try:
                    self.inst.cancel(h.get("request"), f"{by} (the session ended)")
                except Exception:  # noqa: BLE001
                    pass
        d = self.to_dict()
        self.files.usage(d, reason, self.ended_at)
        if store.read_json(self.files.session_path()).get("pid") in (os.getpid(), None):
            store.write_json(self.files.session_path(), {**d, "paired": False})     # kept, saying how it ended
        global _ACTIVE
        if _ACTIVE is self:
            _ACTIVE = None
        return reason

    def close(self, wait: bool = True):
        """After the end: keep answering with the reason for END_ANSWER_S, then close the port."""
        if not self.ended:
            self.end(f"ended at {self.inst.title}")
        if self.server:
            if wait:
                time.sleep(END_ANSWER_S)
            from . import netpanel
            self.server.shutdown()
            self.server.server_close()
            netpanel.clear_status(self.fac.live_dir())

    def serve_in_background(self) -> threading.Thread:
        th = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.5}, daemon=True)
        th.start()
        return th

    # ---- /mcp
    def handle_mcp(self, headers, raw: bytes) -> tuple:
        """(status, extra headers, body) for one POST /mcp (the server checked the Host)."""
        origin, host = headers.get("Origin"), (headers.get("Host") or "").strip()
        if origin and origin.rstrip("/").lower() != f"https://{host}".lower():
            return 403, {}, b"another site's Origin"
        if not (headers.get("Content-Type") or "").lower().startswith("application/json"):
            return 415, {}, b"Content-Type: application/json"
        try:
            msg = json.loads(raw or b"")
        except ValueError:
            return 400, {}, b"not JSON"
        if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
            return 400, {}, b"one JSON-RPC 2.0 request"
        if "id" not in msg:
            return 202, {}, b""                                     # a notification
        mid = msg["id"]
        auth = headers.get("Authorization") or ""
        tok = auth[7:].strip() if auth.lower().startswith("bearer ") else None
        if tok is not None and not self.token_ok(tok):
            why = self.ended or ("another chat paired with this session since" if self.token_hash else
                                 "this session has no chat paired")
            return 401, {"WWW-Authenticate": f'Bearer realm="{self.inst.tool}"'}, _err(
                mid, -32001, f"this session token is not valid any more ({why}): pair again with a new line from "
                             "the session window")
        params = msg.get("params") if msg.get("params") is not None else {}
        if not isinstance(params, dict):
            return 200, {}, _err(mid, -32602, "params: an object")
        m = msg["method"]
        if m == "initialize":
            pv = params.get("protocolVersion")
            name = self.inst.instrument_name() if self.inst.instrument_name else self.inst.title
            res = {"protocolVersion": pv if pv in PROTOCOLS else "2025-06-18",
                   "capabilities": {"tools": {"listChanged": False}},
                   "serverInfo": {"name": f"{self.inst.tool}-session", "title": f"{self.inst.tool}: {name}",
                                  "version": __version__, "labtProtocol": PROTOCOL},
                   "instructions": self.inst.instructions}
            return 200, {"Mcp-Session-Id": secrets.token_hex(8)}, _ok(mid, res)
        if m == "ping":
            return 200, {}, _ok(mid, {})
        if m == "tools/list":
            return 200, {}, _ok(mid, {"tools": self.tool_list()})
        if m == "tools/call":
            name, args = params.get("name"), params.get("arguments")
            args = {} if args is None else args
            if not isinstance(args, dict):
                return 200, {}, _err(mid, -32602, "arguments: an object")
            if self.ended:
                return 200, {}, _ok(mid, text(f"the session has ended ({self.ended}): start a new session at "
                                              f"{self.inst.title} and pair again", error=True))
            if name not in OPEN and not self.token_ok(tok):
                return 200, {}, _ok(mid, text(
                    f"pair first: start '{self.inst.tool} session' on the instrument's PC (Start > {self.inst.tool} > "
                    f"{self.inst.tool} session) and give me the line it shows (address, code, fingerprint)",
                    error=True))
            return 200, {}, _ok(mid, self.call(name, args))
        return 200, {}, _err(mid, -32601, f"no method {m!r}")

    def tool_list(self) -> list:
        tools = [PAIR_TOOL]
        if self.inst.tools is not None:
            tools += [t for t in self.inst.tools.list() if t.get("name") != "pair"]
        return tools

    def call(self, name, args: dict) -> dict:
        if name == "pair":
            unknown = [k for k in args if k != "code"]
            if unknown or "code" not in args:
                return text("pair: one argument, code", error=True)
            try:
                return text(json.dumps(self.pair(args["code"])))
            except Refused as e:
                return text(str(e), error=True)
        if self.inst.tools is None:
            return text(f"no tool {name!r}", error=True)
        return self.inst.tools.call(name, args)


def panel_link(fac: Facility) -> dict:
    """The browser panel's one-time link for the session running on this PC, from any of its processes (the session
    itself, or the translator's MCP server over SSH): {ok, link, url, link_valid_s, fingerprint, note}, or why not."""
    from . import netpanel
    if not fac.active():            # phnt (2026-12-09): a PC without a facility folder raised a TypeError
        return {"ok": False, "error": f"no {fac.inst.tool} session can run on this PC: it has no facility folder "
                                      f"(an admin makes it with `{fac.inst.tool} admin init`)"}
    return netpanel.access(fac.live_dir(), Files(fac).panel_codes_path())


def run_console(fac: Facility, port: int | None = None, network_host: str | None = None, panel=None) -> int:
    """`<tool> session --no-window`: the line printed, ticking until Ctrl+C or stdin closes (Enter: a new code)."""
    try:
        s = Session(fac, port, network_host, panel=panel)
    except (Refused, RuntimeError) as e:
        print(f"no session: {e}", flush=True)
        return 2
    s.serve_in_background()
    print(f"{fac.inst.tool} session for {s.display} until {s.until_text()}\nType this line in the chat:\n\n"
          f"  {s.line()}\n\n(Enter: a new code; Ctrl+C or closing this window ends the session; a running request "
          "goes on)", flush=True)
    stop = threading.Event()

    def keys():
        import sys
        for _ in sys.stdin:
            s.new_code()
            print(f"  {s.line()}", flush=True)
        stop.set()
    threading.Thread(target=keys, daemon=True).start()
    try:
        while not stop.is_set():
            if s.tick():
                break
            stop.wait(1.0)
    except KeyboardInterrupt:
        pass
    reason = s.ended or s.end(f"ended at {fac.inst.title}")
    print(f"session ended: {reason}", flush=True)
    s.close()
    return 0
