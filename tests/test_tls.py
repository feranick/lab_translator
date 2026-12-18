"""labt.tls: the certificate made, kept, made again; fingerprints; a server that serves it."""
import datetime as dt
import socket
import ssl
import threading
from pathlib import Path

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


def _rule(name, profiles="Domain,Private,Public", port="8933", program=None, action="Allow", enabled="Yes",
          protocol="TCP"):
    # `netsh advfirewall firewall show rule name=all dir=in verbose`, one rule as Windows prints it
    return "\n".join(["", f"Rule Name:                            {name}", "-" * 70,
                      "Description:                          ", f"Enabled:                              {enabled}",
                      "Direction:                            In", f"Profiles:                             {profiles}",
                      "Grouping:                             ", "LocalIP:                              Any",
                      "RemoteIP:                             Any", f"Protocol:                             {protocol}",
                      f"LocalPort:                            {port}", "RemotePort:                           Any",
                      "Edge traversal:                       No"]
                     + ([f"Program:                              {program}"] if program else [])
                     + ["InterfaceTypes:                       Any", "Security:                             NotRequired",
                        "Rule source:                          Local Setting",
                        f"Action:                               {action}", ""])


PW = r"D:\innot\python\pythonw.exe"
PUBLIC = "\nPublic Profile Settings: \n" + "-" * 70 + "\nState                                 ON\nOk.\n"


def test_the_firewall_rule_on_the_network_the_pc_is_on():
    """innot's tester, 2026-12-17/18 (labt 2026.12.18.2): its network is Public, and the setup's rule was for domain
    and private networks; Windows' question about pythonw.exe, cancelled, added a block rule for it."""
    assert tls.current_profiles(PUBLIC) == ["Public"]
    assert tls.current_profiles("Domain Profile Settings:\nx\nPrivate Profile Settings:\n") == ["Domain", "Private"]
    names = ("innot session",)
    old = tls.firewall_rules(_rule("innot session", "Domain,Private") + _rule("Core Networking", port="Any") + "Ok.\n")
    assert [r["rule name"] for r in old] == ["innot session", "Core Networking"]
    st = tls.firewall_status_of(old, ["Public"], 8933, names, [PW])
    assert st == {"rule": True, "profiles": ["Domain", "Private"], "current": ["Public"], "covers": False,
                  "blocked": []}
    assert tls.firewall_problem(st) == ("the firewall rule allows the port on Domain, Private networks, and this PC "
                                        "is on a Public network")
    new = tls.firewall_rules(_rule("innot session", program=PW))
    assert tls.firewall_problem(tls.firewall_status_of(new, ["Public"], 8933, names, [PW])) == ""
    assert tls.firewall_status_of(new, [], 8933, names, [PW])["covers"] is None          # categories unread
    cancelled = new + tls.firewall_rules(_rule("pythonw.exe", "Public", "Any", PW.upper(), "Block", protocol="UDP"))
    assert tls.firewall_problem(tls.firewall_status_of(cancelled, ["Public"], 8933, names, [PW])) == (
        "a block rule wins over the port's rule: pythonw.exe")
    other = new + tls.firewall_rules(_rule("x", "Public", "Any", r"C:\x.exe", "Block")
                                     + _rule("y", port="18933", action="Block")
                                     + _rule("z", action="Block", enabled="No"))
    assert tls.firewall_status_of(other, ["Public"], 8933, names, [PW])["blocked"] == []
    assert tls.firewall_status_of(new + tls.firewall_rules(_rule("w", port="8900-8999", action="Block")),
                                  ["Domain"], 8933, names, [PW])["blocked"] == ["w"]
    assert tls.firewall_problem(tls.firewall_status_of(old, ["Domain"], 18933, names)) == (
        "no firewall rule allows the port")
    assert tls.firewall_rules("Nom de la règle: x\n") == [] and tls.firewall_problem(None) == ""


def test_the_firewall_commands_and_the_template_s_setup_agree():
    """The setup's section adds what an administrator would type from the admin page: earlier inbound rules for the
    setup's Python, the rule of that name, then the rule for each interpreter on every network category."""
    progs = [r"$INSTDIR\python\pythonw.exe", r"$INSTDIR\python\python.exe"]
    cmds = tls.firewall_commands("{{ tool }} session", 8933, progs)
    assert cmds[0] == f'netsh advfirewall firewall delete rule name=all dir=in program="{progs[0]}"'
    assert all("profile=any" in c for c in cmds[3:]) and len(cmds) == 5
    assert tls.firewall_command("x", 1, progs) == " & ".join(tls.firewall_commands("x", 1, progs))
    assert tls.firewall_commands("x", 1) == ['netsh advfirewall firewall add rule name="x" dir=in action=allow '
                                             'protocol=TCP localport=1 profile=any']
    nsi = (Path(__file__).parents[1] / "template" / "project" / "installer" / "{{ tool }}.nsi.jinja").read_text(
        encoding="utf-8")
    section = nsi[nsi.index("SecFirewall\n"):nsi.index("SectionEnd", nsi.index("SecFirewall\n"))]
    found = [ln.split("'")[1] for ln in section.splitlines() if "nsExec::ExecToLog" in ln]
    assert found == [c.replace("8933", "{{ port }}") for c in cmds]
    assert "domain,private" not in nsi


def test_setup_programs(tmp_path):
    inst = tmp_path / "innot"
    (inst / "bin").mkdir(parents=True)
    (inst / "python").mkdir()
    for n in ("pythonw.exe", "python.exe"):
        (inst / "python" / n).write_text("", encoding="utf-8")
    assert tls.setup_programs(str(inst / "python" / "python.exe"), nt=True) == [str(inst / "python" / n)
                                                                               for n in ("pythonw.exe", "python.exe")]
    assert tls.setup_programs(str(tmp_path / "venv" / "Scripts" / "python.exe"), nt=True) == []
    assert tls.setup_programs(str(inst / "python" / "python.exe"), nt=False) == []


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


def test_names_are_kept_and_a_slow_lookup_is_cut_short(monkeypatch):
    """macOS runners: a lookup of the PC's own name takes 5 s; labt asks for the names on every status and line."""
    import socket
    import time
    calls = []

    def slow_fqdn(*a):
        calls.append(1)
        time.sleep(2)
        return "slow.example"
    monkeypatch.setattr(socket, "getfqdn", slow_fqdn)
    monkeypatch.setattr(tls, "LOOKUP_S", 0.2)
    t = time.monotonic()
    a = tls.names(fresh=True)
    assert time.monotonic() - t < 1.5                     # cut short, the host name in its place
    assert a["fqdn"] == a["hostname"] and "127.0.0.1" in a["ips"]
    t = time.monotonic()
    b = tls.names()
    assert time.monotonic() - t < 0.05 and b == a and len(calls) == 1      # kept: no second lookup
    b["ips"].append("10.9.9.9")
    assert "10.9.9.9" not in tls.names()["ips"]           # a copy: callers can't change the kept names
