"""Connector interface (external sources: Gmail, Google Calendar and Drive, bank, flights, parcels, weather, ...).

A connector talks to its source and writes to the database through the repositories. It never talks to the user:
what deserves a message goes up as events (`Alert`) that the feature turns (or not) into a notification. It declares:
- `configured()`: settings and keys present (otherwise it does nothing);
- `status()`: lines of `python -m assistant check` (None: nothing to show);
- `jobs()`: its periodic tasks (`Job`: name, function, interval or hours), launched by the scheduler
  (scheduler.py) at their interval (5 min by default), each isolated; each task keeps its own rule (bank
  slots, flight checks...). A function (not a list): the settings are only read at the call, never at import.

The conversation tools specific to a source (search_transactions, get_flight_status, get_parcel_status...) are not
declared here: their list (and its order, which is part of the cached instructions) stays in
features/conversation/tools.py; the connector provides the reads, the feature the formatting.
"""
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any


@dataclass(frozen=True)
class Alert:
    """Event raised by a connector (e.g. ('gcal', 'invitation', {...})): the feature decides on the message."""
    source: str
    kind: str
    data: dict[str, Any] = field(default_factory=dict)


Emit = Callable[[Alert], None]


@dataclass(frozen=True)
class Job:
    """Periodic task. `run(emit)` does one run and passes its events to `emit` as it goes, at the point where
    the message is due (in order, relative to the database writes).
    `every`: interval between the end of a run and the next (None: POLL_SECONDS, 5 min);
    `hours`: the task's own hours, declared (documentation): the task applies them itself at each
    run (due slot, catch-up, new try), the scheduler does not use them;
    `order`: launch order when several tasks are due together."""
    name: str                       # label of the logs and error alerts ("google calendar")
    run: Callable[[Emit], Any]
    order: int
    every: timedelta | None = None
    hours: tuple[int, ...] = ()


@dataclass(frozen=True)
class Status:
    """One line of `check`: `ok` False = failure (exit code 1)."""
    label: str
    text: str
    ok: bool = True


@dataclass(frozen=True)
class Connector:
    name: str
    configured: Callable[[], bool]
    status: Callable[[], Iterable[Status]] = lambda: ()
    jobs: Callable[[], Iterable[Job]] = lambda: ()


def failure(label: str, e: BaseException) -> Status:
    return Status(label, f"FAILED {type(e).__name__}: {e}", ok=False)
