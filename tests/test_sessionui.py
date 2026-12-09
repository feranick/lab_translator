"""labt.sessionui: what the session window shows, without a display; and the window itself when Tk can open one."""
import os
import time

import pytest

from lab_translator import sessions, sessionui


@pytest.fixture()
def s(fac, inst):
    inst.reach_check = None
    sess = sessions.Session(fac, serve=False)
    yield sess
    if not sess.ended:
        sess.end("test")


VIEW = {"rows": [["Objective", "x3"], ["Z", "40242 um"]], "warnings": ["Remote Desktop connected"],
        "request": {"request": "r1", "line": "r1: series, image 2 of 5", "question": "Move Z by 600 um?",
                    "can_answer": True, "can_stop": True}}


def test_texts_of_a_running_session(s):
    t = sessionui.texts(s, VIEW, asked_at=time.time())
    assert t["header"] == f"The Fake: session for {s.display}" and "until" in t["sub"]
    assert t["line"] == s.line() and t["code"].startswith("code valid 4:5") or t["code"].startswith("code valid 5:")
    assert t["paired"] == "No chat paired yet"
    assert t["rows"] == "Objective: x3\nZ: 40242 um" and "Remote Desktop" in t["warnings"]
    assert t["request_line"] == "r1: series, image 2 of 5" and t["question"].startswith("Move Z")
    assert t["no"] and not t["yes"]                              # Yes only after a short delay
    assert sessionui.texts(s, VIEW, asked_at=time.time() - 4)["yes"]
    assert t["stop"] and t["stop_bg"] == sessionui.STOP_RED
    assert "lock the screen" in t["leave"] and "labt" in t["version"]


def test_texts_when_idle_paired_and_ended(s):
    s.pair(s.code)
    t = sessionui.texts(s, {})
    assert t["paired"].startswith("Paired with a chat at") and t["request_line"] == "No request running"
    assert not t["stop"] and t["stop_bg"] == sessionui.STOP_IDLE and not t["yes"] and not t["no"]
    assert t["code"].startswith("code expired or used")
    s.end("ended at the Fake")
    t = sessionui.texts(s, {})
    assert t["header"] == "Session ended" and t["sub"].startswith("ended at the Fake") and t["line"] == ""


def test_reach_problem_is_shown(s):
    s.reach = {"ok": False, "error": "no window", "note": "The Fake's software is open in another account"}
    assert sessionui.texts(s, {})["reach"].startswith("The Fake's software is open in another account (no window)")


def test_always_on_top_is_on_until_turned_off(s):
    assert sessionui.on_top(s)
    sessionui.set_on_top(s, False)
    assert not sessionui.on_top(s)


def test_qr_of_the_line(s):
    png = sessionui.qr_png(s.line())
    assert png is None or png[:4] == b"\x89PNG"


@pytest.mark.skipif(not os.environ.get("DISPLAY") and os.name != "nt", reason="no display")
def test_the_window_opens_and_closes(s, monkeypatch):      # pragma: no cover - needs a display
    import threading
    monkeypatch.setattr(sessionui, "END_ANSWER_S", 0.5)
    t = threading.Timer(1.5, lambda: s.end("test window"))
    t.start()
    assert sessionui.main(s, None) == 0


def test_the_hint_names_this_instruments_entry():
    """2026-12-09: the Phenom's extension was installed for the DSX: the window names the instrument's own."""
    h = sessionui.client_hint("dsxt")
    assert "labt-client.mcpb" in h and "labt-client-dsxt.mcpb" in h and "phnt" not in h and "restart" in h
