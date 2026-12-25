"""Priority-ordered background task queue for AURON agent goals."""
from __future__ import annotations

import heapq
import threading
import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable


class TaskStatus(Enum):
    """Lifecycle states for a queued task."""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class TaskPriority(Enum):
    """Scheduling priorities (lower integer runs first)."""

    HIGH = 1
    NORMAL = 2
    LOW = 3


_TERMINAL_STATES = frozenset((TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED))


@dataclass(order=True)
class Task:
    """Single queued unit of work ordered by priority and submission sequence."""

    priority: int
    created_at: float = field(compare=False)
    task_id: str = field(compare=False)
    goal: str = field(compare=False)
    status: TaskStatus = field(compare=False, default=TaskStatus.PENDING)
    result: Any = field(compare=False, default=None)
    error: str = field(compare=False, default="")
    speak: Any = field(compare=False, default=None)
    on_complete: Any = field(compare=False, default=None)
    cancel_flag: threading.Event = field(compare=False, default_factory=threading.Event)


class TaskQueue:
    """Thread-safe priority queue backed by a bounded pool of daemon workers."""

    def __init__(
        self,
        max_concurrent: int = 1,
        executor: Any = None,
        max_history: int = 500,
    ) -> None:
        self._max_concurrent = max(1, int(max_concurrent))
        self._max_history = max(10, int(max_history))
        self._executor = executor

        self._lock = threading.Lock()
        self._cv = threading.Condition(self._lock)
        self._heap: list[tuple[int, int, str]] = []
        self._seq = 0
        self._tasks: dict[str, Task] = {}
        self._completed_order: list[str] = []

        self._running = False
        self._workers: list[threading.Thread] = []

    def _get_executor(self) -> Any:
        if self._executor is None:
            from core.agent.executor import AgentExecutor

            self._executor = AgentExecutor()
        return self._executor

    def start(self) -> None:
        """Start worker threads if not already running."""
        with self._cv:
            if self._running:
                return
            self._running = True
            self._workers = []
            for idx in range(self._max_concurrent):
                worker = threading.Thread(
                    target=self._worker_loop,
                    daemon=True,
                    name=f"AURON-TaskWorker-{idx + 1}",
                )
                worker.start()
                self._workers.append(worker)
        print(f"[TaskQueue] Started ({self._max_concurrent} worker(s))")

    def stop(self, wait: bool = False, timeout: float = 5.0) -> None:
        """Signal workers to stop; optionally wait for active threads to exit."""
        with self._cv:
            self._running = False
            workers = list(self._workers)
            self._cv.notify_all()
        if wait:
            deadline = time.monotonic() + max(0.0, timeout)
            for worker in workers:
                remaining = max(0.0, deadline - time.monotonic())
                worker.join(timeout=remaining)
        print("[TaskQueue] Stopped")

    def submit(
        self,
        goal: str,
        priority: TaskPriority = TaskPriority.NORMAL,
        speak: Callable | None = None,
        on_complete: Callable | None = None,
    ) -> str:
        """Enqueue a goal and return its short task identifier."""
        task_id = uuid.uuid4().hex[:8]
        task = Task(
            priority=priority.value,
            created_at=time.time(),
            task_id=task_id,
            goal=goal,
            speak=speak,
            on_complete=on_complete,
        )
        with self._cv:
            self._seq += 1
            self._tasks[task_id] = task
            heapq.heappush(self._heap, (task.priority, self._seq, task_id))
            self._cv.notify()
        print(f"[TaskQueue] Queued [{task_id}]: {goal[:60]}")
        return task_id

    def cancel(self, task_id: str) -> bool:
        """Request cancellation of a pending or running task."""
        with self._cv:
            task = self._tasks.get(task_id)
            if task is None or task.status in _TERMINAL_STATES:
                return False
            task.cancel_flag.set()
            was_pending = task.status is TaskStatus.PENDING
            task.status = TaskStatus.CANCELLED
            if was_pending:
                self._record_terminal_locked(task_id)
            self._cv.notify_all()
        print(f"[TaskQueue] Cancelled [{task_id}]")
        return True

    def get_status(self, task_id: str) -> dict[str, Any] | None:
        """Return a status snapshot for one task, or None if unknown."""
        with self._lock:
            task = self._tasks.get(task_id)
            if task is None:
                return None
            return {
                "task_id": task.task_id,
                "goal": task.goal,
                "status": task.status.value,
                "result": task.result,
                "error": task.error,
            }

    def get_all_statuses(self) -> list[dict[str, Any]]:
        """Return compact status summaries for all retained tasks."""
        with self._lock:
            return [
                {
                    "task_id": t.task_id,
                    "goal": t.goal[:50],
                    "status": t.status.value,
                }
                for t in self._tasks.values()
            ]

    def pending_count(self) -> int:
        """Return the number of tasks still waiting to run."""
        with self._lock:
            return sum(
                1
                for t in self._tasks.values()
                if t.status is TaskStatus.PENDING and not t.cancel_flag.is_set()
            )

    def _record_terminal_locked(self, task_id: str) -> None:
        """Track completed task IDs and prune oldest history past max_history."""
        self._completed_order.append(task_id)
        while len(self._completed_order) > self._max_history:
            oldest = self._completed_order.pop(0)
            old_task = self._tasks.get(oldest)
            if old_task is not None and old_task.status in _TERMINAL_STATES:
                self._tasks.pop(oldest, None)

    def _pop_next_locked(self) -> Task | None:
        """Pop the highest-priority pending task, skipping cancelled entries."""
        while self._heap:
            _, _, task_id = heapq.heappop(self._heap)
            task = self._tasks.get(task_id)
            if task is None:
                continue
            if task.status is TaskStatus.PENDING and not task.cancel_flag.is_set():
                task.status = TaskStatus.RUNNING
                return task
        return None

    def _worker_loop(self) -> None:
        while True:
            with self._cv:
                task: Task | None = None
                while self._running:
                    task = self._pop_next_locked()
                    if task is not None:
                        break
                    self._cv.wait(timeout=1.0)
                if task is None:
                    return
            self._execute_task(task)

    def _execute_task(self, task: Task) -> None:
        print(f"[TaskQueue] Running [{task.task_id}]: {task.goal[:60]}")
        callback_result: Any = None
        should_notify_cb = False
        try:
            executor = self._get_executor()
            result = executor.execute(
                goal=task.goal,
                speak=task.speak,
                cancel_flag=task.cancel_flag,
            )
            with self._cv:
                if task.cancel_flag.is_set():
                    task.status = TaskStatus.CANCELLED
                else:
                    task.status = TaskStatus.COMPLETED
                    task.result = result
                    callback_result = result
                    should_notify_cb = task.on_complete is not None
                self._record_terminal_locked(task.task_id)
                self._cv.notify_all()
            if should_notify_cb:
                try:
                    task.on_complete(task.task_id, callback_result)
                except Exception as exc:
                    print(f"[TaskQueue] on_complete callback error: {exc}")
            print(f"[TaskQueue] Finished [{task.task_id}] ({task.status.value})")
        except Exception as exc:
            with self._cv:
                if task.cancel_flag.is_set():
                    task.status = TaskStatus.CANCELLED
                else:
                    task.status = TaskStatus.FAILED
                    task.error = str(exc)
                self._record_terminal_locked(task.task_id)
                self._cv.notify_all()
            print(f"[TaskQueue] Failed [{task.task_id}]: {exc}")


_queue = TaskQueue()
_queue_started = False
_queue_lock = threading.Lock()


def get_queue() -> TaskQueue:
    """Return the process-wide task queue, starting it on first access."""
    global _queue_started
    with _queue_lock:
        if not _queue_started:
            _queue.start()
            _queue_started = True
    return _queue