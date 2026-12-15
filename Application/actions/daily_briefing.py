"""The daily briefing AURON reads out: greeting, weather, today's reminders,
how the PC is doing, and anything worth tidying.

Every section is optional (settings keys ``daily_briefing_include_*``) and
a section that can't get real data is left out rather than guessed.
"""
from __future__ import annotations

import csv
import io
import os
import shutil
import socket
import subprocess
import sys
import time
from datetime import date, datetime

import psutil

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _user_name() -> str:
    name = os.getenv("USER_NAME", "").strip()
    if not name:
        try:
            from core.config_manager import get_user_name
            name = (get_user_name() or "").strip()
        except Exception:
            pass
    return name or "Yuvan"


def _city() -> str:
    try:
        from core.device_location import get_device_city
        return get_device_city(default="Kothagudem")
    except Exception:
        return os.getenv("HOME_CITY", "").strip() or "Kothagudem"


def greeting() -> str:
    hour = datetime.now().hour
    part = ("Good morning" if 5 <= hour < 12 else "Good afternoon" if hour < 17
            else "Good evening" if hour < 22 else "Hello")
    return f"{part}, {_user_name()}. It's {datetime.now():%A, %d %B}."


def weather() -> str:
    city = _city()
    try:
        from actions.weather_report import report
        return report(city, "today")
    except Exception as e:
        print(f"[Briefing] weather: {e}")
        return ""


def reminders_today() -> str:
    """AURON reminders scheduled for the rest of today, from Task Scheduler."""
    if sys.platform != "win32":
        return ""
    try:
        out = subprocess.run(["schtasks", "/Query", "/FO", "CSV", "/NH"], capture_output=True, text=True,
                             timeout=15, creationflags=_NO_WINDOW).stdout
    except Exception:
        return ""
    today = date.today().strftime("%Y-%m-%d")
    times = sorted({row[0].split(today, 1)[1].strip().replace(".", ":")[:5]
                    for row in csv.reader(io.StringIO(out))
                    if row and f"AURON Reminder {today}" in row[0]})
    if not times:
        return ""
    clock = [datetime.strptime(t, "%H:%M").strftime("%I:%M %p").lstrip("0") for t in times]
    return f"You have {len(clock)} reminder{'s' if len(clock) > 1 else ''} today, at {', '.join(clock)}."


def pc_status() -> tuple[str, dict]:
    facts, state = [], {}
    battery = psutil.sensors_battery()
    if battery is not None:
        state.update(battery=int(battery.percent), plugged=bool(battery.power_plugged))
        facts.append(f"Battery is at {state['battery']} percent{' and charging' if state['plugged'] else ''}.")
    free_gb = shutil.disk_usage(os.path.expanduser("~")).free / 1024 ** 3
    state["free_gb"] = free_gb
    facts.append(f"{free_gb:.0f} gigabytes are free on your main drive.")
    ram = psutil.virtual_memory().percent
    if ram >= 80:
        facts.append(f"Memory is already {ram:.0f} percent used.")
    try:
        socket.create_connection(("1.1.1.1", 53), timeout=2).close()
        state["online"] = True
    except OSError:
        state["online"] = False
        facts.append("You seem to be offline.")
    return " ".join(facts), state


def workspace() -> tuple[str, dict]:
    from actions.file_controller import folder
    state, facts = {}, []
    try:
        downloads = [p for p in folder("downloads").iterdir() if p.is_file()]
    except OSError:
        downloads = []
    week_ago = time.time() - 7 * 86400
    state["downloads"] = len(downloads)
    state["new_downloads"] = sum(1 for p in downloads if p.stat().st_mtime > week_ago)
    if state["new_downloads"]:
        facts.append(f"{state['new_downloads']} files arrived in Downloads this week.")
    try:
        desktop_files = [p for p in folder("desktop").iterdir() if p.is_file() and p.suffix.lower() not in (".lnk", ".url", ".ini")]
    except OSError:
        desktop_files = []
    state["desktop_files"] = len(desktop_files)
    return " ".join(facts), state


def suggestions(pc: dict, ws: dict) -> str:
    tips = []
    if pc.get("battery") is not None and pc["battery"] < 20 and not pc.get("plugged"):
        tips.append("Your battery is low, so plug in the charger soon.")
    if pc.get("free_gb", 100) < 15:
        tips.append("Storage is getting tight; I can list your largest files if you want to clear space.")
    if ws.get("desktop_files", 0) > 15:
        tips.append(f"There are {ws['desktop_files']} loose files on your desktop; I can sort them into folders.")
    elif ws.get("downloads", 0) > 40:
        tips.append("Downloads is getting crowded; I can tidy it whenever you like.")
    return " ".join(tips)


def compile_daily_briefing(settings: dict | None = None) -> str:
    s = settings or {}
    want = lambda key: s.get(f"daily_briefing_include_{key}", True)
    parts = [greeting() if s.get("daily_briefing_voice_greeting", True) else f"Hello, {_user_name()}."]
    if want("weather"):
        parts.append(weather())
    parts.append(reminders_today())
    pc_text, pc = pc_status()
    if want("system_status"):
        parts.append(pc_text)
    ws_text, ws = workspace()
    if want("workspace_summary"):
        parts.append(ws_text)
    if want("ai_suggestions"):
        parts.append(suggestions(pc, ws))
    parts.append("What would you like to start with?")
    return "\n\n".join(p for p in parts if p)
