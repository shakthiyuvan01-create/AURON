"""Timed reminders that fire even when AURON is closed.

Each reminder is a one-shot Windows Task Scheduler task named
"AURON Reminder <time>". When it runs, it shows a Windows notification and
plays a short chime, then removes itself. Nothing extra needs installing:
the notification is a few lines of PowerShell using Windows' own toast API.
"""
from __future__ import annotations

import base64
import subprocess
import sys
from datetime import datetime

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_TASK_PREFIX = "AURON Reminder"
_MAX_MESSAGE = 200

# Runs inside the scheduled task. {message} and {task} are filled in, already
# escaped for a single-quoted PowerShell string.
_TOAST_SCRIPT = """
$ErrorActionPreference = 'SilentlyContinue'
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null
$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
$text = [Security.SecurityElement]::Escape('{message}')
$xml.LoadXml("<toast scenario='reminder'><visual><binding template='ToastGeneric'><text>AURON reminder</text><text>$text</text></binding></visual><actions><action content='Dismiss' arguments='dismiss' activationType='system'/></actions></toast>")
$appId = '{{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}}\\WindowsPowerShell\\v1.0\\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($appId).Show([Windows.UI.Notifications.ToastNotification]::new($xml))
[System.Media.SystemSounds]::Exclamation.Play()
schtasks /Delete /TN '{task}' /F | Out-Null
"""


def _ps_quote(text: str) -> str:
    """Make text safe inside a single-quoted PowerShell string."""
    return text.replace("'", "''")


def _clean(message: str) -> str:
    return " ".join((message or "Reminder").split())[:_MAX_MESSAGE] or "Reminder"


def _when(date_str: str, time_str: str) -> datetime | None:
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %I:%M %p"):
        try:
            return datetime.strptime(f"{date_str.strip()} {time_str.strip().upper()}", fmt)
        except ValueError:
            continue
    return None


def schedule(when: datetime, message: str) -> tuple[bool, str]:
    """Register the task. Returns (ok, task name or error)."""
    # Register-ScheduledTask takes an exact timestamp, so this works whatever
    # the PC's date format is (schtasks /SD would not).
    task = f"{_TASK_PREFIX} {when:%Y-%m-%d %H.%M.%S}"
    toast = _TOAST_SCRIPT.format(message=_ps_quote(message), task=_ps_quote(task))
    register = "\n".join([
        "$ErrorActionPreference = 'Stop'",
        "$action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "
        f"'-NoProfile -WindowStyle Hidden -EncodedCommand {_encode(toast)}'",
        f"$trigger = New-ScheduledTaskTrigger -Once -At ([datetime]'{when:%Y-%m-%dT%H:%M:%S}')",
        "$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable "
        "-AllowStartIfOnBatteries -DontStopIfGoingOnBatteries",
        f"Register-ScheduledTask -TaskName '{_ps_quote(task)}' -Action $action "
        "-Trigger $trigger -Settings $settings -Force | Out-Null",
    ])
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", _encode(register)],
        capture_output=True, text=True, creationflags=_NO_WINDOW, timeout=60,
    )
    if result.returncode != 0:
        lines = (result.stderr or result.stdout or "unknown error").strip().splitlines()
        return False, lines[0] if lines else "unknown error"
    return True, task


def cancel(task: str) -> bool:
    result = subprocess.run(["schtasks", "/Delete", "/TN", task, "/F"],
                            capture_output=True, text=True, creationflags=_NO_WINDOW)
    return result.returncode == 0


def _encode(script: str) -> str:
    return base64.b64encode(script.encode("utf-16-le")).decode("ascii")


def reminder(parameters: dict | None = None, response=None, player=None, session_memory=None) -> str:
    args = parameters or {}
    date_str, time_str = str(args.get("date") or ""), str(args.get("time") or "")
    if not date_str or not time_str:
        return "I need both a date and a time for the reminder."
    when = _when(date_str, time_str)
    if when is None:
        return "I couldn't read that date and time. Use a date like 2026-12-31 and a time like 18:30."
    if when <= datetime.now():
        return "That time has already passed."
    message = _clean(str(args.get("message") or "Reminder"))
    if sys.platform == "darwin":
        from core import mac_support
        ok, detail = mac_support.schedule_reminder(when, message)
        if not ok:
            return f"macOS wouldn't schedule the reminder: {detail}"
    elif sys.platform != "win32":
        return "Reminders work on Windows and macOS only."
    else:
        ok, detail = schedule(when, message)
        if not ok:
            return f"Windows wouldn't schedule the reminder: {detail}"
    if player is not None and hasattr(player, "write_log"):
        try:
            player.write_log(f"[Reminder] {when:%Y-%m-%d %H:%M} {message[:40]}")
        except Exception:
            pass
    return f"Reminder set for {when:%B %d at %I:%M %p}."


TOOL = {
    "name": "reminder",
    "description": "Sets a timed reminder that pops up a notification at that time, even if AURON is closed.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "date": {"type": "STRING", "description": "Date in YYYY-MM-DD format"},
            "time": {"type": "STRING", "description": "Time in HH:MM format (24h)"},
            "message": {"type": "STRING", "description": "Reminder message text"},
        },
        "required": ["date", "time", "message"],
    },
    "handler": reminder,
}
