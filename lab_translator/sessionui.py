"""sessionui.py: the session window on the instrument PC (`<tool> session`, Start > <tool> > <tool> session):
tkinter, no console. ls6t's layout after its field tests, as phnt has it, for every translator.

Top to bottom: whose session and until when; the line to type in the chat with Copy, New code, the code's time left
and a QR code (to scan with a phone and paste on the computer); whether a chat is paired; where the client comes
from; the instrument now (the translator's rows) and the request, with the operator's question (Yes and No side by
side on the left: a Yes at the right edge was not seen; Yes enabled after a short delay); STOP, large and red, at
once (ls6t: a confirmation dialog delayed two STOPs by 15-25 s), grey when there is nothing to stop; a message line
cleared after 15 s; End session (asks first: the chat loses access, a running request keeps running); Always on top
(ticked by default and kept: dsxt 2026-12-09, the instrument's own software filled the screen and hid the window
and its STOP); and the reminder to lock the screen, not to log off.

What the window shows comes from `texts(session, view, now)`, a plain function tested without a display. The
translator gives a `panel`: view() -> {"rows": [[label, text], ...], "warnings": [...], "request": {"request",
"line", "question", "can_answer", "can_stop", ...}}, stop(request, body), answer(request, yes, body), close().
body is the view's "request" dict the window was showing when the button was pressed (with "yes" for an answer),
so any key the panel put there (ls6t's question "seq") comes back and the panel answers only that question; a
stop/answer without body is called without it. A dict returned with "ok" false: its "error" shows on the window.

**Actions of the panel's own** (phnt 2026.12.17.1, its sample exchange; labt 2026.12.17.1), optional: actions() ->
[{"id": "unload", "label": "Unload sample"}, ...] (an "enabled": False greys one out), shown as buttons under the
request, only while no request runs (nothing to stop or answer) and the session goes on; a click calls act(id) in a
thread of its own (the window goes on), its buttons greyed until it returns; a dict with "ok" false shows its
"error", one with a "request" says it started. A panel without actions() shows none. Like view(), **actions() never
waits**. act() starts a request (phnt: `api.exchange`) and refuses by itself when the instrument is busy: the buttons
are hidden while a request runs, not locked against one starting from the chat a moment later. A step that changes the
instrument asks its question through that request, as usual (Yes after a short delay). Only in the windows at the PC:
the browser panel on the network port has none.

**`panel.view()` must never wait** (ftirt 2026.12.11.48: the whole desktop slowed down): it runs on the window's thread
every second, in the process that also serves the bridge. No verb, no call to the instrument or its software (DDE,
UI Automation, an SDK), no network: what it shows comes from files (the bridge's heartbeat, whose `instrument` is
what the translator's `bridge.info` found; the request's folder) or a cache another thread fills.

Single mode (not a facility PC; labt 2026.12.10.23): `single_main(host, panel, ...)`, the window of the bridge the
session hosts (bridge.Host): the bridge, the translator's rows, the request with Yes / No and STOP, the last steps,
End session, Always on top; `single_texts` is what it shows, tested without a display. The facility window hosts the
same bridge: `main(factory, panel, close_extra=host.end_when_free)`.
"""
from __future__ import annotations

import time
from pathlib import Path

from . import __version__, netpanel, store
from .sessions import END_ANSWER_S, Refused, Session, _hm

RELEASES = "https://github.com/feranick/lab_translator/releases/latest"


def client_hint(tool: str, repo: str = "") -> str:
    """Where labt-client comes from: the entry for any instrument first, from labt (most people use one at a time);
    this instrument's own, from the translator's releases, for several at once (labt .26: each translator releases its
    own; 2026-12-09: the Phenom's extension was taken for the DSX's)."""
    own = f"{repo.rstrip('/')}/releases/latest" if repo else f"{tool}'s releases"
    return (f"First time? Your chat needs labt-client, once: {RELEASES} (Claude desktop: labt-client.mcpb; other chat "
            "apps: labt-client-setup.exe on Windows, install-labt-client.sh on a Mac or Linux). To use several "
            f"instruments at once: labt-client-{tool} from {own}. "
            "labt's user's guide (USER_GUIDE.md) says how.")


YES_DELAY_S = 3.0
MESSAGE_S = 15.0
STOP_RED, STOP_IDLE = "#c62828", "#b9b9b9"
PREFS = "session_window.json"


def qr_png(text: str, scale: int = 4) -> bytes | None:
    """The line as a QR code (PNG), or None without segno."""
    try:
        import segno
    except ImportError:
        return None
    import io
    buf = io.BytesIO()
    segno.make(text, error="m").save(buf, kind="png", scale=scale, border=2)
    return buf.getvalue()


def prefs_path(s: Session) -> Path:
    return Path(s.inst.home()) / PREFS


def on_top(s: Session) -> bool:
    return bool(store.read_json(prefs_path(s)).get("on_top", True))


def set_on_top(s: Session, on: bool) -> None:
    try:
        store.write_json(prefs_path(s), {**store.read_json(prefs_path(s)), "on_top": bool(on)})
    except OSError:
        pass


def texts(s: Session, view: dict, now: float | None = None, asked_at: float | None = None,
          actions: list | None = None, acting: bool = False) -> dict:
    """Everything the window shows, from the session and the translator's view (actions: panel_actions)."""
    now = time.time() if now is None else now
    inst = s.inst
    out = {"title": f"{inst.tool} session: {s.display}",
           "header": f"{inst.title[:1].upper()}{inst.title[1:]}: session for {s.display}" if not s.ended
           else "Session ended",
           "sub": (f"Since {_hm(s.started)} · until {s.until_text()} · "
                   + ("unsupervised runs allowed" if s.unsupervised else "your requests must end within the session"))
           if not s.ended else f"{s.ended}. A running request goes on; a new session reaches it.",
           "line": s.line() if not s.ended else "",
           "leave": (f"Leaving {inst.title}: lock the screen (Windows + L). Do not log off or switch user: that ends "
                     "this session and your measurements."),
           "version": f"{inst.tool} {inst.version} · labt {__version__}".replace("  ", " ")}
    cs = s.code_state()
    out["code"] = (f"code valid {cs['left_s'] // 60}:{cs['left_s'] % 60:02d}" if cs["live"] else
                   "code expired or used: press New code for another chat")
    out["paired"] = (f"Paired with a chat at {_hm(s.paired_at)}" if s.token_hash and s.paired_at else
                     "No chat paired yet")
    rc = s.reach
    out["reach"] = ("" if rc is None or rc.get("ok") else
                    f"{rc.get('note') or 'This account cannot reach the instrument'} ({rc.get('error')})")
    out["rows"] = "\n".join(f"{r[0]}: {r[1]}" for r in (view.get("rows") or [])[:10] if len(r) >= 2)
    out["warnings"] = "\n".join(str(w) for w in (view.get("warnings") or [])[:4])
    rv = view.get("request") or {}
    out["request"] = rv.get("request")
    out["request_line"] = rv.get("line") or "No request running"
    out["question"] = rv.get("question") or ""
    asking = bool(rv.get("can_answer") and rv.get("request"))
    out["yes"] = asking and asked_at is not None and now - asked_at >= YES_DELAY_S
    out["no"] = asking
    out["stop"] = bool(rv.get("can_stop"))
    out["stop_bg"] = STOP_RED if out["stop"] else STOP_IDLE
    out["actions"] = action_buttons(actions or [], view, acting, over=bool(s.ended))
    return out


def refused_text(e: Exception) -> str:
    return f"No session:\n\n{e}"



def _told(rv, done: str) -> str:
    if isinstance(rv, dict) and rv.get("ok") is False:
        return str(rv.get("error") or "not done")
    return done


def answer(panel, request, yes: bool, shown: dict) -> str:
    """The window's Yes / No: panel.answer with the request dict the window showed (and "yes"); the line to show."""
    body = dict(shown or {}, request=request, yes=yes)
    try:
        rv = panel.answer(request, yes, body) if netpanel._takes(panel.answer, 3) else panel.answer(request, yes)
    except Exception as e:  # noqa: BLE001 - the window says what failed
        rv = {"ok": False, "error": f"{type(e).__name__}: {e}"}
    return _told(rv, "answered yes" if yes else "answered no")


def stop_request(panel, request, shown: dict) -> str:
    """The window's STOP: panel.stop with the request dict the window showed; the line to show."""
    body = dict(shown or {}, request=request)
    try:
        rv = panel.stop(request, body) if netpanel._takes(panel.stop, 2) else panel.stop(request)
    except Exception as e:  # noqa: BLE001
        rv = {"ok": False, "error": f"{type(e).__name__}: {e}"}
    return _told(rv, "STOP sent")


MAX_ACTIONS = 6


def panel_actions(panel) -> list[dict]:
    """The panel's own actions as [{"id", "label", "enabled"}]: none without actions(), or when it fails or gives
    something else; at most MAX_ACTIONS, an id at most once."""
    fn = getattr(panel, "actions", None) if panel is not None else None
    if not callable(fn) or not callable(getattr(panel, "act", None)):
        return []
    try:
        got = fn()
    except Exception:  # noqa: BLE001 - no buttons rather than a broken window
        return []
    out, seen = [], set()
    for a in got if isinstance(got, (list, tuple)) else []:
        if not isinstance(a, dict):
            continue
        aid, label = str(a.get("id") or "").strip(), str(a.get("label") or "").strip()
        if aid and label and aid not in seen:
            seen.add(aid)
            out.append({"id": aid, "label": label, "enabled": a.get("enabled", True) is not False})
    return out[:MAX_ACTIONS]


def action_buttons(actions: list[dict], view: dict, acting: bool = False, over: bool = False) -> list[dict]:
    """The buttons the window shows: the actions while no request runs (nothing to stop or answer) and the session
    goes on (over: ended, or ending); each enabled unless greyed by the panel or while one is acting."""
    rv = view.get("request") or {}
    if over or rv.get("can_stop") or rv.get("can_answer"):
        return []
    return [dict(a, enabled=bool(a.get("enabled", True)) and not acting) for a in actions]


def act(panel, action_id: str, label: str = "") -> str:
    """A click on one of the panel's actions: panel.act(id); the line to show."""
    label = label or action_id
    try:
        rv = panel.act(action_id)
    except Exception as e:  # noqa: BLE001
        rv = {"ok": False, "error": f"{type(e).__name__}: {e}"}
    if isinstance(rv, dict) and rv.get("ok") is not False and rv.get("request"):
        return f"{label}: request {rv['request']} started"
    return _told(rv, f"{label}: done")


class ActionRow:
    """The buttons of the panel's actions in a Tk frame (both windows): rebuilt when the actions change, their state
    set each second; a click runs act() in a thread, its line picked up by poll() on the window's thread."""

    def __init__(self, parent, panel):
        import tkinter as tk
        self.tk, self.panel = tk, panel
        self.frame = tk.Frame(parent)
        self.frame.pack(fill="x", pady=(2, 4))
        self.key, self.buttons, self.acting, self.said = None, {}, False, None

    def _click(self, aid: str, label: str):
        if self.acting:
            return
        self.acting = True
        import threading

        def run():
            line = act(self.panel, aid, label)
            self.said, self.acting = line, False
        threading.Thread(target=run, daemon=True).start()

    def show(self, buttons: list[dict]):
        key = tuple((b["id"], b["label"]) for b in buttons)
        if key != self.key:
            for w in self.buttons.values():
                w.destroy()
            self.buttons = {}
            for b in buttons:
                w = self.tk.Button(self.frame, text=b["label"],
                                   command=lambda i=b["id"], lb=b["label"]: self._click(i, lb))
                w.pack(side="left", padx=(0, 6))
                self.buttons[b["id"]] = w
            self.key = key
        for b in buttons:
            self.buttons[b["id"]].configure(state="normal" if b["enabled"] else "disabled")

    def poll(self) -> str | None:
        line, self.said = self.said, None
        return line


def main(s_or_factory, panel, close_extra=None, minimized: bool = False, close_after: float | None = None) -> int:
    """The window for a session (or a function that makes one: its refusal shown in a dialog). close_extra: called
    once the window closes (dsxt: what else the process serves). minimized: opened as an icon on the taskbar (a
    translator's session at log-in: ftirt E3, 2026-12-12, a full window at every log-in without it; the shortcut's
    own SW_SHOWMINIMIZED is ignored by Tk). close_after: the session ends after that many seconds, without asking
    (tests: instront 2026-12-12, a test session on a facility PC never ended)."""
    import base64
    import threading
    import tkinter as tk
    from tkinter import messagebox

    if callable(s_or_factory) and not isinstance(s_or_factory, Session):
        try:
            s = s_or_factory()
        except (Refused, RuntimeError) as e:
            r = tk.Tk()
            r.withdraw()
            messagebox.showerror("session", refused_text(e))
            r.destroy()
            if panel is not None:
                panel.close()
            return 2
    else:
        s = s_or_factory
    if s.server is not None:
        threading.Thread(target=s.server.serve_forever, kwargs={"poll_interval": 0.5}, daemon=True).start()

    root = tk.Tk()
    t0 = texts(s, {})
    root.title(t0["title"])
    root.minsize(660, 500)
    big = ("Consolas", 18) if root.tk.call("tk", "windowingsystem") == "win32" else ("Menlo", 17)
    pad = {"padx": 14, "pady": 4}
    hdr = tk.Label(root, font=("Segoe UI", 15, "bold"), anchor="w")
    hdr.pack(fill="x", **pad)
    sub = tk.Label(root, anchor="w", fg="#555")
    sub.pack(fill="x", padx=14)

    box = tk.LabelFrame(root, text="Type this line in the chat", padx=10, pady=8)
    box.pack(fill="x", padx=14, pady=8)
    line = tk.Entry(box, font=big, relief="flat", readonlybackground=root.cget("bg"))
    line.pack(anchor="w")
    row = tk.Frame(box)
    row.pack(fill="x", pady=4)
    msg = tk.StringVar()
    said = {"t": 0.0}

    def say(t: str):
        msg.set(t)
        said["t"] = time.monotonic()

    def copy():
        root.clipboard_clear()
        root.clipboard_append(s.line())
        say("copied")

    def new_code():
        s.new_code()
        draw_line()
        say("a new code: the previous one no longer works")

    tk.Button(row, text="Copy", command=copy, width=10).pack(side="left")
    tk.Button(row, text="New code", command=new_code, width=10).pack(side="left", padx=6)
    code_left = tk.Label(row, fg="#555")
    code_left.pack(side="left", padx=8)
    qr = tk.Label(box)
    qr.pack(anchor="w", pady=4)
    paired = tk.Label(box, anchor="w")
    paired.pack(fill="x")
    tk.Label(box, text=client_hint(s.inst.tool, s.inst.repo), anchor="w", fg="#777", wraplength=620, justify="left").pack(fill="x")
    reach = tk.Label(root, anchor="w", fg="#b00020", wraplength=620, justify="left")
    reach.pack(fill="x", padx=14)

    now_box = tk.LabelFrame(root, text=f"{s.inst.title[:1].upper()}{s.inst.title[1:]} now", padx=10, pady=6)
    now_box.pack(fill="both", expand=True, padx=14, pady=4)
    rows = tk.Label(now_box, anchor="w", justify="left", font=("Segoe UI", 10))
    rows.pack(fill="x")
    warns = tk.Label(now_box, anchor="w", justify="left", fg="#b00020", wraplength=600)
    warns.pack(fill="x")
    req = tk.Label(now_box, anchor="w", justify="left", font=("Segoe UI", 11, "bold"), wraplength=600)
    req.pack(fill="x", pady=(6, 0))
    q = tk.Label(now_box, anchor="w", justify="left", wraplength=600, fg="#8a4b00")
    q.pack(fill="x")
    qrow = tk.Frame(now_box)
    qrow.pack(fill="x", pady=4)
    state = {"asked": None, "asked_at": None, "req": None, "shown": {}}

    def ans(yes: bool):
        if state["req"] and panel is not None:
            say(answer(panel, state["req"], yes, state["shown"]))

    yes_b = tk.Button(qrow, text="Yes, go ahead", width=14, command=lambda: ans(True))
    no_b = tk.Button(qrow, text="No, do not run", width=14, command=lambda: ans(False))
    yes_b.pack(side="left")
    no_b.pack(side="left", padx=6)
    acts = ActionRow(now_box, panel)

    def stop():
        say(stop_request(panel, state["req"], state["shown"]) if panel is not None else "STOP sent")  # no dialog

    stop_b = tk.Button(root, text="STOP", command=stop, fg="white", activebackground="#8e0000",
                       font=("Segoe UI", 16, "bold"), height=1)
    stop_b.pack(fill="x", padx=14, pady=6)
    tk.Label(root, textvariable=msg, anchor="w", fg="#333").pack(fill="x", padx=14)
    bottom = tk.Frame(root)
    bottom.pack(fill="x", padx=14, pady=4)
    top_var = tk.BooleanVar(value=on_top(s))

    def apply_on_top():
        root.attributes("-topmost", bool(top_var.get()))
        set_on_top(s, top_var.get())

    tk.Checkbutton(bottom, text="Always on top", variable=top_var, command=apply_on_top).pack(side="left")
    root.attributes("-topmost", bool(top_var.get()))

    def end_session():
        if messagebox.askyesno(t0["title"], "End this session? The chat loses access at once. A request that is "
                                            "running keeps running; its results stay in your folder."):
            finish(f"ended at {s.inst.title}")

    tk.Button(bottom, text="End session", command=end_session).pack(side="right")
    leave = tk.Label(root, fg="#c25e00", wraplength=620, justify="left", anchor="w")
    leave.pack(fill="x", padx=14)
    ver = tk.Label(root, fg="#999", anchor="e")
    ver.pack(fill="x", padx=14, pady=(0, 6))
    img = {"qr": None, "text": None}

    def draw_line():
        t = s.line()
        if img["text"] == t:
            return
        line.configure(state="normal", width=len(t) + 1)     # the whole line, never cut (the window widens)
        line.delete(0, "end")
        line.insert(0, t)
        line.configure(state="readonly")
        png = qr_png(t)
        if png:
            img["qr"] = tk.PhotoImage(data=base64.b64encode(png).decode())
            qr.configure(image=img["qr"])
        img["text"] = t

    closing = {"done": False, "scheduled": False}
    timer = {"id": None}

    def finish(reason: str):
        s.end(reason)
        if not closing["scheduled"]:                 # the port answers with the reason a little longer, then closes
            closing["scheduled"] = True
            root.after(int(END_ANSWER_S * 1000), close)

    def close():
        if closing["done"]:
            return
        closing["done"] = True
        if timer["id"] is not None:                  # no refresh after the window is gone (Tcl's "invalid command")
            try:
                root.after_cancel(timer["id"])
            except Exception:  # noqa: BLE001
                pass
        try:
            s.close(wait=False)
        finally:
            if panel is not None:
                panel.close()
            if close_extra:
                close_extra()
            root.destroy()

    root.protocol("WM_DELETE_WINDOW", lambda: close() if s.ended else end_session())

    def refresh():
        if closing["done"]:
            return
        r = s.ended or s.tick()                      # ended here, by the admin, by its time, or by another thread
        if r:
            finish(r)
        try:
            v = panel.view() if panel is not None else {}
        except Exception as e:  # noqa: BLE001
            v = {"rows": [], "request": {"line": f"could not read: {e}"}}
        rv = v.get("request") or {}
        now_m = time.monotonic()
        key = (rv.get("request"), rv.get("question")) if rv.get("can_answer") else None
        if key != state["asked"]:
            state["asked"], state["asked_at"] = key, now_m
        state["req"], state["shown"] = rv.get("request"), dict(rv)
        t = texts(s, v, now=now_m, asked_at=state["asked_at"], actions=panel_actions(panel), acting=acts.acting)
        acts.show(t["actions"])
        done = acts.poll()
        if done:
            say(done)
        hdr.configure(text=t["header"])
        sub.configure(text=t["sub"])
        code_left.configure(text=t["code"] if not s.ended else "")
        paired.configure(text=t["paired"])
        reach.configure(text=t["reach"])
        rows.configure(text=t["rows"])
        warns.configure(text=t["warnings"])
        req.configure(text=t["request_line"])
        q.configure(text=t["question"])
        yes_b.configure(state="normal" if t["yes"] else "disabled")
        no_b.configure(state="normal" if t["no"] else "disabled")
        stop_b.configure(state="normal" if t["stop"] else "disabled", bg=t["stop_bg"])
        leave.configure(text=t["leave"])
        ver.configure(text=t["version"])
        if msg.get() and now_m - said["t"] > MESSAGE_S:
            msg.set("")
        if not s.ended:
            draw_line()
        elif img["text"] is not None:                # ended: the line and its QR code are of no use any more
            line.configure(state="normal")
            line.delete(0, "end")
            line.configure(state="readonly")
            qr.configure(image="")
            img.update(qr=None, text=None)
        timer["id"] = root.after(1000, refresh)

    draw_line()
    if minimized:
        root.iconify()
    if close_after:
        root.after(int(float(close_after) * 1000), lambda: finish(f"ended after {close_after:g} s (a test)"))
    refresh()
    root.mainloop()
    return 0


# ==================================================================== single mode: the bridge's session window
# `<tool> session` on a PC that is not a facility PC (labt 2026.12.10.23; dsxt's session.py, then ftirt's): the
# bridge served in a thread of this window (bridge.Host), and what a person at the PC needs in one place: the bridge
# (idle, or the verb it is answering), the translator's rows (its instrument now), the request with its go-ahead
# question (Yes / No) and STOP, the last steps (bridge.log), End session (a running request is stopped and puts the
# set-up back first, then the bridge stops) and Always on top. One at a time: a second session brings the first to
# the front. The translator gives the same `panel` as for the facility window.

LOG_LINES = 6


def bridge_line(hb: dict | None) -> str:
    hb = hb or {}
    if hb.get("state") == "busy":
        text = f"answering {hb.get('verb')} (#{hb.get('seq')})"
    else:
        text = hb.get("state") or "starting"
    if hb.get("started"):
        text += f"; {hb.get('handled', 0)} answered since {_hm(hb['started'])}"
    return text


def log_tail(folder, n: int = LOG_LINES) -> list[str]:
    if n <= 0:
        return []
    max_bytes = max(4096, int(n) * 512)
    try:
        with open(Path(folder) / "bridge.log", "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - max_bytes))
            data = f.read().decode("utf-8", "replace")
    except OSError:
        return []
    lines = data.splitlines()
    if size > max_bytes:
        lines = lines[1:]
    return [ln.rstrip() for ln in lines[-n:]]


def single_texts(tool: str, title: str, version: str, hb: dict | None, view: dict, log: list[str],
                 now: float | None = None, asked_at: float | None = None, ending: bool = False,
                 sim: bool = False, actions: list | None = None, acting: bool = False) -> dict:
    """Everything the single-mode window shows: the bridge's heartbeat, the translator's view, the last steps, the
    panel's actions (panel_actions)."""
    now = time.time() if now is None else now
    rows = [("Bridge", bridge_line(hb))] + [(str(r[0]), str(r[1])) for r in (view.get("rows") or [])[:10]
                                            if len(r) >= 2]
    rv = view.get("request") or {}
    asking = bool(rv.get("can_answer") and rv.get("request")) and not ending
    return {"title": f"{tool} session {version}" + (" (simulator)" if sim else ""),
            "rows": "\n".join(f"{a}: {b}" for a, b in rows),
            "warnings": "\n".join(str(w) for w in (view.get("warnings") or [])[:4]),
            "request": rv.get("request"),
            "request_line": ("stopping: the set-up is being put back, then the session ends" if ending and rv
                             else rv.get("line") or "No request running"),
            "question": "" if ending else rv.get("question") or "",
            "yes": asking and asked_at is not None and now - asked_at >= YES_DELAY_S,
            "no": asking,
            "stop": bool(rv.get("can_stop")) and not ending,
            "stop_bg": STOP_RED if rv.get("can_stop") and not ending else STOP_IDLE,
            "actions": action_buttons(actions or [], view, acting, over=ending),
            "log": "\n".join(log) or "(none yet)",
            "leave": (f"Leaving {title}: lock the screen (Windows + L) or disconnect. Do not log off: that ends this "
                      "session, its bridge and the instrument's software."),
            "version": f"{tool} {version} · labt {__version__}"}


def _host_on_top(host) -> bool:
    return bool(store.read_json(Path(host.folder) / PREFS).get("on_top", True))


def _host_set_on_top(host, on: bool) -> None:
    try:
        store.write_json(Path(host.folder) / PREFS, {**store.read_json(Path(host.folder) / PREFS), "on_top": bool(on)})
    except OSError:
        pass


def single(host, panel, tool: str, title: str, version: str, minimized: bool = False,
           close_after: float | None = None, sim: bool = False) -> int:
    """The window (Tk), with host's bridge already serving. Returns when the session ends or the bridge stops."""
    import tkinter as tk
    from tkinter import messagebox

    from .bridge import END_WAIT_S
    root = tk.Tk()
    t0 = single_texts(tool, title, version, {}, {}, [], sim=sim)
    root.title(t0["title"])
    root.minsize(600, 420)
    pad = {"padx": 14, "pady": 4}
    now_box = tk.LabelFrame(root, text=f"{title[:1].upper()}{title[1:]} now", padx=10, pady=6)
    now_box.pack(fill="x", **pad)
    rows = tk.Label(now_box, anchor="w", justify="left", font=("Segoe UI", 10), wraplength=560)
    rows.pack(fill="x")
    warns = tk.Label(now_box, anchor="w", justify="left", fg="#b00020", wraplength=560)
    warns.pack(fill="x")
    req = tk.Label(now_box, anchor="w", justify="left", font=("Segoe UI", 11, "bold"), wraplength=560)
    req.pack(fill="x", pady=(6, 0))
    q = tk.Label(now_box, anchor="w", justify="left", wraplength=560, fg="#8a4b00")
    q.pack(fill="x")
    qrow = tk.Frame(now_box)
    qrow.pack(fill="x", pady=4)
    msg = tk.StringVar()
    said = {"t": 0.0}
    state = {"asked": None, "asked_at": None, "req": None, "shown": {}, "t0": None}

    def say(t: str):
        msg.set(t)
        said["t"] = time.monotonic()

    def ans(yes: bool):
        if state["req"]:
            say(answer(panel, state["req"], yes, state["shown"]))

    yes_b = tk.Button(qrow, text="Yes, go ahead", width=14, command=lambda: ans(True))
    no_b = tk.Button(qrow, text="No, do not run", width=14, command=lambda: ans(False))
    yes_b.pack(side="left")
    no_b.pack(side="left", padx=6)
    acts = ActionRow(now_box, panel)

    def stop():
        say(stop_request(panel, state["req"], state["shown"]))          # at once: no dialog (ls6t)

    stop_b = tk.Button(root, text="STOP", command=stop, fg="white", activebackground="#8e0000",
                       font=("Segoe UI", 16, "bold"), height=1)
    stop_b.pack(fill="x", padx=14, pady=6)
    tk.Label(root, textvariable=msg, anchor="w", fg="#333").pack(fill="x", padx=14)
    tk.Label(root, text="Last steps", font=("Segoe UI", 9, "bold"), anchor="w").pack(fill="x", padx=14)
    log = tk.Label(root, anchor="nw", justify="left", font=("Consolas", 8), fg="#444")
    log.pack(fill="both", expand=True, padx=14)
    bottom = tk.Frame(root)
    bottom.pack(fill="x", padx=14, pady=4)
    top_var = tk.BooleanVar(value=_host_on_top(host))

    def apply_on_top():
        root.attributes("-topmost", bool(top_var.get()))
        _host_set_on_top(host, top_var.get())

    tk.Checkbutton(bottom, text="Always on top", variable=top_var, command=apply_on_top).pack(side="left")
    root.attributes("-topmost", bool(top_var.get()))
    leave = tk.Label(root, fg="#c25e00", wraplength=580, justify="left", anchor="w")
    leave.pack(fill="x", padx=14)
    ver = tk.Label(root, fg="#999", anchor="e")
    ver.pack(fill="x", padx=14, pady=(0, 6))
    timer = {"id": None, "done": False}

    def close():
        if timer["done"]:
            return
        timer["done"] = True
        if timer["id"] is not None:
            try:
                root.after_cancel(timer["id"])
            except Exception:  # noqa: BLE001
                pass
        try:
            panel.close()
        finally:
            root.destroy()

    def finish():
        """After STOP: the request puts the set-up back through this bridge and lets the instrument go; then the
        bridge stops (dsxt H7, 2026-12-09: stopping it at once left the set-up unrestored)."""
        if host.holding and host.holding() and time.monotonic() - state["t0"] < END_WAIT_S:
            root.after(500, finish)
            return
        host.stop()
        close()

    def end(ask: bool = True):
        if state["t0"]:
            return
        if ask and state["req"] and not messagebox.askyesno(
                t0["title"], f"Request {state['req']} is running. Stop it and end the session? The set-up is put "
                             "back first."):
            return
        state["t0"] = time.monotonic()
        if state["req"]:
            stop()
        finish()

    tk.Button(bottom, text="End session", command=end).pack(side="right")
    root.protocol("WM_DELETE_WINDOW", end)

    def refresh():
        if timer["done"]:
            return
        try:
            v = panel.view()
        except Exception as e:  # noqa: BLE001
            v = {"rows": [], "request": {"line": f"could not read: {e}"}}
        rv = v.get("request") or {}
        now_m = time.monotonic()
        key = (rv.get("request"), rv.get("question")) if rv.get("can_answer") else None
        if key != state["asked"]:
            state["asked"], state["asked_at"] = key, now_m
        state["req"], state["shown"] = rv.get("request"), dict(rv)
        t = single_texts(tool, title, version, store.read_json(Path(host.folder) / "heartbeat.json"), v,
                         log_tail(host.folder), now=now_m, asked_at=state["asked_at"], ending=bool(state["t0"]),
                         sim=sim, actions=panel_actions(panel), acting=acts.acting)
        acts.show(t["actions"])
        done = acts.poll()
        if done:
            say(done)
        rows.configure(text=t["rows"])
        warns.configure(text=t["warnings"])
        req.configure(text=t["request_line"])
        q.configure(text=t["question"])
        yes_b.configure(state="normal" if t["yes"] else "disabled")
        no_b.configure(state="normal" if t["no"] else "disabled")
        stop_b.configure(state="normal" if t["stop"] else "disabled", bg=t["stop_bg"])
        log.configure(text=t["log"])
        leave.configure(text=t["leave"])
        ver.configure(text=t["version"])
        if msg.get() and now_m - said["t"] > MESSAGE_S:
            msg.set("")
        if host.raise_asked():
            root.deiconify()
            root.lift()
            root.attributes("-topmost", True)
            root.after(500, lambda: root.attributes("-topmost", bool(top_var.get())))
        if not host.serving() and not state["t0"]:
            close()                                  # the bridge ended (the installer's request): nothing to show
            return
        timer["id"] = root.after(1000, refresh)

    if minimized:
        root.iconify()
    if close_after:
        root.after(int(close_after * 1000), lambda: end(ask=False))
    refresh()
    root.mainloop()
    return 0


def tell(title: str, msg: str) -> None:
    """A message the person sees: a dialog under pythonw (no console), else the console."""
    try:
        import tkinter as tk
        from tkinter import messagebox
        r = tk.Tk()
        r.withdraw()
        messagebox.showinfo(title, msg)
        r.destroy()
    except Exception:  # noqa: BLE001
        import sys
        if sys.stderr:
            sys.stderr.write(msg + "\n")


def single_main(host, panel, tool: str, title: str, version: str, lifecycle=None, minimized: bool = False,
                close_after: float | None = None, sim: bool = False) -> int:
    """`<tool> session` in single mode: one at a time (a second brings the first to the front), the bridge started
    in this process, the installer's request to end honoured (a running request put back first), the window; without
    Tk the bridge serves until Ctrl+C, as `<tool> bridge` does."""
    other = host.other()
    if other:
        if other.get("kind") == "session":
            host.ask_other_to_raise()
            tell(f"{tool} session", f"{tool}'s session is already open here (pid {other.get('pid')}): its window was "
                                    "brought to the front.")
        else:
            tell(f"{tool} session", f"A {tool} bridge already serves here in a console (pid {other.get('pid')}): stop "
                                    "it (Ctrl+C in its window) to open a session instead.")
        return 1
    if not host.start():
        tell(f"{tool} session", f"The bridge did not start: {host.error}")
        return 1
    if lifecycle is not None:
        lifecycle.watch_exit(on_exit=host.end_when_free)
    try:
        return single(host, panel, tool, title, version, minimized=minimized, close_after=close_after, sim=sim)
    except Exception as ex:  # noqa: BLE001  (no Tk, or no display)
        tell(f"{tool} session", f"no window ({type(ex).__name__}: {ex}); the bridge serves until Ctrl+C")
        try:
            while host.serving():
                time.sleep(1)
        except KeyboardInterrupt:
            host.end_when_free()
        return 0
    finally:
        if host.serving():
            host.end_when_free()
