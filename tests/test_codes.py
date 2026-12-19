"""labt.codes: one-time codes, in this process and shared through a file."""
import pytest

from lab_translator import codes


@pytest.fixture(params=["memory", "file"])
def c(request, tmp_path):
    return codes.Codes(tmp_path / "pairing.json" if request.param == "file" else None)


def test_one_use_any_case_any_dashes(c):
    code = c.new(now=1000)
    assert len(code) == 8 and not set(code) & set("ILO01")
    typed = f"{code[:4].lower()}-{code[4:]} "
    assert c.redeem(typed, now=1010) == (True, "ok")
    assert c.redeem(code, now=1011) == (False, "used")


def test_expires_after_five_minutes(c):
    code = c.new(now=1000)
    assert c.state(now=1200)["live"] and c.state(now=1200)["left_s"] == 100
    assert c.redeem(code, now=1301) == (False, "expired")


def test_five_wrong_tries_void_it(c):
    code = c.new(now=0)
    for i in range(4):
        assert c.redeem("AAAAAAAA", now=1) == (False, "wrong")
    assert c.redeem("AAAAAAAA", now=1) == (False, "void")
    assert c.redeem(code, now=2) == (False, "void")
    assert c.state(now=2)["why"] == "void"


def test_a_new_code_replaces_the_previous(c):
    a = c.new(now=0)
    b = c.new(now=1)
    assert c.redeem(a, now=2)[0] is False or a == b
    assert c.redeem(b, now=3) == (True, "ok")


def test_only_the_hash_is_kept(tmp_path):
    f = tmp_path / "p.json"
    code = codes.Codes(f).new()
    assert code not in f.read_text(encoding="utf-8")


def test_two_processes_share_the_file(tmp_path):
    f = tmp_path / "p.json"
    code = codes.Codes(f).new()
    assert codes.Codes(f).redeem(code)[0]
    assert codes.Codes(f).redeem(code) == (False, "used")


def test_stale_lock_is_taken(tmp_path):
    import os
    import time
    f = tmp_path / "p.json"
    lk = tmp_path / "p.json.lock"
    lk.write_text("", encoding="utf-8")
    old = time.time() - 60
    os.utime(lk, (old, old))
    assert codes.Codes(f).new()


def test_lock_timeout_uses_monotonic_clock(tmp_path, monkeypatch):
    """Codes._locked() wait timeout uses time.monotonic(), not wall-clock time.time()."""
    import time
    f = tmp_path / "p.json"
    lk = tmp_path / "p.json.lock"
    lk.write_text("", encoding="utf-8")
    frozen = lk.stat().st_mtime
    monkeypatch.setattr(time, "time", lambda: frozen)        # frozen wall clock: lock stays fresh, wall wait would hang
    t0 = time.monotonic()
    with pytest.raises(TimeoutError, match="locked"):
        with codes.Codes(f)._locked(wait_s=0.05):
            pass
    assert time.monotonic() - t0 < 1.0


def test_shown_and_reasons():
    assert codes.shown("K7QM3XRA") == "K7QM-3XRA"
    assert set(codes.REASONS) == {"none", "used", "void", "expired", "wrong"}


def test_a_busy_file_is_read_again_not_taken_for_missing(tmp_path, monkeypatch):
    """Windows refuses a read while the file is being replaced: read_json tries again (labt CI, 2026-12-09)."""
    import builtins
    from lab_translator import store
    f = tmp_path / "s.json"
    store.write_json(f, {"pid": 1})
    real, calls = builtins.open, {"n": 0}

    def busy_twice(path, *a, **k):
        if str(path) == str(f) and calls["n"] < 2:
            calls["n"] += 1
            raise PermissionError(13, "The process cannot access the file because it is being used")
        return real(path, *a, **k)
    monkeypatch.setattr(builtins, "open", busy_twice)
    assert store.read_json(f) == {"pid": 1} and calls["n"] == 2
    assert store.read_json(tmp_path / "missing.json") == {}
