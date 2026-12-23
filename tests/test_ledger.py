"""The step ledger, on a small pipeline written to a real module file."""
import inspect
import importlib.util
import sys
import textwrap

import pytest

from review3d import ledger

PIPELINE = textwrap.dedent('''
    import numpy as np
    import trimesh


    def _turn(out):
        out["lid"].apply_transform(trimesh.transformations.rotation_matrix(np.radians(30), [0, 0, 1]))


    def _remake(out):
        out["lid"] = trimesh.creation.cylinder(radius=4, height=3)


    def _check(out):
        pass


    def _forgotten(out):
        pass


    def build():
        out = {"lid": trimesh.creation.box((10, 6, 2)), "peg": trimesh.creation.box((2, 2, 2))}
        _turn(out)
        _remake(out)
        out["lid"].apply_translation((0, 0, 5))
        _check(out)
        _forgotten(out)
        return out
''')


@pytest.fixture
def mod(tmp_path):
    path = tmp_path / "toy_pipeline.py"
    path.write_text(PIPELINE)
    spec = importlib.util.spec_from_file_location("toy_pipeline", path)
    m = importlib.util.module_from_spec(spec)
    sys.modules["toy_pipeline"] = m
    spec.loader.exec_module(m)
    yield m
    sys.modules.pop("toy_pipeline", None)


def test_steps_are_read_from_source_in_order(mod):
    assert ledger.steps_in(PIPELINE, "build") == ["_turn", "_remake", "_check", "_forgotten"]
    assert ledger.steps_in(PIPELINE, "no_such_function") == []


def test_each_step_and_inline_code_is_reported(mod, tmp_path):
    ledger.install(mod, {"lid"}, pipeline="build")
    mod.build()
    by_step = {e["step"]: e for e in ledger._LOG}
    assert set(by_step) == {"_turn", "_remake", "between _remake and _check"}

    turn = by_step["_turn"]
    assert turn["what"] == "moved" and turn["deg"] == pytest.approx(30, abs=0.01)
    assert turn["scale"] == pytest.approx(1.0) and turn["n"] == 1

    assert by_step["_remake"]["what"] == "rebuilt" and by_step["_remake"]["n"] == 2

    inline = by_step["between _remake and _check"]
    assert inline["inline"] is True and inline["what"] == "moved"
    assert inline["mm"] == pytest.approx(5.0) and inline["deg"] == pytest.approx(0, abs=0.01)

    # The unwatched part is never logged, and every step ran once in order.
    assert all(e["part"] == "lid" for e in ledger._LOG)
    assert ledger._STEPS == [("_turn", 1), ("_remake", 2), ("_check", 3), ("_forgotten", 4)]

    out = ledger.write(tmp_path / "ledger.json")
    body = ledger.read(out)
    assert body["steps_run"] == 4 and len(body["entries"]) == 3
    assert [e["step"] for e in ledger.after_seam("lid", "_remake")] == [
        "between _remake and _check"]


def test_a_second_run_starts_clean(mod):
    ledger.install(mod, {"lid"}, pipeline="build")
    mod.build()
    mod.build()
    assert len(ledger._LOG) == 3 and ledger._SEEN["steps"] == 4


def test_a_step_left_out_of_the_wrapped_list_is_reported(mod):
    ledger.install(mod, {"lid"}, names=["_turn", "_remake", "_check"], pipeline="build")
    assert ledger.missing(mod, "build") == ["_forgotten"]
    ledger.install(mod, {"lid"}, pipeline="build")
    assert ledger.missing(mod, "build") == []


def test_mark_records_labelled_inline_code(mod):
    ledger.install(mod, {"lid"}, pipeline="build")
    out = {"lid": __import__("trimesh").creation.box((4, 4, 4))}
    mod._check(out)
    out["lid"].apply_translation((1, 0, 0))
    ledger.mark(out, "nudge")
    mod._forgotten(out)
    steps = [(e["step"], e["what"]) for e in ledger._LOG]
    assert steps == [("nudge", "asserted")]


def test_install_needs_the_pipeline_name(mod):
    with pytest.raises(TypeError):
        ledger.install(mod, {"lid"})


def test_delta_is_exact():
    import numpy as np
    a = np.random.default_rng(0).normal(size=(50, 3))
    a -= a.mean(0)                     # about the origin, so the turn does not move the centroid
    R = np.array([[0, -1, 0], [1, 0, 0], [0, 0, 1]], float)
    deg, scale, mm = ledger.delta(a, a @ R.T + [3, 4, 0])
    assert deg == pytest.approx(90) and scale == pytest.approx(1) and mm == pytest.approx(5)
    assert ledger.delta(a, a[:-1]) is None


def test_write_and_read_take_a_plain_string(tmp_path):
    from review3d import ledger
    f = str(tmp_path / "sub" / "ledger.json")
    ledger.write(f)
    assert ledger.read(f)["entries"] == ledger._LOG
    assert ledger.read(str(tmp_path / "missing.json")) is None


SHAPES = textwrap.dedent('''
    import numpy as np
    import trimesh

    CHANGE = None


    def _hold(out):
        pass


    def _late(out):
        v = out["lid"].vertices.copy()
        out["lid"].vertices = CHANGE(v) if CHANGE else v


    def build():
        out = {"lid": trimesh.creation.box((40, 20, 4)).subdivide().subdivide()}
        _hold(out)
        _late(out)
        return out


    def build_then_move():
        out = {"lid": trimesh.creation.box((40, 20, 4))}
        _hold(out)
        out["lid"].apply_translation((0, 0, 7))
        return out
''')


@pytest.fixture
def shapes(tmp_path):
    path = tmp_path / "toy_shapes.py"
    path.write_text(SHAPES)
    spec = importlib.util.spec_from_file_location("toy_shapes", path)
    m = importlib.util.module_from_spec(spec)
    sys.modules["toy_shapes"] = m
    spec.loader.exec_module(m)
    yield m
    sys.modules.pop("toy_shapes", None)


def _corner(v):
    v[v.sum(1).argmax()] += 5
    return v


@pytest.mark.parametrize("change", [
    _corner,
    lambda v: v * [1, 1, -1],                 # a mirror image, which no turn can make
    lambda v: v * [1.3, 0.57, 1],             # longer and narrower, with nearly the same overall size
])
def test_a_part_that_changed_shape_is_logged_as_reshaped(shapes, change):
    ledger.install(shapes, {"lid"}, pipeline="build")
    shapes.CHANGE = change
    shapes.build()
    late = ledger.after_seam("lid", "_hold")
    assert [(e["step"], e["what"]) for e in late] == [("_late", "reshaped")]
    assert late[0]["off_mm"] > 1.0


def test_a_move_a_turn_and_a_size_are_still_moves(shapes):
    import numpy as np
    turn = np.array([[0, -1, 0], [1, 0, 0], [0, 0, 1]], float)
    ledger.install(shapes, {"lid"}, pipeline="build")
    for change in (lambda v: v + 3, lambda v: v @ turn.T, lambda v: v * 1.2):
        shapes.CHANGE = change
        shapes.build()
        assert [e["what"] for e in ledger.after_seam("lid", "_hold")] == ["moved"]
    shapes.CHANGE = None
    shapes.build()
    assert ledger.after_seam("lid", "_hold") == []


def test_a_move_in_the_copies_a_pipeline_returns_is_logged(shapes):
    def build_and_copy(real=shapes.build):
        out = {n: m.copy() for n, m in real().items()}
        out["lid"].apply_translation((0, 0, 9))
        return out
    build_and_copy.__name__ = "build"
    names = ledger.steps_in(inspect.getsource(shapes), "build")
    shapes.build = build_and_copy
    ledger.install(shapes, {"lid"}, names=names, pipeline="build")
    shapes.build()
    assert [(e["step"], e["what"], e["mm"]) for e in ledger.after_seam("lid", "_hold")] == [("after _late", "moved", 9.0)]


def test_a_move_after_the_last_step_is_logged(shapes):
    ledger.install(shapes, {"lid"}, pipeline="build_then_move")
    shapes.build_then_move()
    late = ledger.after_seam("lid", "_hold")
    assert [(e["step"], e["what"], e["mm"]) for e in late] == [("after _hold", "moved", 7.0)]
