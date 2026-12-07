"""Periodic jobs of the features (the connectors' ones: connectors/registry.py). Run by the scheduler
(scheduler.py, via cli/service.py) every 5 min, each isolated; `order`: launch order.
The extensions' jobs (extensions.py) come after."""
from .. import extensions
from ..connectors.base import Job
from . import archive, facts, reminders, review, travel, triage, where


def _review(emit):
    return review.morning_review() if review.review_due() else None


def jobs() -> tuple[Job, ...]:
    return (
        Job("mail check", lambda emit: triage.poll(), order=10),
        Job("place", lambda emit: where.tick(), order=50),
        Job("reminders", lambda emit: reminders.tick(), order=60),
        Job("parcel", lambda emit: travel.parcels_tick(), order=80),
        Job("index catch-up", lambda emit: archive.catch_up(), order=100),
        Job("learnt facts", lambda emit: facts.tick(), order=110),
        Job("morning review", _review, order=120),
        *(j for e in extensions.loaded() if e.jobs for j in e.jobs()),
    )
