"""
services/background_tasks.py — Background task orchestrator for AURON.

Runs AURON's memory upkeep in the background:
  - Heartbeat: folds new facts from recent chats into MEMORY.md (30 min default)
  - Curator: archives stale memory entries (checked hourly, runs weekly)

AURON never changes its own code or prompts (Microsoft Store edition).

All tasks run as asyncio background tasks and gracefully handle failures.
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import TYPE_CHECKING, Any, Callable

if TYPE_CHECKING:
    pass

log = logging.getLogger("background_tasks")


class BackgroundTaskManager:
    """Runs AURON's periodic memory upkeep."""

    def __init__(self, jarvis=None, ui=None):
        self.jarvis = jarvis
        self.ui = ui
        self._tasks: list[asyncio.Task] = []
        self._running = False
        self._start_time = time.time()

    async def start(self):
        """Start all background task loops."""
        if self._running:
            return
        self._running = True
        self._start_time = time.time()

        self._tasks.append(asyncio.create_task(self._heartbeat_loop()))
        self._tasks.append(asyncio.create_task(self._curator_loop()))

        self._log("SYS: Background tasks started (memory heartbeat, curator)")

    async def stop(self):
        """Stop all background tasks."""
        self._running = False
        for task in self._tasks:
            task.cancel()
        self._tasks.clear()
        self._log("SYS: Background tasks stopped")

    # ── Heartbeat loop ────────────────────────────────────────────────────

    async def _heartbeat_loop(self):
        """Run heartbeat every 30 minutes (only if active)."""
        await asyncio.sleep(120)  # Initial delay — let system settle
        while self._running:
            try:
                from core.services.heartbeat import supervisor as hb_super
                # Check if enough time passed and run if so
                loop = asyncio.get_event_loop()
                result = await loop.run_in_executor(None, hb_super)
                if result and isinstance(result, dict) and result.get("updated"):
                    self._log("SYS: Heartbeat updated MEMORY.md")
            except Exception as e:
                log.debug("heartbeat loop: %s", e)
            # Sleep 15 minutes between checks (supervisor enforces actual interval)
            await asyncio.sleep(900)

    # ── Curator loop ─────────────────────────────────────────────────────────

    async def _curator_loop(self):
        """Run memory curator every 7 days (checks hourly if conditions met)."""
        await asyncio.sleep(3600)  # 1 hour initial delay
        while self._running:
            try:
                from core.services.curator import maybe_run
                loop = asyncio.get_event_loop()
                result = await loop.run_in_executor(None, maybe_run)
                if result.get("archived", 0) > 0:
                    self._log(f"SYS: Curator archived {result['archived']} stale entries")
                elif result.get("skipped") and result.get("reason"):
                    pass  # Normal — not time yet
                elif result.get("reviewed", 0) > 0:
                    self._log(f"SYS: Curator reviewed {result['reviewed']} entries, no stale found")
            except Exception as e:
                log.debug("curator loop: %s", e)
            await asyncio.sleep(3600)  # Check hourly

    # ── Manual triggers ───────────────────────────────────────────────────

    async def trigger_heartbeat(self) -> dict:
        """Manually trigger a heartbeat pass."""
        from core.services.heartbeat import run_tick
        loop = asyncio.get_event_loop()
        result = await loop.run_in_executor(None, run_tick, True)
        if result.get("updated"):
            self._log("SYS: Heartbeat (manual) updated MEMORY.md")
        return result

    # ── Helpers ───────────────────────────────────────────────────────────

    def _log(self, msg: str):
        """Write a log message to the UI."""
        log.info(msg)
        if self.ui:
            try:
                self.ui.write_log(msg)
            except Exception:
                pass

    @property
    def uptime(self) -> float:
        return time.time() - self._start_time
