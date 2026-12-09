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
    assert code not in f.read_text()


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
    lk.write_text("")
    old = time.time() - 60
    os.utime(lk, (old, old))
    assert codes.Codes(f).new()


def test_shown_and_reasons():
    assert codes.shown("K7QM3XRA") == "K7QM-3XRA"
    assert set(codes.REASONS) == {"none", "used", "void", "expired", "wrong"}
