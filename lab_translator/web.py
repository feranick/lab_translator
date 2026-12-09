"""web.py: what every labt web server shares, so a check fixed in one is fixed in all (the admin page and the local
pages on 127.0.0.1; the session's /mcp and the network panel over HTTPS on the LAN).

ls6t's audit (2026-12-03) found its three servers had drifted (a negative Content-Length read without limit in all
three, an over-long body truncated and the rest read as the next request, the local panel without the custom header
and a Content-Security-Policy); phnt then gave its servers one base too. This is the merge of the two:

  * the response headers: no caching, no sniffing, no framing, no referrer, a Content-Security-Policy that lets a
    page run its own inline script and style and talk only to its own address, and HSTS on HTTPS;
  * the request body: a Content-Length that is a non-negative number within the route's limit (413 and the
    connection closed above it, so its unread bytes are never taken for the next request), and JSON that is an
    object (an empty body reads as {});
  * the local servers' checks: the Host is a loopback name on this port (DNS rebinding), the key (in the path
    /<key>/..., in ?k= or in the header X-<Tool>-Key) compared in constant time; a POST carries the page's header
    X-<Tool>: 1 (a form on another site cannot send it) and, when the browser sends an Origin, this same address;
  * an exclusive bind: no other program can listen on the port beside this one (Windows' SO_REUSEADDR would let
    it: in ls6t a panel started at log-in took a session's pairing calls).

`Handler` is the base class; each server sets `tool` (the header names: X-Labt by default) and `https`.
"""
from __future__ import annotations

import hmac
import json
import socket
import socketserver
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

LOOPBACK = ("127.0.0.1", "localhost", "::1")
CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
       "img-src 'self' data: blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
SECURITY_HEADERS = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY",
                    "Referrer-Policy": "no-referrer", "Content-Security-Policy": CSP}
HSTS = ("Strict-Transport-Security", "max-age=86400")
JSON_LIMIT = 64 * 1024


class BodyError(ValueError):
    """A request body refused: `status` is the HTTP status to answer."""

    def __init__(self, status: int, why: str):
        super().__init__(why)
        self.status = status


def content_length(headers, limit: int) -> int:
    """The request's Content-Length: missing is 0; not a number or negative: 400; above the limit: 413."""
    raw = headers.get("Content-Length")
    if raw in (None, ""):
        return 0
    try:
        n = int(str(raw).strip())
    except ValueError:
        raise BodyError(400, "Content-Length is not a number") from None
    if n < 0:
        raise BodyError(400, "a negative Content-Length")
    if n > limit:
        raise BodyError(413, f"the body is over {limit} bytes")
    return n


def json_object(raw: bytes) -> dict:
    """The body as a JSON object ({} when empty); anything else: 400."""
    if not raw:
        return {}
    try:
        body = json.loads(raw)
    except ValueError:
        raise BodyError(400, "the body is not JSON") from None
    if not isinstance(body, dict):
        raise BodyError(400, "the body is not a JSON object")
    return body


def split_host(host_header: str | None) -> tuple[str, str]:
    """(name, port) of a Host header, lower case; IPv6 in brackets."""
    host = (host_header or "").strip().lower()
    if host.startswith("["):
        end = host.find("]")
        name, rest = host[1:end], host[end + 1:]
        return name, rest[1:] if rest.startswith(":") else ""
    if host.count(":") == 1:
        name, _, port = host.partition(":")
        return name, port
    return host, ""


def local_host_ok(host_header: str | None, port: int | None = None) -> bool:
    """The Host is a loopback name (on this port when one is given)."""
    name, p = split_host(host_header)
    return name in LOOPBACK and (not port or not p or p == str(port))


def origin_ok(origin: str | None, host_header: str | None) -> bool:
    """No Origin (not a browser's cross-site request), or one on this same host and port."""
    if origin is None:
        return True
    o = urlsplit(origin)
    name, port = split_host(host_header)
    default = "443" if o.scheme == "https" else "80"
    return (o.hostname or "").lower() == name and str(o.port or default) == (port or default)


def key_ok(given: str, key: str) -> bool:
    return bool(key) and hmac.compare_digest(str(given).encode("utf-8"), str(key).encode("utf-8"))


def key_of(path: str) -> tuple[str, str]:
    """(the key, the rest) of a path /<key>/<rest>."""
    parts = urlsplit(path).path.split("/", 2)
    return (parts[1] if len(parts) > 1 else ""), (parts[2] if len(parts) > 2 else "")


def exclusive_bind(server) -> None:
    """Bind so that no other program can listen on the same port. Call from server_bind()."""
    if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
        server.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    server.socket.bind(server.server_address)
    server.server_address = server.socket.getsockname()
    server.server_name, server.server_port = str(server.server_address[0]), server.server_address[1]


class LocalServer(ThreadingHTTPServer):
    """ThreadingHTTPServer without its getfqdn() at start (macOS: seconds; nothing here reads server_name)."""
    daemon_threads = True

    def server_bind(self):
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = str(self.server_address[0]), self.server_address[1]


class Handler(BaseHTTPRequestHandler):
    """The shared base: a quiet log, the response headers, JSON answers, the bounded JSON body, the local checks."""

    tool = "Labt"           # the page's header X-<tool>: 1 and the key header X-<tool>-Key
    https = False
    server_version = "labt"
    sys_version = ""

    def log_message(self, fmt, *args):          # quiet: each server prints its address and its errors only
        pass

    def send_body(self, code: int, body: bytes = b"", ctype: str = "application/json", extra: dict | None = None):
        self.send_response(code)
        if body or code not in (204, 303, 304):
            self.send_header("Content-Type", ctype)
        for k, v in SECURITY_HEADERS.items():
            self.send_header(k, v)
        if self.https:
            self.send_header(*HSTS)
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body and self.command != "HEAD":
            self.wfile.write(body)

    def send_json(self, code: int, obj, extra: dict | None = None):
        self.send_body(code, json.dumps(obj, default=str).encode("utf-8"), extra=extra)

    def read_body(self, limit: int = JSON_LIMIT) -> bytes | None:
        """The raw body within the limit, or None after answering 400 / 413 (the connection then closed)."""
        try:
            n = content_length(self.headers, limit)
            return self.rfile.read(n) if n else b""
        except BodyError as exc:
            self.close_connection = True
            self.send_json(exc.status, {"ok": False, "error": str(exc)})
        except OSError:
            self.close_connection = True
        return None

    def read_json(self, limit: int = JSON_LIMIT) -> dict | None:
        """The body as a JSON object, or None after answering 400 / 413."""
        raw = self.read_body(limit)
        if raw is None:
            return None
        try:
            return json_object(raw)
        except BodyError as exc:
            self.send_json(exc.status, {"ok": False, "error": str(exc)})
            return None

    def given_key(self) -> str:
        """The key: ?k=, the header X-<tool>-Key, or the first part of the path."""
        q = parse_qs(urlsplit(self.path).query).get("k")
        return (q[0] if q else "") or self.headers.get(f"X-{self.tool}-Key") or key_of(self.path)[0]

    def local_ok(self, key: str, port: int | None = None) -> bool:
        """A local page: a loopback Host and the key (403 sent otherwise)."""
        if local_host_ok(self.headers.get("Host"), port) and key_ok(self.given_key(), key):
            return True
        self.send_json(403, {"error": "forbidden"})
        return False

    def post_ok(self) -> bool:
        """A POST from the page itself: its header and its own origin (403 sent otherwise)."""
        if self.headers.get(f"X-{self.tool}") == "1" and origin_ok(self.headers.get("Origin"),
                                                                     self.headers.get("Host")):
            return True
        self.send_json(403, {"error": "forbidden"})
        return False
