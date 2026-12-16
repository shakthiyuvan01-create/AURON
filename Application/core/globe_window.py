"""AURON Globe: a separate window with a 3D Earth and a flat map.

Same shape as the Knowledge Galaxy window: assets/globe/index.html runs in a
QWebEngineView, and any thread can call GlobeWindow.instance().call(...).
Work is handed to the Qt thread through queued signals, so the voice loop
never touches widgets directly.
"""
from __future__ import annotations

import json
import threading
from pathlib import Path

from PyQt6.QtCore import QCoreApplication, QObject, Qt, QUrl, pyqtSignal, pyqtSlot
from PyQt6.QtWidgets import QVBoxLayout, QWidget

_PAGE = Path(__file__).resolve().parents[1] / "assets" / "globe" / "index.html"
_CALL_TIMEOUT_S = 8


class _OnQtThread(QObject):
    create = pyqtSignal()
    run_js = pyqtSignal(str, object)
    visibility = pyqtSignal(bool)

    def __init__(self):
        super().__init__()
        self.create.connect(self._create, Qt.ConnectionType.BlockingQueuedConnection)
        self.run_js.connect(self._run_js, Qt.ConnectionType.QueuedConnection)
        self.visibility.connect(self._visibility, Qt.ConnectionType.QueuedConnection)

    @pyqtSlot()
    def _create(self):
        if GlobeWindow._instance is None:
            GlobeWindow._instance = GlobeWindow()

    @pyqtSlot(str, object)
    def _run_js(self, script: str, reply: dict):
        win = GlobeWindow._instance
        if win is None:
            reply["done"].set()
            return

        def finish(value):
            reply["value"] = value
            reply["done"].set()

        win.when_ready(lambda: win.view.page().runJavaScript(script, finish))

    @pyqtSlot(bool)
    def _visibility(self, show: bool):
        win = GlobeWindow._instance
        if win is None:
            return
        if show:
            win.showNormal()
            win.raise_()
            win.activateWindow()
        else:
            win.hide()


_qt: _OnQtThread | None = None


def _qt_side() -> _OnQtThread:
    global _qt
    if _qt is None:
        _qt = _OnQtThread()
        app = QCoreApplication.instance()
        if app is not None:
            _qt.moveToThread(app.thread())
    return _qt


class GlobeWindow(QWidget):
    _instance: "GlobeWindow | None" = None

    def __init__(self):
        super().__init__(None)
        from PyQt6.QtWebEngineCore import QWebEngineSettings
        from PyQt6.QtWebEngineWidgets import QWebEngineView

        self.setWindowTitle("AURON Globe")
        self.resize(1280, 800)
        self.setMinimumSize(720, 480)
        self.setStyleSheet("background:#03060c;")
        self._ready = False
        self._pending: list = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.view = QWebEngineView(self)
        settings = self.view.settings()
        settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.WebGLEnabled, True)
        layout.addWidget(self.view)
        self.view.loadFinished.connect(self._loaded)
        self.view.load(QUrl.fromLocalFile(str(_PAGE)))

    # Qt-thread helpers
    def _loaded(self, ok: bool):
        self._ready = ok
        queued, self._pending = self._pending, []
        for fn in queued:
            fn()

    def when_ready(self, fn):
        if self._ready:
            fn()
        else:
            self._pending.append(fn)

    # -- thread-safe API ----------------------------------------------------
    @classmethod
    def instance(cls) -> "GlobeWindow":
        if cls._instance is None:
            if threading.current_thread() is threading.main_thread():
                cls._instance = GlobeWindow()
            else:
                _qt_side().create.emit()
        if cls._instance is None:
            raise RuntimeError("the globe window could not be created")
        return cls._instance

    @classmethod
    def is_open(cls) -> bool:
        return cls._instance is not None and cls._instance.isVisible()

    def open(self) -> None:
        _qt_side().visibility.emit(True)

    def close_globe(self) -> None:
        _qt_side().visibility.emit(False)

    def call(self, method: str, *args):
        """Run window.globe.<method>(*args) in the page and return its result."""
        script = f"window.globe && window.globe.{method}(...{json.dumps(list(args))})"
        reply = {"done": threading.Event(), "value": None}
        _qt_side().run_js.emit(script, reply)
        reply["done"].wait(_CALL_TIMEOUT_S)
        return reply["value"]
