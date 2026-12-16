"""Kept so Desktop shortcuts made when AURON was called IRA still work.

Starts launch_auron.pyw, and swaps the old IRA shortcuts for AURON ones.
"""
import runpy
import subprocess
import sys
from pathlib import Path

APP = Path(__file__).resolve().parent

try:
    subprocess.Popen([sys.executable.replace("pythonw.exe", "python.exe"), str(APP / "tools" / "make_shortcut.py")],
                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
except Exception:  # noqa: BLE001 - cosmetic only
    pass
runpy.run_path(str(APP / "launch_auron.pyw"), run_name="__main__")
