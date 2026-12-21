"""Contract tests for breeze.network + breeze.nethosts.

Contract (per the module docstrings):
    breeze.network.parse_ipv4_prefix(text) -> str
    breeze.network.discover_hosts(...) -> list[{"ip","hostname","mac"}]
    breeze.nethosts.show_host_list(parent) -> None  (headless-safe import)

Runnable as a plain script: python3 tests/test_network.py
The discovery tests inject a fake probe, so they never touch the real
network and pass headless.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def test_parse_ipv4_prefix_variants():
    from breeze import network as net

    assert net.parse_ipv4_prefix("192.168.2.22/24") == "192.168.2."
    assert net.parse_ipv4_prefix("10.0.5.7/16") == "10.0.5."
    assert net.parse_ipv4_prefix("172.16.3.9") == "172.16.3."
    assert net.parse_ipv4_prefix("") == ""
    assert net.parse_ipv4_prefix(None) == ""
    assert net.parse_ipv4_prefix("not-an-ip") == ""
    assert net.parse_ipv4_prefix("999.1.1.1/24") == ""  # invalid octet


def test_public_api_surface():
    from breeze import network as net

    for name in ("parse_ipv4_prefix", "discover_hosts"):
        assert hasattr(net, name), f"breeze.network missing {name!r}"
        assert callable(getattr(net, name))

    from breeze import nethosts

    assert hasattr(nethosts, "show_host_list")
    assert callable(nethosts.show_host_list)


def test_discover_hosts_with_injected_probe():
    """discover_hosts(probe=...) must aggregate probed-live addresses."""
    from breeze import network as net

    prefix = net.local_network_prefix()
    if not prefix:
        print("SKIP test_discover_hosts_with_injected_probe (no local prefix)")
        return

    # Fake probe: only .1 and .42 are "live".
    live_ips = {f"{prefix}1", f"{prefix}42"}
    hosts = net.discover_hosts(probe=lambda ip: ip in live_ips)
    ips = {h["ip"] for h in hosts}
    for expected in live_ips:
        assert expected in ips, f"probe-live {expected} must appear in results"
    for h in hosts:
        assert set(h) >= {"ip", "hostname", "mac"}, "host dict keys"
        assert isinstance(h["ip"], str) and h["ip"]
    # Sorted numerically by address.
    parsed = [tuple(int(p) for p in h["ip"].split(".")) for h in hosts]
    assert parsed == sorted(parsed), "results must be IP-sorted"


def test_discover_hosts_real_never_raises():
    """The real scan (no probe) must return a list and never raise,
    even when tools are missing or the network is unreachable."""
    from breeze import network as net

    hosts = net.discover_hosts(timeout=1.0, max_workers=32)
    assert isinstance(hosts, list)
    for h in hosts:
        assert set(h) >= {"ip", "hostname", "mac"}


def test_headless_import_of_nethosts():
    """breeze.nethosts must import without a display (no widgets built)."""
    saved = os.environ.pop("DISPLAY", None)
    try:
        import importlib
        import breeze.nethosts as nh
        importlib.reload(nh)
        assert callable(nh.show_host_list)
    finally:
        if saved is not None:
            os.environ["DISPLAY"] = saved


if __name__ == "__main__":
    failures = []
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"PASS {name}")
            except Exception as exc:  # noqa: BLE001
                failures.append((name, exc))
                print(f"FAIL {name}: {exc}")
    print(f"\n{len(failures)} failure(s)")
    sys.exit(1 if failures else 0)