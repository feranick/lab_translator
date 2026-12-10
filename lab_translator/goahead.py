"""goahead.py: a person's go-ahead before the instrument does something a person must allow (a move, an exposure),
asked in the request's folder (labt 2026.12.10.6; from dsxt's, the same protocol as ls6t's and phnt's).

The runner asks; the question waits in question.json with its id; the answer is its own file, answer.json, written by
whoever the person answers in: the window or panel at the PC, the command line (`<tool> confirm`), or the chat's
`confirm` tool when the instrument allows answers from the chat. An answer names the question it is for (its id): a
click on a question that changed a moment before is refused, never applied to the next one (the windows and pages
poll about once a second). STOP while waiting ends the wait. No answer in time: "none" (the translator then does not
do it).

    from lab_translator import goahead
    a = goahead.ask(f, "May Z move?", wait_s=600, show=lambda f: window.open(f))
    if a["answer"] != "yes": ...                    # "no", "none" (no answer in time), "stopped"
    goahead.pending(f)                              # the question waiting, for status and the panels
    goahead.answer(f, question_id, "yes", by="chat")
    goahead.chat_refusal(chat_answers, owner, me, facility)     # why a chat may not answer, or None

What is asked, and when, stays the translator's: the question's words name what will move and how far.
"""
from __future__ import annotations

import secrets
import time
from pathlib import Path

from . import requests, store

YES = ("yes", "y", "ok", "go", "true")
NO = ("no", "n", "stop", "false")
WHERE = {"window": "the window at the PC", "panel": "the panel", "cli": "the command line", "chat": "the chat"}


def pending(f) -> dict | None:
    """The question waiting for an answer ({id, text, asked}), or None (none asked, answered, or the request was
    stopped)."""
    f = Path(f)
    q = store.read_json(f / "question.json")
    a = store.read_json(f / "answer.json")
    return q if q.get("id") and a.get("id") != q.get("id") and not requests.cancelled(f) else None


def answer(f, question_id: str | None, said: str, by: str) -> dict:
    """A person's answer to the question waiting. question_id: the question they saw (refused when another waits
    now; None only where a person answers what they see at that moment, the window at the PC)."""
    q = pending(f)
    if not q:
        return {"ok": False, "error": "no question is waiting in this request (answered already, or not asked)"}
    if question_id and str(question_id) != q["id"]:
        return {"ok": False, "error": f"question {question_id} is not the one waiting now ({q['id']}): show the "
                                      "person the question waiting now"}
    said_ = str(said).strip().lower()
    if said_ not in YES + NO:
        return {"ok": False, "error": "answer yes or no"}
    a = {"id": q["id"], "answer": "yes" if said_ in YES else "no", "answered_in": WHERE.get(by, by),
         "time": time.time()}
    store.write_json(Path(f) / "answer.json", a)
    return {"ok": True, **a}


def ask(f, text: str, wait_s: float, show=None, poll_s: float = 0.2, stopped=None) -> dict:
    """Asks, waits for the answer, STOP or the time limit; the question is withdrawn after. show(folder): opens a
    window at the PC (its answer, if it says anything, is reported back). stopped(folder): another STOP to watch
    besides cancel.json. Returns {answer: yes|no|none|stopped, answered_in, question, waited_s, shown}."""
    f = Path(f)
    q = {"id": secrets.token_hex(3), "text": text, "asked": time.time()}
    store.write_json(f / "question.json", q)
    shown = None
    try:
        shown = show(f) if show else None
        a = _wait(f, q["id"], wait_s, poll_s, stopped)
    finally:
        try:
            (f / "question.json").unlink()
        except OSError:
            pass
    out = {**a, "question": text, "question_id": q["id"], "waited_s": round(time.time() - q["asked"], 1)}
    if isinstance(shown, dict):
        out["shown"] = {k: v for k, v in shown.items() if k in ("shown", "why", "pid")}
    return out


def _wait(f: Path, qid: str, wait_s: float, poll_s: float, stopped) -> dict:
    end = time.monotonic() + wait_s
    while time.monotonic() < end:
        a = store.read_json(f / "answer.json")         # an unreadable moment on Windows is {}: read again
        if a.get("id") == qid:
            return a
        if requests.cancelled(f) or (stopped is not None and stopped(f)):
            return {"answer": "stopped"}
        time.sleep(poll_s)
    return {"answer": "none"}


def chat_refusal(chat_answers: bool, owner: str | None, me: str | None, facility: bool) -> str | None:
    """Why the chat may not answer, or None. Answers from the chat only when the instrument allows them (a person's
    setting); on a facility PC, a chat answers only its own account's request (dsxt 2026.12.10.1)."""
    if not chat_answers:
        return ("answers from the chat are off on this instrument (a person's setting): the person answers at the "
                "PC (the window, or the command line)")
    if facility and owner and me and str(owner).lower() != str(me).lower():
        return "this request is another account's: its go-ahead is answered by that account"
    return None
