"""Lightweight system resource monitoring without mandatory dependencies.

Linux (Kali, Debian, Termux) is read through ``/proc``; other platforms get a
graceful fallback built from the standard library.  ``psutil`` is used when it is
installed but is never required.
"""

from __future__ import annotations

import os
import platform
import resource
import shutil
import socket
import sys
import threading
import time
from pathlib import Path
from typing import Any

try:  # optional acceleration
    import psutil  # type: ignore
except Exception:  # pragma: no cover - optional dependency
    psutil = None  # type: ignore[assignment]

_START = time.time()
_LOCK = threading.Lock()
_LAST_CPU: dict[str, float] = {}


def _read(path: str) -> str:
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _cpu_percent() -> float:
    """CPU usage since the previous call based on /proc/stat."""
    if psutil is not None:
        try:
            return float(psutil.cpu_percent(interval=None))
        except Exception:  # pragma: no cover
            pass
    stat = _read("/proc/stat")
    line = stat.splitlines()[0] if stat else ""
    parts = line.split()
    if len(parts) < 5 or parts[0] != "cpu":
        return 0.0
    try:
        values = [float(value) for value in parts[1:]]
    except ValueError:
        return 0.0
    idle = values[3] + (values[4] if len(values) > 4 else 0.0)
    total = sum(values)
    with _LOCK:
        previous = _LAST_CPU.get("total")
        previous_idle = _LAST_CPU.get("idle")
        _LAST_CPU["total"] = total
        _LAST_CPU["idle"] = idle
    if previous is None or previous_idle is None or total <= previous:
        return 0.0
    total_delta = total - previous
    idle_delta = idle - previous_idle
    if total_delta <= 0:
        return 0.0
    return round(max(0.0, min(100.0, (total_delta - idle_delta) / total_delta * 100)), 1)


def _memory() -> dict[str, Any]:
    if psutil is not None:
        try:
            mem = psutil.virtual_memory()
            return {
                "total": int(mem.total),
                "used": int(mem.used),
                "available": int(mem.available),
                "percent": round(float(mem.percent), 1),
                "source": "psutil",
            }
        except Exception:  # pragma: no cover
            pass
    info = _read("/proc/meminfo")
    values: dict[str, int] = {}
    for line in info.splitlines():
        name, _, rest = line.partition(":")
        chunks = rest.split()
        if chunks:
            try:
                values[name.strip()] = int(chunks[0]) * 1024
            except ValueError:
                continue
    total = values.get("MemTotal", 0)
    available = values.get("MemAvailable", values.get("MemFree", 0))
    used = max(0, total - available)
    percent = round(used / total * 100, 1) if total else 0.0
    return {
        "total": total,
        "used": used,
        "available": available,
        "percent": percent,
        "source": "/proc/meminfo" if total else "unavailable",
    }


def _process() -> dict[str, Any]:
    rss = 0
    threads = threading.active_count()
    try:
        with open("/proc/self/statm", encoding="utf-8") as handle:
            fields = handle.read().split()
            if len(fields) >= 2:
                rss = int(fields[1]) * os.sysconf("SC_PAGE_SIZE")
    except (OSError, ValueError):
        try:
            rss = int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss) * 1024
        except Exception:  # pragma: no cover
            rss = 0
    if psutil is not None:
        try:
            threads = int(psutil.Process().num_threads())
        except Exception:  # pragma: no cover
            pass
    return {
        "pid": os.getpid(),
        "rss": rss,
        "threads": threads,
        "python": platform.python_version(),
        "uptime_seconds": round(time.time() - _START, 1),
    }


def _disk(root: Path) -> dict[str, Any]:
    try:
        usage = shutil.disk_usage(str(root))
    except OSError:
        return {"total": 0, "used": 0, "free": 0, "percent": 0.0, "path": str(root)}
    percent = round(usage.used / usage.total * 100, 1) if usage.total else 0.0
    return {
        "total": int(usage.total),
        "used": int(usage.used),
        "free": int(usage.free),
        "percent": percent,
        "path": str(root),
    }


def _load() -> dict[str, float | None]:
    try:
        one, five, fifteen = os.getloadavg()
        return {"1m": round(one, 2), "5m": round(five, 2), "15m": round(fifteen, 2)}
    except (AttributeError, OSError):
        return {"1m": None, "5m": None, "15m": None}


def _uptime() -> float:
    try:
        return round(float(_read("/proc/uptime").split()[0]), 1)
    except (IndexError, ValueError):
        return round(time.time() - _START, 1)


def system_metrics(root: Path | str | None = None) -> dict[str, Any]:
    """Return a JSON-serialisable snapshot of host and process resources."""
    base = Path(root) if root else Path.cwd()
    return {
        "cpu": {
            "percent": _cpu_percent(),
            "cores": os.cpu_count() or 1,
            "load": _load(),
        },
        "memory": _memory(),
        "process": _process(),
        "disk": _disk(base),
        "host": {
            "hostname": socket.gethostname(),
            "system": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
            "python": platform.python_version(),
            "uptime_seconds": _uptime(),
        },
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "psutil": psutil is not None,
        "sys_executable": sys.executable,
    }


__all__ = ["system_metrics"]
