"""Breeze system stats: CPU / GPU / RAM / network sampling.

Public API (contract implemented here):

    SAMPLE_KEYS = ("cpu", "gpu", "gpu_temp", "ram", "net")

    sample() -> dict[str, str | None]
        Take one reading of every metric the View menu can show.
        Values are short human-readable strings (e.g. "12%", "4.2 GB/s")
        or None when a metric is unavailable on this machine.

Implementation notes:
- CPU%: /proc/stat delta between two samples (needs >= 1s between calls;
  the first call falls back to an instant reading of the same file which
  is a near-zero value, corrected on the next tick).
- RAM%: /proc/meminfo (MemTotal / MemAvailable).
- Network: /proc/net/dev delta between two samples (rx+tx bytes/s).
- GPU util/temp: multi-source, probed in order and cached between ticks:
    1. nvidia-smi (only when the binary exists, used as a plain command)
    2. sysfs NVML hwmon (NVIDIA proprietary driver: gpu_busy_percent /
       temp*_input under /sys/class/hwmon)
    3. generic DRM hwmon (amdgpu exposes gpu_busy_percent and
       temp*_input here too; intel_gpu_top is NOT used because it needs
       root and parses differently)
  If no source works, the GPU entries stay None and are simply hidden.

Pure stdlib; no GTK imports here.
"""

from __future__ import annotations

import glob
import os
import shutil
import subprocess
import time

SAMPLE_KEYS = ("cpu", "gpu", "gpu_temp", "ram", "net")

# How often the UI refreshes the stats bar (seconds).
INTERVAL_S = 1.0


def _read_cpu_times():
    """Return (idle, total) jiffies from /proc/stat line 'cpu ...'."""
    try:
        with open("/proc/stat", "r", encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("cpu "):
                    parts = [int(p) for p in line.split()[1:]]
                    # user nice system idle iowait irq softirq steal ...
                    idle = parts[3] + (parts[4] if len(parts) > 4 else 0)
                    total = sum(parts)
                    return idle, total
    except (OSError, ValueError, IndexError):
        pass
    return None


def _read_net_bytes():
    """Return (rx, tx) bytes summed over all non-loopback interfaces."""
    try:
        with open("/proc/net/dev", "r", encoding="utf-8") as fh:
            rx = tx = 0
            for line in fh.readlines()[2:]:
                name = line.split(":", 1)[0].strip()
                if not name or name == "lo":
                    continue
                fields = line.split(":", 1)[1].split()
                # fields[0] = received bytes, fields[8] = transmitted bytes
                rx += int(fields[0])
                tx += int(fields[8])
            return rx, tx
    except (OSError, ValueError, IndexError):
        return None


def _read_mem_percent():
    """Return used RAM percentage, or None."""
    try:
        mem_total = mem_avail = None
        with open("/proc/meminfo", "r", encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("MemTotal:"):
                    mem_total = int(line.split()[1])
                elif line.startswith("MemAvailable:"):
                    mem_avail = int(line.split()[1])
                if mem_total is not None and mem_avail is not None:
                    break
        if mem_total and mem_avail is not None and mem_total > 0:
            return (1.0 - mem_avail / mem_total) * 100.0
    except (OSError, ValueError, IndexError):
        pass
    return None


def _read_hwmon_gpu():
    """Read GPU utilization/temp from sysfs hwmon (any vendor).

    NVIDIA proprietary driver exposes nvidia hwmon chips with
    gpu_busy_percent / temp*_input; amdgpu exposes the same names under
    drm hwmon chips. Returns (util, temp) with None for unknown parts.
    """
    util = temp = None
    for chip in sorted(glob.glob("/sys/class/hwmon/hwmon*")):
        try:
            with open(os.path.join(chip, "name"), "r", encoding="utf-8") as fh:
                name = fh.read().strip()
        except OSError:
            continue
        if name not in ("nvidia", "amdgpu", "pci1002", "amdgpu_dm"):
            continue
        try:
            if util is None:
                for f in sorted(glob.glob(os.path.join(chip, "gpu_busy_percent"))):
                    with open(f, "r", encoding="utf-8") as fh:
                        util = float(fh.read().strip())
                    break
        except (OSError, ValueError):
            pass
        try:
            if temp is None:
                temps = sorted(glob.glob(os.path.join(chip, "temp[0-9]*_input")))
                if temps:
                    with open(temps[0], "r", encoding="utf-8") as fh:
                        temp = float(fh.read().strip()) / 1000.0
        except (OSError, ValueError):
            pass
        if util is not None or temp is not None:
            break
    return util, temp


def _read_nvidia():
    """GPU utilization/temp via nvidia-smi (only if the binary exists)."""
    if shutil.which("nvidia-smi") is None:
        return None, None
    try:
        out = subprocess.run(
            ["nvidia-smi",
             "--query-gpu=utilization.gpu,temperature.gpu",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=2,
        )
        if out.returncode == 0 and out.stdout.strip():
            first = out.stdout.strip().splitlines()[0]
            util_s, temp_s = [p.strip() for p in first.split(",")]
            return float(util_s), float(temp_s)
    except Exception:
        pass
    return None, None


def _read_gpu():
    """Multi-source GPU probe: nvidia-smi first, then sysfs hwmon."""
    util, temp = _read_nvidia()
    if util is None or temp is None:
        hw_util, hw_temp = _read_hwmon_gpu()
        util = util if util is not None else hw_util
        temp = temp if temp is not None else hw_temp
    return util, temp


def _fmt_bytes_per_sec(bps: float) -> str:
    for unit in ("B/s", "KB/s", "MB/s", "GB/s"):
        if bps < 1024.0 or unit == "GB/s":
            if unit == "B/s":
                return f"{bps:.0f} {unit}"
            return f"{bps:.1f} {unit}"
        bps /= 1024.0
    return f"{bps:.1f} GB/s"


class StatsSampler:
    """Stateful sampler: keeps previous counters to compute rates.

    Call sample() every ~1s. Each metric degrades gracefully to None
    when its data source is missing (e.g. no nvidia-smi on the system).
    """

    def __init__(self):
        self._prev_cpu = None          # (idle, total)
        self._prev_net = None          # (rx, tx)
        self._prev_t = None            # monotonic timestamp
        self._gpu_cache = (None, None)  # (util, temp)
        self._gpu_cache_t = 0.0

    def sample(self) -> dict:
        """Return {key: string | None} for every SAMPLE_KEYS entry."""
        now = time.monotonic()
        result = {k: None for k in SAMPLE_KEYS}

        # --- CPU ---
        cpu = _read_cpu_times()
        if cpu is not None:
            if self._prev_cpu is not None:
                d_idle = cpu[0] - self._prev_cpu[0]
                d_total = cpu[1] - self._prev_cpu[1]
                if d_total > 0:
                    pct = max(0.0, min(100.0, (1.0 - d_idle / d_total) * 100.0))
                    result["cpu"] = f"{pct:.0f}%"
            self._prev_cpu = cpu

        # --- RAM ---
        ram = _read_mem_percent()
        if ram is not None:
            result["ram"] = f"{ram:.0f}%"

        # --- Network ---
        net = _read_net_bytes()
        if net is not None:
            if self._prev_net is not None and self._prev_t is not None:
                dt = now - self._prev_t
                if dt > 0:
                    rx = net[0] - self._prev_net[0]
                    tx = net[1] - self._prev_net[1]
                    # counters can wrap/reset: ignore negative deltas
                    if rx >= 0 and tx >= 0:
                        bps = (rx + tx) / dt
                        result["net"] = _fmt_bytes_per_sec(bps)
            self._prev_net = net
            self._prev_t = now

        # --- GPU (cached 2s; nvidia-smi/hwmon are probed rarely) ---
        if now - self._gpu_cache_t >= 2.0:
            util, temp = _read_gpu()
            if util is not None:
                self._gpu_cache = (util, self._gpu_cache[1] if temp is None else temp)
                self._gpu_cache_t = now
        util, temp = self._gpu_cache
        if util is not None:
            result["gpu"] = f"{util:.0f}%"
        if temp is not None:
            result["gpu_temp"] = f"{temp:.0f}°C"

        return result


def human_bytes(n: float) -> str:
    """Format a byte count for humans (used elsewhere if needed)."""
    return _fmt_bytes_per_sec(n)