"""The review bench server, which serves the pages, the threads, submissions and "Publish all".

A project builds a `Bench` with its own folders and plug-ins and calls `serve(bench, port)`.

- `model_dirs` are folders searched first for static files. The model's `stages.json` and
  `stages/<name>.glb` live here, and so can any extra pages the project adds.
- `subs_dir` is where submissions and their threads are stored (one JSON file per submission,
  plus PNG pictures).
- `stages_dir` holds the stage files the reply renderer draws from.
- `notifier` is an object with `notify(text) -> (ok, detail)`. The default is `FileNotifier`.
- `rebuild` is a callable that rebuilds the stages and returns a dict, or None.
- `fresh` is a callable returning a dict for `/api/fresh`, or None, which means the stages are
  always reported as up to date.
- `publish_text` is a callable `(ids, subs, stamp, manifest_name) -> str` that builds the message
  sent on publish.
- `may_post` is a callable `(client_address, headers)` asked before every POST (submit, comment,
  publish, rebuild and the project's own). It returns None to allow the post, or a reason, and the
  post is refused with 403 and that reason. `review3d.bench.access.tailnet_users` is one for a bench
  reached over Tailscale. Without it every caller that reaches the bench may post.
- `extra_get` and `extra_post` are callables `(handler, route)` for routes the project adds. They
  return False when the route is not theirs. Any other return value means the route was answered.

The bench never changes the model. A submission is a request, recorded with its before and after
pictures and the exact transform. Applying it is a separate step that the assistant takes.
"""
import base64
import datetime as _dt
import errno
import json
import pathlib
import socketserver
import threading
import time
import urllib.parse
from http.server import SimpleHTTPRequestHandler

from review3d.bench import thread as _TH
from review3d.bench.notify import FileNotifier

STATIC = pathlib.Path(__file__).parent / "static"


def _default_publish_text(ids, subs, stamp, manifest_name):
    first = [f"{d.get('part')}: {(d.get('said') or '').strip()[:60]}" for _, d in subs[:5]]
    return (f"Publish all was pressed at {stamp[9:11]}:{stamp[11:13]}: {len(ids)} submission(s), "
            f"manifest submissions/published/{manifest_name}. First: " + " | ".join(first)
            + ". Read every one and act on it.")


class Bench:
    def __init__(self, model_dirs, subs_dir, stages_dir, notifier=None, rebuild=None, fresh=None,
                 publish_text=None, extra_get=None, extra_post=None, log=print, may_post=None):
        self.model_dirs = [pathlib.Path(d) for d in model_dirs]
        self.subs = pathlib.Path(subs_dir)
        self.stages = pathlib.Path(stages_dir)
        self.notifier = notifier or FileNotifier(self.subs / "published" / "notifications.log")
        self.rebuild = rebuild
        self.fresh = fresh
        self.publish_text = publish_text or _default_publish_text
        self.extra_get = extra_get
        self.extra_post = extra_post
        self.log = log
        self.may_post = may_post
        _TH.configure(self.subs, self.stages)

    @property
    def published(self):
        return self.subs / "published"


def make_handler(bench):
    dirs = bench.model_dirs + [STATIC]

    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *a, **kw):
            super().__init__(*a, directory=str(dirs[0]), **kw)

        def log_message(self, *a):
            pass

        def translate_path(self, path):
            # The first folder that has the file wins: the project's folders first, then the
            # bench's own pages. A path that resolves outside its folder is not served from it.
            # Inside means under the folder itself, so a sibling whose name only starts the same
            # (`model-private` beside `model`) is outside.
            rel = urllib.parse.unquote(path.split("?", 1)[0].split("#", 1)[0]).lstrip("/")
            for d in dirs:
                try:
                    cand = (d / rel).resolve()
                    if cand.is_relative_to(d.resolve()) and cand.exists():
                        return str(cand)
                except (OSError, ValueError):        # a name no file can have
                    return str(STATIC / "no such file")
            # What is left is a link the project put in its first folder, or nothing.
            return super().translate_path(path)

        def end_headers(self):
            # Stages can be rebuilt while the page is open, so a cached file could show an old model.
            self.send_header("Cache-Control", "no-store")
            super().end_headers()

        def send_image(self, body, mime):
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            return self.wfile.write(body)

        def send_json(self, obj, code=200):
            body = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def read_body(self, limit=60 * 1024 * 1024):
            n = int(self.headers.get("Content-Length") or 0)
            if n > limit:
                raise ValueError("request too large")
            return json.loads(self.rfile.read(n) or b"{}") if n else {}

        def do_GET(self):
            route = self.path.split("?")[0]
            try:
                if route == "/api/threads":
                    out = []
                    for d in _TH.every():
                        th = d.get("thread") or []
                        out.append({"id": d["id"], "at": d.get("at"), "part": d.get("part"),
                                    "stage": d.get("stage"), "kind": d.get("kind"),
                                    "state": d.get("state", "new"), "said": d.get("said"),
                                    "replies": len([e for e in th
                                                    if e.get("by") == _TH.ASSISTANT]),
                                    "turns": len(th),
                                    "last": (th[-1].get("text", "")[:90] if th else ""),
                                    "last_by": (th[-1].get("by") if th else None)})
                    return self.send_json({"threads": out})
                if route.startswith("/api/thread/"):
                    # a part named in another alphabet gives an id the browser sends percent-encoded
                    sid = urllib.parse.unquote(route[len("/api/thread/"):]).strip("/")
                    if not sid or "/" in sid or ".." in sid:
                        return self.send_json({"error": "bad id"}, 404)
                    if not (bench.subs / f"{sid}.json").exists():
                        return self.send_json({"error": "no such submission"}, 404)
                    return self.send_json(_TH.read(sid))
                if route == "/api/submissions":
                    out = []
                    for f in sorted(bench.subs.glob("*.json"), reverse=True)[:60]:
                        try:
                            out.append(json.loads(f.read_text()))
                        except Exception:
                            continue
                    return self.send_json({"submissions": out})
                if route.startswith("/api/sub/"):
                    name = urllib.parse.unquote(route[len("/api/sub/"):]).strip("/")
                    f = bench.subs / name
                    if f.exists() and f.suffix == ".png" and f.parent == bench.subs:
                        return self.send_image(f.read_bytes(), "image/png")
                    return self.send_json({"error": "no such shot"}, 404)
                if route == "/api/fresh":
                    return self.send_json(bench.fresh() if bench.fresh else
                                          {"stale": [], "up_to_date": True, "rebuilding": False})
                if bench.extra_get and bench.extra_get(self, route) is not False:
                    return None
            except Exception as e:
                return self.send_json({"error": f"{type(e).__name__}: {e}"}, 500)
            return super().do_GET()

        def do_POST(self):
            route = self.path.split("?")[0]
            if bench.may_post is not None:
                try:
                    why = bench.may_post(self.client_address[0], self.headers)
                except Exception as e:
                    why = f"the check could not decide ({type(e).__name__})"
                if why:
                    bench.log(f"  refused a post to {route} from {self.client_address[0]}: {why}")
                    return self.send_json({"ok": False, "error": f"refused: {why}"}, 403)
            try:
                if route == "/api/rebuild":
                    if not bench.rebuild:
                        return self.send_json({"error": "this bench has no rebuild"}, 404)
                    return self.send_json(bench.rebuild())
                if route == "/api/comment":
                    body = self.read_body()
                    sid = str(body.get("id") or "")
                    text = str(body.get("text") or "").strip()
                    if not sid or "/" in sid or not (bench.subs / f"{sid}.json").exists():
                        return self.send_json({"error": "no such submission"}, 404)
                    if not text:
                        return self.send_json({"error": "say something"}, 400)
                    d = _TH.append(sid, _TH.REVIEWER, text)
                    bench.log(f"  follow-up on {sid}: {text[:90]}")
                    return self.send_json({"ok": True, "turns": len(d["thread"]), "state": d["state"]})
                if route == "/api/publish":
                    self.read_body()
                    return self.send_json(publish(bench))
                if route == "/api/submit":
                    return self.send_json(submit(bench, self.read_body()))
                if bench.extra_post and bench.extra_post(self, route) is not False:
                    return None
            except Exception as e:
                return self.send_json({"error": f"{type(e).__name__}: {e}"}, 500)
            return self.send_json({"error": "unknown route"}, 404)

    return Handler


def submit(bench, body):
    """Record one submission: the reviewer's words, the exact transform, and the pictures.

    The page sends the pictures as PNG data URLs in `before_png`, `after_png` and `marked_png`.
    They are written next to the submission as `<id>-before.png` and so on, and the JSON keeps
    only their file names under `shots`.
    """
    part = str(body.get("part") or "none")
    safe = "".join(c for c in part if c.isalnum() or c in "_-") or "none"
    now = _dt.datetime.now()
    bench.subs.mkdir(parents=True, exist_ok=True)
    with _TH.changing(bench.subs):
        return _submit(bench, body, part, safe, now)


def _submit(bench, body, part, safe, now):
    # The id is good to a second, so a second submission on the same part in that second takes the
    # next free number. It used to take the same id, and replaced the first.
    base = sid = f"{now.strftime('%Y%m%d-%H%M%S')}-{safe}"
    n = 1
    while (bench.subs / f"{sid}.json").exists():
        n += 1
        sid = f"{base}-{n}"
    shots = {}
    for which in ("before", "after", "marked"):
        png = body.pop(which + "_png", "")
        if isinstance(png, str) and png.startswith("data:image/png;base64,"):
            name = f"{sid}-{which}.png"
            (bench.subs / name).write_bytes(base64.b64decode(png.split(",", 1)[1]))
            shots[which] = name
    body.update({"id": sid, "at": now.astimezone().isoformat(), "shots": shots})
    body.setdefault("state", "new")
    _TH.write_whole(bench.subs / f"{sid}.json", json.dumps(body, indent=2))
    bench.log(f"  submission {sid}: {body.get('kind')} on {part}: {(body.get('said') or '')[:70]}")
    return {"ok": True, "id": sid, "shots": shots}


def publish(bench):
    """Stamp every unpublished submission, write a manifest, and notify the assistant once.

    Returns a dict with `count`, `manifest`, `pinged` and `detail`. When nothing is new, the count
    is 0 and the notifier is not called.
    """
    # Held for the whole publish, so a comment sent meanwhile is written before or after it and never
    # over it, and a second press finds everything already stamped.
    with _TH.changing(bench.subs):
        return _publish(bench)


def _publish(bench):
    subs = []
    for f in sorted(bench.subs.glob("*.json")):
        try:
            d = json.loads(f.read_text())
        except Exception:
            continue
        # Selected by the `published` stamp, not by the state. A thread moves on to answered or
        # fixed after it is published, so selecting by state would publish it a second time.
        if not d.get("published"):
            subs.append((f, d))
    if not subs:
        return {"ok": True, "count": 0, "pinged": False, "detail": "nothing new to publish"}
    stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    ids = [d.get("id") or f.stem for f, d in subs]
    bench.published.mkdir(parents=True, exist_ok=True)
    manifest = bench.published / f"publish-{stamp}.json"
    manifest.write_text(json.dumps({"at": _dt.datetime.now().astimezone().isoformat(),
                                    "count": len(ids), "ids": ids}, indent=1))
    for f, d in subs:
        d["published"] = stamp
        d.setdefault("state", "new")
        _TH.write_whole(f, _TH.as_json(d))
    try:
        pinged, detail = bench.notifier.notify(bench.publish_text(ids, subs, stamp, manifest.name))
    except Exception as e:
        pinged, detail = False, f"{type(e).__name__}: {e}"
    bench.log(f"  publish: {len(ids)} -> {manifest.name}; pinged={pinged} {str(detail)[-120:]}")
    return {"ok": True, "count": len(ids), "manifest": manifest.name, "pinged": pinged,
            "detail": detail}


class _Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def addresses(host):
    """The addresses a `host` setting names: "" (every interface) or one address is one item, and a
    list is each of its items."""
    return [host] if isinstance(host, str) else [str(h) for h in host]


def _bind(addr, port, handler, log):
    """A server on `addr`, or None when that address is not on this machine yet."""
    try:
        return _Server((addr, port), handler)
    except OSError as e:
        if e.errno != errno.EADDRNOTAVAIL:
            raise
        log(f"  {addr}:{port} is not on this machine yet; trying it again until it is")
        return None


def _bind_later(addr, port, handler, log, retry_s):
    while True:
        time.sleep(retry_s)
        srv = _bind(addr, port, handler, lambda _m: None)
        if srv is not None:
            log(f"  now also on {addr}:{port}")
            srv.serve_forever()
            return


def serve(bench, port, host="", retry_s=30.0):
    """Serve the bench and block until stopped.

    `host` is "" for every interface, one address, or a list of addresses. A list such as
    `["127.0.0.1", "192.0.2.7"]` answers on this machine and on one other address of it (a VPN
    address, say) and on nothing else, so other devices on the same local network cannot reach a
    bench that has no login. An address that is not on this machine yet, such as a VPN address
    when the bench starts before the VPN, is tried again every `retry_s` seconds until it binds.
    Any other error, a port already in use for example, is raised.
    """
    handler = make_handler(bench)
    running = []
    for addr in addresses(host):
        srv = _bind(addr, port, handler, bench.log)
        if srv is None:
            threading.Thread(target=_bind_later, args=(addr, port, handler, bench.log, retry_s),
                             daemon=True).start()
        else:
            running.append(srv)
    for srv in running[1:]:
        threading.Thread(target=srv.serve_forever, daemon=True).start()
    if running:
        running[0].serve_forever()
    else:
        threading.Event().wait()
