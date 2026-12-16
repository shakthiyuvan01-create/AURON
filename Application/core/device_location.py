"""Which city the PC is in, for weather and briefings.

Order of trust:
  1. A city the person set (HOME_CITY in .env, or ``location_override`` /
     ``city`` in app_settings.json). Location services misspell small towns,
     so a set city always wins.
  2. A recent answer, kept for 30 minutes in memory and on disk.
  3. Windows location (Wi-Fi / GPS) through .NET's GeoCoordinateWatcher,
     turned into a town name with OpenStreetMap.
  4. The internet connection's IP address (ipwho.is, then ip-api.com).
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.request

from core.user_paths import get_user_data_dir

_FRESH_FOR = 30 * 60
_CONFIG = get_user_data_dir() / "config"
_CACHE = _CONFIG / "device_location_cache.json"
_SETTINGS = _CONFIG / "app_settings.json"
_HEADERS = {"User-Agent": "AURON-desktop-assistant"}
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

_remembered: dict | None = None


def _get_json(url: str, timeout: float = 3.0) -> dict:
    with urllib.request.urlopen(urllib.request.Request(url, headers=_HEADERS), timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _set_city() -> str | None:
    city = os.getenv("HOME_CITY", "").strip()
    if city:
        return city
    try:
        data = json.loads(_SETTINGS.read_text(encoding="utf-8"))
        value = data.get("location_override") or data.get("city")
        return value.strip() if isinstance(value, str) and value.strip() else None
    except (OSError, ValueError):
        return None


def _fresh(entry: dict | None) -> bool:
    return bool(entry) and time.time() - entry.get("timestamp", 0) < _FRESH_FOR


def _load_cache() -> dict | None:
    try:
        return json.loads(_CACHE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _save_cache(entry: dict) -> None:
    try:
        _CONFIG.mkdir(parents=True, exist_ok=True)
        _CACHE.write_text(json.dumps(entry, indent=2), encoding="utf-8")
    except OSError:
        pass


def town_at(lat: float, lon: float) -> str | None:
    try:
        addr = _get_json(f"https://nominatim.openstreetmap.org/reverse?format=json&zoom=10&lat={lat}&lon={lon}")
    except Exception:
        return None
    a = addr.get("address", {})
    return a.get("city") or a.get("town") or a.get("village") or a.get("county") or a.get("state_district")


def _from_windows() -> dict | None:
    if sys.platform != "win32":
        return None
    script = ("Add-Type -AssemblyName System.Device; "
              "$w = New-Object System.Device.Location.GeoCoordinateWatcher; $w.Start(); "
              "for ($i = 0; $i -lt 20 -and $w.Status -ne 'Ready'; $i++) { Start-Sleep -Milliseconds 100 }; "
              "$p = $w.Position.Location; "
              "if ($w.Status -eq 'Ready' -and -not $p.IsUnknown) { '{0},{1}' -f $p.Latitude, $p.Longitude }")
    try:
        out = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                             capture_output=True, text=True, timeout=6, creationflags=_NO_WINDOW).stdout.strip()
        lat, lon = (float(v) for v in out.split(","))
    except Exception:
        return None
    city = town_at(lat, lon)
    return {"status": "success", "city": city, "latitude": lat, "longitude": lon,
            "source": "windows_location"} if city else None


def _from_ip() -> dict | None:
    services = (
        ("ipwho.is", "https://ipwho.is/", "city", "region", "country", "latitude", "longitude"),
        ("ip-api.com", "http://ip-api.com/json", "city", "regionName", "country", "lat", "lon"),
    )
    for name, url, city_k, region_k, country_k, lat_k, lon_k in services:
        try:
            data = _get_json(url, timeout=2.5)
        except Exception:
            continue
        city = str(data.get(city_k) or "").strip()
        if city:
            return {"status": "success", "city": city, "region": data.get(region_k),
                    "country": data.get(country_k), "latitude": data.get(lat_k),
                    "longitude": data.get(lon_k), "source": name}
    return None


def get_device_location(force_refresh: bool = False) -> dict:
    global _remembered
    city = _set_city()
    if city:
        return {"status": "success", "city": city, "source": "manual_override"}
    if not force_refresh:
        for entry in (_remembered, _load_cache()):
            if _fresh(entry):
                _remembered = entry
                return entry
    found = _from_windows() or _from_ip()
    if found:
        found["timestamp"] = time.time()
        _remembered = found
        _save_cache(found)
        return found
    stale = _remembered or _load_cache()
    return stale or {"status": "fallback", "city": "Local Area", "source": "default_fallback"}


def get_device_city(default: str = "Local Area") -> str:
    city = get_device_location().get("city")
    return city if city and city != "Local Area" else default
