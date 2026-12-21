"""The Memory window: browse, search, edit, pin and forget what AURON remembers.

The page (assets/memory/index.html) runs in a QWebEngineView and talks to
Python through one QWebChannel slot, ``memory.call(op, json) -> json``. The
operations live in ``handle()`` so they can be tested without Qt.
"""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from .engine import NeuralMemory, ago
from .store import KINDS

_PAGE = Path(__file__).resolve().parents[2] / "assets" / "memory" / "index.html"


def _view(m, now: float) -> dict:
    d = m.to_dict()
    d["when"] = ago(m.created, now)
    d["edited"] = ago(m.updated, now) if m.updated - m.created > 60 else ""
    return d


def handle(memory: NeuralMemory, op: str, args: dict) -> dict:
    """One request from the page. Every answer has ``ok``."""
    now = time.time()
    if op == "list":
        kind = args.get("kind") or None
        items = memory.list(kind=kind, query=str(args.get("query") or "").strip(), limit=300)
        return {"ok": True, "items": [_view(m, now) for m in items], "stats": memory.stats()}
    if op == "get":
        m = memory.get(int(args["id"]))
        return {"ok": bool(m), "item": _view(m, now) if m else None}
    if op == "save":
        ok = memory.edit(int(args["id"]), str(args.get("text") or ""), kind=args.get("kind") or None)
        return {"ok": ok, "message": "Saved." if ok else "Couldn't save an empty memory."}
    if op == "pin":
        ok = memory.edit(int(args["id"]), pinned=bool(args.get("pinned")))
        return {"ok": ok}
    if op == "forget":
        count = memory.forget([int(args["id"])])
        return {"ok": bool(count), "message": "Forgotten." if count else "Already gone."}
    if op == "forget_all":
        if args.get("confirm") != "FORGET":
            return {"ok": False, "message": "Not confirmed."}
        count = memory.forget_all()
        return {"ok": True, "message": f"Forgot {count} memories."}
    if op == "pause":
        memory.pause() if args.get("paused") else memory.resume()
        return {"ok": True, "stats": memory.stats()}
    if op == "export":
        folder = Path.home() / "Documents"
        folder = folder if folder.is_dir() else Path.home()
        path = folder / f"AURON-memories-{time.strftime('%Y%m%d-%H%M')}.json"
        count = memory.export(path)
        return {"ok": True, "message": f"Exported {count} memories to {path}"}
    if op == "kinds":
        return {"ok": True, "kinds": list(KINDS)}
    return {"ok": False, "message": f"Unknown request '{op}'."}


try:
    from PyQt6.QtCore import QCoreApplication, QObject, Qt, QUrl, pyqtSignal, pyqtSlot
    from PyQt6.QtWidgets import QVBoxLayout, QWidget
except Exception:  # tests and headless tools import handle() without Qt
    QObject = None

if QObject is not None:
    class _Bridge(QObject):
        def __init__(self, memory: NeuralMemory, parent=None):
            super().__init__(parent)
            self._memory = memory

        @pyqtSlot(str, str, result=str)
        def call(self, op: str, payload: str) -> str:
            try:
                return json.dumps(handle(self._memory, op, json.loads(payload or "{}")))
            except Exception as exc:
                return json.dumps({"ok": False, "message": f"Something went wrong: {exc}"})

    class _Dispatcher(QObject):
        show_sig = pyqtSignal()

        def __init__(self):
            super().__init__()
            self.show_sig.connect(self._show, Qt.ConnectionType.QueuedConnection)

        @pyqtSlot()
        def _show(self):
            if MemoryWindow._instance is None:
                MemoryWindow._instance = MemoryWindow()
            MemoryWindow._instance.present()

    _dispatcher = None

    class MemoryWindow(QWidget):
        _instance: "MemoryWindow | None" = None

        def __init__(self, memory: NeuralMemory | None = None):
            super().__init__(None)
            from PyQt6.QtWebChannel import QWebChannel
            from PyQt6.QtWebEngineWidgets import QWebEngineView

            from . import get_memory
            self.setWindowTitle("AURON Memory")
            self.resize(1120, 720)
            self.setMinimumSize(760, 480)
            self.setStyleSheet("background:#0b0d12;")
            layout = QVBoxLayout(self)
            layout.setContentsMargins(0, 0, 0, 0)
            self.view = QWebEngineView(self)
            layout.addWidget(self.view)
            self._bridge = _Bridge(memory or get_memory(), self)
            self._channel = QWebChannel(self.view.page())
            self._channel.registerObject("memory", self._bridge)
            self.view.page().setWebChannel(self._channel)
            self.view.load(QUrl.fromLocalFile(str(_PAGE)))

        def present(self):
            self.view.page().runJavaScript("window.MemoryUI && window.MemoryUI.refresh()")
            self.showNormal()
            self.raise_()
            self.activateWindow()

        @classmethod
        def open(cls) -> None:
            """Show the window; safe from any thread."""
            global _dispatcher
            if threading.current_thread() is threading.main_thread():
                if cls._instance is None:
                    cls._instance = MemoryWindow()
                cls._instance.present()
                return
            if _dispatcher is None:
                _dispatcher = _Dispatcher()
                app = QCoreApplication.instance()
                if app is not None:
                    _dispatcher.moveToThread(app.thread())
            _dispatcher.show_sig.emit()
