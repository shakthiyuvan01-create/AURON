"""PC health snapshot and spoken warnings when the PC is struggling.

``get_system_status()`` backs the system_status tool. ``SystemMonitor.check()``
runs every few seconds from AURON's main loop; it returns one short sentence
for AURON to say, or None. Each warning waits at least five minutes before it
can repeat, and CPU must stay high for several checks in a row, so a brief
spike never interrupts anyone.
"""
from __future__ import annotations

import ctypes
import sys
import time

import psutil

DEFAULT_THRESHOLDS = {"cpu": 90.0, "ram": 90.0, "temp": 85.0, "gpu": 95.0}
_REPEAT_AFTER = 300          # seconds between two warnings of the same kind
_CPU_CHECKS_IN_A_ROW = 3

_nvml = None                 # loaded NVIDIA management library, or False if absent


def gpu_percent() -> float | None:
    """NVIDIA GPU load from nvml.dll (comes with the driver), or None."""
    global _nvml
    if _nvml is False:
        return None
    try:
        if _nvml is None:
            names = ("nvml.dll", r"C:\Windows\System32\nvml.dll") if sys.platform == "win32" \
                else ("libnvidia-ml.so.1",)
            loader = ctypes.WinDLL if sys.platform == "win32" else ctypes.CDLL
            for name in names:
                try:
                    lib = loader(name)
                    if lib.nvmlInit_v2() == 0:
                        _nvml = lib
                        break
                except OSError:
                    continue
            else:
                _nvml = False
                return None

        class Utilization(ctypes.Structure):
            _fields_ = [("gpu", ctypes.c_uint), ("memory", ctypes.c_uint)]

        handle, util = ctypes.c_void_p(), Utilization()
        if _nvml.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(handle)) != 0:
            return None
        if _nvml.nvmlDeviceGetUtilizationRates(handle, ctypes.byref(util)) != 0:
            return None
        return float(util.gpu)
    except Exception:
        _nvml = False
        return None


def cpu_temperature() -> float | None:
    """CPU temperature in °C where the hardware reports one (often not on Windows)."""
    try:
        sensors = psutil.sensors_temperatures() if hasattr(psutil, "sensors_temperatures") else {}
        for readings in sensors.values():
            if readings and readings[0].current:
                return float(readings[0].current)
    except Exception:
        pass
    if sys.platform == "win32":
        try:
            import wmi
            zones = wmi.WMI(namespace="root/wmi").MSAcpi_ThermalZoneTemperature()
            if zones:
                return zones[0].CurrentTemperature / 10.0 - 273.15
        except Exception:
            pass
    return None


def get_system_status() -> dict:
    ram = psutil.virtual_memory()
    up = int(time.time() - psutil.boot_time())
    temp, gpu = cpu_temperature(), gpu_percent()
    return {
        "cpu_percent": round(psutil.cpu_percent(interval=0.2), 1),
        "ram_percent": round(ram.percent, 1),
        "ram_used_gb": round(ram.used / 1024 ** 3, 1),
        "ram_total_gb": round(ram.total / 1024 ** 3, 1),
        "cpu_temp_c": round(temp, 1) if temp else None,
        "gpu_percent": round(gpu, 1) if gpu is not None else None,
        "uptime": f"{up // 3600}h {up % 3600 // 60}m",
        "process_count": len(psutil.pids()),
    }


def _heaviest_app() -> str:
    """Name of the app using the most memory right now, for a useful hint."""
    usage: dict[str, int] = {}
    for p in psutil.process_iter(["name", "memory_info"]):
        try:
            name = (p.info["name"] or "").removesuffix(".exe")
            usage[name] = usage.get(name, 0) + p.info["memory_info"].rss
        except (psutil.Error, AttributeError, TypeError):
            continue
    for windows_part in ("System Idle Process", "System", "MemCompression", "Registry", "svchost", "dwm"):
        usage.pop(windows_part, None)
    return max(usage, key=usage.get) if usage else ""


class SystemMonitor:
    def __init__(self, thresholds: dict | None = None):
        self.thresholds = {**DEFAULT_THRESHOLDS, **(thresholds or {})}
        self._last_warned: dict[str, float] = {}
        self._cpu_high = 0

    def _due(self, kind: str) -> bool:
        if time.monotonic() - self._last_warned.get(kind, -_REPEAT_AFTER) < _REPEAT_AFTER:
            return False
        self._last_warned[kind] = time.monotonic()
        return True

    def check(self) -> str | None:
        """One sentence for AURON to say, or None when all is well."""
        try:
            cpu = psutil.cpu_percent(interval=None)
            ram = psutil.virtual_memory().percent
        except Exception:
            return None
        warnings = []
        self._cpu_high = self._cpu_high + 1 if cpu >= self.thresholds["cpu"] else 0
        if self._cpu_high >= _CPU_CHECKS_IN_A_ROW and self._due("cpu"):
            self._cpu_high = 0
            warnings.append(f"Your processor has been at {cpu:.0f} percent for a while; "
                            "closing a heavy app would help.")
        if ram >= self.thresholds["ram"] and self._due("ram"):
            app = _heaviest_app()
            hint = f" {app} is using the most." if app else ""
            warnings.append(f"Memory is {ram:.0f} percent full.{hint}")
        temp = cpu_temperature()
        if temp and temp >= self.thresholds["temp"] and self._due("temp"):
            warnings.append(f"The processor is at {temp:.0f} degrees, which is hot. "
                            "Give it a break or check the fan.")
        gpu = gpu_percent()
        if gpu is not None and gpu >= self.thresholds["gpu"] and self._due("gpu"):
            warnings.append(f"The graphics card is at {gpu:.0f} percent.")
        return " ".join(warnings) or None
