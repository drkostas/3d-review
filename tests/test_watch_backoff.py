import os
import time

from review3d.bench.watch import Watcher


def test_a_sheet_that_stays_behind_is_not_rebuilt_every_pass(tmp_path):
    src = tmp_path / "build.py"
    src.write_text("x = 1")
    behind = {"good", "bad"}
    tried = []

    def repair(names):
        tried.append(list(names))
        behind.discard("good")                  # "good" rebuilds, "bad" fails every time

    w = Watcher(stale=lambda: sorted(behind), repair=repair, sources=lambda: [src], quiet_s=0.0)
    assert w.pass_once() == ["bad", "good"]
    assert w.status()["last_rebuilt"] == ["good"]
    assert w.status()["failing"] == ["bad"] and "bad" in w.status()["error"]
    assert w.pass_once() == []                   # nothing changed, so "bad" is not tried again
    assert tried == [["bad", "good"]]
    time.sleep(0.01)
    src.write_text("x = 2")                      # a source changed: "bad" gets another try
    w.pass_once()
    assert tried[-1] == ["bad"]


def test_a_forced_pass_still_tries_a_failing_sheet(tmp_path):
    src = tmp_path / "build.py"
    src.write_text("x = 1")
    tried = []
    w = Watcher(stale=lambda: ["bad"], repair=lambda n: tried.append(list(n)), sources=lambda: [src],
                quiet_s=0.0)
    w.pass_once()
    w.pass_once(force=True)
    assert tried == [["bad"], ["bad"]]


def test_a_repair_that_raises_is_a_failed_repair(tmp_path):
    src = tmp_path / "build.py"
    src.write_text("x = 1")
    tried = []

    def repair(names):
        tried.append(list(names))
        raise RuntimeError("the step exited 1")

    w = Watcher(stale=lambda: ["bad"], repair=repair, sources=lambda: [src], quiet_s=0.0)
    for _ in range(4):
        w.pass_once()
    assert tried == [["bad"]]
    assert w.status()["failing"] == ["bad"]
    os.utime(src, (1000, 1000))                  # the source is copied back with an older date
    w.pass_once()
    assert tried == [["bad"], ["bad"]]


def test_a_check_that_fails_is_not_up_to_date(tmp_path):
    def stale():
        raise OSError("cannot read the stamps")
    got = Watcher(stale=stale, repair=lambda n: None, sources=lambda: [], quiet_s=0.0).status()
    assert got["up_to_date"] is False and "cannot read" in got["error"]
    assert Watcher(stale=lambda: [], repair=lambda n: None, sources=lambda: [], quiet_s=0.0).status()["up_to_date"]
