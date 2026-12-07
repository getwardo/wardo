"""Scheduler (scheduler.py) with a simulated clock: intervals, order, isolation, errors, stop."""
import threading
from datetime import timedelta

from assistant.connectors.base import Job
from assistant.llm.costs import BudgetExceeded
from assistant.scheduler import Scheduler


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def make(jobs, clock, **kw):
    """Synchronous scheduler: each launched job runs at once (no thread)."""
    errors, results = [], []
    s = Scheduler(jobs, emit=lambda a: None, default_every=300, clock=clock, spawn=lambda fn: fn(),
                  on_error=lambda j, e: errors.append((j.name, e)), on_result=lambda j, r: results.append((j.name, r)),
                  **kw)
    return s, errors, results


def test_everything_due_at_start_in_order():
    ran = []
    jobs = [Job(name, lambda emit, n=name: ran.append(n), order=o) for name, o in (("b", 20), ("a", 10), ("c", 30))]
    s, _, _ = make(jobs, Clock())
    assert [j.name for j in s.tick()] == ["a", "b", "c"] and ran == ["a", "b", "c"]
    assert s.tick() == []  # nothing before the interval


def test_interval_counted_from_the_end():
    clock = Clock()
    ran = []

    def slow(emit):  # lasts 100 s
        ran.append(clock.t)
        clock.t += 100

    s, _, _ = make([Job("poll", slow, order=1), Job("rare", lambda e: ran.append("rare"), order=2,
                                                     every=timedelta(hours=1))], clock)
    s.tick()                       # poll at 1000, ends at 1100; rare at 1100
    clock.t = 1399
    assert s.tick() == []          # poll due at 1100 + 300 = 1400
    clock.t = 1400
    assert [j.name for j in s.tick()] == ["poll"]
    clock.t = 1100 + 3600
    assert [j.name for j in s.tick()] == ["poll", "rare"]
    assert ran == [1000.0, "rare", 1400, 4700.0, "rare"]


def test_one_run_at_a_time():
    pending = []
    s = Scheduler([Job("slow", lambda e: None, order=1), Job("fast", lambda e: None, order=2)], emit=lambda a: None,
                  default_every=300, clock=Clock(), spawn=pending.append, on_error=lambda j, e: None)
    assert len(s.tick()) == 2
    s.clock.t += 10_000
    assert s.tick() == []          # both still running: not launched again
    pending.pop(1)()               # "fast" ends
    s.clock.t += 300
    assert [j.name for j in s.tick()] == ["fast"]  # "slow" still running: not launched again


def test_isolated_errors():
    clock = Clock()

    def boom(emit):
        raise RuntimeError("Gmail unreachable")

    def broke(emit):
        raise BudgetExceeded("cap")

    s, errors, results = make([Job("mails", boom, order=1), Job("bank", broke, order=2),
                               Job("reminders", lambda e: 3, order=3)], clock)
    s.tick()
    assert [(n, type(e).__name__) for n, e in errors] == [("mails", "RuntimeError"), ("bank", "BudgetExceeded")]
    assert results == [("reminders", 3)]
    clock.t += 300
    assert len(s.tick()) == 3      # retried on the next pass


def test_a_slow_job_does_not_block_the_others():
    """Real threads: "slow" blocks, "fast" still runs at each interval."""
    clock = Clock()
    release, counts = threading.Event(), {"fast": 0}
    done = threading.Semaphore(0)

    def fast(emit):
        counts["fast"] += 1
        done.release()

    s = Scheduler([Job("slow", lambda e: release.wait(5), order=1), Job("fast", fast, order=2)], emit=lambda a: None,
                  default_every=300, clock=clock, workers=2, on_error=lambda j, e: None)
    s.tick()
    assert done.acquire(timeout=5)
    for _ in range(3):
        clock.t += 300
        assert [j.name for j in s.tick()] == ["fast"]
        assert done.acquire(timeout=5)
    assert counts["fast"] == 4 and "slow" in s.running
    release.set()
    assert s.wait_idle(5) and not s.running


def test_loop_heartbeat_and_stop():
    beats = []
    s = Scheduler([Job("x", lambda e: None, order=1)], emit=lambda a: None, default_every=300, clock=Clock(),
                  spawn=lambda fn: fn(), on_error=lambda j, e: None, beat=lambda: beats.append(1) or s.stop())
    s.run(poll=0.01)               # stops at the first heartbeat (stop() during the round)
    assert beats == [1] and s.wait_idle(0.1)


def test_the_service_routes_errors(monkeypatch):
    from assistant.cli import service
    sent, budget = [], []
    monkeypatch.setattr(service, "send", lambda text: sent.append(text))
    monkeypatch.setattr(service, "budget_alert", lambda e: budget.append(str(e)))
    monkeypatch.setattr(service, "_last_alert", 0.0)
    monkeypatch.setattr(service, "_fails", {})
    job = Job("mail check", lambda e: None, order=10)
    service.on_error(job, BudgetExceeded("cap reached"))
    service.on_error(job, RuntimeError("one"))
    service.on_error(job, RuntimeError("two"))
    service.on_result(job, 0)                        # a successful pass resets the counter
    service.on_error(job, RuntimeError("one"))
    service.on_error(job, RuntimeError("two"))
    assert budget == ["cap reached"] and sent == []
    service.on_error(job, RuntimeError("three"))     # 3 failures in a row: alert
    service.on_error(job, RuntimeError("four"))      # at most one alert per hour
    assert sent == ["⚠️ assistant: mail check (3 failures in a row): RuntimeError: three"]


def test_jobs_of_the_service():
    """The jobs of the service, in order, all at the default interval (5 min): each keeps its own internal rule
    (bank slots, review, flights, parcels)."""
    from assistant.cli import service
    jobs = service.all_jobs()
    assert [j.name for j in jobs] == ["mail check", "google calendar", "google drive", "bank", "place", "reminders",
                                      "flights", "parcel", "voice calls", "index catch-up", "learnt facts",
                                      "morning review"]
    assert all(j.every is None for j in jobs)
