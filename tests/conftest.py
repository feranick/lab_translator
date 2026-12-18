"""A small fake instrument for labt's own tests: labt is tested without any translator."""
import json

import pytest

from lab_translator import facility as F
from lab_translator import sessions
from lab_translator.instrument import Instrument, Limit

PROFILE = {"limits": {"z_travel_um": 3000, "series_count_max": 50, "max_minutes": 240, "kv_max": 20,
                      "kv_max_sensitive": 15}}


@pytest.fixture()
def inst(tmp_path, monkeypatch):
    monkeypatch.delenv("FAKE_ACCESS", raising=False)
    home, fac = tmp_path / "home", tmp_path / "facility"
    home.mkdir()
    state = {"profile": json.loads(json.dumps(PROFILE)), "facility": fac}
    i = Instrument(
        tool="fake", title="the Fake", prefix="FAKE", port=8999,
        home=lambda: home, facility_dir=lambda: state["facility"], profile=lambda: state["profile"],
        limits=[Limit("z_range_um_max", "largest 3D range", "um", "z_travel_um"),
                Limit("series_count_max", "most images in a series", "", "series_count_max", integer=True),
                Limit("kv_max", "highest kV", "kV", "kv_max", lowers=("kv_max_sensitive",)),
                Limit("request_hours_max", "longest request", "h", "max_minutes", factor=60.0)],
        kinds=("image", "focus", "efi", "series"), default_kinds=("image", "focus"),
        live_names=("calibration.json",), usage_columns=("beam_on_s",))
    i.state = state
    return i


@pytest.fixture()
def fac(inst, monkeypatch):
    """A facility folder made by `admin init`, as its owner (an admin on Linux/macOS: the folder's owner)."""
    f = F.Facility(inst)
    (inst.home() / "calibration.json").write_text("{}", encoding="utf-8")
    (inst.home() / "profile.json").write_text("{}", encoding="utf-8")
    f.init()
    return f


@pytest.fixture()
def sess(fac, inst, monkeypatch):
    """A session of the fake instrument over HTTPS on 127.0.0.1, with two tools."""
    def study_format() -> dict:
        """The format."""
        return {"kinds": ["image"]}

    def run_studies(studies: dict) -> dict:
        """Runs."""
        return {"ok": True, "request": "r1"}

    def confirm(request: str, answer: str) -> dict:
        """The go-ahead (its requests start with r; another's: not found, as a translator answers)."""
        if not request.startswith("r"):
            return {"ok": False, "errors": [f"request {request!r} not found"]}
        return {"ok": True, "by": "fake", "request": request, "answer": answer}

    inst.tools = sessions.FunctionTools({"study_format": study_format, "run_studies": run_studies, "confirm": confirm})
    inst.instrument_name = lambda: "FAKE-1"
    inst.port = 0
    monkeypatch.setattr(sessions, "END_ANSWER_S", 0.1)
    s = sessions.Session(fac, network_host="127.0.0.1")
    s.serve_in_background()
    yield s
    if not s.ended:
        s.end("test over")
    s.close(wait=False)


@pytest.fixture()
def sess2(tmp_path, monkeypatch):
    """A second instrument's session (tool "other", its own facility folder), beside sess: one chat, two instruments."""
    home, facdir = tmp_path / "home2", tmp_path / "facility2"
    home.mkdir()
    state = {"profile": json.loads(json.dumps(PROFILE)), "facility": facdir}
    i = Instrument(tool="other", title="the Other", prefix="OTHER", port=0,
                   home=lambda: home, facility_dir=lambda: state["facility"], profile=lambda: state["profile"],
                   limits=[Limit("series_count_max", "most images in a series", "", "series_count_max", integer=True)],
                   kinds=("image",), default_kinds=("image",))
    i.state = state
    f = F.Facility(i)
    (home / "profile.json").write_text("{}", encoding="utf-8")
    f.init()

    def other_format() -> dict:
        """The other's format."""
        return {"kinds": ["spectrum"]}

    def run_studies(studies: dict) -> dict:
        """Runs on the other."""
        return {"ok": True, "request": "o1"}

    def confirm(request: str, answer: str) -> dict:
        """The other's go-ahead (its requests start with o)."""
        if not request.startswith("o"):
            return {"ok": False, "errors": [f"request {request!r} not found"]}
        return {"ok": True, "by": "other", "request": request, "answer": answer}

    i.tools = sessions.FunctionTools({"other_format": other_format, "run_studies": run_studies, "confirm": confirm})
    i.instrument_name = lambda: "OTHER-1"
    monkeypatch.setattr(sessions, "END_ANSWER_S", 0.1)
    s = sessions.Session(f, network_host="127.0.0.1")
    s.serve_in_background()
    yield s
    if not s.ended:
        s.end("test over")
    s.close(wait=False)
