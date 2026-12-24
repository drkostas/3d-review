"""Know whether a picture or a stage file shows the current model, by what made it, not by when.

A picture is current when it was made from exactly the code, and the subject, that would make it
now. Modification times answer a different question: a revert copied back from a backup, a touch
or a save without changes all move the clock and leave the content as it was, and a file copied
back with its old time hides a real change. So every check here is a content hash, and the clock
is used only for a picture that was never stamped.

- `import_closure(root, folder, packages)` finds the source files a module reaches by import,
  read from their text (a lazy import inside a function is still found).
- `fingerprint(files, extra)` hashes them in an order that depends only on names and contents.
- `Stamps(path)` records which fingerprint made each picture. Take the fingerprint before
  drawing and stamp it after, so an edit made during a render leaves the picture stale.
- `verdict(matched, minutes)` gives the answer, with the content check outranking the clock both
  ways, and `Stale` carries it with the reason.
- `lock(path)` lets one rebuild run at a time across processes, and frees itself when its holder
  has died.

    sources = import_closure("build_stages", "project/", packages={"mylib": mylib_dir})
    fp = fingerprint(sources)
    ... draw the picture ...
    Stamps("out/.fingerprints.json").put("front-view", fp)
"""
import ast
import contextlib
import hashlib
import json
import os
import pathlib
import re

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None

#: the `why` of a picture or stage that should exist and does not
MISSING = "not on disk"

# What each file held the last time it was read, with the stat signature it had then. A watcher
# asks the same questions of the same files every pass, and almost always nothing has changed, so
# a file is read and scanned again only when its signature moved. The signature carries the change
# time (st_ctime), which every write moves and which no copy can set back, so a file copied back
# with its old modification time and the same size is still read again.
_READ = {}


def _signature(path):
    st = os.stat(path)
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)


def _cached(kind, path, make):
    """`make(contents)` for this version of the file at `path`, computed once per version.

    The signature is taken before and after, and a result is kept only when the two agree, so a
    file written meanwhile is read again next time. Raises OSError as a read would."""
    path = pathlib.Path(path)
    key = (kind, os.fspath(path))
    sig = _signature(path)
    hit = _READ.get(key)
    if hit is not None and hit[0] == sig:
        return hit[1]
    if kind == "file":
        raw = path.read_bytes()
        value = (raw, hashlib.sha256(raw).hexdigest())
    else:
        value = make(_cached("file", path, None)[0])
    if _signature(path) == sig:
        _READ[key] = (sig, value)
    return value


def _bytes(path):
    return _cached("file", path, None)[0]


def _sha(path):
    return _cached("file", path, None)[1]


def _module_file(base, dotted):
    """The file for `dotted` (a.b.c) under a package folder `base` that holds package `a`."""
    parts = dotted.split(".")[1:]
    here = pathlib.Path(base).joinpath(*parts) if parts else pathlib.Path(base)
    for f in (here.with_suffix(".py"), here / "__init__.py"):
        if f.exists():
            return f
    return None


def _imports_by_line(raw):
    """The imports of a file this Python cannot parse, read from its lines, in `scan_imports`' form.

    The file may be half-written, or finished and written for a newer Python than the one that runs
    the check. Skipping it would lose every file it imports, and a picture would stay "current" after
    one of those changed. A line of text that only looks like an import costs nothing, because a name
    without a file is not followed."""
    text = raw.decode("utf-8", "replace").replace("\\\n", " ")
    # once as it is and once without comments: a list may hold a comment, and a text may hold a "#"
    text += "\n" + re.sub(r"#[^\n]*", "", text)
    start, end = r"(?:^|[;:])[ \t]*", r"(\([^)]*\)|[^\n;]+)"

    def names(part):
        return tuple(n.split()[0] for n in part.strip("() \t\r\n").split(",") if n.split())

    found = [(0, n, ()) for m in re.finditer(start + r"import[ \t]+" + end, text, re.M) for n in names(m[1])]
    found += [(len(m[1]), m[2], names(m[3])) for m in re.finditer(
        start + r"from\b[ \t]*(\.*)[ \t]*((?:(?!import\b)\w[\w.]*)?)[ \t]*(?<![\w])import\b[ \t]*" + end, text, re.M)]
    return found


def import_closure(root, folder, packages=None, skip=(), resolve=None):
    """Every source file that module `root` (a file `root.py` in `folder`) reaches by import.

    The files are read, not run, so an import written inside a function is found too. Imports of
    modules in `folder` are followed, and so are imports of the packages named in `packages`
    ({top-level name: the package's folder}), including relative imports inside them. Anything else
    (the standard library, numpy) is the edge and is not followed. Modules named in `skip` are not
    walked: a module that only reports on a picture must not date it, or editing the report
    changes the verdict on everything it reports about. `resolve(dotted)` may return the dotted
    name of the module that one really runs, for a re-export module that hands over to another
    (`ball = import_module("mylib.shapes").ball`), and the walk follows that module in its place.
    Returns the files, sorted. Raises `FileNotFoundError` when `root` itself has no file, because a
    fingerprint of no files never changes and would call the picture current for ever.
    """
    folder = pathlib.Path(folder)
    packages = {k: pathlib.Path(v) for k, v in (packages or {}).items()}

    def scan_imports(raw):
        """Every import in one file, as (dots before the module, the module, the names taken from it)."""
        try:
            tree = ast.parse(raw)
        except (SyntaxError, ValueError):
            return _imports_by_line(raw)
        found = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                found += [(0, n.name, ()) for n in node.names]
            elif isinstance(node, ast.ImportFrom):
                found.append((node.level, node.module or "", tuple(n.name for n in node.names)))
        return found

    def file_of(name):
        bits = name.split(".")
        if bits[0] in packages:
            return _module_file(packages[bits[0]], name)
        here = folder.joinpath(*bits)
        return next((f for f in (here.with_name(here.name + ".py"), here / "__init__.py") if f.exists()), None)

    seen, queue, out = set(skip) - {root}, [root], set()

    def with_parents(dotted):
        # importing a.b.c runs a/__init__.py and a/b/__init__.py first, so they count too
        bits = dotted.split(".")
        return [".".join(bits[:i]) for i in range(1, len(bits) + 1)]

    while queue:
        name = queue.pop()
        if name in seen:
            continue
        seen.add(name)
        target = resolve(name) if resolve is not None else None
        if target and target != name:
            queue.extend(with_parents(target))
            continue
        f = file_of(name)
        if f is None:
            continue
        out.add(f)
        try:
            found = _cached("imports", f, scan_imports)
        except OSError:
            continue
        here = name.split(".") if f.name == "__init__.py" else name.split(".")[:-1]
        for level, module, taken in found:
            # `from .x import y` counts from this file's own package, `from ..x` from the one above it
            up = here[: max(0, len(here) - (level - 1))] if level else []
            base = ".".join(up + ([module] if module else []))
            queue.extend(with_parents(base) if base else [])
            queue.extend(f"{base}.{n}" if base else n for n in taken)
    if not out:
        raise FileNotFoundError(f"no source file for the module {root!r} in {folder}")
    return sorted(out)


def _ordered(files):
    """The files in an order that depends only on their names and their contents.

    Sorting by bare name leaves two files of one name (a module and a wrapper of it) in set order,
    which Python changes per process. Sorting by full path makes the answer depend on where the
    folder is, so moving a project rebuilt everything. A tie on the name is broken by the content.
    """
    def key(q):
        try:
            return (q.name, _sha(q))
        except OSError:
            return (q.name, "")
    return sorted({pathlib.Path(f) for f in files}, key=key)


def fingerprint(files, extra=()):
    """sha256 over the files' names and contents, then any raw bytes in `extra` (a stage file a
    picture is drawn from, for example). None when a file cannot be read."""
    h = hashlib.sha256()
    for q in _ordered(files):
        try:
            h.update(q.name.encode())
            h.update(_bytes(q))
        except OSError:
            return None
    for b in extra:
        h.update(b)
    return h.hexdigest()


class Stamps:
    """Which fingerprint made each picture, kept in one JSON file: {name: fingerprint}."""

    def __init__(self, path):
        self.path = pathlib.Path(path)

    def _read(self):
        try:
            return json.loads(self.path.read_text())
        except (OSError, ValueError):
            return {}

    def get(self, name):
        return self._read().get(name)

    def put(self, name, fp):
        """Record `fp` for `name`. Take `fp` before the picture is drawn, not after it."""
        if not fp:
            return
        d = self._read()
        d[name] = fp
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps(d, indent=1, sort_keys=True))
        tmp.replace(self.path)

    def matches(self, name, fp):
        """True when `name` was made from `fp`, False when from something else, None when unknown."""
        if not fp:
            return None
        got = self.get(name)
        return None if got is None else got == fp


class Stale(tuple):
    """`(name, minutes)` to anything that unpacks it, with the reason as `.why`."""

    def __new__(cls, name, minutes, why):
        o = super().__new__(cls, (name, minutes))
        o.why = why
        return o


def verdict(matched, minutes):
    """One picture's answer: (why, minutes) when stale, None when current.

    `matched` is the content check (`Stamps.matches`) and `minutes` how much newer the newest input
    is than the picture. The content check outranks the clock in both directions: True means the
    picture was made from exactly this code, so no timestamp may call it stale, and False means it
    was not, so no timestamp may call it current. The clock decides only when nothing was stamped.
    """
    if matched is False:
        return ("the code that drew it has changed", max(0.0, minutes))
    if matched is True:
        return None
    return ("older than the code that draws it", minutes) if minutes > 0 else None


class StaleInput(RuntimeError):
    """A saved input (a pose, a cache, a measured file) was made by code that has changed since."""


def require_current(stamps, name, fp, strict=True, warn=print):
    """Use a saved input only if it was made by the code that would make it now.

    A check that reads a saved file instead of building it (a saved pose, a cached part) answers
    about the figure the file was made from. When the code moved on, that figure is not the one
    being built, and a check that passes on the wrong figure is worse than one that fails. Stamp the
    file with `stamps.put(name, fp)` when it is written, and call this before reading it. Raises
    `StaleInput` when it was made by other code (with `strict`, the default) and warns when it was
    never stamped. Returns True when the input is current.
    """
    m = stamps.matches(name, fp)
    if m is True:
        return True
    if m is False:
        msg = f"{name} was made by code that has changed since; build it again before reading it"
        if strict:
            raise StaleInput(msg)
    else:
        msg = f"{name} was never stamped, so it may be older than the code that reads it"
    warn(msg)
    return False


def _alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


@contextlib.contextmanager
def _only_reader(path):
    """The lock file open for one process at a time, so its pid is read and replaced in one go."""
    while True:
        f = open(path, "a+")
        try:
            if fcntl is not None:
                fcntl.flock(f, fcntl.LOCK_EX)
                try:
                    if not os.path.samestat(os.fstat(f.fileno()), os.stat(path)):
                        continue                      # it was removed while we waited; take the new one
                except FileNotFoundError:
                    continue
            f.seek(0)
            yield f
            return
        finally:
            f.close()


def _pid_in(f):
    try:
        return int(f.read().strip() or 0)
    except ValueError:
        return 0


@contextlib.contextmanager
def lock(path):
    """Hold `path` as the one rebuild running: yields True when held, False when another live
    process holds it. The holder's pid is in the file, so a lock left by a killed process is
    noticed and taken over. It is reentrant within a process, so a rebuild that calls another
    rebuild step does not wait on itself.

    Without `fcntl` (on Windows) the pid is read and written in two steps, so two processes that start
    at the same moment can both hold it."""
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    me = os.getpid()
    with _only_reader(path) as f:
        other = _pid_in(f)
        taken = not other or (other != me and not _alive(other))
        if taken:
            f.seek(0)
            f.truncate()
            f.write(str(me))
    if not taken:
        yield other == me
        return
    try:
        yield True
    finally:
        try:
            if fcntl is None:                # an open file cannot be removed there
                if path.read_text().strip() == str(me):
                    path.unlink()
            else:
                # removed while it is held for reading, so nobody can take a file that is going away
                with _only_reader(path) as f:
                    if _pid_in(f) in (0, me):
                        path.unlink()
        except OSError:
            pass
