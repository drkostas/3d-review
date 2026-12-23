"""Nothing a person sends is lost: two writers at once, a write that stops, two ids in one second."""
import json
import threading
import urllib.error
import urllib.parse

import pytest

from review3d.bench import server, thread
from test_bench import bench, get, post, submit_move  # noqa: F401 (`bench` is a fixture)


def test_a_comment_sent_during_publish_is_kept(bench):  # noqa: F811
    for _ in range(12):
        sids = [submit_move(bench)["id"] for _ in range(4)]
        go = threading.Barrier(3)
        errors = []

        def run(f, *a):
            go.wait()
            try:
                f(*a)
            except Exception as e:                      # noqa: BLE001 (reported below)
                errors.append(e)
        ts = [threading.Thread(target=run, args=a) for a in (
            (server.publish, bench), (thread.append, sids[0], thread.REVIEWER, "one more thing"),
            (thread.append, sids[-1], thread.ASSISTANT, "done"))]
        [t.start() for t in ts]
        [t.join() for t in ts]
        assert not errors
        first, last = thread.read(sids[0]), thread.read(sids[-1])
        assert [e["text"] for e in first["thread"]] == ["one more thing"] and first["published"]
        assert [e["text"] for e in last["thread"]] == ["done"] and last["published"]


def test_two_submissions_on_one_part_in_one_second_are_both_kept(bench, monkeypatch):  # noqa: F811
    class Clock(server._dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2030, 1, 2, 3, 4, 5)
    monkeypatch.setattr(server._dt, "datetime", Clock)
    a, b = submit_move(bench, "the first"), submit_move(bench, "the second")
    assert a["id"] != b["id"]
    assert [thread.read(x["id"])["said"] for x in (a, b)] == ["the first", "the second"]
    assert len(list(bench.subs.glob("*-before.png"))) == 2


def test_a_write_that_stops_keeps_the_old_file(bench, monkeypatch):  # noqa: F811
    sid = submit_move(bench)["id"]
    before = thread.path(sid).read_text()

    def full(*_a):
        raise OSError("no space left")
    monkeypatch.setattr(thread.os, "replace", full)
    with pytest.raises(OSError):
        thread.append(sid, thread.REVIEWER, "lost?")
    assert thread.path(sid).read_text() == before
    assert not list(bench.subs.glob(".*.tmp"))


def test_two_publishes_at_once_notify_once(bench):  # noqa: F811
    submit_move(bench)
    go, got = threading.Barrier(2), []

    def press():
        go.wait()
        got.append(server.publish(bench)["count"])
    ts = [threading.Thread(target=press) for _ in range(2)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sorted(got) == [0, 1]
    assert len((bench.published / "notifications.log").read_text().splitlines()) == 1


def test_half_an_emoji_is_published(bench):  # noqa: F811
    sid = submit_move(bench, "cut in two \ud83d")["id"]
    got = post(bench, "/api/publish", {})
    assert got["count"] == 1 and got["pinged"] is True
    assert thread.read(sid)["published"]


def test_a_hold_inside_a_hold_does_not_wait_for_itself(bench):  # noqa: F811
    sid = submit_move(bench)["id"]
    done = []

    def nested():
        with thread.changing():
            thread.append(sid, thread.REVIEWER, "inside")
            done.append(True)
    t = threading.Thread(target=nested, daemon=True)
    t.start()
    t.join(10)
    assert done == [True]


def test_only_files_inside_the_served_folders_are_served(tmp_path):
    model, private = tmp_path / "model", tmp_path / "model-private"
    for d in (model, private):
        d.mkdir()
    (model / "a b.txt").write_text("mine")
    (private / "keys.txt").write_text("secret")
    b = server.Bench([model], model / "submissions", model / "stages", log=lambda *_: None)
    srv = server._Server(("127.0.0.1", 0), server.make_handler(b))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    b.url = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        assert get(b, "/a%20b.txt")[2] == b"mine"
        for route in ("/../model-private/keys.txt", "/%2e%2e/model-private/keys.txt", "/a%00b"):
            with pytest.raises(urllib.error.HTTPError) as e:
                get(b, route)
            assert e.value.code == 404
    finally:
        srv.shutdown()
        srv.server_close()


def test_a_part_named_in_another_alphabet_opens(bench):  # noqa: F811
    body = {"kind": "mark", "stage": "parts", "part": "κούπα", "said": "here", "mark": None}
    sid = post(bench, "/api/submit", body)["id"]
    assert "κούπα" in sid
    got = json.loads(get(bench, "/api/thread/" + urllib.parse.quote(sid))[2])
    assert got["part"] == "κούπα"
