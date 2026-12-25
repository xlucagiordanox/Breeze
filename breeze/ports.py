"""Breeze local listening-port viewer.

Public API (contract implemented here):

    listening_sockets() -> list[dict]
        Return one dict per listening socket on this machine:
            {"proto": "tcp"/"tcp6"/"udp"/"udp6", "port": int,
             "address": str, "pid": int, "process": str}
        Source: `ss -H -lntup` when available, else /proc/net/tcp{,6} +
        /proc/net/udp{,6} + /proc/<pid>/fd socket-inode matching.
        Never raises: unavailable sources degrade to an empty/partial list.

    listening_processes() -> list[dict]
        Return one dict per locally-listening process (deduplicated):
            {"pid": int, "process": str}

    open_ports() -> list[dict]
        Probe (concurrently, short timeout) the locally listening TCP ports
        on loopback + this machine's LAN address, and return the open ones:
            {"ip": str, "port": int, "open": True, "error": ""}
        Never raises.

    port_service_name(port: int) -> str
        Best-effort service name from /etc/services ('' when unknown).

The /proc parsing helpers are pure stdlib and headless-safe, so
`import breeze.ports` performs no widget instantiation and no I/O at
import time.
"""

from __future__ import annotations

import concurrent.futures
import glob
import os
import re
import shutil
import socket
import subprocess

__all__ = ["listening_sockets", "listening_processes",
           "open_ports", "port_service_name"]

# Hard ceiling for any single external tool call (seconds).
_TOOL_TIMEOUT_S = 5

# Timeout for each outbound TCP probe of a remote port (seconds).
_PROBE_TIMEOUT_S = 0.5


def _run(cmd: list, timeout: float = _TOOL_TIMEOUT_S) -> str:
    """Run an external command; return its stdout ('' when unavailable)."""
    try:
        out = subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout, check=False)
        return out.stdout or ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def _hex_to_ip4(hexstr: str) -> str:
    """Decode a little-endian hex IPv4 field from /proc/net/tcp{,6}."""
    try:
        v = int(hexstr, 16)
    except ValueError:
        return ""
    # /proc stores IPv4 as a little-endian 32-bit word.
    return ".".join(str((v >> (8 * i)) & 0xFF) for i in range(4))


def _hex_to_ip6(hexstr: str) -> str:
    """Decode a /proc/net/tcp6 32-hex-char address into a readable form."""
    try:
        raw = bytes.fromhex(hexstr)
    except ValueError:
        return ""
    if len(raw) != 16:
        return ""
    # Each 4-byte group is stored little-endian in /proc/net/tcp6.
    groups = []
    for i in range(0, 16, 4):
        word = int.from_bytes(raw[i:i + 4], "little")
        groups.append(f"{word >> 16:04x}")
        groups.append(f"{word & 0xFFFF:04x}")
    return ":".join(groups)


def _pid_of_inode(inode: str) -> int:
    """Map a socket inode to the owning PID via /proc/<pid>/fd (best effort)."""
    if not inode or inode == "0":
        return 0
    target = f"socket:[{inode}]"
    for fd_dir in glob.glob("/proc/[0-9]*/fd"):
        try:
            for fd in os.listdir(fd_dir):
                try:
                    link = os.readlink(os.path.join(fd_dir, fd))
                except OSError:
                    continue
                if link == target:
                    # /proc/<pid>/fd -> the pid is the numeric dir name.
                    return int(fd_dir.split("/")[2])
        except OSError:
            continue
    return 0


def _process_name(pid: int) -> str:
    """Command name of a PID ('' when unknown/not ours to read)."""
    if not pid:
        return ""
    try:
        with open(f"/proc/{pid}/comm", "r", encoding="utf-8",
                  errors="replace") as fh:
            return fh.read().strip()
    except OSError:
        return ""


def _listening_from_ss() -> list:
    """Parse `ss -H -lntup` output; return [] when ss is unavailable."""
    if shutil.which("ss") is None:
        return []
    out = _run(["ss", "-H", "-lntup"])
    rows = []
    for line in out.splitlines():
        parts = line.split()
        if len(parts) < 5:
            continue
        proto, _state, _recvq, _sendq, local = parts[:5]
        if proto not in ("tcp", "udp"):
            continue
        # users:(("name",pid=123,fd=4)) may be absent without root.
        pid = 0
        proc = ""
        m = re.search(r"pid=(\d+)", line)
        if m:
            pid = int(m.group(1))
            proc = _process_name(pid)
        if not proc:
            m2 = re.search(r'\(\("([^"]+)"', line)
            if m2:
                proc = m2.group(1)
        addr, _, port_s = local.rpartition(":")
        try:
            port = int(port_s)
        except ValueError:
            continue
        rows.append({
            "proto": proto,
            "port": port,
            "address": addr,
            "pid": pid,
            "process": proc,
        })
    return rows


def _listening_from_proc() -> list:
    """Parse /proc/net/tcp{,6} and udp{,6}; state 0A = LISTEN (tcp)."""
    rows = []
    for path, proto, want_states in (
            ("/proc/net/tcp", "tcp", {0x0A}),     # TCP_LISTEN
            ("/proc/net/tcp6", "tcp6", {0x0A}),
            ("/proc/net/udp", "udp", {0x07}),     # UDP unconnected (bound)
            ("/proc/net/udp6", "udp6", {0x07})):
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as fh:
                lines = fh.readlines()[1:]  # skip header
        except OSError:
            continue
        for line in lines:
            parts = line.split()
            if len(parts) < 10:
                continue
            local, state, inode = parts[1], parts[3], parts[9]
            try:
                st = int(state, 16)
            except ValueError:
                continue
            if st not in want_states:
                continue
            addr_hex, _, port_hex = local.rpartition(":")
            try:
                port = int(port_hex, 16)
            except ValueError:
                continue
            if proto in ("tcp", "udp"):
                address = _hex_to_ip4(addr_hex)
            else:
                address = _hex_to_ip6(addr_hex)
            pid = _pid_of_inode(inode)
            rows.append({
                "proto": proto,
                "port": port,
                "address": address,
                "pid": pid,
                "process": _process_name(pid),
            })
    return rows


def listening_sockets() -> list:
    """All listening sockets on this machine (ss first, /proc fallback).

    Each entry: {"proto": str, "port": int, "address": str, "pid": int,
    "process": str}. `pid`/`process` are 0/"" when the owner cannot be
    determined (e.g. sockets of other users without root).
    """
    rows = _listening_from_ss()
    if not rows:
        rows = _listening_from_proc()
    # De-duplicate identical (proto, port, address, pid) entries.
    seen = set()
    out = []
    for r in rows:
        key = (r["proto"], r["port"], r["address"], r["pid"])
        if key in seen:
            continue
        seen.add(key)
        out.append(r)
    out.sort(key=lambda r: (r["proto"], r["port"]))
    return out


def listening_processes() -> list:
    """Unique processes owning at least one listening socket on this machine."""
    procs = {}
    for r in listening_sockets():
        if r["pid"]:
            procs[r["pid"]] = r["process"] or _process_name(r["pid"])
    return [{"pid": pid, "process": name}
            for pid, name in sorted(procs.items())]


def _probe_one(ip: str, port: int) -> bool:
    """Return True when a TCP connect to ip:port succeeds quickly."""
    try:
        with socket.create_connection((ip, port), timeout=_PROBE_TIMEOUT_S):
            return True
    except OSError:
        return False


def _probe_targets() -> list:
    """Addresses to probe for open ports: loopback + this machine's LAN IP."""
    targets = ["127.0.0.1"]
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("8.8.8.8", 80))  # sends nothing
            lan = s.getsockname()[0]
            if lan and lan != "127.0.0.1":
                targets.append(lan)
        finally:
            s.close()
    except OSError:
        pass
    return targets


def open_ports() -> list:
    """Probe the locally listening TCP ports; return the reachable ones.

    Returns one dict per open port/address:
        {"ip": str, "port": int, "open": True, "error": ""}
    Ports that refuse or time out are simply omitted (listing thousands
    of closed ports would be noise). Never raises.
    """
    ports = sorted({r["port"] for r in listening_sockets() if r["port"]})
    targets = _probe_targets()
    results = []
    if not ports or not targets:
        return results
    jobs = [(ip, p) for ip in targets for p in ports]
    with concurrent.futures.ThreadPoolExecutor(
            max_workers=min(64, len(jobs))) as ex:
        futures = {ex.submit(_probe_one, ip, p): (ip, p) for ip, p in jobs}
        for fut in concurrent.futures.as_completed(futures):
            ip, port = futures[fut]
            try:
                if fut.result():
                    results.append({"ip": ip, "port": port,
                                    "open": True, "error": ""})
            except Exception:
                pass
    results.sort(key=lambda r: (r["ip"], r["port"]))
    return results


def port_service_name(port: int) -> str:
    """Best-effort service name from /etc/services ('' when unknown)."""
    try:
        with open("/etc/services", "r", encoding="utf-8",
                  errors="replace") as fh:
            for line in fh:
                if line.startswith("#") or not line.strip():
                    continue
                parts = line.split()
                if len(parts) >= 2:
                    name_port = parts[1]
                    _, _, port_part = name_port.rpartition("/")
                    if port_part == str(port):
                        return parts[0]
    except OSError:
        pass
    return ""