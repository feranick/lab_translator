"""labt.facility: modes, the policy, effective limits, refusals in the policy's words, usage."""
import json
import os

import pytest

from lab_translator import facility as F


def as_user(monkeypatch):
    monkeypatch.setenv("FAKE_ACCESS", "user")


def allow(fac, **row):
    pol, _ = fac.load_policy()
    pol["users"][F.current_user()] = {"allowed": True, **row}
    fac.save_policy(pol, "test")


def test_single_without_a_facility_folder(inst):
    f = F.Facility(inst)
    assert f.access()["mode"] == "single"
    assert f.for_request({"a": {"kind": "efi"}})["errors"] == []


def test_init_makes_the_folder_the_policy_and_live(fac, inst):
    root = inst.state["facility"]
    assert (root / "facility.json").exists() and (root / "usage").is_dir()
    assert (root / "profile.json").exists()                    # copied from the account's folder
    assert not (root / "calibration.json").exists()            # live files are not copied
    pol, why = fac.load_policy()
    assert why == [] and pol["admins"] == [F.current_user()]
    assert pol["defaults"]["kinds"] == ["image", "focus"] and pol["defaults"]["allowed"] is False
    assert pol["limits"] == {"z_range_um_max": 3000.0, "series_count_max": 50, "kv_max": 20.0,
                             "request_hours_max": 4.0}
    assert fac.access()["mode"] == "admin"
    assert fac.policy_log()[0]["change"].startswith("the first policy (fake admin init)")


def test_a_user_not_allowed_is_refused_in_the_policys_words(fac, monkeypatch):
    as_user(monkeypatch)
    r = fac.for_request({"a": {"kind": "image"}})
    assert r["mode"] == "user" and "not allowed to run the Fake through fake" in r["errors"][0]
    assert r["errors"][0].endswith(F.ASK)


def test_effective_limits_are_the_lowest(fac, monkeypatch):
    pol, _ = fac.load_policy()
    pol["limits"]["z_range_um_max"] = 2000
    pol["defaults"]["limits"] = {"z_range_um_max": 1500}
    pol["users"][F.current_user()] = {"allowed": True, "kinds": ["image", "efi"], "limits": {"series_count_max": 10},
                                      "request_hours_max": 1}
    fac.save_policy(pol, "caps")
    as_user(monkeypatch)
    r = fac.for_request({"a": {"kind": "efi"}, "b": {"kind": "series"}})
    eff = r["effective"]
    assert eff["limits"]["z_range_um_max"] == 1500 and eff["limits"]["series_count_max"] == 10
    assert eff["limits"]["request_hours_max"] == 1
    assert r["profile"]["limits"]["z_travel_um"] == 1500 and r["profile"]["limits"]["max_minutes"] == 60
    assert r["profile"]["limits"]["series_count_max"] == 10
    assert list(r["study_errors"]) == ["b"] and "kind 'series' is not allowed" in r["study_errors"]["b"][0]


def test_a_limit_lowers_its_sensitive_twin(fac):
    p = fac.apply_limits({"limits": {"kv_max": 20, "kv_max_sensitive": 15}}, {"kv_max": 10})
    assert p["limits"] == {"kv_max": 10, "kv_max_sensitive": 10}


def test_a_policy_above_the_instrument_is_invalid(fac):
    pol, _ = fac.load_policy()
    pol["limits"]["z_range_um_max"] = 5000
    with pytest.raises(ValueError, match="above the instrument's own 3000"):
        fac.save_policy(pol, "too much")
    pol["limits"]["z_range_um_max"] = 1000
    pol["users"]["x"] = {"kinds": ["teleport"], "email": "nope", "colour": 1}
    errs = fac.check_policy(pol, fac.inst.profile())
    assert any("teleport not a kind" in e for e in errs) and any("not an address" in e for e in errs)
    assert any("colour: unknown" in e for e in errs)


def test_only_an_admin_saves(fac, monkeypatch):
    as_user(monkeypatch)
    with pytest.raises(PermissionError):
        fac.save_policy(fac.load_policy()[0], "no")


def test_a_broken_policy_refuses_users_and_is_not_cached(fac, monkeypatch):
    p = fac.policy_path()
    good = p.read_text(encoding="utf-8")
    p.write_text("{ broken", encoding="utf-8")
    as_user(monkeypatch)
    r = fac.for_request({"a": {"kind": "image"}})
    assert "cannot be read" in r["errors"][0] and r["errors"][-1].endswith(F.ASK)
    p.write_text(good, encoding="utf-8")
    os.utime(p, None)
    assert fac.load_policy()[0] is not None


def test_the_cache_sees_a_new_policy(fac):
    pol, _ = fac.load_policy()
    pol["defaults"]["session_hours_max"] = 2.0
    fac.save_policy(pol, "shorter")
    assert fac.load_policy()[0]["defaults"]["session_hours_max"] == 2.0


def test_a_kind_rule_of_the_translator(fac, monkeypatch, inst):
    allow(fac, kinds=["image"])
    as_user(monkeypatch)
    inst.kind_errors = lambda name, s, kinds, user: [] if s.get("kind") == "focus" and "image" in kinds else None
    r = fac.for_request({"a": {"kind": "focus"}, "b": {"kind": "efi"}})
    assert list(r["study_errors"]) == ["b"]


def test_user_errors_have_no_profile_keys(fac):
    errs = ["efi.range_um 2500 is above limits.z_travel_um = 1500 um (FAKE_X or the profile)",
            "another above limits.z_travel_um",
            "series.count 60 is above limits.series_count_max = 10: ask the maintainer"]
    out = fac.user_errors(errs, "PC\\ann", {"limits": {"z_travel_um": 1500, "series_count_max": 10}})
    assert out[0] == f"efi.range_um 2500 is above the facility's cap for PC\\ann (1500 um): {F.ASK}"
    assert len(out) == 2 and "the facility's cap for PC\\ann (10)" in out[1] and out[1].endswith(F.ASK)


def test_status_for_the_llm(fac, monkeypatch):
    assert fac.status()["mode"] == "admin"
    as_user(monkeypatch)
    s = fac.status()
    assert s["allowed"] is False and s["if_allowed"]["kinds"] == ["image", "focus"]


def test_usage_lines_csv_and_known_users(fac, inst, tmp_path):
    req = {"created": "2026-12-09 10:00:00", "studies": {"a": {"kind": "image"}, "b": {"kind": "efi"}}}
    row = fac.request_usage(tmp_path / "r1", req, "finished", acquisition_s=12.34, beam_on_s=5)
    assert row["kinds"] == ["efi", "image"] and row["acquisition_s"] == 12.3 and row["beam_on_s"] == 5
    fac.record_usage(row)
    fac.record_usage({"type": "session", "start": "2026-12-09 09:00:00"})
    rows = fac.read_usage(since="2026-12-09")
    assert [r["type"] for r in rows] == ["request", "session"]
    assert fac.read_usage(until="2026-12-08") == []
    csv = fac.usage_csv(rows).splitlines()
    assert csv[0] == "type,user,request,start,end,minutes,acquisition_s,beam_on_s,kinds,studies,outcome"
    assert "efi;image" in csv[1]
    pol, _ = fac.load_policy()
    pol["users"]["PC\\bob"] = {"allowed": False}
    known = {k["user"]: k for k in fac.known_users(pol)}
    assert known["PC\\bob"]["requests"] == 0 and known[F.current_user()]["requests"] == 1


def test_acl_plan_order_and_a_fake_run(fac, inst):
    root = inst.state["facility"]
    plan = fac.acl_plan(root)
    assert plan[0][1] == str(root) and "(OI)(CI)RX" in plan[0][-1]
    assert any(c[1] == str(root / "live") and c[-1].endswith("(OI)(CI)M") for c in plan)
    ran = []
    out = fac.apply_acls(root, run=lambda c: ran.append(c) or 0)
    assert out and all(o["exit"] == 0 for o in out) and ran[0][1] == str(root)


def test_migrate_live_moves_the_running_files(fac, inst):
    root = inst.state["facility"]
    (root / "live" / "calibration.json").unlink()               # init put the account's in live\ (labt .17)
    (root / "calibration.json").write_text("{}", encoding="utf-8")
    (root / "sim_calibration.json").write_text("{}", encoding="utf-8")
    (root / "panel" / "tls").mkdir(parents=True)
    moved = fac.migrate_live()
    assert set(moved) >= {"calibration.json", "sim_calibration.json", "tls"}
    assert (root / "live" / "calibration.json").exists() and (root / "tls").is_dir()


def test_the_policy_files_are_read_only_for_others(fac):
    if os.name == "nt":
        pytest.skip("icacls")
    assert oct(fac.policy_path().stat().st_mode & 0o777) == "0o644"
    assert json.loads(fac.policy_path().read_text(encoding="utf-8"))["updated_by"] == F.current_user()


def test_a_limit_of_zero_means_none(inst, monkeypatch):
    """dsxt 2026-12-09: its profile's z_travel_um is 0 until a person allows Z moves; `admin init` refused the first
    policy ("a positive number"). 0 is the instrument's own limit: none, and a policy cannot raise it."""
    inst.profile()["limits"]["z_travel_um"] = 0
    fac = F.Facility(inst)
    out = fac.init()
    assert out["ok"] and out["policy_made"]
    pol, why = fac.load_policy()
    assert pol and pol["limits"]["z_range_um_max"] == 0
    pol["users"]["x"] = {"allowed": True, "limits": {"z_range_um_max": 100}}
    assert any("above the instrument's own 0" in e for e in fac.check_policy(pol, inst.profile()))
    pol["users"]["x"]["limits"]["z_range_um_max"] = -1
    assert any("0 or more" in e for e in fac.check_policy(pol, inst.profile()))


def test_init_puts_the_accounts_live_files_in_live(inst):
    """ls6t (2026-12-09): its learned corrections, written while it runs, exist only in the account's folder; `admin
    init` dropped them (live names were skipped, then moved only from the facility root)."""
    (inst.home() / "calibration.json").write_text('{"learned": 1}', encoding="utf-8")
    out = F.Facility(inst).init()
    live = inst.state["facility"] / "live" / "calibration.json"
    assert json.loads(live.read_text(encoding="utf-8")) == {"learned": 1} and out["copied_to_live"] == 1
    assert not (inst.state["facility"] / "calibration.json").exists()           # not in the root
    (inst.home() / "calibration.json").write_text('{"learned": 2}', encoding="utf-8")
    F.Facility(inst).init()                                                      # again: nothing overwritten
    assert json.loads(live.read_text(encoding="utf-8")) == {"learned": 1}


def test_live_names_as_patterns_with_exclusions(inst, tmp_path):
    """ls6t has ~35 live files and gains one with each thing it learns: patterns, the profile never live."""
    from dataclasses import replace
    home = inst.home()
    for n in ("xcal.json", "laser_log.jsonl", "profile.json", "notes.txt"):
        (home / n).write_text("{}", encoding="utf-8")
    (home / "bridge").mkdir()
    (home / "bridge" / "heartbeat.json").write_text("{}", encoding="utf-8")
    (home / "sim_xcal.json").write_text("{}", encoding="utf-8")
    i = replace(inst, live_names=("*.json", "*.jsonl", "bridge"), live_exclude=("notes*",),
                profile_path=lambda: home / "profile.json")
    fac = F.Facility(i)
    assert fac.is_live("xcal.json") and fac.is_live("sim_xcal.json") and fac.is_live("bridge")
    assert not fac.is_live("profile.json") and not fac.is_live("notes.txt")
    assert not any(fac.is_live(n) for n in ("policy.json", "facility.json", "session_end.json", "usage", "tls"))
    fac.init()
    root, live = inst.state["facility"], inst.state["facility"] / "live"
    assert (live / "xcal.json").exists() and (live / "laser_log.jsonl").exists() and (live / "sim_xcal.json").exists()
    assert (live / "bridge" / "heartbeat.json").exists()
    assert (root / "profile.json").exists() and (root / "notes.txt").exists() and (root / "policy.json").exists()
    assert not (live / "profile.json").exists() and not (live / "policy.json").exists()


def test_migrate_live_moves_by_pattern_and_leaves_the_policy(inst):
    from dataclasses import replace
    i = replace(inst, live_names=("*.json",))
    fac = F.Facility(i)
    fac.init()
    root = inst.state["facility"]
    (root / "spot.json").write_text("{}", encoding="utf-8")                       # left in the root by an older translator
    moved = fac.migrate_live()
    assert "spot.json" in moved and (root / "live" / "spot.json").exists()
    assert (root / "policy.json").exists() and (root / "facility.json").exists()


def test_labts_own_live_names_are_live_and_not_carried(inst):
    """ls6t (2026-12-09): is_live said False for the lock and the panel, which migrate_live moves into live\\."""
    fac = F.Facility(inst)
    for n in ("instrument.lock", "panel", "session.json", "panel_codes.json", "sim_instrument.lock", "sim_panel"):
        assert fac.is_live(n), n
    for n in ("policy.json", "facility.json", "session_end.json", "usage", "tls", "live"):
        assert not fac.is_live(n), n
    (inst.home() / "instrument.lock").write_text("old", encoding="utf-8")
    (inst.home() / "session.json").write_text("{}", encoding="utf-8")
    fac.init()
    live = inst.state["facility"] / "live"
    assert not (live / "instrument.lock").exists() and not (live / "session.json").exists()   # never carried


def test_request_usage_takes_a_number_and_a_list(fac, tmp_path):
    """ls6t (2026-12-09): its requests keep created as epoch seconds and studies as a list of names."""
    import time as _t
    t0 = _t.time() - 120
    row = fac.request_usage(tmp_path / "run_x", {"created": t0, "studies": ["a", "b"]}, "finished",
                            kinds=["spectrum", "map", "spectrum"])
    assert row["start"] == _t.strftime("%Y-%m-%d %H:%M:%S", _t.localtime(t0)) and 1.9 <= row["minutes"] <= 2.2
    assert row["kinds"] == ["map", "spectrum"] and row["studies"] == 2
    row = fac.request_usage(tmp_path / "run_y", {"created": _t.strftime("%Y-%m-%d %H:%M:%S"),
                                                 "studies": {"a": {"kind": "image"}}}, "finished")
    assert row["kinds"] == ["image"] and row["studies"] == 1 and row["minutes"] is not None
