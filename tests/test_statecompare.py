"""labt.statecompare: what still differs on the instrument after a request (ftirt's side effects of a STOP)."""
from lab_translator import statecompare as SC


def test_changes_flattened_ignored_and_within_tolerance():
    before = {"range": 4000, "gain": 1.0, "windows": {"collect": False, "setup": False}, "time": 1, "live": {"t": 2}}
    after = {"range": 5500, "gain": 1.0 + 1e-12, "windows": {"collect": True, "setup": False}, "time": 9,
             "live": {"t": 3}, "new": "x"}
    d = SC.changes(before, after, ignore=("time", "live.*"))
    assert d == {"range": [4000, 5500], "windows.collect": [False, True], "new": [None, "x"]}
    assert SC.said(d) == "new None -> 'x'; range 4000 -> 5500; windows.collect False -> True"
    assert SC.changes(before, before) == {} and SC.changes({"a": True}, {"a": 1}) == {"a": [True, 1]}
    assert SC.said({f"k{i}": [0, 1] for i in range(10)}, limit=2).endswith("and 8 more")


def test_files_shared_through_live_are_written_whole(tmp_path):
    """ftirt 2026-12-12: a reference written in place could be read half-written by another process."""
    from lab_translator import store
    p = tmp_path / "live" / "background_reference.spa"
    store.write_bytes(p, b"\x00\x01" * 1000)
    store.write_text(tmp_path / "live" / "state.txt", "done")
    assert p.read_bytes() == b"\x00\x01" * 1000 and (tmp_path / "live" / "state.txt").read_text(encoding="utf-8") == "done"
    assert [x.name for x in (tmp_path / "live").iterdir() if x.name.endswith(".tmp")] == []
