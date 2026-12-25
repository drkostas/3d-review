"""Who may change things on a bench: checks to pass as `Bench(may_post=...)`.

The bench has no login, and what the reviewer submits, comments and publishes reaches the assistant
as the reviewer's own words. Anyone who can post to the bench can therefore speak in the reviewer's
name. When the bench is reached over Tailscale, Tailscale already knows who is asking, and
`tailnet_users` lets only the named Tailscale users (and, if given, only their named devices)
submit, comment, publish or rebuild. Reading the model and the threads stays open.

How each request is judged:

- From this machine (a loopback address) with no proxy headers: a program on this machine, allowed.
- From this machine through Tailscale Serve: Serve sets `Tailscale-User-Login` and removes any copy
  the caller sent, so that header names the person. A tagged device has no login and is refused.
  The device is the last address in `X-Forwarded-For`, which Serve adds.
- From a Tailscale address directly (the bench listening on its own Tailscale address): the address
  itself is asked of `tailscale whois`, which nothing in the request can change. Headers are not
  trusted on this path, because a direct caller can send any header it likes.
- From anywhere else: refused.
- Whoever asks, a page of another website is refused. A browser sends a page's address (`Origin`) with
  each post, and any site the reviewer has open could otherwise post to the bench in their name. A
  website can also point its own name at the bench, so the address has to be this machine's, a
  Tailscale address, a name ending in `.ts.net` or a name without a dot. Give `pages` when the
  reviewer opens the bench under any other name, or through a proxy that changes the `Host` header.
  A page given with `https://` or `http://` is that page only, and one given without is either.

A check returns None to allow a post, or the reason it was refused, which the caller is shown.
"""
import ipaddress
import json
import subprocess
import time
import urllib.parse

TAILNET = (ipaddress.ip_network("100.64.0.0/10"), ipaddress.ip_network("fd7a:115c:a1e0::/48"))


def _ip(text):
    ip = ipaddress.ip_address(str(text).strip())
    return ip.ipv4_mapped if getattr(ip, "ipv4_mapped", None) else ip


def whois(ip, cli="tailscale"):
    """(login, device name, tags) for a Tailscale address, from `tailscale whois --json`, or
    (None, None, []) when Tailscale does not know it."""
    try:
        r = subprocess.run([cli, "whois", "--json", str(ip)], capture_output=True, text=True,
                           timeout=10)
        if r.returncode:
            return None, None, []
        d = json.loads(r.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None, None, []
    node = d.get("Node") or {}
    name = str(node.get("Name") or "").split(".")[0] or None
    return (d.get("UserProfile") or {}).get("LoginName"), name, list(node.get("Tags") or [])


def _page(text):
    """A page as it is compared: its scheme ("" when none is written) and its host, with the port when
    that is not the usual one. A browser leaves the usual port of `http` and `https` out, so it is left
    out here too."""
    scheme, _, rest = str(text or "").strip().lower().rpartition("://")
    rest = rest.strip("/")
    usual = {"http": ":80", "https": ":443"}.get(scheme)
    return scheme, rest.removesuffix(usual) if usual else rest


def _address(text):
    """The host and port of `_page`, for a comparison with a header that carries no scheme."""
    return _page(text)[1]


def _listed(names):
    """The names given, one written as plain text included: read letter by letter it would name nobody.
    An empty name is no name, so an empty text means the same as an empty list."""
    names = [names] if isinstance(names, str) else list(names or ())
    return [n for n in names if str(n).strip()]


def _own_name(host):
    """True for a name that no website can point at the bench: this machine's own, a Tailscale address,
    a Tailscale name in full, or a name without a dot (the short Tailscale one)."""
    try:
        ip = _ip(host)
    except ValueError:
        return host.endswith(".ts.net") or "." not in host
    return ip.is_loopback or any(ip in net for net in TAILNET)


def _other_site(headers, direct, pages=()):
    """The website a post came from when it is not a page of the bench, or None.

    A program sends no `Origin`. A page of the bench sends the address the browser has open, which is
    also the host the request is for. That is not enough by itself, because a website can point its own
    name at the bench, and the two agree then. So the name has to be one that only the reviewer's side
    can give out (`_own_name`), and with `direct` (this machine, no proxy) it has to be this machine's.
    A page listed in `pages` is always the bench's own, with either scheme when none was written.
    """
    origin = str(headers.get("Origin") or "").strip()
    if not origin:
        return None
    try:
        host = urllib.parse.urlsplit(origin).hostname or ""
    except ValueError:
        return origin
    if _page(origin) in pages or ("", _address(origin)) in pages:
        return None
    if direct:
        try:
            own = host == "localhost" or _ip(host).is_loopback
        except ValueError:
            own = False
    else:
        own = bool(host) and _own_name(host) and _address(origin) in {
            _address(headers.get(h)) for h in ("Host", "X-Forwarded-Host")}
    return None if own else origin


def tailnet_users(logins, devices=None, cli="tailscale", ask=None, ttl_s=300.0, pages=()):
    """A `may_post` check that lets only these Tailscale users post, and only from these devices
    when `devices` is given (device names as Tailscale shows them, for example "laptop").

    `ask(ip)` answers like `whois`; it is there for tests and defaults to the `tailscale` CLI.
    Answers are kept for `ttl_s` seconds. `pages` are the bench's own addresses beside the ones that are
    known without it, as the browser shows them (for example "https://bench.example.org"). One written
    without a scheme ("bench.example.org") stands for both `https` and `http`.
    """
    pages = {p for p in map(_page, _listed(pages)) if p[1]}
    allowed = {str(x).lower() for x in _listed(logins)}
    named = {str(x).lower() for x in _listed(devices)} if devices is not None else None
    cache = {}

    def lookup(ip):
        hit = cache.get(ip)
        if hit and time.monotonic() - hit[0] < ttl_s:
            return hit[1]
        got = ask(ip) if ask else whois(ip, cli)
        cache[ip] = (time.monotonic(), got)
        return got

    def judge(login, device, tags, where):
        if tags:
            return f"{where} is a tagged device ({', '.join(tags)}), not a person"
        if not login:
            return f"Tailscale does not know who {where} is"
        if login.lower() not in allowed:
            return f"{login} may not post to this bench"
        if named is not None and (not device or device.lower() not in named):
            return f"{login} may post to this bench, but not from {device or where}"
        return None

    def may_post(client_ip, headers):
        try:
            ip = _ip(client_ip)
        except ValueError:
            return f"{client_ip} is not an address"
        if ip.is_loopback:
            served = headers.get("Tailscale-Headers-Info") or headers.get("X-Forwarded-For")
            site = _other_site(headers, direct=not served, pages=pages)
            if site:
                return f"a page of {site} may not post to this bench"
            if not served:
                return None                                  # a program on this machine
            login = headers.get("Tailscale-User-Login") or ""
            if not login:
                return "came through Tailscale Serve from a device with no person behind it"
            device = None
            chain = [p.strip() for p in str(headers.get("X-Forwarded-For") or "").split(",") if p.strip()]
            if named is not None:
                if not chain:
                    return "came through Tailscale Serve without the caller's address"
                _l, device, _t = lookup(chain[-1])
            return judge(login, device, [], chain[-1] if chain else "the caller")
        if any(ip in net for net in TAILNET):
            site = _other_site(headers, direct=False, pages=pages)
            if site:
                return f"a page of {site} may not post to this bench"
            login, device, tags = lookup(str(ip))
            return judge(login, device, tags, str(ip))
        return f"{ip} is neither this machine nor a Tailscale address"

    return may_post
