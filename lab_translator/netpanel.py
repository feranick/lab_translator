"""netpanel.py: the HTTPS server on the instrument PC's network port: a session's /mcp, and the browser panel for
other computers opened with a one-time link (the merge of ls6t's and phnt's netpanel).

  * HTTPS only, with tls.ensure_cert's certificate; TLS 1.2 at least; the handshake in each connection's own thread
    (a slow client does not hold up the others); an exclusive bind (nothing else listens on the port beside it).
  * The Host must name this PC (its names and addresses: no DNS rebinding), else 403.
  * POST /mcp goes to the session (`mcp.handle_mcp(headers, raw) -> (status, headers, body)`); with no session, a
    JSON-RPC error that says so (the panel alone answered).
  * The panel (optional, `panel`: page(), view(query), stop(request, body), answer(request, yes, body); view's query
    is the GET /view query string as a dict, e.g. {"have": key} so the panel need not send a picture again (phnt);
    body is the POST's JSON as the page sent it, e.g. {"request", "yes", "seq"} so the panel answers only the
    question the click was for (ls6t); a panel method without the last argument is called without it (the session
    window calls stop(request) and answer(request, yes), so give body a default). What stop/answer return, when a
    dict, is the page's answer ({"ok": False, "error": ...} to say why nothing happened); otherwise {"ok": True}.
    GET /?code=XXXXXXXX with a
    valid one-time code sets a session cookie (Secure, HttpOnly, SameSite=Lax: Strict is dropped on the redirect
    after a link opened from the chat app; 12 h or until the server restarts) and redirects to / so the code leaves
    the address bar; a wrong code waits 1 s and gets a plain page; without the cookie nothing about the instrument is
    shown or accepted. POST /stop and /answer need the cookie, the page's header and its own Origin.
  * <folder>/web.json {url, port, fingerprint, pid, ...} says the server runs and where; cleared at its end.
"""
from __future__ import annotations

import inspect
import os
import secrets
import socket
import ssl
import time
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import __version__, codes, procs, store, tls, web

COOKIE_S = 12 * 3600
MCP_BODY = 1024 * 1024
PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>__TITLE__</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>body{font:15px/1.45 -apple-system,"Segoe UI",system-ui,sans-serif;max-width:460px;margin:3em auto;padding:0 1em}
</style></head><body><h1>__TITLE__</h1><p>__MSG__</p></body></html>"""


class NetHandler(web.Handler):
    https = True

    def setup(self):
        self.request.settimeout(15)
        self.request.do_handshake()            # here, in this connection's thread (see Server)
        super().setup()

    @property
    def srv(self) -> "Server":
        return self.server  # type: ignore[return-value]

    def _host_ok(self) -> bool:
        if web.split_host(self.headers.get("Host"))[0] in self.srv.allowed_hosts:
            return True
        self.send_body(403, b"forbidden", "text/plain")
        return False

    def _message(self, msg: str, code: int = 401):
        page = PAGE.replace("__TITLE__", f"{self.srv.tool} panel").replace("__MSG__", msg)
        self.send_body(code, page.encode("utf-8"), "text/html; charset=utf-8")

    def _cookie_ok(self) -> bool:
        for part in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == self.srv.cookie and self.srv.browsers.get(v, 0) > time.time():
                return True
        return False

    def do_GET(self):
        if not self._host_ok():
            return
        url = urlsplit(self.path)
        if url.path == "/mcp":
            return self.send_body(405, b"POST /mcp", "text/plain", {"Allow": "POST"})
        p = self.srv.panel
        if p is None:
            return self._message(f"This is {self.srv.tool}'s session port: the chat app's client talks to it.", 404)
        code = (parse_qs(url.query).get("code") or [""])[0]
        if url.path == "/" and code:
            ok, _ = self.srv.codes.redeem(code)
            if ok:
                tok = secrets.token_urlsafe(32)
                self.srv.browsers[tok] = time.time() + COOKIE_S
                return self.send_body(303, b"", extra={
                    "Location": "/", "Set-Cookie": f"{self.srv.cookie}={tok}; Secure; HttpOnly; SameSite=Lax; Path=/"})
            time.sleep(1.0)                                    # slows guessing; a code also has 5 tries
            return self._message("This link was used already or has expired: ask in the chat for panel access "
                                 "again.", 403)
        if not self._cookie_ok():
            if url.path == "/":
                return self._message("Open the panel with the link from the chat.")
            return self.send_body(401, b"open the link from the chat first", "text/plain")
        if url.path == "/":
            return self.send_body(200, p.page().encode("utf-8"), "text/html; charset=utf-8")
        if url.path == "/view":
            q = {k: v[0] for k, v in parse_qs(url.query).items() if v}
            return self.send_json(200, p.view(q) if _takes_query(p.view) else p.view())
        self.send_body(404, b"not found", "text/plain")

    def do_POST(self):
        if not self._host_ok():
            return
        path = urlsplit(self.path).path
        if path == "/mcp":
            return self._mcp()
        if self.srv.panel is None or not self._cookie_ok():
            self.close_connection = True
            return self.send_body(401, b"open the link from the chat first", "text/plain")
        if not self.post_ok():
            return
        body = self.read_json(10000)
        if body is None:
            return
        p = self.srv.panel
        try:
            if path == "/stop":
                args = (body.get("request"),)
                rv = p.stop(*args, body) if _takes(p.stop, 2) else p.stop(*args)
            elif path == "/answer" and body.get("request"):
                args = (body["request"], bool(body.get("yes")))
                rv = p.answer(*args, body) if _takes(p.answer, 3) else p.answer(*args)
            else:
                return self.send_body(400, b"POST /stop or /answer", "text/plain")
        except Exception as e:  # noqa: BLE001 - the page says what failed, never a stack trace
            rv = {"ok": False, "error": f"{type(e).__name__}: {e}"}
        self.send_json(200, rv if isinstance(rv, dict) else {"ok": True})

    def _mcp(self):
        raw = self.read_body(MCP_BODY)
        if raw is None:
            return
        m = self.srv.mcp
        if m is None:
            return self.send_json(200, {"jsonrpc": "2.0", "id": None, "error": {"code": -32001, "message": (
                f"no {self.srv.tool} session runs on this PC: its network panel answered. Start '{self.srv.tool} "
                "session' at the instrument (close the network panel first: they share the port)")}})
        try:
            code, extra, body = m.handle_mcp(self.headers, raw)
        except Exception as e:  # noqa: BLE001 - never a stack trace to a client
            code, extra, body = 500, {}, f"{type(e).__name__}: {e}".encode()
        ctype = "application/json" if body[:1] in (b"{", b"[") else "text/plain"
        self.send_body(code, body, ctype, extra)


def _takes(fn, n: int) -> bool:
    """Whether fn can be called with n positional arguments (a panel written before the argument was added cannot)."""
    try:
        ps = inspect.signature(fn).parameters.values()
    except (TypeError, ValueError):
        return False
    if any(q.kind == q.VAR_POSITIONAL for q in ps):
        return True
    return sum(q.kind in (q.POSITIONAL_ONLY, q.POSITIONAL_OR_KEYWORD) for q in ps) >= n


def _takes_query(fn) -> bool:
    return _takes(fn, 1)


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False                # and, on Windows, exclusive

    def server_bind(self):
        web.exclusive_bind(self)

    def handle_error(self, request, client_address):
        pass                                   # a browser refusing the certificate, a port scan: not worth a trace


def make_server(tool: str, tls_dir: Path, status_dir: Path, port: int, bind: str = "0.0.0.0", mcp=None,
                panel=None, code_file: Path | None = None, link_host: str | None = None) -> Server:
    """The server, bound and ready (serve_forever in a thread). tls_dir: the certificate's folder; status_dir: where
    web.json goes; code_file: the panel's one-time codes, shared with the MCP server's panel_access (None: in this
    process)."""
    nm = tls.names()
    cert = tls.ensure_cert(tls_dir, tool, nm, [link_host] if link_host else None)
    handler = type("Handler", (NetHandler,), {"tool": tool[:1].upper() + tool[1:],
                                              "server_version": f"{tool}/{__version__}"})
    try:
        httpd = Server((bind, port), handler)
    except OSError as e:
        raise RuntimeError(f"port {port} {port_in_use(status_dir, port)} ({e})") from e
    ctx = tls.server_context(cert)
    # the handshake in the handler's thread, not in accept(): a slow client does not hold up the others
    httpd.socket = ctx.wrap_socket(httpd.socket, server_side=True, do_handshake_on_connect=False)
    httpd.tool, httpd.mcp, httpd.panel = tool, mcp, panel
    httpd.cookie = f"{tool}_session"
    httpd.browsers = {}
    httpd.codes = codes.Codes(code_file)
    httpd.allowed_hosts = set(nm["dns"]) | set(nm["ips"]) | {"127.0.0.1", "::1", "localhost"} | (
        {link_host.lower()} if link_host else set())
    httpd.port = httpd.server_address[1]
    host = tls.line_host(nm, link_host)
    httpd.url = f"https://{tls.url_host(host)}:{httpd.port}/"
    httpd.cert = cert
    httpd.status_dir = Path(status_dir)
    store.write_json(httpd.status_dir / "web.json", {
        "url": httpd.url, "port": httpd.port, "fingerprint": cert["fingerprint"], "pid": os.getpid(),
        "pid_started": procs.started_at(),
        "started": time.strftime("%Y-%m-%d %H:%M:%S"), "certificate": cert["cert"], "session": mcp is not None})
    return httpd


def running(status_dir: Path) -> dict | None:
    """web.json when its server's process still runs, else None."""
    d = store.read_json(Path(status_dir) / "web.json")
    return d if d.get("url") and procs.record_alive(d, "pid_started") else None


def port_in_use(status_dir: Path, port: int) -> str:
    """Who holds the port: this tool's server (by its web.json) or another program."""
    d = store.read_json(Path(status_dir) / "web.json")
    if d.get("port") == port and procs.record_alive(d, "pid_started"):
        what = "a session" if d.get("session") else "the network panel"
        return f"is in use by {what} (pid {d['pid']}): close it first"
    return "is in use by another program"


def clear_status(status_dir: Path) -> None:
    try:
        p = Path(status_dir) / "web.json"
        if store.read_json(p).get("pid") == os.getpid():
            p.unlink()
    except OSError:
        pass


def access(status_dir: Path, code_file: Path | None) -> dict:
    """For the person in the chat (the MCP tool panel_access): the link with a fresh one-time code, and the
    certificate's fingerprint. Never opened by the LLM."""
    st = running(status_dir)
    if not st:
        return {"ok": False, "error": "the panel is not running for the network on the PC"}
    code = codes.Codes(code_file).new()
    return {"ok": True, "link": f"{st['url']}?code={code}", "url": st["url"], "link_valid_s": codes.TTL_S,
            "fingerprint": st["fingerprint"],
            "note": "open the link once (one browser, within 5 minutes); the first time, the browser warns about a "
                    "certificate it does not know: accept it only if its SHA-256 fingerprint is this one; the "
                    "browser then stays connected until the panel restarts or 12 h"}


def peer_fingerprint(host: str, port: int, timeout: float = 10.0) -> str:
    """The certificate fingerprint a server presents (for tests and `client check`)."""
    import hashlib
    ctx = ssl.create_default_context()
    ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
    with socket.create_connection((host, port), timeout=timeout) as raw:
        with ctx.wrap_socket(raw, server_hostname=host) as s:
            der = s.getpeercert(binary_form=True)
    h = hashlib.sha256(der).hexdigest().upper()
    return ":".join(h[i:i + 2] for i in range(0, len(h), 2))
