"""client.py: labt-client, a facility user's chat app on their own computer to a session at an instrument's PC: one
client for every instrument (ls6t's Raman, phnt's Phenom, dsxt's DSX). The merge of ls6t's and phnt's clients,
phnt's being the later with both's field fixes. Standard library only (Python 3.8+), one file: it also runs copied
alone (`python labt_client.py`). The same client in Node is client_kit/index.js (the Claude desktop extension and the
single program); change both together (tests run both through the same cases).

  * A stdio MCP server for the chat app on one side; the session's /mcp over HTTPS on the instrument PC on the other.
  * One entry per instrument in the chat app (`--name dsxt`, `--name phnt`...): its own folder, its own pins and
    token, the tools of that instrument; two instruments' tools never mix. Without --name: one entry for any.
  * pair(address, code, fingerprint): the line the person types from the session window ("dsx-pc.example.edu:8873
    K7QM-3XRA 9591-194B-40A5-66F9"). It connects, checks the PC's certificate against the fingerprint digits BEFORE
    anything is sent (the code goes to the PC on the screen, not to whoever answers), then sends the code and keeps
    the token. check_connection(address): the same check without a code.
  * The PC's tools are listed before pairing too (the last list seen, merged with the list shipped for that
    instrument, client_tools/<name>.json: the Claude app does not always refresh a server's tools when told the list
    changed); they answer "pair first" until then. After pairing they are forwarded (a new tool needs no new client).
  * In ~/.labt-client/<name> (LABT_CLIENT_DIR; 0700, files 0600): the token while the session lasts (an app restart
    keeps it; dropped on any 401) and each PC's certificate fingerprint, keyed host:port (a later change is refused,
    clearly). A computer that paired with ls6t's or phnt's own client keeps its pins (read once from ~/.ls6t-client,
    ~/.phnt-client).
  * Plain messages, never a stack trace: an address that is not one, this computer instead of the PC, the name not
    found (DNS), a silent PC once paired (the session has probably ended), the network panel answering instead of a
    session, the PC's own reason for a refusal, a session of a newer labt.
  * `labt-client check ADDRESS`: the certificate check from a terminal.
"""
from __future__ import annotations

import hashlib
import http.client
import json
import os
import re
import shutil
import socket
import ssl
import sys
import threading
from pathlib import Path

try:
    from . import PROTOCOL as LABT_PROTOCOL
    from . import __version__
except ImportError:                                  # copied alone
    __version__, LABT_PROTOCOL = "standalone", 1

REPO = "https://github.com/feranick/lab_translator"
RELEASE = f"{REPO}/releases/latest"
MCP_PROTOCOL = "2025-06-18"
TIMEOUT_S = 70.0            # a call, once connected (the PC's tools answer within sessions.TOOL_WAIT_S, 40 s)
CONNECT_S = 10.0            # the connection itself (an ended session's port is silent: the firewall drops it)
NAME_OK = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$")
OLD_CLIENTS = ("ls6t", "phnt")                       # their own clients' folders: ~/.ls6t-client, ~/.phnt-client
NAME = None                                          # --name: one entry per instrument

INSTRUCTIONS = """labt-client: the chat's link to an instrument at a shared facility (a Raman, an SEM, a digital
microscope...), through a session the person starts at the instrument's PC with their own account. Its window shows a
line: the PC's address, a one-time code and fingerprint digits. Call pair with those three exactly as the person
typed them; never guess, reuse or invent a code. If pairing fails, check_connection (the address only) says whether
the PC answers and shows its fingerprint. The PC's tools are listed before pairing too: they answer "pair first" until
then; after pairing, study_format first. A question waiting (study_status awaiting_confirmation): show it word for
word; confirm only with the person's own answer. A refusal that ends "ask the instrument's admin": tell the person so,
never try to get round it.
This entry keeps a pairing with each instrument paired (pair adds one; pairing again with an instrument replaces only
its own), so one chat can use several. A tool given a request (study_status, confirm, cancel, get_image...) goes to the
instrument that started that request, or to its optional instrument; with several paired, a request this client did
not start is refused until its instrument is given. Other tools listed under their own names go to
the instrument whose tools this chat app listed when it started. For another paired instrument, or when an instrument's tools are not listed by name, use
instrument_tools (instrument: which one) to see its tools and call (tool, arguments, instrument) to run them: no
restart and no new pairing is needed. Say which instrument each request is for; with several paired, always give
call's instrument."""


def instructions() -> str:
    if not NAME:
        return INSTRUCTIONS
    return (INSTRUCTIONS + f"\nThis entry ({NAME}) is for one instrument: pair it only with that instrument's PC; pair "
            "says which instrument it reached (instrument_name). With several entries, say which instrument each "
            "request is for.")


PAIR_TOOL = {"name": "pair", "description": (
    "Connects this chat to a session the person started at the instrument's PC ('<tool> session'). Give the three "
    "parts of the line the session window shows, as the person typed them: address (e.g. dsx-pc.example.edu:8873), "
    "code (e.g. K7QM-3XRA) and fingerprint (e.g. 9591-194B-40A5-66F9). The certificate is checked against the "
    "fingerprint before the code is sent. Only with the person's own line; never guess a code."),
    "inputSchema": {"type": "object", "properties": {"address": {"type": "string"}, "code": {"type": "string"},
                                                     "fingerprint": {"type": "string"}},
                    "required": ["address", "code", "fingerprint"]}}
CHECK_TOOL = {"name": "check_connection", "description": (
    "Checks the connection to the instrument's PC without pairing and without a code: reads the PC's certificate "
    "fingerprint (the person compares it with the third part of the session window's line) and shows that a wrong "
    "fingerprint is refused before anything is sent. address: the first part of the line. Use it when pairing "
    "fails, or when the person asks to check the connection."),
    "inputSchema": {"type": "object", "properties": {"address": {"type": "string"}}, "required": ["address"]}}
INSTRUMENT_TOOLS_TOOL = {"name": "instrument_tools", "description": (
    "A paired instrument's own tools, as its session serves them now (name, description, inputSchema), and every "
    "instrument paired. instrument: which one (its tool name, e.g. dsxt, phnt, ls6t; default the one paired last). "
    "Use it for an instrument whose tools are not listed under their own names (this chat app read its tools when "
    "it started). name: one tool only. Then run them with call."),
    "inputSchema": {"type": "object", "properties": {"name": {"type": "string"}, "instrument": {"type": "string"}}}}
CALL_TOOL = {"name": "call", "description": (
    "Runs one of a paired instrument's tools (instrument_tools lists them): tool, its name (e.g. study_format, "
    "run_studies); arguments, an object as that tool's inputSchema says; instrument, which paired instrument (e.g. "
    "dsxt, phnt, ls6t; default the one paired last: give it whenever several are paired). The same as calling the "
    "tool by its name, with the same checks and limits on that instrument's PC."),
    "inputSchema": {"type": "object", "properties": {"tool": {"type": "string"},
                                                     "arguments": {"type": "object", "additionalProperties": True},
                                                     "instrument": {"type": "string"}},
                    "required": ["tool"]}}
LOCAL_TOOLS = (PAIR_TOOL, CHECK_TOOL)
# 2026-12-10: the PC's tools reached without a restart (instrument_tools, call), when the app listed another's
PROXY_TOOLS = (INSTRUMENT_TOOLS_TOOL, CALL_TOOL)
LOCAL_NAMES = (None, "", "pair", "check_connection", "instrument_tools", "call")


# ---------------------------------------------------------------- this computer's files
def data_dir() -> Path:
    base = os.environ.get("LABT_CLIENT_DIR")
    d = Path(base) if base else Path.home() / ".labt-client" / (NAME or "default")
    new = not d.exists()
    d.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(d, 0o700)
    except OSError:
        pass
    if new and not base:
        _adopt_old_pins(d)
    return d


def _adopt_old_pins(d: Path) -> None:
    """The pins of ls6t's or phnt's own client (the certificates this computer checked): kept, so a person who paired
    before labt is not asked to check them again. Tokens are not carried (a new session needs a new pairing)."""
    olds = [NAME] if NAME in OLD_CLIENTS else []
    if NAME:
        olds += [f"{t}/{NAME}" for t in OLD_CLIENTS]          # phnt-client --instance NAME
    for o in olds:
        tool, _, inst = o.partition("/")
        src = Path.home() / f".{tool}-client" / inst / "pins.json"
        if src.exists():
            try:
                shutil.copyfile(src, d / "pins.json")
                os.chmod(d / "pins.json", 0o600)
            except OSError:
                pass
            return


def _load(name: str) -> dict:
    try:
        return json.loads((data_dir() / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


_SAVE_LK = threading.Lock()


def _save(name: str, data) -> None:
    """Atomic, one writer at a time (each request is answered in a thread of its own)."""
    p = data_dir() / name
    tmp = p.with_name(f"{p.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    with _SAVE_LK:
        fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=1)
        os.replace(tmp, p)


SHIPPED = Path(__file__).with_name("client_tools")


def _read_book() -> dict:
    """The pairings (2026-12-10): {sessions: {tool: {address, token, user, tool, instrument_name}}, current: the one
    paired last, listed: the one whose tools the chat app listed (its tools by name go there)}. The entry for any
    instrument keeps one per instrument, so one chat uses several; an instrument's own entry keeps one. Before: one
    {address, token, ...}, read as it is."""
    raw = _load("session.json")
    owners = raw.get("requests") if isinstance(raw.get("requests"), dict) else {}
    if isinstance(raw.get("sessions"), dict):
        return {"sessions": raw["sessions"], "current": raw.get("current"), "listed": raw.get("listed"),
                "requests": owners}
    k = str(raw["tool"]).lower() if raw.get("tool") else None
    return {"sessions": {k: raw} if k and (raw.get("address") or raw.get("tool")) else {}, "current": k, "listed": k,
            "requests": {}}


# 2026-12-10, at the DSX: the chat's "yes" to the DSX's go-ahead went to the Phenom (confirm by name: the instrument whose
# tools the app listed). A request's tools follow the instrument that started it: labt-client learns each request's
# owner (from the instrument's answers and the calls that named it) and keeps it in session.json beside the pairings.
REQUESTS_KEPT = 200
INSTRUMENT_ARG = {"type": "string", "description": (
    "Optional: the paired instrument this request belongs to (its tool name, e.g. dsxt). Leave it out: labt-client "
    "sends the call to the instrument that started the request.")}


def _answer_of(result) -> dict | None:
    """A tools/call result's JSON text, if it is an answer and not a refusal (an error, or ok: false: a request
    another instrument does not know is answered so, and must not make it that request's owner)."""
    if not isinstance(result, dict) or result.get("isError"):
        return None
    try:
        obj = json.loads(result["content"][0]["text"])
    except (KeyError, IndexError, TypeError, ValueError):
        return None
    return obj if isinstance(obj, dict) and obj.get("ok") is not False else None


def _with_instrument_arg(tools: list) -> list:
    """The tools that take a request also take `instrument` (labt-client's routing; never sent to the PC)."""
    out = []
    for t in tools:
        props = (t.get("inputSchema") or {}).get("properties") or {}
        if "request" in props and "instrument" not in props:
            t = {**t, "inputSchema": {**t["inputSchema"], "properties": {**props, "instrument": INSTRUMENT_ARG}}}
        out.append(t)
    return out


def _book_tool(b: dict):
    return b.get("listed") or b.get("current")


def known_tools() -> list:
    """The PC's tools as last listed (kept after each pairing), with the ones shipped for this instrument that the
    last list did not have (ls6t T9.55: an older cached list hid a new tool until the next pairing)."""
    out: list = []
    sources = [data_dir() / "tools.json"]
    tool = _book_tool(_read_book()) or NAME
    if tool:
        sources.append(SHIPPED / f"{str(tool).split('-')[0]}.json")
    for p in sources:
        try:
            t = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(t, list):
            have = {x.get("name") for x in out}
            out += [x for x in t if isinstance(x, dict) and x.get("name") not in LOCAL_NAMES
                    and x.get("name") not in have]
    return out


# ---------------------------------------------------------------- addresses and messages
def _same_instrument(entry: str, tool: str) -> bool:
    """An entry --name phnt (or phnt-pure: a second entry for the same kind of instrument) and a session's tool."""
    entry, tool = str(entry).lower(), str(tool).lower()
    return entry == tool or entry.startswith(tool + "-")


def wrong_instrument(entry: str, inst: dict) -> str:
    t = inst.get("tool")
    return (f"this is labt-client's {entry} entry, and the line is for {inst.get('title') or t} ({t}): the code was "
            f"NOT sent. Use {t}'s own entry (labt-client-{t}.mcpb in Claude desktop, from {t}'s releases; elsewhere "
            f"its setup or one-line installer), or labt's entry for any instrument (labt-client.mcpb, from {RELEASE})")


def restart_note(before, now, name=None, others=()) -> str | None:
    """The entry for any instrument (no --name) paired with another instrument than the one whose tools the app
    listed: chat apps read a server's tools when they start (Claude desktop ignores list_changed): its tools through
    instrument_tools and call, no restart (2026-12-10); the other instruments stay paired."""
    if NAME or not now or (before and str(before).lower() == str(now).lower()):
        return None
    return (f"Paired with {name or now} ({now}). This chat app may still show "
            + (f"the tools of another instrument ({before}): those names go to {before}" if before
               else "only pair and check_connection")
            + f": use instrument_tools to see {now}'s tools and call to run them (call with tool, arguments and "
            f'instrument "{now}"); no restart is needed.'
            + (f" Still paired: {', '.join(others)}: give call's instrument for each request." if others else "")
            + " The tools appear under their own names after the chat app's next restart.")


class Unreachable(Exception):
    pass


class Mismatch(Exception):
    """The PC's certificate is not the one the line (or an earlier pairing) names."""


def _hex(s) -> str:
    return "".join(ch for ch in str(s or "").upper() if ch in "0123456789ABCDEF")


def _fmt_fp(fp: str) -> str:
    h = _hex(fp)[:16]
    return "-".join(h[i:i + 4] for i in range(0, len(h), 4))


def _split(address: str):
    """(host, port) of an address as typed (a scheme or a path are dropped); not an address: Unreachable."""
    a = str(address or "").strip()
    for pre in ("https://", "http://"):
        if a.lower().startswith(pre):
            a = a[len(pre):]
    a = a.split("/", 1)[0]
    h, port = a, "443"
    if a.startswith("["):
        h, _, rest = a[1:].partition("]")
        port = rest[1:] if rest.startswith(":") else "443"
    elif a.count(":") == 1:
        h, port = a.split(":")
    if not h or not port.isdigit() or not 0 < int(port) < 65536:
        raise Unreachable(f"{address}: not an address; give the first part of the line, e.g. dsx-pc.example.edu:8873")
    return h, int(port)


def _is_loopback(host: str) -> bool:
    h = str(host or "").lower()
    return h in ("localhost", "::1") or h.startswith("127.")


def _unreachable(address: str, host: str, exc) -> str:
    if _is_loopback(host):
        return (f"nothing answers at {address}, which is this computer, not the instrument's PC: give the first part "
                f"of the line in the session window ({exc})")
    return f"cannot reach the instrument's PC at {address}: on campus or VPN? Is its session running? ({exc})"


def _pin_key(address: str) -> str:
    """The pins' key: host:port, lower case, whatever scheme or path was typed."""
    try:
        h, p = _split(address)
    except Unreachable:
        return str(address or "").strip().lower()
    return f"{h.lower()}:{p}"


def _err_text(body) -> str:
    if not isinstance(body, dict):
        return ""
    e = body.get("error")
    return str(e.get("message") or "") if isinstance(e, dict) else str(e or "")


def _refusal(address: str, status: int, body) -> str:
    why = _err_text(body)
    if re.match(r"no \w+ session runs", why):         # the network panel alone on the port
        return f"{address}: {why}"
    if status == 401 and why.startswith("no session"):
        return (f"{address} answered, but no session runs there (its network panel answered): start the session at "
                "the instrument (close the network panel first: they share the port)")
    return f"{address} refused (HTTP {status}): {why}" if why else f"unexpected answer from {address} (HTTP {status})"


def _text(obj, is_error: bool) -> dict:
    return {"content": [{"type": "text", "text": json.dumps(obj, default=str)}], "isError": bool(is_error)}


# ---------------------------------------------------------------- the client
class Client:
    def __init__(self):
        self.book = _read_book()                    # the pairings: one per instrument (_read_book)
        self.pins = _load("pins.json")              # {host:port: fingerprint (64 hex)}
        self._mid = 0
        self._lk = threading.Lock()

    _SSL_CTX: ssl.SSLContext | None = None

    @classmethod
    def _ssl_context(cls) -> ssl.SSLContext:
        if cls._SSL_CTX is None:
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE             # self-signed: the fingerprint is the check (pinned below)
            cls._SSL_CTX = ctx
        return cls._SSL_CTX

    @classmethod
    def _connect(cls, address: str, timeout: float = TIMEOUT_S):
        """(connection, the certificate's SHA-256 in hex): TLS only, nothing sent yet."""
        host, port = _split(address)
        ctx = cls._ssl_context()
        try:
            c = http.client.HTTPSConnection(host, port, context=ctx, timeout=min(CONNECT_S, timeout))
            c.connect()
            c.sock.settimeout(timeout)
        except (OSError, ssl.SSLError) as exc:
            raise Unreachable(_unreachable(address, host, exc)) from exc
        return c, hashlib.sha256(c.sock.getpeercert(binary_form=True)).hexdigest().upper()

    def check(self, address: str) -> dict:
        """The certificate check without a code: the PC's fingerprint, then the same connection with a wrong one,
        which must be refused before anything is sent."""
        try:
            c, fp = self._connect(address, timeout=15)
            c.close()
        except Unreachable as exc:
            return {"ok": False, "error": str(exc)}
        wrong = ("0" if fp[0] != "0" else "1") + fp[1:16]
        sent = True
        try:
            self._post(address, {"jsonrpc": "2.0", "id": 0, "method": "ping"}, None, expect_fp=wrong)
        except Mismatch:
            sent = False
        except Unreachable as exc:
            return {"ok": False, "error": str(exc)}
        pinned = self.pins.get(_pin_key(address))
        return {"ok": not sent, "address": address, "fingerprint": _fmt_fp(fp),
                "compare": "the same 16 digits as the third part of the line in the session window",
                "wrong_fingerprint_tried": _fmt_fp(wrong), "wrong_fingerprint_refused": not sent,
                "sent_with_the_wrong_fingerprint": "something (a fault: report it)" if sent else "nothing",
                "pinned_here": None if not pinned else (pinned == fp)}

    def _post(self, address: str, msg: dict, token, expect_fp=None):
        c, fp = self._connect(address)
        host, port = _split(address)
        try:
            pinned = self.pins.get(_pin_key(address))
            if expect_fp is not None:
                if len(_hex(expect_fp)) < 16 or not fp.startswith(_hex(expect_fp)):
                    raise Mismatch(f"the certificate of {address} does not match the fingerprint digits {expect_fp}: "
                                   "the code was NOT sent. Check the address and the line in the session window")
            elif pinned and pinned != fp:
                raise Mismatch(f"the certificate of {address} changed since this computer last paired with it: "
                               "refused. If the PC's certificate was renewed, pair again with the line from the "
                               "session window")
            h = {"Host": f"{host}:{port}" if port != 443 else host, "Content-Type": "application/json",
                 "Accept": "application/json, text/event-stream"}
            if token:
                h["Authorization"] = f"Bearer {token}"
            c.request("POST", "/mcp", body=json.dumps(msg).encode("utf-8"), headers=h)
            r = c.getresponse()
            raw = r.read()
            try:
                body = json.loads(raw) if raw else {}
            except ValueError:
                body = {"error": {"message": raw[:300].decode("utf-8", "replace")}}
            if expect_fp is not None and r.status == 200:
                with self._lk:
                    self.pins[_pin_key(address)] = fp
                    _save("pins.json", dict(self.pins))
            return r.status, body
        except (OSError, http.client.HTTPException) as exc:
            raise Unreachable(f"cannot reach the instrument's PC at {address}: on campus or VPN? ({exc})") from exc
        finally:
            c.close()

    def _rpc(self, address, method, params, token, expect_fp=None):
        with self._lk:
            self._mid += 1
            mid = self._mid
        return self._post(address, {"jsonrpc": "2.0", "id": mid, "method": method, "params": params}, token,
                          expect_fp)

    # ---- what the chat app sees
    def sess(self, key) -> dict:
        return self.book["sessions"].get(key) or {}

    def paired(self, key=...) -> bool:
        if key is ...:
            return any(self.paired(k) for k in list(self.book["sessions"]))
        x = self.sess(key)
        return bool(x.get("address") and x.get("token"))

    @property
    def state(self) -> dict:
        """The instrument paired last."""
        return self.sess(self.book.get("current"))

    def _save_book(self):
        _save("session.json", self.book)

    def paired_list(self) -> list:
        return [{"instrument": k, "name": self.sess(k).get("instrument_name"), "address": self.sess(k).get("address")}
                for k in list(self.book["sessions"]) if self.paired(k)]

    def resolve(self, which):
        """(key, error): which pairing, by the instrument's tool name, its name or its PC's address; none: the one
        paired last."""
        if which in (None, ""):
            return self.book.get("current"), None
        w = str(which).lower()
        for k in list(self.book["sessions"]):
            x = self.sess(k)
            if k == w or str(x.get("instrument_name") or "").lower() == w or str(x.get("address") or "") == w:
                return k, None
        have = [x["instrument"] for x in self.paired_list()]
        return None, f"instrument {which}: not paired" + (f" (paired: {', '.join(have)})" if have else "")

    def tools(self) -> list:
        """pair, check_connection, instrument_tools, call and the tools of the instrument paired last (the app lists
        them: its tools by name go there); unpaired or unreachable: the tools last seen ("pair first")."""
        key = self.book.get("current")
        if self.book.get("listed") != key:
            with self._lk:
                self.book["listed"] = key
                self._save_book()
        local = list(LOCAL_TOOLS + PROXY_TOOLS)
        if not self.paired(key):
            return local + _with_instrument_arg(known_tools())
        x = self.sess(key)
        try:
            st, body = self._rpc(x["address"], "tools/list", {}, x["token"])
        except (Unreachable, Mismatch):
            return local + _with_instrument_arg(known_tools())
        if st == 401:
            self._drop(key)
            return local + _with_instrument_arg(known_tools())
        remote = [t for t in (body.get("result") or {}).get("tools", []) if t.get("name") not in LOCAL_NAMES]
        if remote:
            try:
                _save("tools.json", remote)
            except OSError:
                pass
        return local + _with_instrument_arg(remote or known_tools())

    def instrument_tools(self, name=None, which=None) -> dict:
        """A paired instrument's tools now, for call (2026-12-10)."""
        key, err = self.resolve(which)
        if err:
            return _text({"ok": False, "error": err}, True)
        if not self.paired(key):
            return _text({"ok": False, "error": f"{key or 'no instrument'}: not paired: pair first"}, True)
        x = self.sess(key)
        try:
            st, body = self._rpc(x["address"], "tools/list", {}, x["token"])
        except (Unreachable, Mismatch) as exc:
            return _text({"ok": False, "error": f"the instrument's PC does not answer ({exc}): pair again with the "
                                                "line from a new session"}, True)
        if st == 401:
            self._drop(key)
            return _text({"ok": False, "error": f"the session with {key} ended: pair again"}, True)
        tools = [t for t in (body.get("result") or {}).get("tools", []) if t.get("name") not in LOCAL_NAMES]
        if name:
            tools = [t for t in tools if t.get("name") == name]
            if not tools:
                return _text({"ok": False, "error": f"{name}: not one of {key}'s tools"}, True)
        return _text({"ok": True, "instrument": key, "instrument_name": x.get("instrument_name"), "tools": tools,
                      "paired": self.paired_list(), "run_with": f'call {{tool, arguments, instrument: "{key}"}}'},
                     False)

    def _drop(self, key):
        with self._lk:
            x = self.sess(key)                       # the instrument stays known: its shipped tools are listed
            if key:
                self.book["sessions"][key] = {k: x.get(k) for k in ("tool", "instrument_name") if x.get(k)}
            self._save_book()

    def which_instrument(self, address: str, fingerprint: str) -> dict:
        """The session's instrument ({tool, title}), asked before any code is sent (initialize needs none); {} when
        it does not say (a session older than labt)."""
        st, body = self._rpc(address, "initialize", {"protocolVersion": "2025-06-18"}, None, expect_fp=fingerprint)
        info = ((body or {}).get("result") or {}).get("serverInfo") or {}
        name = str(info.get("name") or "")
        return {"tool": name[:-len("-session")], "title": info.get("title")} if name.endswith("-session") else {}

    def pair(self, address: str, code: str, fingerprint: str) -> dict:
        if len(_hex(fingerprint)) < 16:
            return {"ok": False, "error": "the fingerprint is the third part of the line: 16 hex digits"}
        if NAME:                    # an instrument's entry pairs only with that instrument (2026-12-09: a Phenom
            try:                    # entry paired with the DSX and showed the Phenom's tools)
                inst = self.which_instrument(address, fingerprint)
            except (Unreachable, Mismatch) as exc:
                return {"ok": False, "error": str(exc)}
            if inst and not _same_instrument(NAME, inst["tool"]):
                return {"ok": False, "error": wrong_instrument(NAME, inst)}
        try:
            st, body = self._rpc(address, "tools/call", {"name": "pair", "arguments": {"code": code}}, None,
                                 expect_fp=fingerprint)
        except (Unreachable, Mismatch) as exc:
            return {"ok": False, "error": str(exc)}
        try:
            txt = body["result"]["content"][0]["text"]
        except (KeyError, IndexError, TypeError):
            return {"ok": False, "error": _refusal(address, st, body)}
        try:
            out = json.loads(txt)
        except ValueError:
            out = {"ok": False, "error": txt}               # the PC's sentence (a wrong or used code, an ended session)
        if not isinstance(out, dict):
            out = {"ok": False, "error": str(out)}
        proto = out.get("protocol")
        if out.get("ok") and isinstance(proto, int) and proto > LABT_PROTOCOL:
            return {"ok": False, "error": f"the instrument's session speaks a newer labt (protocol {proto}; this client "
                                          f"{LABT_PROTOCOL}): update labt-client from {RELEASE}"}
        if out.get("ok") and NAME and out.get("tool") and not _same_instrument(NAME, out["tool"]):
            return {"ok": False, "error": wrong_instrument(NAME, {"tool": out["tool"], "title": out.get("instrument_name")})}
        if out.get("ok") and out.get("token"):
            key = str(out.get("tool") or address).lower()
            multi = not NAME              # the entry for any instrument keeps every instrument's pairing
            with self._lk:
                if not multi:
                    self.book["sessions"] = {}
                self.book["sessions"][key] = {"address": address.lower(), "token": out.pop("token"),
                                              "user": out.get("user"), "tool": out.get("tool"),
                                              "instrument_name": out.get("instrument_name")}
                self.book["current"] = key
                self._save_book()
            others = [x["instrument"] for x in self.paired_list() if x["instrument"] != key]
            note = restart_note(self.book.get("listed"), out.get("tool"), out.get("instrument_name"), others)
            if note:
                out["tools_through_call"], out["note"] = True, note
            out["paired_with"] = address
            if multi:
                out["paired"] = self.paired_list()
        return out

    def call(self, name: str, args: dict) -> dict:
        """A tools/call result for the app."""
        if name == "pair":
            out = self.pair(args.get("address", ""), args.get("code", ""), args.get("fingerprint", ""))
            return _text(out, not out.get("ok"))
        if name == "check_connection":
            out = self.check(args.get("address", ""))
            return _text(out, not out.get("ok"))
        if not self.paired():
            return _text({"ok": False, "error": "pair first: start the session at the instrument's PC and give me "
                                                "the line its window shows"}, True)
        if name == "instrument_tools":
            return self.instrument_tools(args.get("name"), args.get("instrument"))
        if name == "call":
            tool, a = args.get("tool"), args.get("arguments") or {}
            if isinstance(a, str):
                try:
                    a = json.loads(a) if a.strip() else {}
                except ValueError:
                    return _text({"ok": False, "error": "arguments: an object (or its JSON text)"}, True)
            if not isinstance(a, dict):
                return _text({"ok": False, "error": "arguments: an object, as the tool's inputSchema says"}, True)
            if not tool or tool in ("call", "instrument_tools"):
                return _text({"ok": False, "error": "tool: the name of one of the instrument's tools "
                                                    "(instrument_tools lists them)"}, True)
            if args.get("instrument") in (None, "") and "request" in a:
                key, err = self.route(a)                              # the request's own instrument, or refused
                if err:
                    return _text({"ok": False, "error": err}, True)
                if key:
                    return self.forward(key, tool, a)
            key, err = self.resolve(args.get("instrument"))
            if err:
                return _text({"ok": False, "error": err}, True)
            return self.forward(key, tool, a)
        # a tool by its own name. With a request: its instrument (named, else the one that started it); else the
        # instrument whose tools the app listed (its inputs are that one's), if paired
        if "request" in args:
            a = {k: v for k, v in args.items() if k != "instrument"}
            if args.get("instrument") not in (None, ""):
                key, err = self.resolve(args["instrument"])
                if err:
                    return _text({"ok": False, "error": err}, True)
                return self.forward(key, name, a)
            key, err = self.route(a)
            if err:
                return _text({"ok": False, "error": err}, True)
            if key:
                return self.forward(key, name, a)
            args = a
        listed = self.book.get("listed")
        return self.forward(listed if self.paired(listed) else self.book.get("current"), name, args)

    def route(self, args: dict):
        """(key, error) for a call naming a request, without an instrument: its owner; not known here and several
        instruments paired: refused, sent nowhere (2026-12-10: a request id belongs to one instrument; the default one
        would answer for another's request); not known and one paired: that one."""
        own = self.owner(args)
        if own:
            return own, None
        have = [x["instrument"] for x in self.paired_list()]
        if len(have) > 1:
            return None, (f"several instruments are paired ({', '.join(have)}) and request {args.get('request')} was not "
                          "started through this client: say which instrument it belongs to (instrument: "
                          f"{' or '.join(have)}), or use that instrument's own tool")
        return (have[0] if have else None), None

    def owner(self, args: dict):
        """The instrument that started the request these arguments name (None: not known here)."""
        r = args.get("request") if isinstance(args, dict) else None
        return self.book.get("requests", {}).get(r) if isinstance(r, str) else None

    def _own(self, key, *requests):
        """Remember which instrument these requests belong to (the newest REQUESTS_KEPT)."""
        with self._lk:
            owners = self.book.setdefault("requests", {})
            changed = False
            for r in requests:
                if isinstance(r, str) and r and owners.get(r) != key:
                    owners.pop(r, None)
                    owners[r] = key
                    changed = True
            while len(owners) > REQUESTS_KEPT:
                owners.pop(next(iter(owners)))
            if changed:
                self._save_book()

    def forward(self, key, name: str, args: dict) -> dict:
        if not self.paired(key):
            have = [x["instrument"] for x in self.paired_list()]
            return _text({"ok": False, "error": f"{key or 'the instrument'}: not paired (its session ended): pair "
                                                "again with the line from a new session"
                          + (f"; paired now: {', '.join(have)} (call with instrument)" if have else "")}, True)
        addr, token = self.sess(key)["address"], self.sess(key)["token"]
        try:
            st, body = self._rpc(addr, "tools/call", {"name": name, "arguments": args}, token)
        except Unreachable as exc:
            if isinstance(exc.__cause__, socket.gaierror):
                # the PC's name does not resolve: the network, not the session (ls6t T9.53)
                return _text({"ok": False, "error": (
                    f"cannot find the instrument PC's name ({addr}): this computer is not on the campus network or "
                    f"VPN, or its DNS fails; the session may still be running ({exc})")}, True)
            # paired, and the PC is silent: most often the session ended, which closes its port (ls6t T9.46)
            return _text({"ok": False, "error": (
                f"the instrument's PC at {addr} does not answer: the session has probably ended (at the instrument, "
                "or from the admin page): pair again with the line from a new session. If no session was ended: on "
                f"campus or VPN? ({exc})")}, True)
        except Mismatch as exc:
            return _text({"ok": False, "error": str(exc)}, True)
        if st == 401:
            why = _err_text(body)
            self._drop(key)
            return _text({"ok": False, "error": _refusal(addr, st, body)
                          if why.startswith("no session") else (why or "the session ended: pair again")}, True)
        if "error" in body:
            return _text({"ok": False, "error": _err_text(body) or f"HTTP {st}"}, True)
        res = body.get("result")
        ans = _answer_of(res)
        if ans is not None:
            self._own(key, ans.get("request"), args.get("request") if isinstance(args, dict) else None)
        return res or _text({"ok": False, "error": f"HTTP {st}"}, True)


def serve(inp=None, out=None) -> int:
    """The stdio MCP server (newline-delimited JSON-RPC), each request in its own thread."""
    inp = inp or sys.stdin
    out = out or sys.stdout
    cl = Client()
    wlk = threading.Lock()

    def send(obj):
        with wlk:
            out.write(json.dumps(obj, default=str) + "\n")
            out.flush()

    def handle(msg):
        mid, method, params = msg.get("id"), msg.get("method"), msg.get("params") or {}
        try:
            if method == "initialize":
                res = {"protocolVersion": params.get("protocolVersion") or MCP_PROTOCOL,
                       "capabilities": {"tools": {"listChanged": True}},
                       "serverInfo": {"name": f"labt-client{'-' + NAME if NAME else ''}", "version": __version__,
                                      "title": f"labt: {NAME}" if NAME else "labt: a facility instrument"},
                       "instructions": instructions()}
            elif method == "ping":
                res = {}
            elif method == "tools/list":
                res = {"tools": cl.tools()}
            elif method == "tools/call":
                was = cl.paired()
                res = cl.call(params.get("name"), params.get("arguments") or {})
                if cl.paired() != was:
                    send({"jsonrpc": "2.0", "method": "notifications/tools/list_changed"})
            else:
                send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"{method}: not found"}})
                return
            send({"jsonrpc": "2.0", "id": mid, "result": res})
        except Exception as exc:  # noqa: BLE001
            send({"jsonrpc": "2.0", "id": mid, "result": _text({"ok": False, "error": f"{type(exc).__name__}: "
                                                                                     f"{exc}"}, True)})

    for line in inp:
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        if not isinstance(msg, dict) or "id" not in msg:          # notifications (initialized, cancelled...)
            continue
        threading.Thread(target=handle, args=(msg,), daemon=True).start()
    return 0


def main(argv=None) -> int:
    """`labt-client [--name NAME]`: the stdio MCP server for the chat app; `labt-client [--name NAME] check ADDRESS`:
    the certificate check without a code."""
    global NAME
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] in (["--name"], ["--instance"]):
        if len(argv) < 2 or not NAME_OK.match(argv[1]):
            print("--name NAME: 1-32 letters, digits, - and _ (the instrument: dsxt, phnt, ls6t, phnt-pure...)")
            return 2
        NAME, argv = argv[1], argv[2:]
    if argv[:1] == ["check"]:
        if len(argv) != 2:
            print("usage: labt-client [--name NAME] check ADDRESS   (e.g. dsx-pc.example.edu:8873)")
            return 2
        r = Client().check(argv[1])
        print(json.dumps(r, indent=1))
        return 0 if r.get("ok") else 1
    if argv in (["--version"], ["-V"]):
        print(f"labt-client {__version__}")
        return 0
    if argv:
        print("usage: labt-client [--name NAME] [check ADDRESS | --version]")
        return 2
    return serve()


if __name__ == "__main__":
    sys.exit(main())
