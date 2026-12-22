"""bridge.py: a process in the instrument software's desktop session, and how the translator talks to it.

Some instrument software can be reached only from the desktop session where it runs: UI Automation (dsxt, DSX-BSW),
DDE (ftirt, OMNIC), an API that attaches to the running program (instront, Bluehill). A command from SSH or from
another session (session 0) cannot reach it. The bridge is the one process that does, started in that session (at
log-in, or from SSH through an Interactive scheduled task: winsetup); everything else (the CLI, the MCP server, the
runner, over SSH too) talks to it through files in its folder:

  cmd_<seq>.json   {"protocol", "seq", "verb", "args", "timeout_s", "sent", "from"}   written atomically by the caller
  res_<seq>.json   {"protocol", "seq", "verb", "ok", "result" | "error", "seconds", "late"}   the bridge's answer
  heartbeat.json   rewritten about once a second: the bridge (pid, version, protocol, mode, kind, instance), its
                   state (idle / busy, the verb, since when, how long it may stay silent: its allowance; stopped)
                   and the instrument (`instrument`: what the translator's info() says, every few seconds)
  bridge.log       one line per command

The translator gives only its verbs ({name: Verb(fn, allowance_s, tier)}) and, if it wants, a function saying how
the instrument is (`info`) and a context its verbs get (`context`; default: a Call). Everything a command does or
sends is answered, never fatal to the bridge: an error is its answer. Built from dsxt's bridge (2026-12-08..10,
tested at the DSX); moved here for ftirt and instront (2026-12-11, labt 2026.12.10.21).

    from lab_translator import bridge
    VERBS = {"status": bridge.Verb(read_status, 10), "collect": bridge.Verb(collect, 600, tier=2)}
    b = bridge.Bridge("ftirt", VERBS, folder, version=__version__, info=omnic_info, mode="dde")
    bridge.main_serve(b, lifecycle=LIFE, holding=request_running)          # in OMNIC's session

    c = bridge.Client("ftirt", folder, start_hint="Start > ftirt > ftirt session, at the PC")
    c.call("collect", {"title": "..."}, timeout_s=600)                     # from anywhere: the result dict

dialogs: a function listing the instrument software's open modal dialogs (labt 2026.12.12.4; ftirt: "Smart Accessory
Change" at every OMNIC start, Experiment Setup left open): while it lists one, verbs of tier 1 or more (set, move)
are refused, naming it, and a read still answers. Put the same list in info(), so the heartbeat and the session
window show it.

watch, every_s (labt 2026.12.12.4; instront's Watch): a function reading the instrument (its status, its live values),
called on a thread of its own every every_s while no verb runs (a verb and it never touch the instrument at once:
one-client APIs, Bluehill's), its result in the heartbeat's `instrument` with `as_of` (a failure: reachable false,
why, code; the bridge goes on). A verb can `ctx.publish({...})` what it just read: the heartbeat has it at once,
`as_of_how: published`. Neither runs on the heartbeat's thread. So the session window shows the instrument live,
during a request too, without ever calling it; when nothing was published during a verb, `as_of` says how old the
values are (instront C3, 2026-12-12: Force and Displacement looked live while frozen).
"""
from __future__ import annotations

import itertools
import os
import socket
import threading
import time
import traceback
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import store

_SEQ_LOCK = threading.Lock()
_SEQ_COUNT = itertools.count(1)

PROTOCOL = 1             # the file protocol's own version; a translator may pass its own (both sides the same)
HEARTBEAT_S = 1.0
INFO_EVERY_S = 5.0       # how often the heartbeat asks the translator how the instrument is
WATCH_S = 5.0            # how often the watcher reads the instrument while the bridge is idle
FRESH_S = 5.0            # a heartbeat older than this, outside a busy verb's allowance: the bridge is not running
END_WAIT_S = 50.0        # the setup's end scripts give running requests about 60 s


@dataclass
class Verb:
    """One thing the bridge does: fn(ctx) -> dict (ctx: a Call, or the translator's context); allowance_s: how long
    it may keep the bridge busy (the client waits that long, the heartbeat says so); tier: 0 reads, 1 sets, 2 moves
    (a bridge can be limited to some tiers)."""
    fn: Callable
    allowance_s: float = 30.0
    tier: int = 0
    doc: str = ""


@dataclass
class Call:
    """What a verb gets by default: its arguments, the bridge, and when its answer is due (deadline: on
    time.monotonic(), labt 2026.12.12.4: a clock set by Windows' time sync cut waits short or stretched them)."""
    bridge: "Bridge"
    args: dict
    deadline: float
    seq: str | None = None

    def remaining(self) -> float:
        return max(0.0, self.deadline - time.monotonic())

    def publish(self, values: dict) -> None:
        """What the verb just read, into the heartbeat now (the session window stays live during a request, with no
        second call to the instrument: instront's `read` reads its channels every second anyway)."""
        self.bridge.publish(values)


class BridgeError(RuntimeError):
    """The bridge did not answer (not running, too slow) or refused; the message says what to do. `answer` (when it
    answered with an error): its error, what it did before failing (`did`, if the context says), its trace."""

    answer: dict = {}


# ==================================================================== the bridge (in the desktop session)
class Bridge:
    def __init__(self, tool: str, verbs: dict, folder, version: str = "", protocol: int = PROTOCOL,
                 info: Callable[[], dict] | None = None, mode: str = "", kind: str = "console",
                 tiers=None, context: Callable | None = None, dialogs: Callable[[], list] | None = None,
                 watch: Callable[[], dict] | None = None, every_s: float = WATCH_S):
        self.tool, self.verbs, self.version, self.protocol = tool, dict(verbs), version, protocol
        self.dialogs = dialogs                  # the software's open modal dialogs: verbs that change refused
        self.watch, self.every_s = watch, float(every_s)   # read the instrument while idle (instront's Watch)
        self._watched: dict = {}                # its last reading, or what a verb published: {..., as_of, as_of_how}
        self._io = threading.Lock()             # a verb or the watcher: never both at once (one-client APIs)
        self.info, self.mode, self.kind = info, mode, kind
        self.tiers = set(tiers) if tiers is not None else None      # None: every tier
        self.context = context                  # context(bridge, args, deadline, seq) -> what verbs get
        self.dir = Path(folder)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.started = time.time()
        self.instance = f"{os.getpid()}-{time.time_ns()}"    # pid alone is not enough: two in one process (tests)
        self.state, self.verb, self.seq, self.since, self.allowance = "idle", None, None, None, None
        self.instrument: dict = {}
        self._info: dict = {}
        self._info_at = 0.0
        self.handled = 0
        self._stop = threading.Event()
        self.stopped = threading.Event()        # set once the heartbeat says stopped
        self._lock = threading.Lock()

    # ---------------------------------------------------------------- heartbeat
    def heartbeat(self) -> dict:
        now = time.time()
        if self.info and (now - self._info_at >= INFO_EVERY_S or not self._info):
            try:
                self._info = dict(self.info() or {})
            except Exception as ex:  # noqa: BLE001
                self._info = {"reachable": False, "why": f"could not read: {type(ex).__name__}: {ex}"[:200]}
            self._info_at = now
        with self._lock:
            self.instrument = {**self._info, **self._watched}         # the watcher's reading over info's
            hb = {"tool": self.tool, "protocol": self.protocol, "version": self.version, "mode": self.mode,
                  "pid": os.getpid(), "kind": self.kind, "instance": self.instance,
                  "started": round(self.started, 3), "time": round(now, 3), "state": self.state,
                  "verb": self.verb, "seq": self.seq, "since": self.since, "allowance_s": self.allowance,
                  "handled": self.handled, "instrument": self.instrument}
        store.write_json(self.dir / "heartbeat.json", hb)
        return hb

    # ---------------------------------------------------------------- the watcher (labt 2026.12.12.4)
    def publish(self, values: dict) -> None:
        with self._lock:
            self._watched = {**self._watched, **dict(values), "as_of": round(time.time(), 3), "as_of_how": "published"}
        try:
            self.heartbeat()
        except Exception:  # noqa: BLE001
            pass

    def watch_once(self) -> bool:
        """One reading by the watcher, if no verb holds the instrument (else nothing: the next beat). True: read."""
        if self.watch is None or self._stop.is_set() or not self._io.acquire(blocking=False):
            return False
        try:
            if self._stop.is_set():                 # stopped meanwhile: what the bridge held may be closed now
                return False
            try:
                r = dict(self.watch() or {})
            except Exception as ex:  # noqa: BLE001  (a failure is a reading: the bridge goes on)
                r = {"reachable": False, "why": f"{type(ex).__name__}: {ex}"[:300], "code": type(ex).__name__}
            with self._lock:
                self._watched = {**r, "as_of": round(time.time(), 3), "as_of_how": "watched"}
            return True
        finally:
            self._io.release()

    def _watch_loop(self):
        """instront's Watch, for every translator: the instrument read every every_s while the bridge is idle, on
        this thread (never the heartbeat's: a reading waiting behind a running verb would leave the heartbeat stale),
        so the session window shows it live without calling the instrument."""
        while not self._stop.is_set():
            self.watch_once()
            self._stop.wait(self.every_s)

    def _beat(self):
        while not self._stop.is_set():
            try:
                self.heartbeat()
            except Exception:  # noqa: BLE001  (a heartbeat that failed once is written again next time)
                pass
            self._stop.wait(HEARTBEAT_S)

    # ---------------------------------------------------------------- commands
    def _refuse_dialogs(self, verb: str) -> str | None:
        if self.verbs[verb].tier >= 1 and self.dialogs is not None:
            try:
                open_ = [str(d) for d in (self.dialogs() or [])]
            except Exception as ex:  # noqa: BLE001
                open_ = [f"(could not tell: {type(ex).__name__}: {ex})"[:200]]
            if open_:
                return (f"{verb} refused: the software shows {', '.join(repr(d) for d in open_)}: close "
                        f"{'it' if len(open_) == 1 else 'them'} at the PC first (a command sent now could go into it)")
        return None

    def refuse(self, cmd: dict, *, check_dialogs: bool = True) -> str | None:
        verb = cmd.get("verb")
        if cmd.get("protocol") != self.protocol:
            return (f"protocol {cmd.get('protocol')} (this bridge speaks {self.protocol}): update {self.tool} on "
                    "both sides")
        if verb not in self.verbs:
            return f"unknown verb {verb!r}: this bridge does {', '.join(self.verbs)}"
        if self.tiers is not None and self.verbs[verb].tier not in self.tiers:
            return f"{verb} is tier {self.verbs[verb].tier}: this bridge acts on tiers {sorted(self.tiers)} only"
        return self._refuse_dialogs(verb) if check_dialogs else None

    def handle(self, cmd: dict) -> dict:
        """The shim: protocol, verb and tier checked here; dialogs checked under _io while busy; the verb itself is
        the translator's function."""
        seq, verb = cmd.get("seq"), cmd.get("verb")
        t0, m0 = time.time(), time.monotonic()          # t0: when (the heartbeat's since); m0: for durations
        res = {"protocol": self.protocol, "seq": seq, "verb": verb}
        refused = self.refuse(cmd, check_dialogs=False)
        if refused:
            return {**res, "ok": False, "error": refused}
        v = self.verbs[verb]
        timeout = float(cmd.get("timeout_s") or v.allowance_s)
        args, deadline = dict(cmd.get("args") or {}), m0 + 0.95 * timeout
        self._busy(verb, seq, t0, max(v.allowance_s, timeout))
        self._io.acquire()                      # a watcher's reading in progress ends first (dialogs too)
        ctx = None
        try:
            refused = self._refuse_dialogs(verb)
            if refused:
                res.update(ok=False, error=refused)
            else:
                ctx = self.context(self, args, deadline, seq) if self.context else Call(self, args, deadline, seq)
                res.update(ok=True, result=v.fn(ctx))
        except Exception as ex:  # noqa: BLE001
            res.update(ok=False, error=f"{type(ex).__name__}: {ex}"[:1000], trace=traceback.format_exc()[-2000:])
            did = getattr(ctx, "done", None)
            if did is not None:
                res["did"] = did
        finally:
            self._io.release()
            self._busy(None, None, None, None)
        dt = time.monotonic() - m0
        res["seconds"] = round(dt, 3)
        res["late"] = dt > 0.95 * timeout
        return res

    def _busy(self, verb, seq, since, allowance) -> None:
        with self._lock:
            if verb is None:
                self.handled += 1
            self.state = "busy" if verb else "idle"
            self.verb, self.seq, self.allowance = verb, seq, allowance
            self.since = round(since, 3) if since else None

    def pending(self) -> list[Path]:
        try:
            names = [e.name for e in os.scandir(self.dir) if e.name.startswith("cmd_") and e.name.endswith(".json")]
        except OSError:
            return []
        return [self.dir / n for n in sorted(names)]

    def serve_once(self) -> int:
        """Answer every waiting command, oldest first."""
        n = 0
        for p in self.pending():
            cmd = store.read_json(p)
            if not cmd:
                continue                    # being replaced, or unreadable for a moment: the next pass reads it
            try:
                p.unlink()                  # taken: the caller can no longer take it back
            except OSError:
                continue
            t0 = time.monotonic()
            try:
                res = self.handle(cmd)
            except Exception as ex:  # noqa: BLE001
                res = {"protocol": self.protocol, "seq": cmd.get("seq"), "verb": cmd.get("verb"), "ok": False,
                       "error": f"bridge error: {type(ex).__name__}: {ex}"[:1000]}
            res.setdefault("seconds", round(time.monotonic() - t0, 3))
            res.setdefault("late", False)
            try:
                store.write_json(self.dir / f"res_{cmd.get('seq')}.json", res)
                with open(self.dir / "bridge.log", "a", encoding="utf-8") as f:
                    f.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')} {cmd.get('seq')} {cmd.get('verb')} "
                            f"{'ok' if res.get('ok') else 'FAILED ' + str(res.get('error'))[:120]} "
                            f"{res['seconds']:.2f}s from {cmd.get('from', '?')}\n")
            except OSError:
                pass
            n += 1
        return n

    # ---------------------------------------------------------------- running
    def other_bridge(self) -> dict | None:
        """A live bridge already serving this folder (another process, or another Bridge): two would answer the
        same commands."""
        hb = store.read_json(self.dir / "heartbeat.json")
        if hb and hb.get("instance") != self.instance and hb.get("state") != "stopped" \
                and time.time() - float(hb.get("time") or 0) < 5 * HEARTBEAT_S:
            return hb
        return None

    def serve(self, poll: float = 0.1, stop: threading.Event | None = None) -> None:
        """Serve until stopped (stop_and_wait, the stop event, or an exception); the heartbeat then says stopped."""
        if stop is not None:
            self._stop = stop
        beat = threading.Thread(target=self._beat, name=f"{self.tool}-bridge-heartbeat", daemon=True)
        beat.start()
        if self.watch is not None:
            threading.Thread(target=self._watch_loop, name=f"{self.tool}-bridge-watch", daemon=True).start()
        try:
            while not self._stop.is_set():
                try:
                    busy = self.serve_once()
                except Exception:  # noqa: BLE001  (the folder unreadable for a moment: try again)
                    busy = 0
                if not busy:
                    self._stop.wait(poll)
        finally:
            self._stop.set()
            beat.join(timeout=2)
            with self._lock:
                self.state = "stopped"
            store.write_json(self.dir / "heartbeat.json", {**store.read_json(self.dir / "heartbeat.json"),
                                                           "state": "stopped", "time": round(time.time(), 3)})
            self.stopped.set()

    def serve_in_background(self, poll: float = 0.1) -> threading.Thread:
        """serve() in a daemon thread: a window that hosts the bridge (dsxt's session window), or a test."""
        t = threading.Thread(target=self.serve, kwargs={"poll": poll}, name=f"{self.tool}-bridge", daemon=True)
        t.start()
        return t

    def stop_and_wait(self, timeout: float = 5.0) -> bool:
        """Stop serving and wait until the heartbeat says stopped (dsxt 2026.12.09.2: a process ended right after
        asking left the heartbeat 'idle')."""
        self._stop.set()
        return self.stopped.wait(timeout)

    def end_when_free(self, holding: Callable[[], object] | None = None, timeout: float = END_WAIT_S,
                      poll: float = 0.5) -> bool:
        """The setup's request to end, or End session: while a request holds the instrument (holding() true: its
        runner alive), wait, up to timeout, so it can put the set-up back through this bridge first (dsxt H7,
        2026-12-09: the bridge ended right after STOP and the request could not); then stop. True: it was free."""
        t0 = time.monotonic()
        free = True
        if holding is not None:
            while holding():
                if time.monotonic() - t0 >= timeout:
                    free = False
                    break
                time.sleep(poll)
        self.stop_and_wait()
        return free


# ==================================================================== the bridge in the session window
RAISE = "session_raise"          # a second session writes it: the running window comes to the front


class Host:
    """The bridge served in a thread of the session window's process (dsxt's session.py, then ftirt's): a person at
    the PC sees the bridge, the request and STOP in one window, and ending the session ends the bridge, after a
    running request has put the set-up back (Nicola, 2026-12-11: the bridge belongs in the session window, not
    windowless beside it). The window keeps the main thread; sessionui.single is that window in single mode, and
    labt's facility window hosts the same bridge (close_extra=host.end_when_free).

        host = bridge.Host(make_bridge(kind="session"), holding=lambda: lock.holder())
        if host.start(): ...                       # refused while another bridge or session serves the folder
        host.end_when_free()                       # End session, the installer's request to end
    """

    def __init__(self, bridge: Bridge, holding: Callable[[], object] | None = None,
                 on_end: Callable[[], object] | None = None):
        self.bridge, self.holding, self.on_end = bridge, holding, on_end
        self.thread: threading.Thread | None = None
        self.error: str | None = None
        self._ended = False

    @property
    def folder(self) -> Path:
        return self.bridge.dir

    def other(self) -> dict | None:
        """A live bridge or session already serving this folder (its heartbeat: pid, kind)."""
        return self.bridge.other_bridge()

    def start(self, poll: float = 0.1) -> bool:
        other = self.other()
        if other:
            what = "a session" if other.get("kind") == "session" else "a bridge in a console"
            self.error = f"{what} (pid {other.get('pid')}) already serves {self.folder}"
            return False
        try:
            self.bridge.heartbeat()
        except Exception as ex:  # noqa: BLE001
            self.error = f"{type(ex).__name__}: {ex}"
            return False
        self.thread = self.bridge.serve_in_background(poll=poll)
        return True

    def serving(self) -> bool:
        return self.thread is not None and self.thread.is_alive() and not self.bridge.stopped.is_set()

    def _joined(self, ok: bool) -> bool:
        """The heartbeat says stopped a moment before the serving thread returns: wait for it (labt 2026.12.12.1).
        Then on_end, once (instront 2026-12-12: Bluehill's API takes one client at a time, and the bridge's link held
        it after the bridge stopped): after any verb or watcher reading in progress has finished."""
        if self.thread is not None:
            self.thread.join(5.0)
        if self.on_end is not None and not self._ended:
            self._ended = True
            got = self.bridge._io.acquire(timeout=30)
            try:
                self.on_end()
            except Exception:  # noqa: BLE001  (ending goes on)
                traceback.print_exc()
            finally:
                if got:
                    self.bridge._io.release()
        return ok

    def stop(self, timeout: float = 5.0) -> bool:
        return self._joined(self.bridge.stop_and_wait(timeout)) if self.thread is not None else True

    def end_when_free(self, timeout: float = END_WAIT_S) -> bool:
        """A running request first puts the set-up back through this bridge (up to timeout), then the bridge stops."""
        return self._joined(self.bridge.end_when_free(self.holding, timeout)) if self.thread is not None else True

    def ask_other_to_raise(self) -> None:
        store.write_json(self.folder / RAISE, {"pid": os.getpid(), "time": time.time()})

    def raise_asked(self) -> bool:
        p = self.folder / RAISE
        if not p.exists():
            return False
        try:
            p.unlink()
        except OSError:
            pass
        return True


def main_serve(b: Bridge, lifecycle=None, holding: Callable[[], object] | None = None, out=print,
               start_hint: str = "") -> int:
    """`<tool> bridge`: serve in this process until Ctrl+C or the setup's request to end (lifecycle: labt's
    Lifecycle; a running request first puts the set-up back). Refused while another bridge serves the folder."""
    other = b.other_bridge()
    if other:
        what = "window" if other.get("kind") == "session" else "bridge"
        out(f"Another {b.tool} {what} (pid {other.get('pid')}) is serving {b.dir}: stop it first.")
        return 1
    hb = b.heartbeat()
    out(f"{b.tool} bridge {b.version} ({b.mode or 'live'}) serving {b.dir}")
    if hb.get("instrument"):
        out(f"the instrument: {hb['instrument'].get('why') or hb['instrument']}")
    out("Ctrl+C stops it." + (f" {start_hint}" if start_hint else ""))
    if lifecycle is not None:
        lifecycle.watch_exit(on_exit=lambda: b.end_when_free(holding))
    try:
        b.serve()
    except KeyboardInterrupt:
        out("stopped")
    return 0


# ==================================================================== the client (anywhere, the same account)
class Client:
    """Talking to the bridge through its folder: any process of the same account, in any session (over SSH too).
    Alive = a fresh heartbeat, or a busy one still within its verb's allowance; a stale heartbeat is what *was*:
    reported as old, never compared with anything as if it were live."""

    def __init__(self, tool: str, folder, protocol: int = PROTOCOL, start_hint: str = ""):
        self.tool, self.dir, self.protocol = tool, Path(folder), protocol
        self.start_hint = start_hint or f"start it in the desktop session where {tool}'s instrument software runs"

    def heartbeat(self) -> dict:
        hb = store.read_json(self.dir / "heartbeat.json")
        if not hb:
            return {"present": False}
        hb["present"] = True
        hb["age_s"] = round(time.time() - float(hb.get("time") or 0), 1)
        return hb

    def alive(self, hb: dict | None = None) -> tuple[bool, str]:
        hb = self.heartbeat() if hb is None else hb
        name = f"the {self.tool} bridge"
        if not hb.get("present"):
            return False, f"{name} has never run with this folder ({self.dir}): {self.start_hint}"
        age = hb.get("age_s", 1e9)
        if hb.get("state") == "stopped":
            return False, f"{name} was stopped {age:.0f} s ago: {self.start_hint}"
        if age <= FRESH_S:
            return True, "fresh heartbeat"
        if hb.get("state") == "busy" and hb.get("since") and \
                time.time() - float(hb["since"]) <= float(hb.get("allowance_s") or 0) + FRESH_S:
            return True, f"busy with {hb.get('verb')} (within its allowance)"
        return False, (f"{name}'s heartbeat is {age:.0f} s old: it is not running, or its desktop session is not "
                       f"active; {self.start_hint}")

    @staticmethod
    def _seq() -> str:
        with _SEQ_LOCK:
            n = next(_SEQ_COUNT)
        return f"{time.time_ns():020d}_{os.getpid()}_{n:06d}"

    def _answer(self, res_path: Path, verb: str) -> dict | None:
        if not res_path.exists():
            return None
        res = store.read_json(res_path)
        if not res:
            return None                     # being written: the next look reads it
        try:
            res_path.unlink()
        except OSError:
            pass
        got_verb = res.get("verb")
        if got_verb and got_verb != verb:
            raise BridgeError(f"the {self.tool} bridge answered {got_verb!r} for {verb!r} (seq {res.get('seq')})")
        if not res.get("ok"):
            err = BridgeError(f"the {self.tool} bridge refused or failed {verb}: {res.get('error')}")
            err.answer = {k: res.get(k) for k in ("error", "did", "trace", "seconds")}
            raise err
        out = res.get("result")
        out = out if isinstance(out, dict) else {"value": out}
        out.setdefault("_bridge", {"seconds": res.get("seconds"), "late": res.get("late")})
        return out

    def _wait(self, res_path: Path, verb: str, until: float, poll: float, hb_every: float = 0.5) -> dict | None:
        """Look for the answer until `until`; give up early if the bridge stops (heartbeat looked at every 0.5 s)."""
        next_hb, dead_since = time.monotonic() + hb_every, None
        while time.monotonic() < until:
            out = self._answer(res_path, verb)
            if out is not None:
                return out
            now = time.monotonic()
            if now >= next_hb:
                hb = self.heartbeat()
                if self.alive(hb)[0]:
                    dead_since = None
                elif hb.get("state") == "stopped":
                    return self._answer(res_path, verb)     # it may have answered just before it stopped
                elif dead_since is None:
                    dead_since = now                        # a clock set meanwhile ages the heartbeat until its
                elif now - dead_since >= 2 * HEARTBEAT_S + hb_every:   # next beat: dead only if it stays so
                    return self._answer(res_path, verb)
                next_hb = now + hb_every
            time.sleep(poll)
        return None

    def call(self, verb: str, args: dict | None = None, timeout_s: float = 30.0, poll: float = 0.05,
             require_alive: bool = True, late_s: float = 0.0) -> dict:
        """Send one command and wait for its answer: the verb's result (a dict, with _bridge: seconds, late).
        BridgeError when the bridge is not alive, does not answer within timeout_s, or answers with an error.
        late_s: when the bridge took the command but is slower than timeout_s, wait that much longer for its answer
        (marked _bridge.late_answer), so what it did is known (dsxt C1: an answer after 316 s, nobody listening)."""
        if require_alive:
            ok, why = self.alive()
            if not ok:
                raise BridgeError(why)
        seq = self._seq()
        cmd = {"protocol": self.protocol, "seq": seq, "verb": verb, "args": args or {}, "timeout_s": timeout_s,
               "sent": round(time.time(), 3), "from": f"{socket.gethostname()}:{os.getpid()}"}
        store.write_json(self.dir / f"cmd_{seq}.json", cmd)
        res_path = self.dir / f"res_{seq}.json"
        out = self._wait(res_path, verb, time.monotonic() + timeout_s, poll)
        if out is not None:
            return out
        try:                                # not answered: take the command back if the bridge has not taken it
            (self.dir / f"cmd_{seq}.json").unlink()
            taken = False
        except OSError:
            taken = True
        if taken and late_s > 0:
            out = self._wait(res_path, verb, time.monotonic() + late_s, max(poll, 0.2))
            if out is not None:
                out["_bridge"]["late_answer"] = True
                return out
        ok, why = self.alive()
        raise BridgeError(f"no answer to {verb} within {timeout_s + (late_s if taken else 0):.0f} s"
                          + ("; the bridge took the command and may still answer" if taken else "")
                          + ("" if ok else f"; {why}"))
