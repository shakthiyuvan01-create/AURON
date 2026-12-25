"""Unit tests for the rewritten priority TaskQueue."""
import sys
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from core.agent.task_queue import TaskPriority, TaskQueue, TaskStatus  # noqa: E402


class _FakeExecutor:
    def __init__(self, fn=None):
        self.calls: list[str] = []
        self.lock = threading.Lock()
        self.fn = fn

    def execute(self, goal: str, speak=None, cancel_flag=None):
        with self.lock:
            self.calls.append(goal)
        if self.fn:
            return self.fn(goal, cancel_flag)
        return f"ok:{goal}"


class TaskQueueTests(unittest.TestCase):
    def _wait_until(self, predicate, timeout: float = 3.0) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return True
            time.sleep(0.01)
        return False

    def test_priority_ordering_and_fifo_tiebreak(self):
        exec_ = _FakeExecutor()
        q = TaskQueue(max_concurrent=1, executor=exec_)
        q.submit("low", TaskPriority.LOW)
        q.submit("normal-1", TaskPriority.NORMAL)
        q.submit("high", TaskPriority.HIGH)
        q.submit("normal-2", TaskPriority.NORMAL)
        self.assertEqual(q.pending_count(), 4)
        q.start()
        try:
            self.assertTrue(self._wait_until(lambda: len(exec_.calls) == 4))
            self.assertEqual(exec_.calls, ["high", "normal-1", "normal-2", "low"])
        finally:
            q.stop(wait=True)

    def test_cancel_pending_task_skips_execution(self):
        exec_ = _FakeExecutor()
        q = TaskQueue(max_concurrent=1, executor=exec_)
        tid = q.submit("never-run", TaskPriority.NORMAL)
        self.assertTrue(q.cancel(tid))
        self.assertFalse(q.cancel(tid))  # already cancelled
        self.assertEqual(q.pending_count(), 0)
        self.assertEqual(q.get_status(tid)["status"], TaskStatus.CANCELLED.value)
        q.start()
        try:
            time.sleep(0.05)
            self.assertEqual(exec_.calls, [])
        finally:
            q.stop(wait=True)

    def test_failure_and_on_complete_callback(self):
        completed = []

        def run(goal, cancel_flag):
            if goal == "boom":
                raise RuntimeError("broken")
            return "done"

        q = TaskQueue(max_concurrent=1, executor=_FakeExecutor(run))
        bad_id = q.submit("boom")
        good_id = q.submit("good", on_complete=lambda tid, res: completed.append((tid, res)))
        q.start()
        try:
            self.assertTrue(
                self._wait_until(
                    lambda: q.get_status(bad_id)["status"] == "failed"
                    and q.get_status(good_id)["status"] == "completed"
                )
            )
            self.assertIn("broken", q.get_status(bad_id)["error"])
            self.assertEqual(q.get_status(good_id)["result"], "done")
            self.assertEqual(completed, [(good_id, "done")])
        finally:
            q.stop(wait=True)

    def test_history_pruning_respects_max_history(self):
        exec_ = _FakeExecutor()
        q = TaskQueue(max_concurrent=2, executor=exec_, max_history=10)
        ids = [q.submit(f"job-{i}") for i in range(18)]
        q.start()
        try:
            self.assertTrue(self._wait_until(lambda: len(exec_.calls) == 18))
            time.sleep(0.05)
            self.assertLessEqual(len(q.get_all_statuses()), 10)
            self.assertIsNone(q.get_status(ids[0]))
        finally:
            q.stop(wait=True)


if __name__ == "__main__":
    unittest.main()
