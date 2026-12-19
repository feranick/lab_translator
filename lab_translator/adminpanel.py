"""adminpanel.py: the facility's admin page: `<tool> admin` on the PC (an elevated console), or `<tool> admin --ssh
admin@pc` on the admin's own computer (fed over one SSH connection by `<tool> admin-feed` on the PC; nothing new
listens on the PC). The merge of ls6t's and phnt's (phnt's page, with ls6t's "For users" section), for any instrument.

Who: an elevated Administrator changes everything; an account in the policy's admins that is not elevated sees the
page read-only; everybody else is refused ("ask the instrument's admin"). With no facility folder the page says to run
`<tool> admin init`.

Sections: Limits (each next to the instrument's own maximum), Defaults (accounts without a row), Users (every account
the policy lists or that ran a request; an admin's row says so), Admins, Session (the one now; End this session, also
its request), Usage (filters, the translator's own columns, CSV), For users (this PC's session address and certificate
fingerprint, the firewall rule), Changes (the policy log). Every change is validated, written atomically, logged, and
applies at once (each call reads the policy).

The page is served on 127.0.0.1 with a random key in its address; the Host must be a loopback name, and a POST needs
the header X-<Tool> and a same-host Origin (web).
"""
from __future__ import annotations

import copy
import json
import re
import secrets
import subprocess
import sys
import threading
import time
from urllib.parse import parse_qs, urlsplit

from . import __version__, store, tls, web
from .facility import ASK, Facility, current_user, norm
from .sessions import Files

DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
CLIENT = "https://github.com/feranick/lab_translator/releases/latest"


class Refused(Exception):
    pass


# ---------------------------------------------------------------- the data, on the PC
class Local:
    """What the page shows and changes, read from this PC's facility folder."""
    where = "this PC"
    FOR_USERS_TTL_S = 60.0

    def __init__(self, fac: Facility):
        self.fac, self.inst, self.files = fac, fac.inst, Files(fac)
        self._for_users_cache = None

    def who(self) -> dict:
        t, user = self.inst.tool, current_user()
        if not self.fac.active():
            return {"ok": False, "user": user,
                    "why": f"this PC has no facility folder yet: run `{t} admin init` in a console run as "
                           "Administrator (it makes the facility folder and a first policy)"}
        if self.fac.forced_user():
            return {"ok": False, "user": user, "why": f"this {t} acts as a facility user ({self.inst.prefix}_ACCESS="
                                                      "user): the admin page is for the instrument's admins"}
        if self.fac.is_windows_admin():
            return {"ok": True, "user": user, "write": True}
        pol, _ = self.fac.load_policy()
        if pol and norm(user) in {norm(a) for a in pol.get("admins", [])}:
            return {"ok": True, "user": user, "write": False,
                    "note": "read-only: changes need this page opened from a console run as Administrator"}
        return {"ok": False, "user": user, "why": f"the admin page is for the instrument's admins: {ASK}"}

    def for_users(self) -> dict | None:
        """This PC's session address and certificate (ls6t's section), if a certificate was made (admin init). The
        address is the admin's (the policy's `address`), else the one labt picks (`auto`); `in_cert`: whether the
        certificate lists it (clients that check names)."""
        d = self.fac.tls_dir()
        made = list(d.glob("*cert.pem")) if d.exists() else []
        if not made:
            self._for_users_cache = None
            return None
        cert = made[0]
        given = self.fac.address()
        try:
            st = cert.stat()
            sig = (str(cert), st.st_mtime_ns, st.st_size, self.inst.port, given)
        except OSError:
            return None
        now = time.monotonic()
        cached = self._for_users_cache
        if cached is not None and cached[0] == sig and now - cached[1] < self.FOR_USERS_TTL_S:
            return dict(cached[2])
        try:
            pem = cert.read_bytes()
            fp = tls.fingerprint_of(pem)
            info = tls.cert_info(pem) or {}
        except Exception:  # noqa: BLE001
            return None
        port = self.inst.port
        rules = (f"{self.inst.tool} session",)
        host = tls.line_host(None, given)
        res = {"address": f"{tls.url_host(host)}:{port}", "host": host, "given": given or "",
               "auto": tls.line_host(), "in_cert": host in (info.get("dns") or []) + (info.get("ips") or []),
               "fingerprint": tls.short_fingerprint(fp),
               "fingerprint_full": fp, "client": CLIENT}
        # its end, and whether it should be made again (labt 2026.12.19.5): a user's session cannot renew it (tls\ is
        # read-only for users) and serves it as it is; Save, here, makes it again (users then pair again). A person's
        # own certificate (cert.pem) is theirs to renew.
        end = info.get("not_after")
        res["not_after"] = f"{end:%Y-%m-%d}" if end else ""
        res["renew"] = ""
        if end and cert.name != "cert.pem":
            nm = tls.names()
            dns, ips = list(nm["dns"]), list(nm["ips"])
            tls._extra_names(dns, ips, [given] if given else None)
            res["renew"] = tls.renewal_reason(info, dns, ips) or ""
        # the rule on the networks this PC is on now, no block rule winning (labt 2026.12.18.2: a rule for domain
        # and private networks used to count on innot's Public network); netsh's words unread: the old check
        progs = tls.setup_programs()
        st = tls.firewall_status(port, rules, progs)
        res["firewall"] = (not tls.firewall_problem(st)) if st is not None else tls.firewall_rule_present(port, rules)
        res["firewall_note"] = tls.firewall_problem(st) or "no firewall rule allows the port"
        res["firewall_command"] = tls.firewall_command(rules[0], port, progs)
        self._for_users_cache = (sig, now, res)
        return dict(res)

    def state(self, since: str = "", until: str = "", user: str = "") -> dict:
        w = self.who()
        if not w["ok"]:
            return {"who": w}
        fac = self.fac
        prof = self.inst.profile()
        pol, why = fac.load_policy(prof)
        raw = pol if pol is not None else store.read_json(fac.policy_path())
        allu = fac.read_usage()
        want = norm(user) if user else None
        usage = [r for r in allu if (not want or norm(r.get("user")) == want)
                 and (not since or str(r.get("start") or "")[:10] >= since)
                 and (not until or str(r.get("start") or "")[:10] <= until)]
        last, count = {}, {}
        for r in allu:
            k = norm(r.get("user"))
            if r.get("type") == "request":
                count[k] = count.get(k, 0) + 1
            last.setdefault(k, r.get("end") or r.get("start"))
        p = pol or raw or fac.default_policy(prof)
        admins = {norm(a) for a in p.get("admins", [])}
        names = {norm(a): a for a in p.get("admins", [])}                     # every admin is listed, said so
        names.update({norm(u): u for u in (p.get("users") or {})})
        for r in allu:
            if r.get("user"):
                names.setdefault(norm(r.get("user")), r.get("user"))
        known = {norm(e["user"]): e for e in fac.known_users(p)}    # with the accounts seen at a session's start
        for k, e in known.items():
            names.setdefault(k, e["user"])
        users = []
        for k, name in sorted(names.items()):
            row = (p.get("users") or {}).get(name)
            eff = fac.effective(p, name, prof)
            kn = known.get(k) or {}
            users.append({"user": name, "row": row, "own": row is not None, "admin": k in admins,
                          "effective": {x: eff.get(x) for x in ("allowed", "kinds", "unsupervised",
                                                                "session_hours_max", "limits")},
                          "last_use": last.get(k), "requests": count.get(k, 0),
                          **{x: kn.get(x) for x in ("first_seen", "last_seen", "sessions", "refused",
                                                    "last_refused")},
                          "new": bool(kn.get("new")) and k not in admins})
        return {"who": w, "version": __version__, "tool": self.inst.tool, "tool_version": self.inst.version,
                "title": self.inst.title, "facility": str(fac.folder()), "policy": p,
                "policy_errors": why if pol is None else [], "instrument_max": fac.instrument_max(prof),
                "labels": {x.key: [x.label, x.unit] for x in self.inst.limits}, "kinds": list(self.inst.kinds),
                "usage_columns": list(self.inst.usage_columns), "users": users, "usage": usage[:500],
                "users_reviewed": fac.users_reviewed(),
                "usage_total": len(usage), "changes": fac.policy_log(100), "session": self.files.current(),
                "for_users": self.for_users(), "where": self.where}

    def _need_write(self):
        w = self.who()
        if not w["ok"] or not w.get("write"):
            raise Refused(w.get("why") or w.get("note") or f"read-only: {ASK}")

    def act(self, op: str, a: dict) -> dict:
        self._need_write()
        self._for_users_cache = None
        fac = self.fac
        prof = self.inst.profile()
        pol, _ = fac.load_policy(prof)
        pol = copy.deepcopy(pol or store.read_json(fac.policy_path()) or fac.default_policy(prof))
        if op == "set_limits":
            pol["limits"] = {k: v for k, v in (a.get("limits") or {}).items() if v not in (None, "")}
            change = f"limits: {json.dumps(pol['limits'])}"
        elif op == "set_defaults":
            pol["defaults"] = {k: v for k, v in (a.get("defaults") or {}).items() if v not in (None, "")}
            change = f"defaults: {json.dumps(pol['defaults'])}"
        elif op == "set_user":
            u = str(a.get("user") or "").strip()
            if not u:
                raise ValueError("give the account as DOMAIN\\user")
            row = {k: v for k, v in (a.get("row") or {}).items() if v not in (None, "")}
            if isinstance(row.get("limits"), dict):
                row["limits"] = {k: v for k, v in row["limits"].items() if v not in (None, "")}
                if not row["limits"]:
                    row.pop("limits")
            users = pol.setdefault("users", {})
            for k in [k for k in users if norm(k) == norm(u)]:
                del users[k]
            users[u] = row
            change = f"user {u}: {json.dumps(row)}"
        elif op == "row_from_defaults":
            u = str(a.get("user") or "").strip()
            if not u:
                raise ValueError("give the account as DOMAIN\\user")
            users = pol.setdefault("users", {})
            if any(norm(k) == norm(u) for k in users):
                raise ValueError(f"{u} has its own row already: edit it")
            users[u] = copy.deepcopy(pol.get("defaults") or {})
            change = f"user {u}: its own row, from the defaults: {json.dumps(users[u])}"
        elif op == "mark_reviewed":
            t = fac.mark_users_reviewed(current_user())
            return {"ok": True, "change": f"accounts marked reviewed at {t}"}
        elif op == "remove_user":
            u = str(a.get("user") or "")
            users = pol.setdefault("users", {})
            for k in [k for k in users if norm(k) == norm(u)]:
                del users[k]
            change = f"user {u}: its own settings removed (the defaults apply)"
        elif op == "set_address":
            from .facility import address_problem
            addr = str(a.get("address") or "").strip()
            why = address_problem(addr)
            if why:
                raise ValueError(why)
            if addr:
                pol["address"] = addr
            else:
                pol.pop("address", None)
            change = f"address users reach this PC at: {addr or '(this PC picks it)'}"
            fac.save_policy(pol, change, prof)
            note = ""
            try:                                             # the certificate lists it now: the fingerprint shown is
                c = tls.ensure_cert(fac.tls_dir(), self.inst.tool,   # the one users' lines will carry
                                    extra=[fac.address()] if fac.address() else None)
                if c.get("own") and fac.address() and fac.address() not in c["dns"] + c["ips"]:
                    note = f"; your own certificate (cert.pem) does not list {fac.address()}"
                elif c.get("made"):
                    note = "; the session's certificate was made again with it (a new fingerprint: every user pairs again)"
            except Exception as e:  # noqa: BLE001
                note = f"; the certificate was not made again ({type(e).__name__}: {e}): Save again as an administrator (elevated)"
            self._for_users_cache = None
            return {"ok": True, "change": change + note}
        elif op == "set_admins":
            pol["admins"] = [x.strip() for x in a.get("admins") or [] if str(x).strip()]
            change = f"admins: {', '.join(pol['admins'])}"
        elif op == "end_session":
            r = self.files.request_end(current_user(), bool(a.get("stop_request")))
            if not r.get("ok"):
                return r
            store.append_jsonl(fac.policy_log_path(), {
                "time": time.strftime("%Y-%m-%dT%H:%M:%S"), "by": current_user(),
                "change": f"ended the session of {r['ending']}" + (" and its running request" if a.get("stop_request")
                                                                    else "")})
            return {"ok": True, "note": "the session ends within a second or two"}
        else:
            raise ValueError(f"unknown change {op!r}")
        fac.save_policy(pol, change, prof)
        return {"ok": True, "change": change}

    def csv(self, since: str = "", until: str = "", user: str = "") -> str:
        w = self.who()
        if not w["ok"]:
            raise Refused(w["why"])
        return self.fac.usage_csv(self.fac.read_usage(since or None, until or None, user or None))


# ---------------------------------------------------------------- the same, over SSH
def feed(src: Local, inp=None, out=None) -> int:
    """`<tool> admin-feed` on the PC: JSON requests on stdin, one answer line each on stdout."""
    inp, out = inp or sys.stdin, out or sys.stdout
    src.where = "the PC, over SSH"
    for line in inp:
        line = line.strip()
        if not line:
            continue
        q: dict = {}
        try:
            q = json.loads(line)
            op = q.get("op")
            if op == "state":
                res = src.state(q.get("since", ""), q.get("until", ""), q.get("user", ""))
            elif op == "csv":
                res = src.csv(q.get("since", ""), q.get("until", ""), q.get("user", ""))
            elif op == "act":
                res = src.act(q.get("change"), q.get("args") or {})
            else:
                raise ValueError(f"unknown {op!r}")
            ans = {"id": q.get("id"), "ok": True, "result": res}
        except (Refused, PermissionError) as e:
            ans = {"id": q.get("id") if isinstance(q, dict) else None, "ok": False, "refused": str(e)}
        except Exception as e:  # noqa: BLE001
            ans = {"id": q.get("id") if isinstance(q, dict) else None, "ok": False, "error": f"{type(e).__name__}: {e}"}
        out.write(json.dumps(ans, default=str) + "\n")
        out.flush()
    return 0


class Ssh:
    """The page's data from the PC through `ssh -T <dest> <tool> admin-feed` (one connection, kept)."""

    def __init__(self, dest: str, remote):
        self.where = f"{dest}, over SSH"
        cmd = remote if isinstance(remote, list) else ["ssh", "-T", "-x", "-o", "ServerAliveInterval=30", dest, remote]
        self.p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  text=True, bufsize=1,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        threading.Thread(target=self._drain, daemon=True).start()     # stderr must not fill and block ssh
        self.lock = threading.Lock()
        self.n = 0

    def _drain(self):
        for _ in self.p.stderr:
            pass

    def _ask(self, q: dict):
        with self.lock:
            self.n += 1
            q["id"] = self.n
            self.p.stdin.write(json.dumps(q) + "\n")
            self.p.stdin.flush()
            line = self.p.stdout.readline()
        if not line:
            raise RuntimeError("the SSH connection to the PC ended")
        a = json.loads(line)
        if a.get("refused"):
            raise Refused(a["refused"])
        if not a.get("ok"):
            raise RuntimeError(a.get("error"))
        return a["result"]

    def state(self, since="", until="", user=""):
        return self._ask({"op": "state", "since": since, "until": until, "user": user})

    def csv(self, since="", until="", user=""):
        return self._ask({"op": "csv", "since": since, "until": until, "user": user})

    def act(self, op, a):
        return self._ask({"op": "act", "change": op, "args": a})

    def close(self):
        try:
            self.p.stdin.close()
            self.p.wait(5)
        except Exception:  # noqa: BLE001
            self.p.kill()


# ---------------------------------------------------------------- the page
class Handler(web.Handler):
    def do_GET(self):
        srv = self.server
        if not self.local_ok(srv.key, srv.server_address[1]):
            return
        u = urlsplit(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        f = {k: q.get(k, "") for k in ("since", "until", "user")}
        for k in ("since", "until"):
            if f[k] and not DATE.match(f[k]):
                return self.send_json(400, {"ok": False, "error": f"{k}: YYYY-MM-DD"})
        try:
            if u.path == "/":
                return self.send_body(200, srv.page.encode("utf-8"), "text/html; charset=utf-8")
            if u.path == "/state":
                return self.send_json(200, srv.src.state(**f))
            if u.path == "/usage.csv":
                name = f"{srv.tool}_usage" + "".join(f"_{f[k]}" for k in ("since", "until") if f[k]) + ".csv"
                return self.send_body(200, srv.src.csv(**f).encode("utf-8"), "text/csv; charset=utf-8",
                                      {"Content-Disposition": f'attachment; filename="{name}"'})
        except Refused as e:
            return self.send_json(403, {"ok": False, "refused": str(e)})
        except Exception as e:  # noqa: BLE001
            return self.send_json(500, {"ok": False, "error": f"{type(e).__name__}: {e}"})
        self.send_body(404, b"not found", "text/plain")

    def do_POST(self):
        srv = self.server
        if not self.local_ok(srv.key, srv.server_address[1]) or not self.post_ok():
            return
        body = self.read_json()
        if body is None:
            return
        if urlsplit(self.path).path != "/act":
            return self.send_body(404, b"not found", "text/plain")
        try:
            return self.send_json(200, srv.src.act(str(body.get("change")), body.get("args") or {}))
        except (Refused, PermissionError) as e:
            return self.send_json(403, {"ok": False, "refused": str(e)})
        except ValueError as e:
            return self.send_json(400, {"ok": False, "error": str(e)})
        except Exception as e:  # noqa: BLE001
            return self.send_json(500, {"ok": False, "error": f"{type(e).__name__}: {e}"})


def make_server(src, tool: str, title: str, port: int = 0) -> web.LocalServer:
    hdr = tool[:1].upper() + tool[1:]
    handler = type("AdminHandler", (Handler,), {"tool": hdr, "server_version": f"{tool}-admin"})
    httpd = web.LocalServer(("127.0.0.1", port), handler)
    httpd.daemon_threads = True
    httpd.src, httpd.tool = src, tool
    httpd.key = secrets.token_urlsafe(18)
    httpd.page = PAGE.replace("__KEY__", httpd.key).replace("__TOOL__", tool).replace("__HDR__", hdr).replace(
        "__TITLE__", title)
    httpd.url = f"http://127.0.0.1:{httpd.server_address[1]}/?k={httpd.key}"
    return httpd


def main(fac: Facility, ssh: str | None = None, port: int = 0, open_browser: bool = True, remote=None) -> int:
    """`<tool> admin [--ssh USER@PC]`: the page in this computer's browser."""
    t = fac.inst.tool
    src = Ssh(ssh, remote or f"{t} admin-feed") if ssh else Local(fac)
    httpd = None
    try:
        if not ssh:
            w = src.who()
            if not w["ok"]:
                print(w["why"], flush=True)
                return 2
        httpd = make_server(src, t, fac.inst.title, port)
        print(f"{t} admin page: {httpd.url}\n(this window keeps it running: close it, or Ctrl+C, to stop)", flush=True)
        if open_browser:
            try:
                import webbrowser
                webbrowser.open(httpd.url)
            except Exception:  # noqa: BLE001
                pass
        try:
            httpd.serve_forever(poll_interval=0.5)
        except KeyboardInterrupt:
            pass
    finally:
        if httpd is not None:
            httpd.server_close()
        if hasattr(src, "close"):
            src.close()
    return 0


PAGE = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>__TOOL__ admin</title>
<style>
:root{color-scheme:light dark;--bg:light-dark(#f6f5f2,#141518);--ink:light-dark(#1c1d20,#e8e6e1);--mute:light-dark(#62605b,#a29d96);
--line:light-dark(#d8d3cb,#2c2d31);--acc:#2d6cdf;--bad:#c2410c;--card:light-dark(#fff,#1b1c20)}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.45 system-ui,-apple-system,Segoe UI,sans-serif}
header{padding:16px 22px 6px}h1{margin:0;font-size:24px}h2{font-size:17px;margin:0 0 8px}
.sub{color:var(--mute);margin:2px 0}main{padding:8px 22px 30px;display:grid;gap:14px;max-width:1200px}
section{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:14px 16px}
table{border-collapse:collapse;width:100%}td,th{border-bottom:1px solid var(--line);padding:5px 6px;text-align:left;vertical-align:top}
th{font-weight:600;color:var(--mute);font-size:13px}td.n{text-align:right;font-variant-numeric:tabular-nums}
input,select,textarea,button{font:inherit}input[type=number]{width:7em}input[type=text]{width:16em}textarea{width:100%;min-height:4em}
button{min-height:34px;padding:0 12px;border:1px solid var(--line);border-radius:6px;background:var(--card);color:var(--ink);cursor:pointer}
button.p{background:var(--acc);border-color:var(--acc);color:#fff}button:disabled{opacity:.5;cursor:default}
.msg{min-height:1.4em;color:var(--mute)}.err{color:var(--bad)}.tag{font-size:12px;color:var(--mute)}
.kinds label{margin-right:10px;white-space:nowrap}.scroll{overflow-x:auto}
</style></head><body>
<header><h1>__TOOL__ admin: __TITLE__</h1><p class="sub" id="who">…</p></header>
<main id="main"><section><p>Loading…</p></section></main>
<script>
{
const KEY="__KEY__", $=id=>document.getElementById(id);
const esc=s=>String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
let S=null, F={since:"",until:"",user:""}, edit=null;
async function load(){
  const q=new URLSearchParams({k:KEY,...F});
  const r=await fetch("/state?"+q,{cache:"no-store"}); S=await r.json(); render();
}
async function act(change,args){
  const r=await fetch("/act?k="+KEY,{method:"POST",headers:{"Content-Type":"application/json","X-__HDR__":"1"},body:JSON.stringify({change,args})});
  const a=await r.json(); const m=$("msg");
  if(a.ok){m.className="msg";m.textContent="saved: "+(a.change||a.note||"");edit=null;await load();}
  else{m.className="msg err";m.textContent=a.refused||a.error||"refused";}
}
const num=v=>v===""||v==null?null:Number(v);
const caps=row=>{const l=(row&&row.limits)||{};return Object.keys(l).map(k=>`${(S.labels[k]||[k])[0]} ${l[k]}${(S.labels[k]||[0,""])[1]?" "+S.labels[k][1]:""}`).join("; ")||"";};
function kindsBox(id,sel){return `<span class="kinds" id="${id}">`+S.kinds.map(k=>`<label><input type="checkbox" value="${k}" ${sel&&sel.includes(k)?"checked":""}> ${k}</label>`).join("")+"</span>";}
const kindsOf=id=>[...document.querySelectorAll("#"+id+" input:checked")].map(x=>x.value);
function render(){
  const w=S.who||{};
  $("who").textContent = w.ok ? `${w.user} · ${w.write?"can change the policy":"read-only"} · ${S.facility} · ${S.where} · __TOOL__ ${S.tool_version} · labt ${S.version}` : "";
  if(!w.ok){$("main").innerHTML=`<section><p class="err">${esc(w.why)}</p></section>`;return;}
  const P=S.policy, ro=!w.write?"disabled":"", L=S.labels, M=S.instrument_max;
  let h=`<section><div class="msg" id="msg">${w.note?esc(w.note):""}</div>`+
    (S.policy_errors.length?`<p class="err">The policy is not valid, so every user request is refused: ${esc(S.policy_errors.join("; "))}</p>`:"")+`</section>`;
  h+=`<section><h2>Limits</h2><p class="tag">For every facility user; never above the instrument's own (its profile's limits, which a person reviewed).</p><table><tr><th>Limit</th><th>Facility</th><th>Instrument's own</th></tr>`+
    Object.keys(L).map(k=>`<tr><td>${esc(L[k][0])}${L[k][1]?" ("+L[k][1]+")":""}</td><td><input type="number" step="any" id="lim_${k}" value="${P.limits?.[k]??""}" ${ro}></td><td class="n">${M[k]??""}</td></tr>`).join("")+
    `</table><button class="p" id="saveLim" ${ro}>Save limits</button></section>`;
  const D=P.defaults||{};
  h+=`<section><h2>Defaults</h2><p class="tag">For an account without a row of its own.</p>
   <p><label><input type="checkbox" id="d_allowed" ${D.allowed?"checked":""} ${ro}> allowed</label>
   <label><input type="checkbox" id="d_unsup" ${D.unsupervised?"checked":""} ${ro}> unsupervised runs</label>
   · longest request <input type="number" step="any" id="d_req" value="${D.request_hours_max??""}" ${ro}> h
   · longest session <input type="number" step="any" id="d_sess" value="${D.session_hours_max??""}" ${ro}> h</p>
   <p>Kinds: ${kindsBox("d_kinds",D.kinds||[])}</p><button class="p" id="saveDef" ${ro}>Save defaults</button></section>`;
  // every account that started a session, allowed or refused, as soon as it did (labt 2026.12.15.4): the PC's log-on is
  // the check, the defaults let accounts in, and an admin sees each new one here and overrides it if needed
  const nNew=S.users.filter(u=>u.new).length;
  h+=`<section><h2>Users</h2><p class="tag">Every account that started a session here, allowed or refused, and every account with its own row. Accounts without a row use the defaults.
    ${nNew?`<b>${nNew} new</b> since the accounts were last marked reviewed${S.users_reviewed?" ("+esc(S.users_reviewed)+")":""}.`:(S.users_reviewed?"Reviewed "+esc(S.users_reviewed)+".":"")}
    ${w.write?` <button id="markRev">Mark all reviewed</button>`:""}</p>
    <div class="scroll"><table><tr><th>Account</th><th>Allowed</th><th>Kinds</th><th>Unsup.</th><th>Request / session h</th><th>Own caps</th><th>Contact</th><th>First seen</th><th>Last seen</th><th>Sessions</th><th>Last use</th><th>Requests</th><th></th></tr>`+
    S.users.map((u,i)=>{const e=u.effective;const A=u.admin;
    // an admin is not limited by the policy: its row says so, instead of the defaults' "Allowed: no" (2026-12-04, U2)
    // and its own row, when it has one: it applies with --access user, or if it stops being an admin (2026-12-04, U2
    // on the Pure: the row's kinds and cap were not shown anywhere but in Edit)
    const own=u.own?`; its own row (used with --access user, or if it stops being an admin): ${e.allowed?"allowed":"<b>not allowed</b>"}, ${esc((e.kinds||[]).join(", ")||"no kinds")}, own caps ${esc(caps(u.row))}`:"";
    const note=A?`<br><span class="tag">admin: every tool, the instrument's own limits${own}</span>`:"";
    const fresh=u.new?' <b class="tag">new</b>':"";
    const refused=u.refused?`<br><span class="err">refused ${u.refused} time${u.refused>1?"s":""}${u.last_refused?": "+esc(u.last_refused.why)+" ("+esc(u.last_refused.time)+")":""}</span>`:"";
    return `<tr><td>${esc(u.user)}${fresh}${(u.own||A)?"":' <span class="tag">(defaults)</span>'}${note}${refused}</td>
    <td>${A?"<b>admin</b>":(e.allowed?"yes":"no")}</td><td>${A?"every kind":esc((e.kinds||[]).join(", "))}</td><td>${A?"yes":(e.unsupervised?"yes":"no")}</td>
    <td class="n">${A?"&ndash; / 12+":`${e.limits.request_hours_max??""} / ${e.session_hours_max??""}`}</td><td>${A?"the instrument's":esc(caps(u.row))}</td>
    <td>${esc(u.row?.name||"")} ${esc(u.row?.email||"")}</td><td>${esc(u.first_seen||"")}</td><td>${esc(u.last_seen||"")}</td><td class="n">${u.sessions??""}</td><td>${esc(u.last_use||"")}</td><td class="n">${u.requests}</td>
    <td><button data-edit="${i}" ${ro}>Edit</button>${(!u.own&&!A)?` <button data-fromdef="${i}" ${ro} title="A row of its own, starting from the defaults">Own row</button>`:""}</td></tr>`}).join("")+`</table></div>
    <p><input type="text" id="newUser" placeholder="DOMAIN\\user" ${ro}> <button id="addUser" ${ro}>Add an account</button></p><div id="editor"></div></section>`;
  h+=`<section><h2>Admins</h2><p class="tag">One account per line: every tool, the instrument's own limits.</p><textarea id="admins" ${ro}>${esc((P.admins||[]).join("\n"))}</textarea><button class="p" id="saveAdm" ${ro}>Save admins</button></section>`;
  const se=S.session;
  h+=`<section><h2>Session</h2>`+(se?`<p>${esc(se.display||se.user)} since ${esc(se.since||se.started)} until ${esc(se.until||"")}; ${se.paired?"a chat is paired":"no chat paired"}; request ${esc(se.request||"none")}</p>
     <p><label><input type="checkbox" id="stopReq" ${ro}> Also stop the request that is running</label> <button id="endSess" ${ro}>End this session</button></p>`:`<p class="tag">No session runs.</p>`)+`</section>`;
  h+=`<section><h2>Usage</h2><p>From <input type="date" id="u_since" value="${F.since}"> to <input type="date" id="u_until" value="${F.until}">
    account <input type="text" id="u_user" value="${esc(F.user)}"> <button id="filt">Show</button> <a href="/usage.csv?${new URLSearchParams({k:KEY,...F})}">Download CSV</a></p>
    <div class="scroll"><table><tr><th>Type</th><th>Account</th><th>Request</th><th>Start</th><th>End</th><th>Min</th><th>Acquisition s</th>${S.usage_columns.map(c=>`<th>${esc(c)}</th>`).join("")}<th>Kinds</th><th>Outcome</th></tr>`+
    S.usage.map(r=>`<tr><td>${esc(r.type)}</td><td>${esc(r.user)}</td><td>${esc(r.request||"")}</td><td>${esc(r.start)}</td><td>${esc(r.end)}</td><td class="n">${r.minutes??""}</td><td class="n">${r.acquisition_s??""}</td>${S.usage_columns.map(c=>`<td class="n">${r[c]??""}</td>`).join("")}<td>${esc((r.kinds||[]).join(", "))}</td><td>${esc(r.outcome)}</td></tr>`).join("")+
    `</table></div><p class="tag">${S.usage_total} lines${S.usage_total>S.usage.length?" (the newest "+S.usage.length+" shown; the CSV has all)":""}</p></section>`;
  const fu=S.for_users;
  h+=`<section><h2>For users</h2>`+(fu?`<p>Facility users start <b>__TOOL__ session</b> at this PC (Start &gt; __TOOL__ &gt; __TOOL__ session) and type its line in their chat, with labt-client (${esc(fu.client)}). This PC's session: <b>${esc(fu.address)}</b>, certificate fingerprint <b>${esc(fu.fingerprint)}</b> (the line's third part)${fu.not_after?`, valid until ${esc(fu.not_after)}`:""}${fu.renew?` · <span class="err">the certificate should be made again (${esc(fu.renew)}): Save, below, makes it${w.write?"":" (as an administrator, elevated)"}, and every user then pairs again with the new line; until then it goes on working</span>`:""}${fu.in_cert===false?` · <span class="err">the certificate does not list ${esc(fu.host)} yet</span>`:""}${fu.firewall===false?` · <span class="err">${esc(fu.firewall_note||"no firewall rule allows the port")}; in a Command Prompt run as administrator: ${esc(fu.firewall_command)}</span>`:""}.</p>
   <p>The address users' computers reach this PC at: <input type="text" id="addr" value="${esc(fu.given)}" placeholder="${esc(fu.auto)}" ${ro}> ${w.write?`<button id="saveAddr">Save</button>`:""}
   <span class="tag">a host name or an IP; empty: this PC's own name (${esc(fu.auto)}). Set it when that name does not route from users' computers.</span></p>`:`<p class="tag">No session certificate yet: \`__TOOL__ admin init\` makes it.</p>`)+`</section>`;
  h+=`<section><h2>Changes</h2><table>`+S.changes.map(c=>`<tr><td>${esc(c.time)}</td><td>${esc(c.by)}</td><td>${esc(c.change)}</td></tr>`).join("")+`</table></section>`;
  $("main").innerHTML=h;
  if(w.write) bind();
  $("filt").onclick=()=>{F={since:$("u_since").value,until:$("u_until").value,user:$("u_user").value.trim()};load();};
  if(edit!==null) editor(edit);
}
function bind(){
  $("saveLim").onclick=()=>{const l={};Object.keys(S.labels).forEach(k=>{const v=num($("lim_"+k).value);if(v!==null)l[k]=v;});act("set_limits",{limits:l});};
  $("saveDef").onclick=()=>act("set_defaults",{defaults:{allowed:$("d_allowed").checked,unsupervised:$("d_unsup").checked,kinds:kindsOf("d_kinds"),request_hours_max:num($("d_req").value),session_hours_max:num($("d_sess").value)}});
  $("saveAdm").onclick=()=>act("set_admins",{admins:$("admins").value.split(/\n/).map(x=>x.trim()).filter(Boolean)});
  $("addUser").onclick=()=>{const u=$("newUser").value.trim();if(!u)return;edit={user:u,row:{allowed:true}};editor(edit);};
  document.querySelectorAll("[data-edit]").forEach(b=>b.onclick=()=>{const u=S.users[+b.dataset.edit];edit={user:u.user,row:u.row||{}};editor(edit);});
  document.querySelectorAll("[data-fromdef]").forEach(b=>b.onclick=()=>act("row_from_defaults",{user:S.users[+b.dataset.fromdef].user}));
  if($("markRev")) $("markRev").onclick=()=>act("mark_reviewed",{});
  if($("saveAddr")) $("saveAddr").onclick=()=>act("set_address",{address:$("addr").value.trim()});
  if($("endSess")) $("endSess").onclick=()=>act("end_session",{stop_request:$("stopReq").checked});
}
function editor(e){
  const r=e.row||{}, l=r.limits||{};
  $("editor").innerHTML=`<h2>${esc(e.user)}</h2>
   <p><label><input type="checkbox" id="e_allowed" ${(r.allowed??true)?"checked":""}> allowed</label> <b class="err" id="e_warn"></b>
   <label><input type="checkbox" id="e_unsup" ${r.unsupervised?"checked":""}> unsupervised runs</label>
   · longest request <input type="number" step="any" id="e_req" value="${r.request_hours_max??""}"> h
   · longest session <input type="number" step="any" id="e_sess" value="${r.session_hours_max??""}"> h</p>
   <p>Kinds: ${kindsBox("e_kinds",r.kinds||S.policy.defaults?.kinds||[])}</p>
   <p>Own caps (lower only): `+Object.keys(S.labels).map(k=>`${esc(S.labels[k][0])} <input type="number" step="any" id="el_${k}" value="${l[k]??""}">`).join(" · ")+`</p>
   <p>Name <input type="text" id="e_name" value="${esc(r.name||"")}"> Email <input type="text" id="e_email" value="${esc(r.email||"")}"> Note <input type="text" id="e_note" value="${esc(r.note||"")}"></p>
   <button class="p" id="e_save">Save ${esc(e.user)}</button> <button id="e_rm">Remove its own settings</button> <button id="e_cancel">Cancel</button>`;
  // allowed starts ticked for a row that never set it, as Add does; unticked is said beside it (2026-12-04, U2 on the
  // Pure: an admin's row saved unallowed, unnoticed)
  const warn=()=>{$("e_warn").textContent=$("e_allowed").checked?"":"not allowed: this account may run nothing";};
  $("e_allowed").onchange=warn; warn();
  $("e_save").onclick=()=>{const lim={};Object.keys(S.labels).forEach(k=>{const v=num($("el_"+k).value);if(v!==null)lim[k]=v;});
    act("set_user",{user:e.user,row:{allowed:$("e_allowed").checked,unsupervised:$("e_unsup").checked,kinds:kindsOf("e_kinds"),
      request_hours_max:num($("e_req").value),session_hours_max:num($("e_sess").value),limits:lim,
      name:$("e_name").value.trim(),email:$("e_email").value.trim(),note:$("e_note").value.trim()}});};
  $("e_rm").onclick=()=>act("remove_user",{user:e.user});
  $("e_cancel").onclick=()=>{edit=null;$("editor").innerHTML="";};
}
load(); setInterval(()=>{if(edit===null && document.activeElement.tagName!=="INPUT" && document.activeElement.tagName!=="TEXTAREA") load();},10000);
}
</script></body></html>
"""
