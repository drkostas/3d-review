"""What the pages record, with their own code run under node against a real bench server.

The page is read from the package, so these tests exercise the code the browser runs. Only the drawing is left out.
"""
import json
import pathlib
import shutil
import subprocess
import threading

import pytest
import trimesh

from review3d import stages
from review3d.bench import server

HERE = pathlib.Path(__file__).resolve().parent
STATIC = HERE.parent / "src/review3d/bench/static"

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def box(size, at):
    m = trimesh.creation.box(size)
    m.apply_translation(at)
    return m


def lid_and_case(d, x=40):
    """The lid is put together above the case, and laid out x mm to the right of there. It turns about its left edge."""
    stages.write_stages(
        {"parts": {"lid": box((20, 12, 4), (x, 0, 10)), "case": box((20, 10, 16), (0, 0, 0))},
         "assembled": {"lid": box((20, 12, 4), (0, 0, 10)), "case": box((20, 10, 16), (0, 0, 0))},
         "printed": {"plate": box((30, 30, 2), (0, 0, 0))}},
        d, offsets={"lid": (x, 0, 0), "case": (0, 0, 0)}, pivots={"lid": (-10, 0, 10)}, default="parts")


@pytest.fixture
def run(tmp_path):
    """run(case, write=...) plays one case of page/run.mjs and answers (what it saw, the submissions it sent)."""
    model = tmp_path / "model"
    model.mkdir()
    bench = server.Bench([model], model / "submissions", model / "stages", log=lambda m: None)
    handler = server.make_handler(bench)

    class Handler(handler):
        def do_GET(self):
            if self.path == "/rebuild":
                lid_and_case(model, x=70)
            return super().do_GET()

    srv = server._Server(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def play(case, write=lid_and_case):
        write(model)
        r = subprocess.run(["node", str(HERE / "page/run.mjs"), case, f"http://127.0.0.1:{srv.server_address[1]}",
                            str(STATIC / "twist.html"), str(tmp_path / "modules")],
                           capture_output=True, text=True, timeout=300)
        assert r.returncode == 0, r.stderr[-2000:]
        sent = [json.loads(p.read_text()) for p in sorted((model / "submissions").glob("*.json"))]
        return json.loads(r.stdout.splitlines()[-1]), sent

    yield play
    srv.shutdown()
    srv.server_close()


def near(a, b, tol=0.01):
    return all(abs(p - q) <= tol for p, q in zip(a, b, strict=True))


def test_a_move_is_recorded_where_the_ghost_is_when_the_parts_are_drawn_together(run):
    seen, (s,) = run("moved with the parts together")
    assert near(seen["drawn"][0], [0, 0, 10]) and near(seen["drawn"][1], [0, 0, 10])
    assert near(s["change"]["move_mm"], [3, 0, 0])
    assert near(s["change"]["centre_before"], [0, 0, 10]) and near(s["change"]["centre_after"], [3, 0, 10])


def test_a_mark_is_recorded_on_the_marked_part_when_another_was_only_picked(run):
    _, (s,) = run("picked one, marked another")
    assert (s["kind"], s["part"], s["mark"]["part"], s["change"]) == ("mark", "case", "case", None)


def test_a_move_and_a_mark_are_both_sent(run):
    _, (s,) = run("moved one, marked another")
    assert (s["kind"], s["part"], s["mark"]["part"]) == ("move", "lid", "case")
    assert near(s["change"]["move_mm"], [3, 0, 0])


def test_a_mark_does_not_follow_to_another_stage(run):
    seen, sent = run("marked, then changed the stage")
    assert seen == {"submit_off": True, "circles": 0} and sent == []


def test_a_mark_goes_where_its_part_goes(run):
    seen, (s,) = run("marked, then slid the parts together")
    assert near(seen["lid"], [0, 0, 10])
    x, y, z = s["mark"]["at"]                             # on the lid's skin, where the lid is drawn now
    assert abs(x) <= 10.01 and abs(y) <= 6.01 and abs(z - 10) <= 2.01
    assert abs(seen["circle"][0] - x) < 1


def test_a_stretch_along_one_axis_is_recorded(run):
    seen, (s,) = run("stretched along one axis")
    grew = [b / a for a, b in zip(seen["before"], seen["after"], strict=True)]
    assert max(grew) > 1.2 and sorted(grew)[1] < 1.001       # one direction only
    c = s["change"]
    axis = c["scale_axes"][c["scale_xyz"].index(max(c["scale_xyz"]))]
    assert abs(max(c["scale_xyz"]) - max(grew)) < 0.01 and sorted(c["scale_xyz"])[:2] == [1, 1]
    assert abs(axis[grew.index(max(grew))]) > 0.999          # and it names that direction
    assert c["scale"] == max(c["scale_xyz"])
    assert seen["panel"] == f"size ×{c['scale']:.3f} along its middle axis"


def test_a_plain_size_is_recorded_as_before(run):
    seen, (s,) = run("made bigger all round")
    assert seen["panel"] == "size ×1.500" and s["change"]["scale"] == 1.5 and s["change"]["scale_xyz"] == [1.5] * 3


def test_part_names_are_the_names_in_the_stage(run):
    def write(d):
        stages.write_stages({"parts": {"left arm": box((10, 10, 10), (-30, 0, 0)), "arm1": box((10, 10, 10), (0, 0, 0)),
                                       "arm.1": box((10, 10, 10), (30, 0, 0))}}, d)
    seen, (s,) = run("names", write)
    assert sorted(seen["names"]) == ["arm.1", "arm1", "left arm"]
    assert s["part"] == "arm.1" and near(s["change"]["centre_before"], [30, 0, 0])


def test_only_the_stage_chosen_last_is_drawn(run):
    seen, _ = run("changed the stage twice quickly")
    assert seen == {"stage": "printed", "parts": ["plate"], "chosen": "printed"}


def test_a_rebuilt_stage_is_read_with_its_own_joints(run):
    seen, _ = run("stages rebuilt while the page is open")
    assert near(seen["lid"], [70, 0, 10]) and near(seen["turns_about"], [60, 0, 10])


def test_a_carried_part_is_shown_once_in_the_after_picture(run):
    def write(d):
        stages.write_stages({"parts": {"hand": box((10, 10, 10), (0, 0, 0)), "cup": box((6, 6, 12), (0, -12, 0)),
                                       "hat": box((8, 8, 8), (0, 0, 40))}}, d, carries={"hand": ["cup"]})
    seen, _ = run("moved a part that carries another", write)
    assert seen == {"before": ["cup", "hand", "hat"], "after": ["hat"]}


def test_a_reply_goes_to_the_comment_on_the_screen():
    r = subprocess.run(["node", str(HERE / "page/threads.mjs"), str(STATIC / "threads.html")],
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr[-2000:]
    seen = json.loads(r.stdout)
    assert (seen["shown"], seen["sent"]) == ("wheel", ["wheel"])
    assert "size ×[1, 2, 1] along [1, 0, 0], [0, 1, 0], [0, 0, 1]" in seen["numbers"]
