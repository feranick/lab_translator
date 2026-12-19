"""tls.py: the PC's names, the certificate of the session's HTTPS server, its fingerprint, the firewall rule.

The certificate (ls6t's, with phnt's fixes): a person's own certificate (from IT, for the PC's name) is used as it
is when `cert.pem` and `key.pem` are in the TLS folder; otherwise labt makes a self-signed EC P-256 certificate for
the PC's names (host name, FQDN, LAN addresses, localhost) and keeps it in `<tool>-cert.pem` / `<tool>-key.pem`. It
is made again when one of the PC's names is missing from it, when it ends within 30 days, or when it cannot be read;
valid 820 days (Apple's limit for a server certificate is 825). Not Let's Encrypt: that needs the name proven from
the internet (public DNS or an open port 80) and renewing every 90 days, not something a lab PC can do.

Users check the PC by its fingerprint: the SHA-256 of the certificate as browsers show it (AB:CD:...), and in the
session's line its first 16 hex digits (`short_fingerprint`: 9591-194B-40A5-66F9). A certificate made again changes
the fingerprint: a client that pinned the old one refuses the new one, clearly, until the person pairs again from
the new line.

Moving a translator (white paper): phnt kept its self-made certificate as `cert.pem` / `key.pem`, which labt reads as
a person's own (never made again). Rename them to `phnt-cert.pem` / `phnt-key.pem` once (same fingerprint: pinned
clients keep working); `adopt_self_made` does it.
"""
from __future__ import annotations

import copy
import datetime as _dt
import hashlib
import ipaddress
import os
import re
import socket
import ssl
import subprocess
import threading
import time
from pathlib import Path

CERT_DAYS = 820
RENEW_DAYS = 30


# ---------------------------------------------------------------- names
def ip_ok(s: str) -> bool:
    try:
        ip = ipaddress.ip_address(s)
    except ValueError:
        return False
    return not (ip.is_unspecified or ip.is_multicast)


def primary_ip() -> str | None:
    """The address other computers reach this PC at: the one the system would send from (a UDP 'connect' sends
    nothing)."""
    for target in ("192.0.2.1", "10.255.255.255"):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect((target, 9))
                ip = s.getsockname()[0]
            if ip_ok(ip) and not ip.startswith("127."):
                return ip
        except OSError:
            continue
    return None


NAMES_TTL_S = 60          # a PC's names seldom change; looking them up can take seconds (macOS: 5 s per lookup)
LOOKUP_S = 3.0            # the longest one name lookup may take; past that its answer is left out
_names: dict = {"at": 0.0, "value": None, "refreshing": False}
_names_lock = threading.Lock()


def _within(fn, default, limit_s=None):
    """fn() if it answers within limit_s, else default (the lookup goes on in a daemon thread and is forgotten)."""
    out = {"v": default}

    def run():
        try:
            out["v"] = fn()
        except OSError:
            pass
    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(LOOKUP_S if limit_s is None else limit_s)
    return out["v"] if not t.is_alive() else default


def _refresh_names_bg() -> None:
    try:
        v = _look_up_names()
        with _names_lock:
            _names.update(at=time.monotonic(), value=v, refreshing=False)
    except Exception:  # noqa: BLE001
        with _names_lock:
            _names["refreshing"] = False


def names(fresh: bool = False) -> dict:
    """This PC's names and IPv4 addresses (loopback included: the PC's own browser): {hostname, fqdn, dns, ips,
    primary_ip}. The certificate's names, and the Host values a server accepts. Kept NAMES_TTL_S (fresh: look up
    again); stale cache refreshes in the background so UI threads never block on DNS."""
    with _names_lock:
        if not fresh and _names["value"] is not None:
            if time.monotonic() - _names["at"] >= NAMES_TTL_S and not _names["refreshing"]:
                _names["refreshing"] = True
                threading.Thread(target=_refresh_names_bg, daemon=True).start()
            return copy.deepcopy(_names["value"])
        v = _look_up_names()
        _names.update(at=time.monotonic(), value=v, refreshing=False)
        return copy.deepcopy(v)


def _look_up_names() -> dict:
    host = socket.gethostname()
    fqdn = _within(socket.getfqdn, host) or host
    ips: list[str] = []
    p = primary_ip()
    if p:
        ips.append(p)
    for n in {host, fqdn}:
        for _, _, _, _, sa in _within(lambda n=n: socket.getaddrinfo(n, None, socket.AF_INET), []):
            if sa[0] not in ips and ip_ok(sa[0]):
                ips.append(sa[0])
    if "127.0.0.1" not in ips:
        ips.append("127.0.0.1")
    dns = []
    for n in (host, fqdn, "localhost"):
        n = (n or "").strip().lower().rstrip(".")
        if n and n not in dns and not ip_ok(n):
            dns.append(n)
    return {"hostname": host, "fqdn": fqdn, "dns": dns, "ips": ips, "primary_ip": p}


def url_host(h: str) -> str:
    try:
        return f"[{h}]" if ipaddress.ip_address(h).version == 6 else h
    except ValueError:
        return h


def line_host(nm: dict | None = None, given: str | None = None) -> str:
    """The name to put in the session's line: the one given (the policy's or the installer's), else the FQDN when
    it has a dot, else the primary address."""
    if given:
        return given.strip().lower().rstrip(".")
    nm = nm or names()
    fqdn = (nm.get("fqdn") or "").lower().rstrip(".")
    if "." in fqdn and not fqdn.endswith(".local") and not ip_ok(fqdn):
        return fqdn
    return nm.get("primary_ip") or nm.get("hostname") or "localhost"


# ---------------------------------------------------------------- fingerprints
def fingerprint_of(cert_pem: str | bytes) -> str:
    """SHA-256 of the certificate (DER), as browsers show it: AB:CD:..."""
    pem = cert_pem.decode("ascii", "replace") if isinstance(cert_pem, bytes) else cert_pem
    h = hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest().upper()
    return ":".join(h[i:i + 2] for i in range(0, len(h), 2))


def short_fingerprint(fp: str) -> str:
    """The first 16 hex digits in four groups, as the session's line shows them: 9591-194B-40A5-66F9."""
    h = fp.replace(":", "").replace("-", "").upper()[:16]
    return "-".join(h[i:i + 4] for i in range(0, 16, 4))


def fingerprint_matches(full: str, given: str) -> bool:
    """A fingerprint someone typed (any separators, any case, at least 16 digits) is the start of this one."""
    g = re.sub(r"[^0-9A-Fa-f]", "", given or "").upper()
    return len(g) >= 16 and full.replace(":", "").upper().startswith(g)


# ---------------------------------------------------------------- the certificate
def have_cryptography() -> bool:
    try:
        import cryptography
        return bool(cryptography.__version__)
    except ImportError:
        return False


def cert_info(cert_pem: bytes) -> dict:
    """The SANs and the end of validity: {dns, ips, not_after, self_signed} ({} without `cryptography`)."""
    try:
        from cryptography import x509
    except ImportError:
        return {}
    c = x509.load_pem_x509_certificate(cert_pem)
    dns, ips = [], []
    try:
        san = c.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        dns = [d.lower() for d in san.get_values_for_type(x509.DNSName)]
        ips = [str(i) for i in san.get_values_for_type(x509.IPAddress)]
    except x509.ExtensionNotFound:
        pass
    try:
        end = c.not_valid_after_utc
    except AttributeError:      # cryptography < 42
        end = c.not_valid_after.replace(tzinfo=_dt.timezone.utc)
    return {"dns": dns, "ips": ips, "not_after": end, "self_signed": c.issuer == c.subject}


def make_cert(cert_path: Path, key_path: Path, dns: list, ips: list, tool: str = "labt",
              days: int = CERT_DAYS) -> None:
    """A self-signed EC P-256 server certificate for these names (SANs, serverAuth: what browsers check). The key
    file only for this account (0600 where that means something), both files written atomically."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    cn = (dns[0] if dns else (ips[0] if ips else tool))[:64]
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn),
                         x509.NameAttribute(NameOID.ORGANIZATION_NAME, f"{tool} session (self-signed)")])
    now = _dt.datetime.now(_dt.timezone.utc)
    sans = [x509.DNSName(d) for d in dns] + [x509.IPAddress(ipaddress.ip_address(i)) for i in ips]
    cert = (x509.CertificateBuilder()
            .subject_name(subject).issuer_name(subject)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - _dt.timedelta(minutes=5))
            .not_valid_after(now + _dt.timedelta(days=days))
            .add_extension(x509.SubjectAlternativeName(sans), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=False, key_encipherment=False,
                                         data_encipherment=False, key_agreement=True, key_cert_sign=False,
                                         crl_sign=False, encipher_only=False, decipher_only=False), critical=True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .sign(key, hashes.SHA256()))
    cert_path.parent.mkdir(parents=True, exist_ok=True)
    key_bytes = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                  serialization.NoEncryption())
    tmp = key_path.with_name(key_path.name + ".tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(key_bytes)
    os.replace(tmp, key_path)
    tmp_c = cert_path.with_name(cert_path.name + ".tmp")
    tmp_c.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    os.replace(tmp_c, cert_path)


def _extra_names(dns: list, ips: list, extra) -> None:
    for x in extra or []:
        x = str(x).strip().lower().rstrip(".")
        if not x:
            continue
        if ip_ok(x):
            if x not in ips:
                ips.append(x)
        elif x not in dns:
            dns.append(x)


def renewal_reason(info: dict, dns, ips, now=None) -> str | None:
    """Why a self-signed certificate should be made again: a name of this PC not in it, or its end within RENEW_DAYS
    (None: it does not need to be). `info`: cert_info's."""
    missing = [x for x in dns if x not in info["dns"]] + [x for x in ips if x not in info["ips"]]
    if missing:
        return "names not in it: " + ", ".join(missing)
    if info["not_after"] - (now or _dt.datetime.now(_dt.timezone.utc)) < _dt.timedelta(days=RENEW_DAYS):
        return f"it ends {info['not_after']:%Y-%m-%d}"
    return None


def ensure_cert(folder: Path, tool: str = "labt", nm: dict | None = None, extra=None) -> dict:
    """The certificate a server of this PC serves, in `folder`: the person's own (cert.pem + key.pem) when both are
    there, else the self-signed one, made (again) when missing, when a name of this PC is not in it, when it ends
    within RENEW_DAYS, or when it cannot be read. {cert, key, own, made, made_because, renew, fingerprint, dns, ips,
    not_after}. A certificate that should be made again but cannot be (the facility folder's tls\\ is read-only for
    users: a user's session) goes on being served, with `renew` saying why: labt-client pins its fingerprint, not its
    end nor its names, and a new one would make every user pair again. An administrator renews it (the admin page's
    For users, Save). labt 2026.12.19.5; before, such a session could not start."""
    folder = Path(folder)
    own_c, own_k = folder / "cert.pem", folder / "key.pem"
    if own_c.exists() and own_k.exists():
        pem = own_c.read_bytes()
        info = cert_info(pem)
        return {"cert": str(own_c), "key": str(own_k), "own": True, "made": False, "made_because": None, "renew": None,
                "fingerprint": fingerprint_of(pem), "dns": info.get("dns", []), "ips": info.get("ips", []),
                "not_after": str(info.get("not_after") or "")}
    nm = nm or names()
    dns, ips = list(nm["dns"]), list(nm["ips"])
    _extra_names(dns, ips, extra)
    c, k = folder / f"{tool}-cert.pem", folder / f"{tool}-key.pem"
    why = None
    readable = False
    if not have_cryptography():
        if not (c.exists() and k.exists()):
            raise RuntimeError("the 'cryptography' package is needed to make the session's certificate")
    elif c.exists() and k.exists():
        try:
            info = cert_info(c.read_bytes())
            k.read_bytes()
            readable = True
            why = renewal_reason(info, dns, ips)
        except Exception as exc:  # noqa: BLE001
            why = f"unreadable ({type(exc).__name__})"
    else:
        why = "none yet"
    renew = None
    if why is not None:
        try:
            make_cert(c, k, dns, ips, tool)
        except OSError:
            if not readable:                  # nothing to serve: the session cannot start, as before
                raise
            renew, why = why, None            # kept: see the docstring
    pem = c.read_bytes()
    info = cert_info(pem) or {"dns": dns, "ips": ips}
    return {"cert": str(c), "key": str(k), "own": False, "made": why is not None, "made_because": why, "renew": renew,
            "fingerprint": fingerprint_of(pem), "dns": info.get("dns", dns), "ips": info.get("ips", ips),
            "not_after": str(info.get("not_after") or "")}


def adopt_self_made(folder: Path, tool: str) -> bool:
    """A translator's own self-signed certificate kept as cert.pem / key.pem (phnt before labt): renamed to
    <tool>-cert.pem / <tool>-key.pem so that labt keeps it up to date. A certificate not self-signed, or one not
    made by this tool, stays: it is a person's own. True when renamed."""
    folder = Path(folder)
    c, k = folder / "cert.pem", folder / "key.pem"
    if not (c.exists() and k.exists()) or (folder / f"{tool}-cert.pem").exists():
        return False
    try:
        from cryptography import x509
        cert = x509.load_pem_x509_certificate(c.read_bytes())
    except Exception:  # noqa: BLE001
        return False
    org = " ".join(a.value for a in cert.subject if a.oid.dotted_string in ("2.5.4.3", "2.5.4.10"))
    if cert.issuer != cert.subject or tool.lower() not in org.lower():
        return False
    os.replace(k, folder / f"{tool}-key.pem")
    os.replace(c, folder / f"{tool}-cert.pem")
    return True


def server_context(cert: dict) -> ssl.SSLContext:
    """A TLS server context for ensure_cert's certificate (TLS 1.2 at least)."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(cert["cert"], cert["key"])
    return ctx


# ---------------------------------------------------------------- Windows' firewall
# The session's rule (labt 2026.12.18.2, innot at the tester, 2026-12-17/18): on every network category, Public too
# (a rule for domain and private networks never applied on a PC whose network Windows calls Public); on a setup's
# installation, tied to its Python (pythonw.exe for the shortcuts, python.exe for `<tool> session` typed in its shell),
# whose earlier inbound rules go first: a Cancel on Windows' own question about that program adds a block rule for it,
# which wins over any allow rule. A rule for the program also keeps Windows from asking again.
PROFILES = ("Domain", "Private", "Public")


def setup_programs(executable: str | None = None, nt: bool | None = None) -> list[str]:
    """A setup's installation (<install>\\python\\pythonw.exe with <install>\\bin): its two interpreters, the ones
    the session runs on. Elsewhere [] (a pip install or a venv: a venv's python.exe only starts the base Python, so a
    rule tied to it would not match; the rule is then for the port alone). `nt`: Windows or not (tests)."""
    if not (os.name == "nt" if nt is None else nt):
        return []
    import sys
    py = Path(executable or sys.executable).parent
    if py.name.lower() != "python" or not (py.parent / "bin").is_dir():
        return []
    return [str(py / n) for n in ("pythonw.exe", "python.exe") if (py / n).exists()]


def firewall_commands(rule: str, port: int, programs=()) -> list[str]:
    """What an administrator runs (the installers do the same): earlier inbound rules for the programs, the rule of
    this name, then the rule: TCP port, inbound, on every network category, for each program (or for the port)."""
    out = [f'netsh advfirewall firewall delete rule name=all dir=in program="{p}"' for p in programs]
    if programs:
        out.append(f'netsh advfirewall firewall delete rule name="{rule}"')
    add = f'netsh advfirewall firewall add rule name="{rule}" dir=in action=allow'
    tail = f'protocol=TCP localport={int(port)} profile=any'
    out += [f'{add} program="{p}" {tail}' for p in programs] or [f'{add} {tail}']
    return out


def firewall_command(rule: str, port: int, programs=()) -> str:
    """The same as one line for a Command Prompt run as administrator (the installers add the rule themselves).
    Without programs: the rule for the port alone, as before 2026.12.18.2 but on every network category."""
    return " & ".join(firewall_commands(rule, port, programs))


def _port_in(port: int, text: str) -> bool:
    # the port as a number of its own (ls6t's audit, 3 Dec: '8643' in '18643' counted); a range "8000-9000" too
    for part in re.split(r"[,\s]+", text or ""):
        m = re.fullmatch(r"(\d+)(?:-(\d+))?", part)
        if m and int(m.group(1)) <= int(port) <= int(m.group(2) or m.group(1)):
            return True
    return False


def firewall_rules(text: str) -> list[dict]:
    """`netsh advfirewall firewall show rule ... verbose`, one dict per rule, its keys in lower case ("rule name",
    "enabled", "profiles", "localport", "program", "action", ...). [] when the text is not netsh's (or another
    language's)."""
    rules, cur = [], None
    for line in (text or "").splitlines():
        m = re.match(r"^([A-Za-z][A-Za-z ]*?):\s*(.*)$", line.strip())
        if not m:
            continue
        key, val = m.group(1).strip().lower(), m.group(2).strip()
        if key == "rule name":
            cur = {"rule name": val}
            rules.append(cur)
        elif cur is not None:
            cur[key] = val
    return rules


def current_profiles(text: str) -> list[str]:
    """`netsh advfirewall show currentprofile`: the categories of the networks this PC is on now (one heading each)."""
    found = re.findall(r"^\s*(Domain|Private|Public) Profile Settings", text or "", re.M | re.I)
    return [p for p in PROFILES if p.lower() in {f.lower() for f in found}]


def firewall_status_of(rules: list[dict], current: list[str], port: int, names, programs=()) -> dict:
    """From netsh's rules and the current categories: whether an enabled rule of these names allows the port
    ("rule"), on which categories ("profiles"), whether that covers every network the PC is on now ("covers": None
    when the categories are unknown), and the enabled block rules that win over it ("blocked": for the programs, or
    for the port)."""
    names = {n.lower() for n in names}
    fold = lambda x: str(x).replace("/", "\\").casefold()           # noqa: E731 (Windows: case ignored)
    progs = {fold(p) for p in programs}
    yes = lambda r, k, v: (r.get(k) or "").lower() == v                                          # noqa: E731
    allow = [r for r in rules if r["rule name"].lower() in names and yes(r, "enabled", "yes")
             and yes(r, "action", "allow") and _port_in(port, r.get("localport", ""))]
    prof = set()
    for r in allow:
        v = (r.get("profiles") or "").lower()
        prof |= set(PROFILES) if v == "any" else {p for p in PROFILES if p.lower() in v}

    def wins(r):                        # an enabled block rule for one of the programs, or for the port (any program)
        if not (yes(r, "enabled", "yes") and yes(r, "action", "block")):
            return False
        prog = r.get("program", "")
        if prog and prog.lower() != "any":
            return fold(prog) in progs
        return _port_in(port, r.get("localport", ""))
    blocked = sorted({r["rule name"] for r in rules if wins(r)})
    return {"rule": bool(allow), "profiles": [p for p in PROFILES if p in prof], "current": list(current),
            "covers": (set(current) <= prof) if current else None, "blocked": blocked}


def _netsh(*args: str) -> str | None:
    try:
        r = subprocess.run(["netsh", *args], capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


def firewall_status(port: int, names, programs=()) -> dict | None:
    """Windows: firewall_status_of this PC's inbound rules and networks (None: not Windows, or netsh's words not
    read)."""
    if os.name != "nt":
        return None
    rules = firewall_rules(_netsh("advfirewall", "firewall", "show", "rule", "name=all", "dir=in", "verbose") or "")
    if not rules:
        return None
    return firewall_status_of(rules, current_profiles(_netsh("advfirewall", "show", "currentprofile") or ""),
                              port, names, programs)


def firewall_problem(st: dict | None) -> str:
    """What stops users' chats, in words ("" when nothing seen, or unknown)."""
    if not st:
        return ""
    if st["blocked"]:
        return "a block rule wins over the port's rule: " + ", ".join(st["blocked"])
    if not st["rule"]:
        return "no firewall rule allows the port"
    if st["covers"] is False:
        return (f"the firewall rule allows the port on {', '.join(st['profiles']) or 'no'} networks, and this PC is "
                f"on a {', '.join(st['current'])} network")
    return ""


def firewall_rule_present(port: int, rules: tuple[str, ...], programs=()) -> bool | None:
    """Windows: whether an inbound rule of these names allows the port on the networks this PC is on now, with no
    block rule winning over it (None: cannot tell, or not Windows). Before 2026.12.18.2 a rule for domain and
    private networks counted on a Public network too (innot's tester)."""
    if os.name != "nt":
        return None
    st = firewall_status(port, rules, programs)
    if st is not None:
        return not firewall_problem(st)
    for name in rules:                  # netsh's words not read (another language): the rule's name and port only
        try:
            r = subprocess.run(["netsh", "advfirewall", "firewall", "show", "rule", f"name={name}"],
                               capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.SubprocessError):
            return None
        if r.returncode == 0 and re.search(rf"(?<!\d){int(port)}(?!\d)", r.stdout or ""):
            return True
    return False
