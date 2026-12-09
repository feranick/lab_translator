"""labt.tls: the certificate made, kept, made again; fingerprints; a server that serves it."""
import datetime as dt
import socket
import ssl
import threading

from lab_translator import tls

NM = {"hostname": "pc", "fqdn": "pc.lab.example.edu", "dns": ["pc", "pc.lab.example.edu", "localhost"],
      "ips": ["10.0.0.5", "127.0.0.1"], "primary_ip": "10.0.0.5"}


def test_made_once_then_kept(tmp_path):
    a = tls.ensure_cert(tmp_path, "dsxt", NM)
    assert a["made"] and not a["own"] and a["made_because"] == "none yet"
    assert (tmp_path / "dsxt-cert.pem").exists() and "10.0.0.5" in a["ips"] and "pc.lab.example.edu" in a["dns"]
    b = tls.ensure_cert(tmp_path, "dsxt", NM)
    assert not b["made"] and b["fingerprint"] == a["fingerprint"]


def test_made_again_for_a_new_name(tmp_path):
    a = tls.ensure_cert(tmp_path, "dsxt", NM)
    b = tls.ensure_cert(tmp_path, "dsxt", {**NM, "ips": NM["ips"] + ["10.0.0.9"]})
    assert b["made"] and "10.0.0.9" in b["made_because"] and b["fingerprint"] != a["fingerprint"]


def test_made_again_when_it_ends_soon(tmp_path):
    tls.make_cert(tmp_path / "dsxt-cert.pem", tmp_path / "dsxt-key.pem", NM["dns"], NM["ips"], "dsxt", days=10)
    assert tls.ensure_cert(tmp_path, "dsxt", NM)["made_because"].startswith("it ends")


def test_a_persons_own_certificate_is_used_as_it_is(tmp_path):
    tls.make_cert(tmp_path / "cert.pem", tmp_path / "key.pem", ["other"], [], "it", days=10)
    r = tls.ensure_cert(tmp_path, "dsxt", NM)
    assert r["own"] and not r["made"] and r["cert"].endswith("cert.pem")


def test_a_tools_own_self_made_cert_is_adopted_with_its_fingerprint(tmp_path):
    tls.make_cert(tmp_path / "cert.pem", tmp_path / "key.pem", NM["dns"], NM["ips"], "phnt")
    fp = tls.fingerprint_of((tmp_path / "cert.pem").read_bytes())
    assert not tls.adopt_self_made(tmp_path, "dsxt")          # not this tool's
    assert tls.adopt_self_made(tmp_path, "phnt")
    r = tls.ensure_cert(tmp_path, "phnt", NM)
    assert not r["own"] and not r["made"] and r["fingerprint"] == fp


def test_fingerprints():
    fp = "95:91:19:4B:40:A5:66:F9:" + ":".join(["00"] * 24)
    assert tls.short_fingerprint(fp) == "9591-194B-40A5-66F9"
    assert tls.fingerprint_matches(fp, "9591-194b-40a5-66f9")
    assert not tls.fingerprint_matches(fp, "9591-194B")
    assert not tls.fingerprint_matches(fp, "9591-194B-40A5-66F8")


def test_line_host():
    assert tls.line_host(NM) == "pc.lab.example.edu"
    assert tls.line_host({**NM, "fqdn": "pc.local"}) == "10.0.0.5"
    assert tls.line_host(NM, "Given.Example.EDU.") == "given.example.edu"


def test_firewall_command():
    assert 'localport=8873' in tls.firewall_command("dsxt session", 8873)
    assert tls.firewall_rule_present(8873, ("x",)) in (None, False, True)


def test_a_tls_server_serves_it_and_the_fingerprint_matches(tmp_path):
    cert = tls.ensure_cert(tmp_path, "dsxt", {**NM, "dns": ["localhost"], "ips": ["127.0.0.1"]})
    ctx = tls.server_context(cert)
    ls = socket.socket()
    ls.bind(("127.0.0.1", 0))
    ls.listen(1)
    port = ls.getsockname()[1]

    def serve():
        conn, _ = ls.accept()
        try:
            with ctx.wrap_socket(conn, server_side=True) as s:
                s.recv(1)
        except (ssl.SSLError, OSError):
            pass

    threading.Thread(target=serve, daemon=True).start()
    cctx = ssl.create_default_context()
    cctx.check_hostname, cctx.verify_mode = False, ssl.CERT_NONE
    with socket.create_connection(("127.0.0.1", port), timeout=5) as raw:
        with cctx.wrap_socket(raw, server_hostname="localhost") as s:
            der = s.getpeercert(binary_form=True)
            s.sendall(b"x")
    import hashlib
    h = hashlib.sha256(der).hexdigest().upper()
    assert cert["fingerprint"].replace(":", "") == h
    assert dt.datetime.now(dt.timezone.utc) < dt.datetime.fromisoformat(cert["not_after"])
