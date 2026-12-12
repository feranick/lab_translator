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
    h = sessionui.client_hint("dsxt", "https://github.com/x/dsxt-repo")
    assert "labt-client.mcpb" in h and "labt-client-dsxt from https://github.com/x/dsxt-repo/releases/latest" in h
    assert "phnt" not in h
    assert "dsxt's releases" in sessionui.client_hint("dsxt")             # a translator that gave no repo


def test_the_windows_yes_and_stop_carry_what_it_showed():
    """ls6t (item 8): the window's Yes answers only the question it showed (the panel's own keys come back)."""
    from lab_translator import sessionui

    class P:
        got = []

        def answer(self, request, yes, body=None):
            self.got.append(body)
            return {"ok": False, "error": "the question changed"} if body.get("seq") != 4 else {"ok": True}

        def stop(self, request, body=None):
            self.got.append(body)
            raise RuntimeError("bridge gone")
    p = P()
    shown = {"request": "r1", "question": "Fire the laser?", "seq": 4, "can_answer": True}
    assert sessionui.answer(p, "r1", True, shown) == "answered yes"
    assert sessionui.answer(p, "r1", False, dict(shown, seq=3)) == "the question changed"
    assert sessionui.stop_request(p, "r1", shown) == "RuntimeError: bridge gone"
    assert p.got[0] == dict(shown, yes=True) and p.got[2] == shown

    class Old:
        calls = []

        def answer(self, request, yes):
            self.calls.append((request, yes))

        def stop(self, request):
            self.calls.append(request)
    o = Old()
    assert sessionui.answer(o, "r1", False, shown) == "answered no" and sessionui.stop_request(o, "r1", {}) == "STOP sent"
    assert o.calls == [("r1", False), "r1"]


# ---- single mode: the bridge's session window (labt 2026.12.10.23)
def test_single_texts_show_the_bridge_the_rows_and_the_request():
    hb = {"state": "busy", "verb": "collect", "seq": 7, "handled": 3, "started": time.time() - 60}
    t = sessionui.single_texts("fakt", "the Fake", "2026.01.01.1", hb, VIEW, ["a", "b"], asked_at=time.time())
    assert t["title"] == "fakt session 2026.01.01.1"
    assert t["rows"].startswith("Bridge: answering collect (#7); 3 answered since ") and "Objective: x3" in t["rows"]
    assert t["request_line"] == "r1: series, image 2 of 5" and t["question"].startswith("Move Z")
    assert t["no"] and not t["yes"] and t["stop"] and t["stop_bg"] == sessionui.STOP_RED
    assert sessionui.single_texts("fakt", "the Fake", "1", hb, VIEW, [], asked_at=time.time() - 4)["yes"]
    assert t["log"] == "a\nb" and "Do not log off" in t["leave"] and "labt" in t["version"]
    idle = sessionui.single_texts("fakt", "the Fake", "1", {"state": "idle"}, {}, [], sim=True)
    assert idle["title"].endswith("(simulator)") and idle["rows"] == "Bridge: idle"
    assert idle["request_line"] == "No request running" and not idle["stop"] and idle["log"] == "(none yet)"
    ending = sessionui.single_texts("fakt", "the Fake", "1", hb, VIEW, [], asked_at=0, ending=True)
    assert ending["request_line"].startswith("stopping") and not (ending["yes"] or ending["no"] or ending["stop"])


def test_bridge_line_and_log_tail(tmp_path):
    assert sessionui.bridge_line(None) == "starting" and sessionui.bridge_line({"state": "stopped"}) == "stopped"
    (tmp_path / "bridge.log").write_text("".join(f"line {i}\n" for i in range(10)))
    assert sessionui.log_tail(tmp_path) == [f"line {i}" for i in range(4, 10)]
    assert sessionui.log_tail(tmp_path / "none") == []


def test_the_facility_window_can_open_minimized():
    """A translator's session at log-in (ftirt E3, 2026-12-12): labt's facility window took no `minimized`."""
    import inspect
    assert inspect.signature(sessionui.main).parameters["minimized"].default is False
    assert inspect.signature(sessionui.single).parameters["minimized"].default is False
