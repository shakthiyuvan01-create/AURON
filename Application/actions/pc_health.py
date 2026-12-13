"""PC health at a glance: memory and CPU hogs, battery, drives, screen brightness.

Everything is read locally with psutil (and Windows' WMI for brightness), so
the tool costs nothing and works offline. Closing apps is deliberately not
here: that goes through the task manager tool, which asks the user first.
"""
from __future__ import annotations

import subprocess
import sys
from collections import defaultdict
from typing import Any

import psutil

_GB = 1024 ** 3
_MB = 1024 ** 2


# -- processes ---------------------------------------------------------------

def _grouped_processes(sample_cpu: bool) -> list[dict[str, Any]]:
    """One row per program name, summing every instance (Chrome has dozens)."""
    procs = list(psutil.process_iter(["name"]))
    if sample_cpu:
        for p in procs:
            try:
                p.cpu_percent(None)
            except psutil.Error:
                pass
        psutil.cpu_percent(interval=0.4)
    groups: dict[str, dict[str, Any]] = defaultdict(lambda: {"rss": 0, "cpu": 0.0, "count": 0})
    for p in procs:
        name = (p.info.get("name") or "").strip()
        if not name or name.lower() in ("system idle process", "idle"):
            continue
        try:
            row = groups[name]
            row["rss"] += p.memory_info().rss
            if sample_cpu:
                row["cpu"] += p.cpu_percent(None)
            row["count"] += 1
        except psutil.Error:
            continue
    cores = psutil.cpu_count() or 1
    return [
        {"name": n.removesuffix(".exe"), "mb": g["rss"] / _MB,
         "cpu": g["cpu"] / cores, "count": g["count"]}
        for n, g in groups.items()
    ]


def top_memory(limit: int = 5) -> str:
    vm = psutil.virtual_memory()
    rows = sorted(_grouped_processes(False), key=lambda r: r["mb"], reverse=True)[:limit]
    head = f"Memory: {vm.percent:.0f}% used ({vm.used / _GB:.1f} of {vm.total / _GB:.1f} GB)."
    body = []
    for i, r in enumerate(rows, 1):
        copies = f" x{r['count']}" if r["count"] > 1 else ""
        body.append(f"{i}. {r['name']}{copies}: {r['mb']:,.0f} MB")
    return "\n".join([head, "Biggest users:", *body])


def top_cpu(limit: int = 5) -> str:
    rows = sorted(_grouped_processes(True), key=lambda r: r["cpu"], reverse=True)[:limit]
    head = f"CPU: {psutil.cpu_percent(interval=None):.0f}% busy."
    body = [f"{i}. {r['name']}: {r['cpu']:.1f}% CPU, {r['mb']:,.0f} MB"
            for i, r in enumerate(rows, 1)]
    return "\n".join([head, "Busiest apps:", *body])


# -- battery and drives ------------------------------------------------------

def battery() -> str:
    b = psutil.sensors_battery()
    if b is None:
        return "This PC has no battery; it runs on mains power."
    pct = round(b.percent)
    if b.power_plugged:
        return f"Battery at {pct}%, " + ("fully charged." if pct >= 99 else "charging.")
    left = b.secsleft
    if left in (psutil.POWER_TIME_UNKNOWN, psutil.POWER_TIME_UNLIMITED) or not 0 < left < 48 * 3600:
        return f"Battery at {pct}%, on battery power."
    hours, minutes = divmod(left // 60, 60)
    return f"Battery at {pct}%, about {hours} h {minutes} min left."


def drives() -> str:
    lines = []
    for part in psutil.disk_partitions(all=False):
        if "cdrom" in part.opts or not part.fstype:
            continue
        try:
            use = psutil.disk_usage(part.mountpoint)
        except (PermissionError, OSError):
            continue
        lines.append(f"{part.device.rstrip(chr(92))} {use.free / _GB:.0f} GB free of "
                     f"{use.total / _GB:.0f} GB ({use.percent:.0f}% used)")
    return "Drives:\n" + "\n".join(lines) if lines else "I couldn't read any drives."


# -- brightness --------------------------------------------------------------

def _powershell(script: str) -> str:
    out = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True, text=True, timeout=8,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    return out.stdout.strip()


def get_brightness() -> int | None:
    if sys.platform != "win32":
        return None
    try:
        value = _powershell("(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness"
                            " | Select-Object -First 1).CurrentBrightness")
        return int(value) if value.isdigit() else None
    except (OSError, subprocess.SubprocessError):
        return None


def set_brightness(level: int) -> str:
    level = max(0, min(100, int(level)))
    if sys.platform != "win32":
        return "Brightness control works on Windows only."
    try:
        _powershell("Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods"
                    f" | Invoke-CimMethod -MethodName WmiSetBrightness -Arguments @{{Timeout=1; Brightness={level}}}")
    except (OSError, subprocess.SubprocessError):
        return "I couldn't change the brightness."
    now = get_brightness()
    if now is None:
        return "This screen doesn't let Windows set its brightness (external monitors usually don't)."
    return f"Brightness set to {now}%."


def brightness(level: Any = None) -> str:
    if level in (None, ""):
        now = get_brightness()
        return f"Screen brightness is {now}%." if now is not None else \
            "I can't read the brightness of this screen."
    try:
        return set_brightness(int(float(level)))
    except (TypeError, ValueError):
        return "Give the brightness as a number from 0 to 100."


# -- overview and tool entry point -------------------------------------------

def overview() -> str:
    vm = psutil.virtual_memory()
    parts = [f"CPU {psutil.cpu_percent(interval=0.3):.0f}%",
             f"memory {vm.percent:.0f}% ({vm.used / _GB:.1f}/{vm.total / _GB:.1f} GB)",
             battery().rstrip(".")]
    sys_drive = psutil.disk_usage("C:\\" if sys.platform == "win32" else "/")
    parts.append(f"system drive {sys_drive.free / _GB:.0f} GB free")
    return "PC status: " + "; ".join(parts)


_ACTIONS = {
    "ram": ("ram", "ram_hogs", "memory", "top_ram"),
    "cpu": ("cpu", "cpu_hogs", "processor"),
    "battery": ("battery", "power", "battery_health"),
    "disk": ("disk", "storage", "drives"),
    "brightness": ("brightness", "set_brightness", "dim", "brighten"),
}


def system_diagnostics(parameters: dict | None = None, player=None, speak=None) -> str:
    args = parameters or {}
    asked = str(args.get("action") or args.get("command") or "status").strip().lower()
    action = next((k for k, names in _ACTIONS.items() if asked in names), "status")
    try:
        limit = max(1, min(15, int(args.get("limit") or 5)))
    except (TypeError, ValueError):
        limit = 5
    if action == "ram":
        return top_memory(limit)
    if action == "cpu":
        return top_cpu(limit)
    if action == "battery":
        return battery()
    if action == "disk":
        return drives()
    if action == "brightness":
        return brightness(args.get("level", args.get("value")))
    return overview()
