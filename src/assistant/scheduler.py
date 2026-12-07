"""Scheduler of the periodic tasks (`Job` declared by the connectors and the features).

- Each task has its interval (`Job.every`, otherwise `default_every` = POLL_SECONDS, 5 min) counted from the END
  of its last run (run, then wait).
- Scheduled tasks (bank at BANK_HOURS, review at REVIEW_HOUR, facts after 06:00, flights and parcels by their
  rules) keep their internal rule (due slot, catch-up on return, new try 30 min after a failure): the
  scheduler checks them at each interval; `Job.hours` remains a declaration (documentation, `check`).
- Isolated: a small pool of threads (`workers`); a slow or failing task does not block the others, and a task never
  has two runs at the same time (not relaunched until the previous one is finished).
- At startup, all tasks are due, launched in `Job.order` order.
- Errors: `on_error(job, exc)` (alert after 3 failures in a row, at most 1x/h, budget exceeded: one message per day;
  cli/service.py); the task resumes at the next run. Result: `on_result(job, value)` (log of the number handled).
- Heartbeat (`beat`) at each turn of the loop: "the scheduler is running" (healthcheck), not "all is
  well" (an API outage does not make the container unhealthy).
- Shutdown: `stop()` (SIGTERM) ends the loop; `wait_idle` gives a few seconds to the running tasks.

Injectable clock and launcher (`clock`, `spawn`): tests with a simulated clock (tests/test_scheduler.py).
"""
import functools
import logging
import queue
import threading
import time
from collections.abc import Callable, Iterable
from typing import Any

from .connectors.base import Emit, Job

log = logging.getLogger(__name__)


class Scheduler:
    def __init__(self, jobs: Iterable[Job], *, emit: Emit, default_every: float,
                 on_error: Callable[[Job, Exception], None], on_result: Callable[[Job, Any], None] = lambda j, r: None,
                 beat: Callable[[], None] = lambda: None, workers: int = 4, clock: Callable[[], float] = time.monotonic,
                 spawn: Callable[[Callable[[], None]], None] | None = None):
        self.jobs = sorted(jobs, key=lambda j: j.order)
        names = [j.name for j in self.jobs]
        if len(set(names)) != len(names):
            raise ValueError(f"duplicate tasks: {names}")
        self.emit, self.default_every = emit, default_every
        self.on_error, self.on_result, self.beat = on_error, on_result, beat
        self.clock = clock
        self.next_at = {j.name: 0.0 for j in self.jobs}  # everything is due at startup
        self.running: dict[str, float] = {}               # running task -> start
        self._lock = threading.Lock()
        self._idle = threading.Condition(self._lock)
        self._stop = threading.Event()
        self._queue: queue.Queue = queue.Queue()
        if spawn is None:
            for i in range(workers):
                threading.Thread(target=self._worker, daemon=True, name=f"task-{i + 1}").start()
            spawn = self._queue.put
        self._spawn = spawn

    def every(self, job: Job) -> float:
        return job.every.total_seconds() if job.every else self.default_every

    def tick(self, now: float | None = None) -> list[Job]:
        """Launches the due tasks (in order), except those already running. Returns the launched tasks."""
        now = self.clock() if now is None else now
        with self._lock:
            due = [j for j in self.jobs if j.name not in self.running and now >= self.next_at[j.name]]
            for j in due:
                self.running[j.name] = now
        for j in due:
            self._spawn(functools.partial(self.execute, j))
        return due

    def execute(self, job: Job) -> None:
        """One run of a task (in a pool thread); next run = end + interval."""
        try:
            self.on_result(job, job.run(self.emit))
        except Exception as e:
            try:
                self.on_error(job, e)
            except Exception:
                log.exception("reporting the error of %s", job.name)
        finally:
            with self._lock:
                self.running.pop(job.name, None)
                self.next_at[job.name] = self.clock() + self.every(job)
                self._idle.notify_all()

    def _worker(self) -> None:
        while True:
            self._queue.get()()

    def run(self, poll: float = 5.0) -> None:
        """Loop: launches what is due, beats, waits `poll` seconds; until stop()."""
        while not self._stop.is_set():
            try:
                self.tick()
                self.beat()
            except Exception:
                log.exception("scheduler")
            self._stop.wait(poll)

    def stop(self) -> None:
        self._stop.set()

    def wait_idle(self, timeout: float) -> bool:
        """Waits for the running tasks to finish (at most `timeout` s); True if nothing runs any more."""
        with self._idle:
            return self._idle.wait_for(lambda: not self.running, timeout)
