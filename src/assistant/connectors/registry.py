"""Connector registry: the main loop (tasks) and `check` (status) go through it without knowing each one.

Order = order of the lines of `check` (gmail, google calendar, google drive, bank, flights, parcels).
"""
from collections.abc import Iterator

from .. import extensions
from . import bank, flights, gcal, gdrive, gmail, parcels, stt, weather
from .base import Connector, Job

# the extensions' ones (extensions.py) at the end
CONNECTORS: tuple[Connector, ...] = (gmail.CONNECTOR, gcal.CONNECTOR, gdrive.CONNECTOR, bank.CONNECTOR,
                                     flights.CONNECTOR, parcels.CONNECTOR, weather.CONNECTOR, stt.CONNECTOR,
                                     *extensions.collect("connectors"))


def jobs() -> Iterator[Job]:
    for conn in CONNECTORS:
        yield from conn.jobs()


def get(name: str) -> Connector:
    return next(c for c in CONNECTORS if c.name == name)
