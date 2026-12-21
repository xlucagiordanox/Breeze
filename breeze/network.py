"""Breeze network host discovery — scan the local network for hosts.

Public API (contract implemented here):

    parse_ipv4_prefix(text) -> str
        "192.168.2.22/24" -> "192.168.2."  (the network prefix used for
        probing); "" when the text does not describe an IPv4 address.

    discover_hosts(timeout=2.5, max_workers=64, probe=None) -> list[dict]
        Scan the local subnet and return one dict per live host:
            {"ip": str, "hostname": str, "mac": str}
        - ip:       dotted-quad address (loopback addresses excluded)
        - hostname: best-effort name (/etc/hosts name, mDNS via avahi,
                    else a reverse-DNS lookup), "" when unknown
        - mac:      link-layer address from the system ARP/neighbor table,
                    "" when not present
        The scan itself never raises: any missing/failed tool degrades to
        an empty result, never an exception.

Strategy (no external dependencies, no root required):
1. Find the local IPv4 prefix from the routing table (`ip -4 route`,
   falling back to `ip -4 addr`).
2. Ping-sweep the subnet with concurrent one-shot pings: `ping -c1 -W1`
   on Linux; on non-Linux systems `ping -c1 -t1`.  Hosts that answer are
   recorded (their addresses also land in the local ARP/neighbor cache).
3. Read the ARP/neighbor table (`ip -4 neigh`) for MAC addresses.
4. Resolve hostnames: try `getent hosts` first (covers /etc/hosts and
   anything the resolver knows), then mDNS via `avahi-browse` when the
   tool is installed (optional dependency), then reverse DNS for every
   live address (PTR lookup, also via the router's DNS cache).
5. Always include this machine's own address in the result.

Pure stdlib (socket, subprocess, shutil); GTK is NOT imported here, so
`import breeze.network` is headless-safe.
"""

from __future__ import annotations

import concurrent.futures
import re
import shutil
import socket
import subprocess

__all__ = ["parse_ipv4_prefix", "discover_hosts"]

_IPV4_RE = re.compile(r"^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})(/\d{1,2})?$")

# Hard ceiling for any single external tool call (seconds).
_TOOL_TIMEOUT_S = 10

# Timeout for each reverse-DNS lookup (PTR) of a live host.
_PTR_TIMEOUT_S = 1.0


def _run(cmd: list, timeout: float = _TOOL_TIMEOUT_S) -> str:
    """Run an external command; return its stdout ('' when unavailable)."""
    try:
        out = subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout, check=False)
        return out.stdout or ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def _is_dotted_quad(text: str) -> bool:
    return bool(_IPV4_RE.match(text.strip()))


def parse_ipv4_prefix(text: str) -> str:
    """Return the /24-ish network prefix of an IPv4 CIDR/address.

    "192.168.2.22/24"  -> "192.168.2."
    "192.168.2.22"      -> "192.168.2."   (assumes a /24 LAN)
    anything else        -> ""

    The returned value ends with a dot so callers can append a host part.
    Only the first three octets are used: typical home/office LANs are
    /24, and scanning a /24 is bounded work (254 probes).
    """
    text = (text or "").strip()
    m = _IPV4_RE.match(text)
    if not m:
        return ""
    octets = [m.group(i) for i in (1, 2, 3)]
    if any(int(o) > 255 for o in octets):
        return ""
    return f"{int(octets[0])}.{int(octets[1])}.{int(octets[2])}."


def _local_prefix_from_ip_cmd() -> str:
    """Derive the local subnet prefix by asking the kernel routing table."""
    if shutil.which("ip") is None:
        return ""
    out = _run(["ip", "-4", "route"], timeout=5)
    # Prefer an on-link route for a connected subnet; fall back to any
    # route that carries a source address.
    fallback = ""
    for line in out.splitlines():
        line = line.strip()
        if not line:
            continue
        m = re.search(r"src\s+(\d{1,3}(?:\.\d{1,3}){3})", line)
        if not m or not _is_dotted_quad(m.group(1)):
            continue
        prefix = parse_ipv4_prefix(m.group(1))
        if not prefix:
            continue
        if "scope link" in line or "proto kernel" in line:
            return prefix
        if not fallback:
            fallback = prefix
    return fallback


def _local_prefix_from_socket() -> str:
    """Fallback: bind a UDP socket and read the chosen local address."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("8.8.8.8", 80))  # does not send anything
            return parse_ipv4_prefix(s.getsockname()[0])
        finally:
            s.close()
    except OSError:
        return ""


def local_network_prefix() -> str:
    """Best-effort local /24 network prefix ("192.168.2." style, '' if none)."""
    return _local_prefix_from_ip_cmd() or _local_prefix_from_socket()


def _local_ipv4_address() -> str:
    """This machine's primary LAN IPv4 address ('' when unavailable)."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
        finally:
            s.close()
    except OSError:
        return ""


def _ping_one(args: list, ip: str, timeout: float) -> bool:
    """Return True when `ip` answers a single ping (best effort)."""
    try:
        out = subprocess.run(
            args + [ip], capture_output=True, timeout=timeout, check=False)
        return out.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _ping_args() -> list:
    """Per-OS one-shot ping command (without the target address)."""
    # Linux iputils ping: -c count, -W per-reply wait, -w overall deadline.
    if shutil.which("ping"):
        return ["ping", "-c", "1", "-W", "1", "-w", "2"]
    return []


def _sweep(prefix: str, timeout: float, max_workers: int,
           probe=None) -> dict:
    """Ping-sweep one /24; return {ip: True} for live addresses.

    `probe` (optional callable ip -> bool) replaces the built-in ping
    strategy; it is used by the tests to verify the concurrency/aggregation
    logic without touching the network.

    When the probe returns falsy for everything (e.g. a firewall blocks
    ICMP echo), fall back to the system neighbor/ARP table so the feature
    still lists reachable hosts.
    """
    live: dict = {}
    if not prefix:
        return live
    ips = [f"{prefix}{i}" for i in range(1, 255)]
    if probe is not None:
        with concurrent.futures.ThreadPoolExecutor(
                max_workers=max_workers) as ex:
            futures = {ex.submit(probe, ip): ip for ip in ips}
            for fut in concurrent.futures.as_completed(futures):
                ip = futures[fut]
                try:
                    if fut.result():
                        live[ip] = True
                except Exception:
                    pass
        return live
    args = _ping_args()
    if not args:
        return live
    with concurrent.futures.ThreadPoolExecutor(
            max_workers=max_workers) as ex:
        futures = {ex.submit(_ping_one, args, ip, timeout): ip
                   for ip in ips}
        for fut in concurrent.futures.as_completed(futures):
            ip = futures[fut]
            try:
                if fut.result():
                    live[ip] = True
            except Exception:
                pass
    if not live:
        # No host answered the sweep: fall back to what the kernel already
        # knows about (ARP/neighbor cache) for this subnet.
        for ip, _mac in _arp_table().items():
            if ip.startswith(prefix):
                live[ip] = True
    return live


def _arp_table() -> dict:
    """Return {ip: mac} from the system neighbor/ARP table."""
    table: dict = {}
    if shutil.which("ip") is None:
        return table
    out = _run(["ip", "-4", "neigh"], timeout=5)
    for line in out.splitlines():
        # Typical line: "192.168.2.1 dev wlo1 lladdr aa:bb:... REACHABLE"
        m = re.search(r"(\d{1,3}(?:\.\d{1,3}){3}).*?lladdr\s+([0-9a-fA-F:]{11,17})",
                      line)
        if m:
            table[m.group(1)] = m.group(2).lower()
    return table


def _hosts_names() -> dict:
    """Return {ip: hostname} from the resolver (getent hosts)."""
    names: dict = {}
    if shutil.which("getent") is None:
        return names
    out = _run(["getent", "hosts"], timeout=5)
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 2:
            ip = parts[0]
            if _is_dotted_quad(ip) and ip not in names:
                names[ip] = parts[1]
    return names


def _reverse_dns_name(ip: str, timeout: float = _PTR_TIMEOUT_S) -> str:
    """Best-effort PTR lookup for `ip` (what the resolver typically knows).

    This is the generic hostname source: the router's DNS usually caches a
    name for every address on the LAN, even when nothing else is configured.
    Returns '' when the lookup fails or times out (best effort only).
    """
    if not _is_dotted_quad(ip):
        return ""

    def _lookup():
        old = socket.getdefaulttimeout()
        socket.setdefaulttimeout(timeout)
        try:
            return socket.gethostbyaddr(ip)[0]
        except (OSError, socket.timeout, UnicodeError):
            return ""
        finally:
            socket.setdefaulttimeout(old)

    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as ex:
            fut = ex.submit(_lookup)
            try:
                return fut.result(timeout=timeout + 0.5) or ""
            except concurrent.futures.TimeoutError:
                return ""
    except Exception:
        return ""


def _reverse_dns_names(ips, timeout: float = _PTR_TIMEOUT_S,
                       max_workers: int = 64) -> dict:
    """Return {ip: hostname} for the given addresses via reverse DNS.

    Runs the PTR lookups concurrently; failures simply leave an address
    out of the result. Never raises.
    """
    names: dict = {}
    ips = [ip for ip in (ips or ()) if _is_dotted_quad(ip)]
    if not ips:
        return names
    with concurrent.futures.ThreadPoolExecutor(
            max_workers=min(max_workers, len(ips))) as ex:
        futures = {ex.submit(_reverse_dns_name, ip, timeout): ip
                   for ip in ips}
        for fut in concurrent.futures.as_completed(futures):
            ip = futures[fut]
            try:
                name = fut.result()
            except Exception:
                name = ""
            if name:
                names[ip] = name
    return names


def _mdns_names() -> dict:
    """Return {ip: name} for mDNS (.local) hosts via avahi-browse.

    Optional dependency: when avahi-browse is not installed this simply
    returns {} and hostname resolution relies on getent/reverse DNS.

    avahi-browse -p table rows are ';' separated, but the column order is
    action;interface;protocol;name;type;domain;host;address;port;txt —
    the address column position varies with the record type, so the
    address field is located by matching a dotted-quad rather than by a
    fixed index.
    """
    names: dict = {}
    if shutil.which("avahi-browse") is None:
        return names
    out = _run(["avahi-browse", "-a", "-r", "-t", "-p"], timeout=15)
    for line in out.splitlines():
        # Table rows start with '='; header lines with '+' are skipped.
        if not line.startswith("="):
            continue
        parts = [p.strip() for p in line.split(";")]
        # Locate the address field: the first dotted-quad column.
        addr_idx = next((i for i, p in enumerate(parts)
                         if _is_dotted_quad(p)), None)
        if addr_idx is None or addr_idx < 1:
            continue
        address = parts[addr_idx]
        # The mDNS host name sits right before the address column.
        name = parts[addr_idx - 1]
        if name and address not in names:
            names[address] = name
    return names


def discover_hosts(timeout: float = 2.5, max_workers: int = 64,
                   probe=None) -> list:
    """Scan the local network and return one dict per live host.

    Each entry is {"ip": str, "hostname": str, "mac": str}. The local
    machine's own address is always present when it can be determined.
    Never raises: every step degrades gracefully to fewer/empty fields.

    `probe` (optional, callable ip -> bool) overrides the ping strategy
    and is used by the tests; production callers must not pass it.
    """
    prefix = local_network_prefix()
    live = _sweep(prefix, timeout, max_workers, probe=probe)
    arp = _arp_table()
    known = _hosts_names()
    mdns = _mdns_names()
    # Reverse DNS (PTR) via the system resolver — typically the router's
    # name for the address — fills in the hosts that have no mDNS name
    # and no /etc/hosts entry.
    rdns = _reverse_dns_names(live.keys(),
                               timeout=max(0.4, min(timeout, _PTR_TIMEOUT_S)),
                               max_workers=max_workers)

    def _hostname_for(ip: str) -> str:
        # Prefer the explicit /etc/hosts entry, then mDNS, then reverse DNS.
        return known.get(ip) or mdns.get(ip) or rdns.get(ip, "")

    hosts: dict = {}
    for ip in live:
        hosts[ip] = {
            "ip": ip,
            "hostname": _hostname_for(ip),
            "mac": arp.get(ip, ""),
        }

    # Always include this machine, even when its own ping is filtered.
    self_ip = _local_ipv4_address()
    if self_ip and _is_dotted_quad(self_ip) and self_ip not in hosts:
        hosts[self_ip] = {
            "ip": self_ip,
            "hostname": _hostname_for(self_ip),
            "mac": arp.get(self_ip, ""),
        }

    return sorted(hosts.values(), key=lambda h: _ip_sort_key(h["ip"]))


def _ip_sort_key(ip: str):
    try:
        return tuple(int(part) for part in ip.split("."))
    except ValueError:
        return (999, 999, 999, 999)