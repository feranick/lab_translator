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
            "apps: labt-client-setup.exe on Windows, install-labt-client.sh on a Mac or Linux). After the first "
            f"pairing, restart the chat app once. To use several instruments at once: labt-client-{tool} from {own}. "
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


def texts(s: Session, view: dict, now: float | None = None, asked_at: float | None = None) -> dict:
    """Everything the window shows, from the session and the translator's view."""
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


def main(s_or_factory, panel, close_extra=None) -> int:
    """The window for a session (or a function that makes one: its refusal shown in a dialog). close_extra: called
    once the window closes (dsxt: what else the process serves)."""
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
        said["t"] = time.time()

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
        line.configure(state="normal", width=len(t) + 1)     # the whole line, never cut (the window widens)
        line.delete(0, "end")
        line.insert(0, t)
        line.configure(state="readonly")
        if img["text"] != t:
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
        key = (rv.get("request"), rv.get("question")) if rv.get("can_answer") else None
        if key != state["asked"]:
            state["asked"], state["asked_at"] = key, time.time()
        state["req"], state["shown"] = rv.get("request"), dict(rv)
        t = texts(s, v, asked_at=state["asked_at"])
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
        if msg.get() and time.time() - said["t"] > MESSAGE_S:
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
    refresh()
    root.mainloop()
    return 0
