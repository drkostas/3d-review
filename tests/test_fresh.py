import os
import pathlib
import signal
import subprocess
import sys
import threading
import time

import pytest

from review3d import fresh
from review3d.bench import watch


def _project(root):
    """A tiny project: build.py imports helper lazily and a package, report.py imports build."""
    (root / "proj").mkdir(parents=True)
    (root / "lib" / "mylib").mkdir(parents=True)
    (root / "proj" / "build.py").write_text(
        "import json\nfrom mylib.shapes import ball\n\ndef make():\n    import helper\n    return helper.x\n")
    (root / "proj" / "helper.py").write_text("x = 1\n")
    (root / "proj" / "report.py").write_text("import build\n")
    (root / "proj" / "unused.py").write_text("y = 2\n")
    (root / "lib" / "mylib" / "__init__.py").write_text("")
    (root / "lib" / "mylib" / "shapes.py").write_text("from .core import radius\n\ndef ball():\n    return radius\n")
    (root / "lib" / "mylib" / "core.py").write_text("radius = 3\n")
    return root / "proj", {"mylib": root / "lib" / "mylib"}


def test_the_closure_follows_lazy_and_package_imports(tmp_path):
    proj, pkgs = _project(tmp_path)
    names = {f.name for f in fresh.import_closure("build", proj, pkgs)}
    assert names == {"build.py", "helper.py", "shapes.py", "core.py", "__init__.py"}


def test_a_report_does_not_date_what_it_reports_on(tmp_path):
    proj, pkgs = _project(tmp_path)
    names = {f.name for f in fresh.import_closure("report", proj, pkgs, skip={"build"})}
    assert names == {"report.py"}


def test_the_fingerprint_is_about_content_not_place_or_time(tmp_path):
    a, _ = _project(tmp_path / "a")
    b, _ = _project(tmp_path / "b")
    fa = fresh.fingerprint(sorted(a.glob("*.py")))
    fb = fresh.fingerprint(sorted(b.glob("*.py"), reverse=True))
    assert fa == fb                                           # same files elsewhere, any order
    os.utime(a / "helper.py", (1, 1))
    assert fresh.fingerprint(a.glob("*.py")) == fa            # a touch changes nothing
    (a / "helper.py").write_text("x = 2\n")
    assert fresh.fingerprint(a.glob("*.py")) != fa


def test_an_unchanged_file_is_read_once(tmp_path, monkeypatch):
    proj, pkgs = _project(tmp_path)
    first = fresh.import_closure("build", proj, pkgs)
    fp = fresh.fingerprint(first)
    reads = []
    real = pathlib.Path.read_bytes
    monkeypatch.setattr(pathlib.Path, "read_bytes", lambda self: reads.append(self) or real(self))
    assert fresh.import_closure("build", proj, pkgs) == first
    assert fresh.fingerprint(first) == fp
    assert reads == []                                        # nothing changed, so nothing is read
    (proj / "helper.py").write_text("x = 5\n")
    assert fresh.fingerprint(first) != fp
    assert [q.name for q in reads] == ["helper.py"]           # only the changed file is read again


def test_a_change_that_keeps_the_size_and_the_time_is_still_seen(tmp_path):
    # a file copied back with its old modification time (cp -p) and the same size: only the
    # change time, which no copy can set back, tells the cached reading is old
    proj, pkgs = _project(tmp_path)
    (proj / "abcd.py").write_text("z = 0\n")
    fp = fresh.fingerprint([proj / "helper.py"])
    names = {f.name for f in fresh.import_closure("build", proj, pkgs)}
    assert "abcd.py" not in names
    for name, old, new in (("helper.py", "x = 1", "x = 9"), ("build.py", "import json", "import abcd")):
        f = proj / name
        st = f.stat()
        f.write_text(f.read_text().replace(old, new))
        os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns))
        assert (f.stat().st_size, f.stat().st_mtime_ns) == (st.st_size, st.st_mtime_ns)
    assert fresh.fingerprint([proj / "helper.py"]) != fp
    assert "abcd.py" in {f.name for f in fresh.import_closure("build", proj, pkgs)}


def test_the_content_check_outranks_the_clock_both_ways(tmp_path):
    proj, pkgs = _project(tmp_path)
    stamps = fresh.Stamps(tmp_path / "out" / ".fingerprints.json")
    fp = fresh.fingerprint(fresh.import_closure("build", proj, pkgs))
    stamps.put("front", fp)
    # the code was touched after the picture: still current, because the content is the same
    assert fresh.verdict(stamps.matches("front", fp), minutes=12.0) is None
    # the code changed and was copied back with an old time: stale, whatever the clock says
    (proj / "helper.py").write_text("x = 5\n")
    os.utime(proj / "helper.py", (1, 1))
    now = fresh.fingerprint(fresh.import_closure("build", proj, pkgs))
    why, _m = fresh.verdict(stamps.matches("front", now), minutes=-30.0)
    assert why == "the code that drew it has changed"
    # never stamped: the clock decides
    assert fresh.verdict(None, minutes=3.0)[0] == "older than the code that draws it"
    assert fresh.verdict(None, minutes=-3.0) is None


def test_the_lock_is_reentrant_and_frees_a_dead_holder(tmp_path):
    path = tmp_path / ".rebuilding.lock"
    with fresh.lock(path) as held:
        assert held
        with fresh.lock(path) as again:
            assert again                                      # the same process may take it again
    assert not path.exists()
    path.write_text("999999")                                 # a holder that no longer exists
    with fresh.lock(path) as held:
        assert held
    path.write_text(str(os.getppid()))                        # a live holder that is not us
    with fresh.lock(path) as held:
        assert not held


def test_the_watcher_repairs_what_is_behind():
    done = []
    w = watch.Watcher(stale=lambda: [("card", 4.0)], repair=done.append)
    assert w.pass_once() == ["card"] and done == [["card"]]
    assert w.status()["stale"] == [{"sheet": "card", "minutes": 4.0}]


def test_the_watcher_waits_while_the_code_is_edited_or_held(tmp_path):
    src = tmp_path / "build.py"
    src.write_text("x = 1\n")
    hold = tmp_path / ".hold"
    done = []
    w = watch.Watcher(stale=lambda: ["card"], repair=done.append, sources=lambda: [src], hold=hold)
    assert w.editing() and w.pass_once() == []                # just edited
    os.utime(src, (time.time() - 600, time.time() - 600))
    hold.write_text("")
    assert w.held() and w.pass_once() == [] and w.status()["held"]
    os.utime(hold, (time.time() - 7200, time.time() - 7200))  # a hold someone forgot
    assert not w.held() and w.pass_once() == ["card"]


def test_run_step_reports_a_failed_step_and_ends_a_slow_one(tmp_path):
    assert watch.run_step("print('ok')", "a step", log=lambda s: None) == 0
    with pytest.raises(RuntimeError):
        watch.run_step("raise SystemExit(3)", "a failing step", log=lambda s: None)
    t = time.time()
    with pytest.raises(RuntimeError):
        watch.run_step("import time; time.sleep(30)", "a slow step", timeout=1, log=lambda s: None)
    assert time.time() - t < 10


_WRAPPER = """
import signal, subprocess, sys, time
job = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(20)"], start_new_session=True)
open({pid!r}, "w").write(str(job.pid))
def stop(*_a):
    job.kill()
    job.wait()
    sys.exit(0)
{handler}
print("started", flush=True)
{then}
"""


def _alive(pid):
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def _timed_step(code, **kw):
    """Run a step in a thread, so that one that never comes back fails the test and does not hang it."""
    got, said = [], []

    def go():
        try:
            got.append(watch.run_step(code, "a step", log=said.append, **kw))
        except RuntimeError as e:
            got.append(e)
    t = threading.Thread(target=go, daemon=True)
    t.start()
    t.join(15)
    return (got[0] if got else None), said


def test_a_step_past_its_timeout_can_end_the_job_it_started_in_a_session_of_its_own(tmp_path):
    # what a job queue does: SIGKILL gave it no chance, and the job ran on with nobody waiting for it
    pid = tmp_path / "pid"
    code = _WRAPPER.format(pid=str(pid), handler="signal.signal(signal.SIGTERM, stop)", then="time.sleep(20)")
    got, said = _timed_step(code, timeout=3)
    job = int(pid.read_text())
    try:
        assert isinstance(got, RuntimeError) and "did not finish in 3 s" in str(got)   # though it exited 0
        assert not _alive(job) and any("started" in s for s in said)
    finally:
        if _alive(job):
            os.kill(job, signal.SIGKILL)


@pytest.mark.parametrize("then, late", [("time.sleep(20)", True), ("", False)])
def test_a_job_that_holds_the_output_open_does_not_hold_the_watcher(tmp_path, monkeypatch, then, late):
    monkeypatch.setattr(watch, "READ_GRACE_S", 0.5, raising=False)
    pid = tmp_path / "pid"
    kw = {"grace": 1} if hasattr(watch, "STOP_GRACE_S") else {}
    got, said = _timed_step(_WRAPPER.format(pid=str(pid), handler="", then=then), timeout=3, **kw)
    job = int(pid.read_text())
    try:
        assert _alive(job)                                  # it still holds the pipes, so this is the hard case
        assert isinstance(got, RuntimeError) if late else got == 0
        assert any("started" in s for s in said)
    finally:
        os.kill(job, signal.SIGKILL)


def test_resolve_follows_a_module_that_hands_over_to_another(tmp_path):
    proj, pkgs = _project(tmp_path)
    (proj / "build.py").write_text("from shim import ball\n")
    (proj / "shim.py").write_text("from importlib import import_module\nball = import_module('mylib.shapes').ball\n")
    names = {f.name for f in fresh.import_closure("build", proj, pkgs,
                                                  resolve=lambda n: "mylib.shapes" if n == "shim" else None)}
    assert "shapes.py" in names and "core.py" in names and "shim.py" not in names


def test_a_saved_input_from_older_code_is_refused(tmp_path):
    proj, pkgs = _project(tmp_path)
    stamps = fresh.Stamps(tmp_path / "pose" / ".stamps.json")
    stamps.put("pose", fresh.fingerprint(fresh.import_closure("build", proj, pkgs)))
    now = fresh.fingerprint(fresh.import_closure("build", proj, pkgs))
    assert fresh.require_current(stamps, "pose", now)
    (proj / "helper.py").write_text("x = 9\n")                # the code moved on after the save
    later = fresh.fingerprint(fresh.import_closure("build", proj, pkgs))
    with pytest.raises(fresh.StaleInput):
        fresh.require_current(stamps, "pose", later)
    said = []
    assert not fresh.require_current(stamps, "pose", later, strict=False, warn=said.append) and said
    assert not fresh.require_current(fresh.Stamps(tmp_path / "none.json"), "pose", later, warn=said.append)


_SERVER = """
import os, signal, sys, threading, time
sys.path.insert(0, {src!r})
from review3d.bench import watch
{before}
watch.stop_on_signals()
def step():
    try:
        watch.run_step("import time; time.sleep(60)", "a long step", log=lambda s: None)
    except RuntimeError:
        pass  # the step was ended, which is what the test is for
threading.Thread(target=step, daemon=True).start()
for _ in range(100):
    if watch._STEPS:
        break
    time.sleep(0.05)
print(next(iter(watch._STEPS)).pid, flush=True)
{then}
time.sleep(30)
"""


def _serve(then, before=""):
    import pathlib
    import subprocess
    src = str(pathlib.Path(watch.__file__).resolve().parents[2])
    code = _SERVER.format(src=src, then=then, before=before)
    return subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True)


def _gone(pid, wait_s=5.0):
    import time
    t0 = time.time()
    while time.time() - t0 < wait_s:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.05)
    return False


def test_a_stop_signal_ends_the_server_and_its_steps():
    p = _serve("")
    step = int(p.stdout.readline())
    p.send_signal(signal.SIGTERM)
    out, err = p.communicate(timeout=10)
    assert p.returncode == 0, err
    assert "Traceback" not in err, err
    assert _gone(step)


def test_a_second_signal_while_exiting_prints_no_traceback():
    # the server is already exiting when the next signal comes, as when a whole session is stopped
    then = ("import atexit\n"
            "atexit.register(lambda: (os.kill(os.getpid(), signal.SIGTERM), time.sleep(0.3)))\n"
            "os.kill(os.getpid(), signal.SIGTERM)")
    p = _serve(then)
    step = int(p.stdout.readline())
    out, err = p.communicate(timeout=10)
    assert p.returncode == 0, err
    assert "Traceback" not in err and "SystemExit" not in err, err
    assert _gone(step)


def test_a_signal_while_the_server_exits_by_itself_prints_no_traceback():
    # registered before stop_on_signals, so it runs late in exit, as logging's own shutdown does
    before = "import atexit\natexit.register(lambda: (os.kill(os.getpid(), signal.SIGTERM), time.sleep(0.3)))"
    p = _serve("sys.exit(0)", before=before)
    step = int(p.stdout.readline())
    out, err = p.communicate(timeout=10)
    assert p.returncode == 0, err
    assert "Traceback" not in err and "SystemExit" not in err, err
    assert _gone(step)


@pytest.mark.parametrize("line, changed", [
    ("import os, helper", "helper.py"),
    ("import os; import helper", "helper.py"),
    ("try: import helper\nexcept ImportError: pass", "helper.py"),
    ("from sub.part import x", "sub/part.py"),
    ("import sub.part", "sub/part.py"),
    ("from mylib import (\n    core,  # the first\n    shapes,\n)", "../lib/mylib/shapes.py"),
    ("from mylib import core, \\\n    shapes", "../lib/mylib/shapes.py"),
    ("import json, mylib.core", "../lib/mylib/core.py"),
])
def test_every_way_of_writing_an_import_is_followed(tmp_path, line, changed):
    proj, pkgs = _project(tmp_path)
    (proj / "sub").mkdir()
    (proj / "sub" / "__init__.py").write_text("")
    (proj / "sub" / "part.py").write_text("x = 1\n")
    (proj / "build.py").write_text(line + "\n")
    before = fresh.fingerprint(fresh.import_closure("build", proj, pkgs))
    (proj / changed).write_text("radius = x = 7\n")
    assert fresh.fingerprint(fresh.import_closure("build", proj, pkgs)) != before


def test_a_builder_with_no_file_is_refused_and_not_current_for_ever(tmp_path):
    proj, pkgs = _project(tmp_path)
    with pytest.raises(FileNotFoundError, match="biuld"):
        fresh.import_closure("biuld", proj, pkgs)


def test_a_half_written_file_still_dates_the_picture(tmp_path):
    proj, pkgs = _project(tmp_path)
    (proj / "helper.py").write_text("x = (1,\n")
    broken = fresh.import_closure("build", proj, pkgs)
    assert "helper.py" in {f.name for f in broken}
    before = fresh.fingerprint(broken)
    (proj / "helper.py").write_text("x = (1,)\n")
    assert fresh.fingerprint(fresh.import_closure("build", proj, pkgs)) != before


def test_what_a_hold_stopped_is_tried_again_and_not_called_failed(tmp_path):
    behind, hold, runs = {"front", "back"}, tmp_path / ".hold", []

    def repair(names):
        runs.append(names)
        behind.discard("front")
        if len(runs) == 1:
            hold.write_text("")
            raise RuntimeError("stopped: held")
        behind.discard("back")

    w = watch.Watcher(stale=lambda: sorted(behind), repair=repair, sources=lambda: [], quiet_s=0,
                      hold=hold, hold_s=3600)
    w.pass_once()
    assert w.status()["failing"] == [] and w.status()["last_rebuilt"] == ["front"]
    w.pass_once()
    assert len(runs) == 1                        # held
    hold.unlink()
    w.pass_once()
    assert runs == [["back", "front"], ["back"]] and w.status()["up_to_date"]


def test_a_repair_that_says_it_was_stopped_is_tried_again_and_one_that_broke_is_not():
    for error, tries in ((watch.Stopped, 2), (RuntimeError, 1)):
        runs = []

        def repair(names):
            runs.append(names)
            raise error("the pause came and went meanwhile")

        w = watch.Watcher(stale=lambda: ["front"], repair=repair, sources=lambda: [], quiet_s=0)
        w.pass_once()
        w.pass_once()
        assert len(runs) == tries, error


def test_a_forced_try_that_was_stopped_clears_an_older_failure():
    errors, runs = [RuntimeError("broke"), watch.Stopped("paused"), RuntimeError("broke")], []

    def repair(names):
        runs.append(names)
        raise errors[len(runs) - 1]

    w = watch.Watcher(stale=lambda: ["front"], repair=repair, sources=lambda: [], quiet_s=0)
    w.pass_once()
    w.pass_once()
    assert len(runs) == 1 and w.status()["failing"] == ["front"]
    w.pass_once(force=True)                                  # the person asks for it, and it is stopped
    assert w.status()["failing"] == []
    w.pass_once()
    w.pass_once()
    assert len(runs) == 3 and w.status()["failing"] == ["front"]


def test_the_imports_of_a_file_this_python_cannot_parse_are_followed(tmp_path):
    proj, pkgs = _project(tmp_path)
    for n in ("one", "two", "three", "four", "five", "six"):
        (proj / f"{n}.py").write_text("")
    (proj / "build.py").write_text(
        "import json, one as o\ndef make(x) -> !! newer syntax:\n    import helper; import two\n"
        "    from three import (a,  # why, so\n        b)\n    s = \"#\"; import six\ntry: from mylib . shapes import ball\nexcept: pass\n"
        "from mylib.shapes import ball\nfrom . import four\n# import five\n")
    names = {f.name for f in fresh.import_closure("build", proj, pkgs)}
    assert names == {"build.py", "one.py", "helper.py", "two.py", "three.py", "four.py", "six.py",
                     "shapes.py", "core.py", "__init__.py"}


def test_spaces_in_an_import_do_not_matter_in_a_file_that_cannot_be_parsed():
    read = lambda line: fresh._imports_by_line(line.encode() + b"\n!!\n")
    for line, want in (("from .import helper", (1, "", ("helper",))), ("from . import helper", (1, "", ("helper",))),
                       ("from ..import helper", (2, "", ("helper",))), ("from .sub import (a, b)", (1, "sub", ("a", "b"))),
                       ("from important import a", (0, "important", ("a",))),
                       ("from .import_tools import a", (1, "import_tools", ("a",))),
                       ("from . sub import a", (1, "sub", ("a",))), ("from mylib.shapes import ball", (0, "mylib.shapes", ("ball",)))):
        assert set(read(line)) == {want}, line
    assert not read("from sub_import a") and not read("fromage import a")


@pytest.mark.skipif(os.name == "nt", reason="the lock between processes needs fcntl")
def test_a_lock_is_not_removed_while_another_reads_it(tmp_path):
    path, held, end = tmp_path / ".lock", threading.Event(), threading.Event()

    def holder():
        with fresh.lock(path) as mine:
            assert mine
            held.set()
            end.wait(20)

    t = threading.Thread(target=holder)
    t.start()
    assert held.wait(20)
    with fresh._only_reader(path) as f:          # another process looks who holds it, while the holder ends
        end.set()
        t.join(0.5)
        assert t.is_alive() and path.exists()
        assert fresh._pid_in(f) == os.getpid()
    t.join(20)
    assert not t.is_alive() and not path.exists()


_RACER = """
import os, sys, time
sys.path.insert(0, {src!r})
from review3d import fresh
path, log = sys.argv[1:]
for i in range(40):
    at = {start} + i * 0.05
    time.sleep(max(0.0, at - time.time()))
    with fresh.lock(path) as held:
        if held:
            with open(log, "a") as f:
                f.write("in\\n"); f.flush()
                time.sleep(0.004)
                f.write("out\\n")
"""


@pytest.mark.skipif(os.name == "nt", reason="the lock between processes needs fcntl")
def test_two_processes_never_hold_the_lock_at_once(tmp_path):
    src = str(pathlib.Path(fresh.__file__).parents[1])
    code = _RACER.format(src=src, start=time.time() + 6.0)
    path, log = tmp_path / ".lock", tmp_path / "log"
    racers = [subprocess.Popen([sys.executable, "-c", code, str(path), str(log)]) for _ in range(3)]
    assert [p.wait(timeout=120) for p in racers] == [0, 0, 0]
    lines = log.read_text().split()
    assert lines and lines == ["in", "out"] * (len(lines) // 2)
    assert not path.exists()
