"""Bench settings read from a small TOML file, so machine-specific values stay out of the code.

    port = 8766                 # the port the bench listens on
    host = ""                   # "" listens on every interface, "127.0.0.1" on this machine only,
                                # and ["127.0.0.1", "192.0.2.7"] on each address in the list
    model_dirs = ["."]          # searched first for stages.json, stages/*.glb and extra pages
    subs_dir = "submissions"    # where the threads are stored
    stages_dir = "stages"       # the stage files used to render reply pictures
    post_from = ["alice@example.com"]   # optional: only these Tailscale users may post
    post_devices = ["laptop"]           # optional: and only from these devices
    post_pages = ["https://bench.example.org"]   # optional: the bench's address, when it is not this
                                        # machine's or a Tailscale one (see `access`). Without
                                        # "https://" it stands for https and http
    tailscale = "tailscale"             # the Tailscale command, for `tailscale whois`

Relative paths are resolved against the folder that holds the TOML file. A missing file gives the
defaults.
"""
import pathlib

try:
    import tomllib
except ImportError:  # Python 3.10
    import tomli as tomllib

DEFAULTS = {"port": 8766, "host": "", "model_dirs": ["."], "subs_dir": "submissions",
            "stages_dir": "stages", "post_from": None, "post_devices": None, "post_pages": None,
            "tailscale": "tailscale"}


def load(path):
    path = pathlib.Path(path)
    got = dict(DEFAULTS)
    if path.exists():
        got.update(tomllib.loads(path.read_text()))
    base = path.parent
    got["model_dirs"] = [base / d for d in got["model_dirs"]]
    got["subs_dir"] = base / got["subs_dir"]
    got["stages_dir"] = base / got["stages_dir"]
    return got


def may_post(cfg):
    """The post check the settings ask for, or None when they have neither `post_from` nor
    `post_devices`. An empty list or an empty text is an answer too: it names nobody, so only this
    machine may post."""
    if cfg.get("post_from") is None:
        if cfg.get("post_devices") is not None:
            raise ValueError("post_devices needs post_from beside it: name the users who may post "
                             "from those devices")
        return None
    from review3d.bench.access import tailnet_users
    return tailnet_users(cfg["post_from"], cfg.get("post_devices"), cli=cfg.get("tailscale") or "tailscale",
                         pages=cfg.get("post_pages") or ())
