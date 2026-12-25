"""Who may post to a bench reached over Tailscale (`review3d.bench.access.tailnet_users`)."""
from review3d.bench import access

# What `tailscale whois` would say about each address in these tests.
WHO = {"100.64.0.5": ("alice@example.com", "laptop", []),
       "100.64.0.6": ("alice@example.com", "server", []),
       "100.64.0.7": ("bob@example.com", "phone", []),
       "100.64.0.8": ("tagged-devices", "printer", ["tag:iot"])}


def check(devices=None):
    return access.tailnet_users(["alice@example.com"], devices, ask=lambda ip: WHO.get(ip, (None, None, [])))


def served(login, xff):
    h = {"Tailscale-Headers-Info": "https://tailscale.com/s/serve-headers", "X-Forwarded-For": xff}
    if login:
        h["Tailscale-User-Login"] = login
    return h


def test_a_program_on_this_machine_may_post():
    assert check()("127.0.0.1", {}) is None
    assert check()("::1", {}) is None
    assert check()("::ffff:127.0.0.1", {}) is None


def test_through_serve_the_login_serve_sets_decides():
    assert check()("127.0.0.1", served("alice@example.com", "100.64.0.5")) is None
    assert "bob@example.com may not post" in check()("127.0.0.1", served("bob@example.com", "100.64.0.7"))
    assert "no person behind it" in check()("127.0.0.1", served(None, "100.64.0.8"))


def test_through_serve_the_device_is_the_last_forwarded_address():
    ok = check(["laptop"])
    assert ok("127.0.0.1", served("alice@example.com", "100.64.0.5")) is None
    assert "not from server" in ok("127.0.0.1", served("alice@example.com", "100.64.0.6"))
    # an address the caller put in front of the one Serve adds changes nothing
    assert ok("127.0.0.1", served("alice@example.com", "100.64.0.6, 100.64.0.5")) is None


def test_a_direct_tailnet_caller_is_asked_of_whois_and_its_headers_are_ignored():
    forged = {"Tailscale-User-Login": "alice@example.com"}
    assert check()("100.64.0.5", {}) is None
    assert "bob@example.com may not post" in check()("100.64.0.7", forged)
    assert "tagged device" in check()("100.64.0.8", forged)
    assert "does not know" in check()("100.64.0.9", forged)
    assert "not from server" in check(["laptop"])("100.64.0.6", {})


def test_any_other_address_is_refused():
    assert "neither this machine nor a Tailscale address" in check()("192.0.2.4", {})


def test_whois_answers_are_kept_for_a_while():
    asked = []
    may = access.tailnet_users(["alice@example.com"], ask=lambda ip: asked.append(ip) or WHO[ip])
    for _ in range(3):
        assert may("100.64.0.5", {}) is None
    assert asked == ["100.64.0.5"]


def test_a_page_of_another_website_may_not_post_in_the_reviewers_name():
    may = check()
    here = {"Host": "127.0.0.1:8766"}
    assert may("127.0.0.1", {**here, "Origin": "http://127.0.0.1:8766"}) is None
    assert may("127.0.0.1", {**here, "Origin": "http://localhost:8766"}) is None
    assert "https://example.org" in may("127.0.0.1", {**here, "Origin": "https://example.org"})
    assert may("127.0.0.1", {**here, "Origin": "null"})                      # a page with no address of its own
    # a site can point its own name at this machine, so its name is not taken for the bench's
    assert may("127.0.0.1", {"Host": "example.org:8766", "Origin": "http://example.org:8766"})

    via = {**served("alice@example.com", "100.64.0.5"), "Host": "bench.tail1234.ts.net"}
    assert may("127.0.0.1", {**via, "Origin": "https://bench.tail1234.ts.net"}) is None
    assert may("127.0.0.1", {**via, "Host": "bench:8767", "Origin": "http://bench:8767"}) is None
    assert "other" in may("127.0.0.1", {**via, "Origin": "https://other.tail1234.ts.net"})
    assert "example.org" in may("127.0.0.1", {**via, "Origin": "https://example.org"})
    assert may("100.64.0.5", {"Host": "100.64.0.1:8766", "Origin": "http://100.64.0.1:8766"}) is None
    assert "example.org" in may("100.64.0.5", {"Host": "100.64.0.1:8766", "Origin": "https://example.org"})


def test_a_website_that_points_its_name_at_the_bench_may_not_post():
    named = {"Host": "example.org:8766", "Origin": "http://example.org:8766"}
    # through the proxy's headers, which a page can send to its own name, and straight to the Tailscale address
    for devices in (None, ["laptop"]):
        may = check(devices)
        assert "example.org" in may("127.0.0.1", {**served("alice@example.com", "100.64.0.5"), **named})
        assert "example.org" in may("100.64.0.5", named)
    assert may("127.0.0.1", {"Host": "127.0.0.1:8766", "Origin": "http://[bad"})


def test_a_bench_under_its_own_domain_names_its_page():
    who = lambda ip: WHO.get(ip, (None, None, []))
    may = access.tailnet_users(["alice@example.com"], ask=who, pages=["https://bench.example.net/"])
    # a proxy that changes the Host header, so only the list can tell that this is the bench's page
    via = {**served("alice@example.com", "100.64.0.5"), "Host": "127.0.0.1:8766"}
    assert may("127.0.0.1", {**via, "Origin": "https://bench.example.net"}) is None
    assert may("127.0.0.1", {**via, "Origin": "https://bench.example.net:444"})
    assert check()("127.0.0.1", {**via, "Origin": "https://bench.example.net"})
    from review3d.bench import settings
    may = settings.may_post({"post_from": ["alice@example.com"], "post_pages": ["https://bench.example.net"]})
    assert may("127.0.0.1", {**via, "Origin": "https://bench.example.net"}) is None


def test_the_usual_port_in_a_listed_page_changes_nothing():
    via = {**served("alice@example.com", "100.64.0.5"), "Host": "127.0.0.1:8766"}
    who = lambda ip: WHO.get(ip, (None, None, []))
    for page, yes, no in (("https://bench.example.net:443/", "https://bench.example.net", "https://bench.example.net:80"),
                          ("http://bench.example.net:80", "http://bench.example.net", "http://bench.example.net:443")):
        may = access.tailnet_users("alice@example.com", ask=who, pages=page)
        assert may("127.0.0.1", {**via, "Origin": yes}) is None
        assert may("127.0.0.1", {**via, "Origin": no})


def test_a_listed_page_with_a_scheme_is_that_scheme_only():
    via = {**served("alice@example.com", "100.64.0.5"), "Host": "127.0.0.1:8766"}
    who = lambda ip: WHO.get(ip, (None, None, []))
    secure, plain = "https://bench.example.net", "http://bench.example.net"
    for page, yes, no in (("https://bench.example.net", [secure], [plain]),
                          ("https://bench.example.net:443", [secure], [plain]),
                          ("HTTP://Bench.example.net/", [plain], [secure]),
                          ("https://bench.example.net:8443", [secure + ":8443"], [plain + ":8443", secure]),
                          ("bench.example.net", [secure, plain], [secure + ":8443"]),
                          ("bench.example.net:8443", [secure + ":8443", plain + ":8443"], [secure]),
                          ([secure, plain], [secure, plain], ["https://example.org"])):
        may = access.tailnet_users("alice@example.com", ask=who, pages=page)
        for origin in yes:
            assert may("127.0.0.1", {**via, "Origin": origin}) is None, (page, origin)
        for origin in no:
            assert origin in may("127.0.0.1", {**via, "Origin": origin}), (page, origin)


def test_an_empty_text_and_an_empty_name_are_nobody():
    unnamed = lambda ip: ("alice@example.com", None, [])
    empty = lambda ip: ("alice@example.com", "", [])
    for ask in (unnamed, empty, lambda ip: WHO.get(ip, (None, None, []))):
        for none in ("", " ", [""], ["", " "], []):
            may = access.tailnet_users("alice@example.com", none, ask=ask)
            assert may("100.64.0.5", {}), none
            assert may("127.0.0.1", served("alice@example.com", "100.64.0.5")), none
            assert access.tailnet_users(none, None, ask=ask)("100.64.0.5", {}), none
        assert ask is not unnamed or access.tailnet_users("alice@example.com", "laptop", ask=ask)("100.64.0.5", {})
    for none in ("", [""], "https://"):
        may = access.tailnet_users("alice@example.com", "laptop", ask=lambda ip: WHO[ip], pages=none)
        assert may("127.0.0.1", {**served("alice@example.com", "100.64.0.5"), "Origin": "file://"}), none


def test_an_empty_text_in_the_settings_lets_only_this_machine_post():
    from review3d.bench import settings
    may = settings.may_post({"post_from": "alice@example.com", "post_devices": "", "tailscale": "/nonexistent"})
    assert may("127.0.0.1", {}) is None
    assert may("127.0.0.1", served("alice@example.com", "100.64.0.5"))


def test_one_name_written_without_a_list_is_that_name():
    who = lambda ip: WHO.get(ip, (None, None, []))
    may = access.tailnet_users("alice@example.com", "laptop", ask=who, pages="https://bench.example.net")
    via = {**served("alice@example.com", "100.64.0.5"), "Host": "127.0.0.1:8766"}
    assert may("127.0.0.1", {**via, "Origin": "https://bench.example.net"}) is None
    assert may("127.0.0.1", {**via, "Origin": "https://b"})
    assert may("127.0.0.1", {**via, **served("bob@example.com", "100.64.0.7")})


def test_an_empty_list_of_devices_lets_none_post():
    assert check([])("100.64.0.5", {})
