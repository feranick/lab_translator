"""facility.py: a translator on a shared facility PC: who is asking (admin or user), the admin's policy, each
account's effective limits, and the usage log. The merge of ls6t's (2026-12-01, user mode step 1) and phnt's
(2026-12-03, ported from it, with its later fixes).

  The facility folder   inst.facility_dir() (%ProgramData%\\<tool>), active when it holds facility.json (made by
                        `<tool> admin init`). Every account's translator then works on it: the profile, the lock, the
                        learned data, the policy, the usage log. Requests and results stay in each account's own
                        output folder. What changes while the instrument runs is in live\\, the one folder users may
                        change (phnt, 2026.12.03.13; Nicola: facility users' write access kept to a minimum).
  Three modes           single (no facility folder: as before), admin (an account in the policy's admins, or an
                        elevated Administrator), user (any other account, or <PREFIX>_ACCESS=user, which only lowers
                        rights: an admin's second chat entry sees exactly what a user sees).
  The policy            policy.json: limits (each at most the instrument's own, the profile's: a person reviewed
                        them), defaults for accounts without a row, a row per account, the admins. Written only by an
                        elevated Administrator (the admin page, `admin init`, an installer): validated, atomic,
                        logged in policy_log.jsonl, its permissions set again after each write. Missing or invalid:
                        every user request is refused. Reads are cached by the file's identity, size and time, and a
                        failed read is never cached (phnt 2026.12.05.17: one failed read, Windows holding the file
                        while it was replaced, refused every facility user until policy.json changed).
  What a user gets      effective(): for each limit the lowest of the instrument's, the policy's, the defaults' and
                        the account's own; apply_limits() puts them on a copy of the profile and the translator's
                        validation runs against it as always. Refusals say so in the policy's words (no profile keys,
                        no environment variables) and end "ask the instrument's admin".
  The usage log         usage/<account>.jsonl: a line per request and per session (who, when, how long, the kinds,
                        the outcome, and the translator's own columns). CSV for the admin page.

The limits are guardrails on what an LLM does through a translator, not a security boundary: a person with a Windows
login at the PC can use the instrument's own software anyway.

A translator makes one `Facility(INSTRUMENT)` and calls it as it called its own facility module.
"""
from __future__ import annotations

import copy
import csv
import fnmatch
import getpass
import io
import json
import math
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

from . import __version__, store
from .instrument import Instrument

ASK = "ask the instrument's admin"
VERSION = 1
USER_KEYS = ("allowed", "kinds", "unsupervised", "request_hours_max", "session_hours_max", "limits", "email",
             "name", "note")
DEFAULT_KEYS = ("allowed", "kinds", "unsupervised", "request_hours_max", "session_hours_max", "limits")
TOP_KEYS = ("version", "limits", "defaults", "users", "admins", "address", "updated", "updated_by")
SID_ADMINS, SID_SYSTEM, SID_USERS, SID_CREATOR = "*S-1-5-32-544", "*S-1-5-18", "*S-1-5-32-545", "*S-1-3-0"
# never copied from an account's folder into a new facility folder: live files, locks, what init makes itself
INIT_SKIP = {"instrument.lock", "panel", "live", "tls", "facility.json", "policy.json", "policy_log.jsonl", "usage",
             "session.json", "session_end.json", "panel_codes.json"}
# what labt itself keeps in live\ (each also as sim_<name>): live, but never carried from an account's folder
LABT_LIVE = {"instrument.lock", "panel", "session.json", "panel_codes.json"}
CSV_BASE = ("type", "user", "request", "start", "end", "minutes", "acquisition_s")
CSV_TAIL = ("kinds", "studies", "outcome")


def num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def current_user() -> str:
    """DOMAIN\\user on Windows (the account the translator runs as), else the login name. No logins of our own."""
    if os.name == "nt":
        dom, usr = os.environ.get("USERDOMAIN", ""), os.environ.get("USERNAME", "")
        if usr:
            return f"{dom}\\{usr}" if dom else usr
    try:
        return getpass.getuser()
    except Exception:  # noqa: BLE001
        return os.environ.get("USER") or "?"


def norm(name) -> str:
    return str(name or "").strip().lower()


def safe_name(account) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "_", str(account or "unknown")) or "unknown"


def address_problem(a) -> str | None:
    """Why this is not an address users can be given (a host name or an IP, no scheme, port or path), or None."""
    if a in (None, ""):
        return None
    if not isinstance(a, str):
        return "text: a host name or an IP address"
    a = a.strip()
    from .tls import ip_ok
    if ip_ok(a.strip("[]")):
        return None
    if len(a) > 253 or not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}"
                                         r"[A-Za-z0-9])?)*\.?", a):
        return (f"{a!r} is not a host name or an IP address (give it as brkrspc-x.mit.edu or 10.53.7.131: no "
                "https://, port or path)")
    return None


class Facility:
    def __init__(self, inst: Instrument):
        self.inst = inst
        self._lock = threading.Lock()
        self._raw: dict = {}
        self._val: dict = {}
        self._usage_cache: dict = {}

    # ------------------------------------------------------------ folders
    def folder(self) -> Path | None:
        f = self.inst.facility_dir()
        return Path(f) if f else None

    def active(self) -> bool:
        f = self.folder()
        return bool(f and (f / "facility.json").exists())

    def live_dir(self) -> Path:
        return self.folder() / "live"

    def policy_path(self) -> Path:
        return self.folder() / "policy.json"

    def policy_log_path(self) -> Path:
        return self.folder() / "policy_log.jsonl"

    def usage_dir(self) -> Path:
        return self.folder() / "usage"

    def tls_dir(self) -> Path:
        """The session's certificate: the facility folder's tls\\ (made by an admin: read-only for users), else the
        account's own."""
        return (self.folder() / "tls") if self.active() else (Path(self.inst.home()) / "panel" / "tls")

    # ------------------------------------------------------------ who
    def forced_user(self) -> bool:
        """<PREFIX>_ACCESS=user: this process is a user whatever its account (any other value changes nothing)."""
        return os.environ.get(f"{self.inst.prefix}_ACCESS", "").strip().lower() == "user"

    def is_windows_admin(self) -> bool:
        """An elevated Administrator (Windows; an SSH login there is elevated), root, or (elsewhere: tests, a
        developer's Mac) the facility folder's owner. Never with <PREFIX>_ACCESS=user."""
        if self.forced_user():
            return False
        if os.name == "nt":
            try:
                import ctypes
                return bool(ctypes.windll.shell32.IsUserAnAdmin())
            except Exception:  # noqa: BLE001
                return False
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            return True
        p = self.folder()
        if not p:
            return False
        while not p.exists() and p != p.parent:   # before `admin init`: the folder it would be made in
            p = p.parent
        try:
            return p.stat().st_uid == os.getuid()
        except (OSError, AttributeError):
            return False

    def access(self, pol: dict | None = None) -> dict:
        """{facility, mode (single / admin / user), user, why}."""
        user = current_user()
        if not self.active():
            return {"facility": False, "mode": "single", "user": user,
                    "why": f"no facility folder: one person's {self.inst.tool}"}
        if self.forced_user():
            return {"facility": True, "mode": "user", "user": user, "why": f"{self.inst.prefix}_ACCESS=user"}
        if pol is None:
            pol, _ = self.load_policy()
        if pol and norm(user) in {norm(a) for a in pol.get("admins", [])}:
            return {"facility": True, "mode": "admin", "user": user, "why": "listed in the policy's admins"}
        if self.is_windows_admin():
            return {"facility": True, "mode": "admin", "user": user, "why": "an elevated Administrator"}
        return {"facility": True, "mode": "user", "user": user, "why": "a facility user"}

    def is_user(self) -> bool:
        return self.access()["mode"] == "user"

    # ------------------------------------------------------------ the policy
    def instrument_max(self, prof: dict) -> dict:
        """The profile's limits in the policy's units: the instrument's own maxima."""
        lim = (prof or {}).get("limits") or {}
        out = {}
        for x in self.inst.limits:
            v = lim.get(x.profile_key)
            if num(v):
                v = float(v) / x.factor
                out[x.key] = int(v) if x.integer else round(v, 4)
        return out

    def default_policy(self, prof: dict) -> dict:
        return {"version": VERSION, "limits": self.instrument_max(prof),
                "defaults": {"allowed": False, "kinds": list(self.inst.default_kinds), "unsupervised": False,
                             "session_hours_max": 4.0},
                "users": {}, "admins": []}

    def _check_limits(self, where: str, lim, maxima: dict) -> list:
        if not isinstance(lim, dict):
            return [f"{where}: an object of limits"]
        keys = [x.key for x in self.inst.limits]
        errs = []
        for k, v in lim.items():
            if k not in keys:
                errs.append(f"{where}.{k}: not a limit (limits: {', '.join(keys)})")
            elif not num(v) or v < 0:                    # 0: none (dsxt's z_travel_um 0: no Z moves at all)
                errs.append(f"{where}.{k}: a number, 0 or more")
            elif k in maxima and v > maxima[k] + 1e-9:
                errs.append(f"{where}.{k} {v:g} is above the instrument's own {maxima[k]:g} (the profile's limits)")
        return errs

    def _check_row(self, where: str, row, maxima: dict, keys) -> list:
        if not isinstance(row, dict):
            return [f"{where}: an object"]
        errs = []
        for k, v in row.items():
            if k not in keys:
                errs.append(f"{where}.{k}: unknown (allowed: {', '.join(keys)})")
            elif k in ("allowed", "unsupervised") and not isinstance(v, bool):
                errs.append(f"{where}.{k}: true or false")
            elif k == "kinds":
                if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
                    errs.append(f"{where}.kinds: a list of study kinds")
                else:
                    bad = [x for x in v if x not in self.inst.kinds]
                    if bad:
                        errs.append(f"{where}.kinds: {', '.join(bad)} not a kind ({', '.join(self.inst.kinds)})")
            elif k in ("request_hours_max", "session_hours_max") and (not num(v) or v <= 0):
                errs.append(f"{where}.{k}: a positive number of hours")
            elif k == "request_hours_max" and v > maxima.get("request_hours_max", math.inf) + 1e-9:
                errs.append(f"{where}.request_hours_max {v:g} is above the instrument's own "
                            f"{maxima['request_hours_max']:g}")
            elif k == "limits":
                errs += self._check_limits(f"{where}.limits", v, maxima)
            elif k in ("name", "note", "email") and not isinstance(v, str):
                errs.append(f"{where}.{k}: text")
            elif k == "email" and v and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", v):
                errs.append(f"{where}.email: not an address")
        return errs

    def check_policy(self, pol, prof: dict) -> list:
        """Every problem with a policy; [] when it is valid."""
        if not isinstance(pol, dict):
            return ["the policy is not a JSON object"]
        maxima = self.instrument_max(prof)
        errs = [] if pol.get("version") == VERSION else [f"version: {VERSION}"]
        errs += [f"{k}: unknown (allowed: {', '.join(TOP_KEYS)})" for k in pol if k not in TOP_KEYS]
        errs += self._check_limits("limits", pol.get("limits", {}), maxima)
        errs += self._check_row("defaults", pol.get("defaults", {}), maxima, DEFAULT_KEYS)
        users = pol.get("users", {})
        if not isinstance(users, dict):
            errs.append("users: an object {account: settings}")
        else:
            for u, row in users.items():
                if not str(u).strip():
                    errs.append("users: an account with no name")
                errs += self._check_row(f"users[{u}]", row, maxima, USER_KEYS)
        adm = pol.get("admins", [])
        if not isinstance(adm, list) or not all(isinstance(a, str) and a.strip() for a in adm):
            errs.append("admins: a list of accounts (DOMAIN\\user)")
        why = address_problem(pol.get("address", ""))
        if why:
            errs.append(f"address: {why}")
        return errs

    def address(self) -> str | None:
        """The address users' computers reach this PC at, as the admin set it (the policy's `address`: a name or an
        IP), or None: labt then picks this PC's full name, else its address (tls.line_host). instront 2026-12-12:
        the PC's full name did not route from users' computers; only its IP did."""
        if not self.folder():
            return None
        pol, _ = self.load_policy()
        raw = pol if pol is not None else store.read_json(self.policy_path())
        a = str((raw or {}).get("address") or "").strip()
        if not a or address_problem(a):
            return None
        from .tls import ip_ok
        return a.strip("[]") if ip_ok(a.strip("[]")) else a.lower().rstrip(".")

    @staticmethod
    def _sig(p: Path | None):
        try:
            st = p.stat()
            return (st.st_ino, st.st_mtime_ns, st.st_size)
        except (OSError, AttributeError):
            return None

    def clear_cache(self) -> None:
        with self._lock:
            self._raw.clear()
            self._val.clear()
            self._usage_cache.clear()

    def _read_policy(self, p: Path):
        sig = self._sig(p)
        if sig is None:
            with self._lock:
                self._raw.pop(str(p), None)
            return None, f"no policy ({p})", None
        with self._lock:
            hit = self._raw.get(str(p))
            if hit and hit[0] == sig:
                return copy.deepcopy(hit[1]), None, sig
        try:
            pol = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:      # never cached (see above)
            return None, f"the policy cannot be read ({type(e).__name__}: {e})", sig
        with self._lock:
            if len(self._raw) >= 16:
                self._raw.clear()
            self._raw[str(p)] = (sig, copy.deepcopy(pol))
        return pol, None, sig

    def _profile(self) -> tuple[dict, bool]:
        if self.inst.profile_checked:
            return self.inst.profile_checked()
        return self.inst.profile(), True

    def load_policy(self, prof: dict | None = None) -> tuple:
        """(policy, []) or (None, [why]): missing, unreadable or invalid."""
        if not self.folder():
            return None, ["no facility folder"]
        p = self.policy_path()
        pol, err, sig = self._read_policy(p)
        if err is not None:
            return None, [err]
        if prof is not None:
            errs = self.check_policy(pol, prof)
            return (None, errs) if errs else (pol, [])
        pp = self.inst.profile_path() if self.inst.profile_path else None
        key = (str(p), sig, str(pp), self._sig(pp)) if pp else None
        if key:
            with self._lock:
                hit = self._val.get(key)
                if hit:
                    return copy.deepcopy(hit[0]), list(hit[1])
        prof_now, read_well = self._profile()
        errs = self.check_policy(pol, prof_now)
        out = (None, errs) if errs else (pol, [])
        if key and read_well:                   # a check against a profile not read well is not kept
            with self._lock:
                if len(self._val) >= 16:
                    self._val.clear()
                self._val[key] = (copy.deepcopy(out[0]), list(out[1]))
        return out

    @staticmethod
    def _row(pol: dict, user: str):
        for u, row in (pol.get("users") or {}).items():
            if norm(u) == norm(user):
                return u, row
        return None, None

    def effective(self, pol: dict, user: str, prof: dict) -> dict:
        """An account's settings: the defaults with its own row on top; each limit the lowest of the instrument's,
        the policy's, the defaults' and its own. {allowed, kinds, unsupervised, session_hours_max, limits, user,
        listed, ...}."""
        name, row = self._row(pol, user)
        d = {"allowed": False, "kinds": list(self.inst.default_kinds), "unsupervised": False,
             "session_hours_max": 4.0}
        d.update({k: v for k, v in (pol.get("defaults") or {}).items() if k != "limits"})
        d.update({k: v for k, v in (row or {}).items() if k != "limits"})
        lim = dict(self.instrument_max(prof))
        for src in (pol.get("limits"), (pol.get("defaults") or {}).get("limits"), (row or {}).get("limits")):
            for k, v in (src or {}).items():
                lim[k] = min(lim[k], v) if k in lim else v
        if d.get("request_hours_max"):
            lim["request_hours_max"] = min(lim.get("request_hours_max", math.inf), d["request_hours_max"])
        d["limits"], d["user"], d["listed"] = lim, name or user, name is not None
        return d

    def apply_limits(self, prof: dict, limits: dict) -> dict:
        """A copy of the profile with these limits where lower (and what each limit `lowers`)."""
        p = copy.deepcopy(prof)
        lim = p.setdefault("limits", {})
        for k, v in (limits or {}).items():
            x = self.inst.limit(k)
            if not x or not num(v):
                continue
            val = v * x.factor
            if x.profile_key not in lim or val < lim[x.profile_key]:
                lim[x.profile_key] = int(val) if x.integer else val
            for other in x.lowers:
                if other in lim:
                    lim[other] = min(lim[other], lim[x.profile_key])
        return p

    def save_policy(self, pol: dict, change: str, prof: dict | None = None) -> dict:
        """Only an elevated Administrator (never with <PREFIX>_ACCESS=user): stamped, validated, written atomically,
        logged, and protected again (an atomic write makes a new file, which takes the folder's permissions)."""
        if not self.is_windows_admin():
            raise PermissionError(f"only an Administrator (elevated) writes the facility's policy: {ASK}")
        pol = copy.deepcopy(pol)
        pol["updated"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        pol["updated_by"] = current_user()
        errs = self.check_policy(pol, prof if prof is not None else self.inst.profile())
        if errs:
            raise ValueError("the policy is not valid: " + "; ".join(errs))
        store.write_json(self.policy_path(), pol)
        self.clear_cache()
        store.append_jsonl(self.policy_log_path(), {"time": pol["updated"], "by": pol["updated_by"],
                                                     "change": change})
        self.protect([self.policy_path(), self.policy_log_path()])
        return pol

    def policy_log(self, n: int = 50) -> list:
        return list(reversed(store.tail_jsonl(self.policy_log_path(), n))) if self.folder() else []

    # ------------------------------------------------------------ permissions (Windows: well-known SIDs)
    @staticmethod
    def _protect_cmds(paths) -> list:
        return [["icacls", str(p), "/inheritance:r", "/grant:r", f"{SID_ADMINS}:F", f"{SID_SYSTEM}:F",
                 f"{SID_USERS}:R"] for p in paths]

    def protect(self, paths, run=None) -> list:
        """Administrators and SYSTEM full control, Users read (any Windows language); elsewhere 0644."""
        done = []
        for p in paths:
            p = Path(p)
            if not p.exists():
                continue
            if os.name == "nt" or run:
                cmd = self._protect_cmds([p])[0]
                try:
                    code = (run or _run)(cmd)
                    done.append({"cmd": " ".join(cmd), "exit": code})
                except Exception as e:  # noqa: BLE001
                    done.append({"cmd": " ".join(cmd), "error": f"{type(e).__name__}: {e}"})
            else:
                try:
                    os.chmod(p, 0o644)
                    done.append({"chmod": str(p)})
                except OSError as e:
                    done.append({"chmod": str(p), "error": str(e)})
        return done

    def acl_plan(self, root) -> list:
        """The icacls commands for the facility folder: users read everywhere, change only live\\, add their own file
        to usage\\, read the policy files; Administrators and SYSTEM full control. The root first, then its reset,
        then the folders and files the reset would otherwise undo (ls6t's order)."""
        r = Path(root)
        lv, us = r / "live", r / "usage"
        full = [f"{SID_ADMINS}:(OI)(CI)F", f"{SID_SYSTEM}:(OI)(CI)F"]
        plan = [["icacls", str(r), "/inheritance:r", "/grant:r", *full, f"{SID_USERS}:(OI)(CI)RX"],
                ["icacls", str(r / "*"), "/reset", "/T", "/C", "/Q"],
                ["icacls", str(lv), "/inheritance:r", "/grant:r", *full, f"{SID_USERS}:(OI)(CI)M"],
                ["icacls", str(lv / "*"), "/reset", "/T", "/C", "/Q"],
                ["icacls", str(us), "/inheritance:r", "/grant:r", *full, f"{SID_USERS}:(RD,WD,AD,X,RA,REA,RC)",
                 f"{SID_CREATOR}:(OI)(IO)M"],
                ["icacls", str(us / "*"), "/reset", "/C", "/Q"]]
        return plan + self._protect_cmds([r / n for n in ("policy.json", "policy_log.jsonl", "facility.json")])

    def apply_acls(self, root=None, run=None) -> list:
        """acl_plan on Windows (elsewhere nothing unless `run` is given). A wildcard on an empty folder fails in
        icacls: skipped. Each command with its exit code."""
        root = Path(root or self.folder())
        if os.name != "nt" and run is None:
            return []
        out = []
        for c in self.acl_plan(root):
            target = Path(c[1])
            if target.name == "*" and not (target.parent.is_dir() and any(target.parent.iterdir())):
                continue
            if target.name != "*" and not target.exists():
                continue
            try:
                out.append({"cmd": " ".join(c), "exit": (run or _run)(c)})
            except Exception as e:  # noqa: BLE001
                out.append({"cmd": " ".join(c), "error": f"{type(e).__name__}: {e}"})
        return out

    # ------------------------------------------------------------ the folder
    def is_live(self, name: str) -> bool:
        """A top-level name of the facility folder (or an account's) that changes while the instrument runs: labt's own
        (LABT_LIVE: the lock, the panel, the session's record and its panel codes), or one of `Instrument.live_names`
        (names or glob patterns; also as sim_<name>) not in `live_exclude`; never the profile's file nor what the
        facility folder holds of its own (policy, usage, tls...)."""
        base = name.removeprefix("sim_")
        if base in LABT_LIVE:
            return True              # ls6t (2026-12-09): reported not live, though migrate_live moves them to live\
        if name in INIT_SKIP or base in INIT_SKIP or base in ("live", "tls", "usage"):
            return False
        never = set(self.inst.live_exclude)
        try:
            pp = self.inst.profile_path() if self.inst.profile_path else None
            if pp:
                never.add(Path(pp).name)
        except Exception:  # noqa: BLE001
            pass
        if any(fnmatch.fnmatch(base, p) or fnmatch.fnmatch(name, p) for p in never):
            return False
        return any(fnmatch.fnmatch(base, p) for p in self.inst.live_names)

    def migrate_live(self) -> list:
        """What changes while the instrument runs (inst.live_names, and the session's files) moved from the
        facility folder into live\\ (each also as sim_<name>), and a certificate from panel\\tls to tls\\. Nothing in
        live\\ or tls\\ is overwritten. An admin, once: `admin init`."""
        f = self.folder()
        live = f / "live"
        live.mkdir(parents=True, exist_ok=True)
        moved = []
        for old in (f / "panel" / "tls", f / "sim_panel" / "tls"):
            if old.is_dir() and not (f / "tls").exists():
                shutil.move(str(old), str(f / "tls"))
                moved.append("tls")
        names = sorted({p.name for p in f.iterdir()} if f.exists() else set())
        for n in names:
            if self.is_live(n):
                src, dst = f / n, live / n
                if src.exists() and not dst.exists():
                    shutil.move(str(src), str(dst))
                    moved.append(n)
        return moved

    def init(self, copy_from: Path | None = None, make_cert=None) -> dict:
        """`<tool> admin init` (an elevated Administrator): the facility folder with facility.json, this account's
        folder copied in (nothing overwritten; its live files into live\\), a first policy from the profile with nobody
        allowed and this account an admin, live\\, the certificate (`make_cert(tls_dir)`), the permissions."""
        t = self.inst.tool
        if not self.is_windows_admin():
            raise PermissionError(f"`{t} admin init` needs an Administrator (elevated): {ASK}")
        f = self.folder()
        if not f:
            raise RuntimeError(f"no facility folder on this computer: set {self.inst.prefix}_FACILITY")
        made = not (f / "facility.json").exists()
        f.mkdir(parents=True, exist_ok=True)
        src = Path(copy_from or self.inst.home()).expanduser()
        skip = INIT_SKIP | set(self.inst.init_skip)
        copied, there, to_live = [], [], []
        if src.exists() and src.resolve() != f.resolve():
            for p in src.rglob("*"):
                rel = p.relative_to(src)
                top = rel.parts[0]
                if top in skip or top.removeprefix("sim_") in skip or p.suffix in (".tmp", ".lock"):
                    continue
                live = self.is_live(top)     # the account's live files go to live\ (ls6t 2026-12-09: its learned
                dst = (f / "live" / rel) if live else (f / rel)        # corrections were dropped)
                if p.is_dir():
                    dst.mkdir(parents=True, exist_ok=True)
                    continue
                if dst.exists():
                    there.append(str(rel))
                    continue
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(p, dst)
                (to_live if live else copied).append(str(rel))
        if made:
            store.write_json(f / "facility.json", {"created": time.strftime("%Y-%m-%dT%H:%M:%S"),
                                                   "by": current_user(), "copied_from": str(src), "tool": t,
                                                   "labt": __version__})
        (f / "usage").mkdir(exist_ok=True)
        policy_made = False
        if not self.policy_path().exists():
            pol = self.default_policy(self.inst.profile())
            pol["admins"] = [current_user()]
            self.save_policy(pol, f"the first policy ({t} admin init): nobody allowed, the creator an admin")
            policy_made = True
        moved = self.migrate_live()
        cert = None
        if make_cert:
            try:
                cert = make_cert(f / "tls")["fingerprint"]      # made here, by an admin: read-only for users
            except Exception as e:  # noqa: BLE001
                cert = f"not made: {type(e).__name__}: {e}"
        acls = self.apply_acls(f)
        bad = [a for a in acls if a.get("exit") not in (0, None) or a.get("error")]
        return {"ok": True, "facility": str(f), "made": made, "policy_made": policy_made, "copied": len(copied),
                "copied_to_live": len(to_live),
                "already_there": len(there), "moved_to_live": moved, "certificate": cert,
                "permissions": ("set" if acls and not bad else "not on this OS" if not acls else
                                f"{len(bad)} icacls command(s) failed: {bad}"),
                "next": f"{t} admin (elevated) to allow accounts and set their limits; each user then runs {t} as "
                        "themselves (their requests in their own output folder)"}

    # ------------------------------------------------------------ validation with the policy
    def for_request(self, studies: dict, prof: dict | None = None) -> dict:
        """What the translator's validation needs: {mode, user, profile (with the account's limits), errors (refuse
        every study), study_errors {name: [...]}, effective}. Single and admin modes: the profile as it is."""
        prof = self.inst.profile() if prof is None else prof
        acc = self.access()
        out = {"mode": acc["mode"], "user": acc["user"], "profile": prof, "errors": [], "study_errors": {},
               "effective": None}
        if acc["mode"] != "user":
            return out
        user = acc["user"]
        pol, why = self.load_policy(prof)
        if pol is None:
            out["errors"] = [f"facility policy: {w}" for w in why[:5]] + [f"no request can run until it is fixed: {ASK}"]
            return out
        eff = self.effective(pol, user, prof)
        out["effective"] = eff
        if not eff.get("allowed"):
            out["errors"] = [f"facility policy: the account {user} is not allowed to run {self.inst.title} through "
                             f"{self.inst.tool}: {ASK}"]
            return out
        kinds = list(eff.get("kinds") or [])
        for name, s in (studies or {}).items():
            errs = self.inst.kind_errors(name, s, kinds, user) if self.inst.kind_errors else None
            if errs is None:
                k = self.inst.kind_of(s)
                errs = [] if (k is None or k in kinds) else [
                    f"facility policy: kind '{k}' is not allowed for {user} (allowed: "
                    f"{', '.join(sorted(kinds)) or 'none'}): {ASK}"]
            if errs:
                out["study_errors"].setdefault(name, []).extend(errs)
        out["profile"] = self.apply_limits(prof, eff["limits"])
        return out

    def user_errors(self, errors: list, user: str, prof: dict) -> list:
        """A user's errors in the policy's words: no profile keys or environment variables (a user can change
        neither), one sentence per limit, ending with whom to ask."""
        lim_re = re.compile(r"limits\.(\w+)(?:\s*=\s*([0-9.]+)\s*([a-zA-Z%]+)?)?")
        out, seen = [], set()
        for e in errors:
            t = str(e)
            m = lim_re.search(t)
            if m:
                key = m.group(1)
                x = next((x for x in self.inst.limits if key == x.profile_key or key in x.lowers), None)
                if x and x.key in seen:
                    continue
                if x:
                    seen.add(x.key)
                val = ((prof or {}).get("limits") or {}).get(key)
                unit = x.unit if x else ""
                shown = (f" ({val:g}{(' ' + unit) if unit and unit != 'h' else ''})" if num(val) else "")
                cap = f"the facility's cap for {user}{shown}"
                t = lim_re.sub(lambda _m: cap, t, count=1)       # a function: DOMAIN\user's backslash is literal
            t = re.sub(rf"\s*\((?:{self.inst.prefix}_\w+|limits\.\w+)[^)]*\)", "", t)
            t = t.replace("or ask the maintainer", f"or {ASK}").replace("ask the maintainer", ASK)
            if "facility" in t and ASK not in t:
                t = t.rstrip(". ") + f": {ASK}"
            if t not in out:
                out.append(t)
        return out

    def status(self) -> dict:
        """study_format's status.facility: whom the LLM is talking for."""
        acc = self.access()
        if acc["mode"] == "single":
            return {"mode": "single"}
        if acc["mode"] == "admin":
            return {"mode": "admin", "user": acc["user"], "note": "the instrument's own limits and every kind apply"}
        prof = self.inst.profile()
        pol, why = self.load_policy(prof)
        if pol is None:
            return {"mode": "user", "user": acc["user"], "allowed": False, "kinds": [],
                    "limits": f"no request can run: the facility policy is missing or invalid ({'; '.join(why)}): {ASK}"}
        eff = self.effective(pol, acc["user"], prof)
        base = {"mode": "user", "user": eff["user"], **({} if eff["listed"] else {"note": "the policy's defaults apply"})}
        if not eff.get("allowed"):
            return {**base, "allowed": False, "kinds": [],
                    "limits": f"this account may not run {self.inst.title} through {self.inst.tool} now: {ASK}",
                    "if_allowed": {"kinds": eff.get("kinds"), "limits": eff["limits"]}}
        return {**base, "allowed": True, "kinds": eff.get("kinds"),
                "limits": "the profile's limits in this template are this account's (the facility's caps applied)",
                "request_hours_max": eff["limits"].get("request_hours_max"),
                "unsupervised": bool(eff.get("unsupervised"))}

    def policy_for_request(self, prof: dict | None = None) -> dict | None:
        """What a user's request keeps: the limits it was validated with apply to its whole run (a lowered limit
        applies from the next request)."""
        acc = self.access()
        if acc["mode"] != "user":
            return None
        prof = self.inst.profile() if prof is None else prof
        pol, _ = self.load_policy(prof)
        if not pol:
            return None
        eff = self.effective(pol, acc["user"], prof)
        return {"user": eff["user"], "limits": eff["limits"], "kinds": eff.get("kinds"),
                "unsupervised": bool(eff.get("unsupervised")),
                "request_hours_max": eff["limits"].get("request_hours_max")}

    # ------------------------------------------------------------ usage
    def record_usage(self, row: dict) -> None:
        """A line in usage/<account>.jsonl (facility mode only; a failure never stops a request)."""
        try:
            if not self.active():
                return
            row = {"user": current_user(), **row}
            store.append_jsonl(self.usage_dir() / f"{safe_name(row['user'])}.jsonl", row)
        except Exception:  # noqa: BLE001
            pass

    def request_usage(self, folder: Path, req: dict, state: str, acquisition_s=None, kinds=None, **extra) -> dict:
        """The usage line of a finished request: its start and end, minutes, kinds, studies, outcome; the
        translator adds its acquisition time and its own columns. `req["created"]`: "%Y-%m-%d %H:%M:%S" or epoch
        seconds; `req["studies"]`: {name: study} (the kinds read from it) or a list of names (then give `kinds`)
        (ls6t, 2026-12-09)."""
        studies = req.get("studies") or {}
        start, end = req.get("created"), time.strftime("%Y-%m-%d %H:%M:%S")
        if isinstance(start, (int, float)) and not isinstance(start, bool):
            start = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(start))
        try:
            mins = round((time.mktime(time.strptime(end, "%Y-%m-%d %H:%M:%S"))
                          - time.mktime(time.strptime(start, "%Y-%m-%d %H:%M:%S"))) / 60.0, 2)
        except (TypeError, ValueError):
            mins = None
        if kinds is not None:
            kinds = sorted({str(k) for k in kinds})
        elif isinstance(studies, dict):
            kinds = sorted({self.inst.kind_of(s) for s in studies.values()} - {None})
        else:
            kinds = []
        return {"type": "request", "access": self.access()["mode"], "request": Path(folder).name,
                "folder": str(folder), "start": start, "end": end, "minutes": mins,
                "acquisition_s": None if acquisition_s is None else round(float(acquisition_s), 1),
                "kinds": kinds, "studies": len(studies), "outcome": state, **extra}

    def read_usage(self, since: str | None = None, until: str | None = None, user: str | None = None) -> list:
        """Usage lines, newest first, filtered by date (YYYY-MM-DD, inclusive) and account."""
        if not self.folder() or not self.usage_dir().exists():
            return []
        rows = []
        stem, want = (safe_name(user).lower(), norm(user)) if user else (None, None)
        files = list(self.usage_dir().glob("*.jsonl"))
        seen_paths = {str(f) for f in files}
        with self._lock:
            for k in [k for k in self._usage_cache if k not in seen_paths]:
                self._usage_cache.pop(k, None)
        for f in files:
            if stem and f.stem.lower() != stem:
                continue
            key = str(f)
            try:
                st = f.stat()
                sig = (st.st_mtime_ns, st.st_size)
            except OSError:
                continue
            with self._lock:
                hit = self._usage_cache.get(key)
            if hit is not None and hit[0] == sig:
                parsed = hit[1]
            else:
                try:
                    fh = open(f, encoding="utf-8", errors="replace")
                except OSError:
                    continue
                parsed = []
                with fh:
                    for ln in fh:
                        try:
                            r = json.loads(ln)
                        except ValueError:
                            continue
                        if isinstance(r, dict):
                            parsed.append(r)
                with self._lock:
                    self._usage_cache[key] = (sig, parsed)
            for r in parsed:
                if want and norm(r.get("user")) != want:
                    continue
                day = str(r.get("start") or "")[:10]
                if (since and day < since) or (until and day > until):
                    continue
                rows.append(dict(r))
        rows.sort(key=lambda r: str(r.get("start") or ""), reverse=True)
        return rows

    def csv_columns(self) -> tuple:
        return CSV_BASE + tuple(self.inst.usage_columns) + CSV_TAIL

    def usage_csv(self, rows: list) -> str:
        cols = self.csv_columns()
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(cols)
        for r in rows:
            w.writerow([";".join(r.get(c) or []) if c == "kinds" else "" if r.get(c) is None else r.get(c)
                        for c in cols])
        return buf.getvalue()

    # ------------------------------------------------------------ accounts seen (labt 2026.12.15.4)
    # The PC's log-on is the check (IT and the lab manager who trained them decide who logs on: Nicola, 2026-12-15),
    # so the policy's defaults can let every account in; what an admin needs is to see each account as soon as it
    # starts a session, allowed or refused, and to override it. A session writes its account's record when it starts:
    # usage\<account>.seen.json (one file per account, written by that account: no two writers), beside its usage.
    def seen_path(self, user: str) -> Path:
        return self.usage_dir() / f"{safe_name(user)}.seen.json"

    def record_seen(self, user: str, refused: str | None = None, mode: str = "user") -> None:
        """The account started a session (or tried: `refused`, why). Facility mode only; a failure never stops it."""
        try:
            if not self.active() or not user:
                return
            now = time.strftime("%Y-%m-%dT%H:%M:%S")
            p = self.seen_path(user)
            rec = store.read_json(p) or {}
            rec = {"user": user, "first_seen": rec.get("first_seen") or now, "last_seen": now, "mode": mode,
                   "sessions": int(rec.get("sessions") or 0) + (0 if refused else 1),
                   "refused": int(rec.get("refused") or 0) + (1 if refused else 0),
                   "last_refused": ({"time": now, "why": refused[:300]} if refused else rec.get("last_refused"))}
            p.parent.mkdir(parents=True, exist_ok=True)
            store.write_json(p, rec)
        except Exception:  # noqa: BLE001
            pass

    def read_seen(self) -> dict:
        """{norm(account): its seen record}."""
        out: dict = {}
        if not self.folder() or not self.usage_dir().exists():
            return out
        for f in self.usage_dir().glob("*.seen.json"):
            rec = store.read_json(f)
            if isinstance(rec, dict) and rec.get("user"):
                out[norm(rec["user"])] = rec
        return out

    def reviewed_path(self) -> Path:
        return self.folder() / "users_reviewed.json"

    def users_reviewed(self) -> str | None:
        """When an admin last marked the accounts reviewed (the admin page's Users: newer ones are "new")."""
        return (store.read_json(self.reviewed_path()) or {}).get("time")

    def mark_users_reviewed(self, by: str) -> str:
        now = time.strftime("%Y-%m-%dT%H:%M:%S")
        store.write_json(self.reviewed_path(), {"time": now, "by": by})
        store.append_jsonl(self.policy_log_path(), {"time": now, "by": by, "change": "accounts marked reviewed"})
        return now

    def known_users(self, pol: dict | None) -> list:
        """Every account the policy lists, that started a session or ran a request here: its first and last seen,
        last use, sessions, requests, refusals, whether it has a row of its own, and whether it is new (first seen
        after the accounts were last marked reviewed)."""
        reviewed = self.users_reviewed() or ""
        seen: dict = {}

        def entry(name):
            return seen.setdefault(norm(name), {"user": name, "first_seen": None, "last_seen": None, "last_use": None,
                                                "sessions": 0, "requests": 0, "refused": 0, "listed": False})
        for k in ((pol or {}).get("users") or {}):
            entry(k)["listed"] = True
        for r in self.read_usage():
            if not r.get("user"):
                continue
            e = entry(r.get("user"))
            if r.get("type") == "session":
                e["sessions"] += 1
                continue
            e["requests"] += 1
            if not e["last_use"] or str(r.get("start")) > str(e["last_use"]):
                e["last_use"] = r.get("start")
        for rec in self.read_seen().values():
            e = entry(rec["user"])
            e["first_seen"], e["last_seen"] = rec.get("first_seen"), rec.get("last_seen")
            e["sessions"] = max(e["sessions"], int(rec.get("sessions") or 0))   # the record counts open ones too
            e["refused"] = int(rec.get("refused") or 0)
            if rec.get("last_refused"):
                e["last_refused"] = rec["last_refused"]
        for e in seen.values():
            e["new"] = bool(e["first_seen"]) and str(e["first_seen"]) > reviewed and not e["listed"]
        return sorted(seen.values(), key=lambda e: norm(e["user"]))


def _run(cmd) -> int:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).returncode
