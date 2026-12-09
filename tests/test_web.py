"""labt.web: the shared HTTP safeguards, through a real server on 127.0.0.1."""
import http.client
import json
import threading
from http.server import ThreadingHTTPServer

import pytest

from lab_translator import web


class H(web.Handler):
    key = "k3y"

    def do_GET(self):
        if self.path.startswith("/open"):
            return self.send_json(200, {"ok": True})
        if self.local_ok(self.key, self.server.server_address[1]):
            self.send_json(200, {"ok": True, "path": self.path})

    def do_POST(self):
        if not self.post_ok():
            return
        body = self.read_json(limit=100)
        if body is not None:
            self.send_json(200, {"got": body})


@pytest.fixture()
def srv():
    s = ThreadingHTTPServer(("127.0.0.1", 0), H)
    t = threading.Thread(target=s.serve_forever, daemon=True)
    t.start()
    yield s.server_address[1]
    s.shutdown()


def call(port, method, path, body=None, headers=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    c.request(method, path, body=body, headers=headers or {})
    r = c.getresponse()
    data = r.read()
    c.close()
    return r, (json.loads(data) if data else None)


def test_headers_on_every_answer(srv):
    r, _ = call(srv, "GET", "/open")
    for k in ("Cache-Control", "X-Content-Type-Options", "X-Frame-Options", "Referrer-Policy",
              "Content-Security-Policy"):
        assert r.getheader(k)
    assert r.getheader("Strict-Transport-Security") is None        # plain HTTP


def test_the_key_in_the_path_the_query_or_the_header(srv):
    assert call(srv, "GET", "/k3y/x")[0].status == 200
    assert call(srv, "GET", "/x?k=k3y")[0].status == 200
    assert call(srv, "GET", "/x", headers={"X-Labt-Key": "k3y"})[0].status == 200
    assert call(srv, "GET", "/nope/x")[0].status == 403


def test_a_foreign_host_is_refused_even_with_the_key(srv):
    assert call(srv, "GET", "/k3y/x", headers={"Host": f"evil.example:{srv}"})[0].status == 403
    assert call(srv, "GET", "/k3y/x", headers={"Host": f"localhost:{srv + 1}"})[0].status == 403
    assert call(srv, "GET", "/k3y/x", headers={"Host": f"[::1]:{srv}"})[0].status == 200


def test_post_needs_the_header_and_its_own_origin(srv):
    ok = {"X-Labt": "1", "Content-Type": "application/json"}
    assert call(srv, "POST", "/p", b'{"a": 1}', ok)[1] == {"got": {"a": 1}}
    assert call(srv, "POST", "/p", b'{"a": 1}', {"Content-Type": "application/json"})[0].status == 403
    assert call(srv, "POST", "/p", b"{}", {**ok, "Origin": "https://evil.example"})[0].status == 403
    assert call(srv, "POST", "/p", b"{}", {**ok, "Origin": f"http://127.0.0.1:{srv}"})[0].status == 200


@pytest.mark.parametrize("length,body,status", [("-1", b"", 400), ("abc", b"", 400), ("500", b"x" * 500, 413)])
def test_bad_lengths(srv, length, body, status):
    c = http.client.HTTPConnection("127.0.0.1", srv, timeout=5)
    c.putrequest("POST", "/p")
    c.putheader("X-Labt", "1")
    c.putheader("Content-Length", length)
    c.endheaders()
    if body:
        c.send(body)
    assert c.getresponse().status == status


@pytest.mark.parametrize("body,status", [(b"[1]", 400), (b"not json", 400), (b"", 200)])
def test_bodies(srv, body, status):
    assert call(srv, "POST", "/p", body, {"X-Labt": "1"})[0].status == status


def test_split_host_and_origin():
    assert web.split_host("[::1]:8773") == ("::1", "8773")
    assert web.split_host("PC.example.edu") == ("pc.example.edu", "")
    assert web.origin_ok("https://pc.example.edu", "pc.example.edu:443")
    assert not web.origin_ok("https://pc.example.edu:8443", "pc.example.edu:443")
    assert web.origin_ok(None, "anything")
