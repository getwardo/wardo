"""The user's current time and place: time zone from the timeline of their locations (table `locations`).

Read only (signal collection and messages are in features/where.py). With no row: home (settings.TZ,
settings.HOME_CITY). Storage stays in home time; what they see or dictate follows their position (today's date,
review, night silence, reminders, calendar display, dictated times).

Low layer (just above db): connectors, features and channels use it.
"""
import logging
import time as _time
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from . import db
from .i18n import t
from .settings import settings

log = logging.getLogger(__name__)



class _Weekdays:
    """Short weekday names in the user's language, indexed by `date.weekday()` (0 = Monday)."""

    def __getitem__(self, i: int) -> str:
        return (t("Mon"), t("Tue"), t("Wed"), t("Thu"), t("Fri"), t("Sat"), t("Sun"))[i]


WEEKDAYS = _Weekdays()
JOURS = WEEKDAYS  # former name, still used by connectors/gcal
_cache: dict[str, Any] = {"at": -1e9, "rows": []}


def rows() -> list[dict]:
    """Active locations (read again at most once a minute)."""
    if _time.monotonic() - _cache["at"] > 60:
        try:
            with db.conn() as c:
                _cache["rows"] = db.locations.active(c)
        except Exception:
            log.exception("reading locations (keeping the last known ones)")
        _cache["at"] = _time.monotonic()
    return _cache["rows"]


def parse_hm(s: str) -> time:
    """"22:30" -> time(22, 30)."""
    h, m = s.split(":")
    return time(int(h), int(m))


def parse_date(s) -> date | None:
    """"YYYY-MM-DD" -> date; None if empty or unreadable."""
    try:
        return date.fromisoformat(s) if s else None
    except ValueError:
        return None


def invalidate():
    _cache["at"] = -1e9


def home() -> dict:
    return {"id": None, "tz": settings.TZ, "city": settings.HOME_CITY, "country": settings.HOME_COUNTRY,
            "source": "home", "starts_at": None, "ends_at": None}


def at(when: datetime | None = None) -> dict:
    """Location at a moment: the "user" window containing it, else the last row started, else home."""
    when = when or datetime.now(UTC)
    if when.tzinfo is None:
        when = when.replace(tzinfo=settings.TZ)
    rs = rows()
    win = [r for r in rs if r["ends_at"] and r["starts_at"] <= when < r["ends_at"]]
    if win:
        r = max(win, key=lambda r: r["id"])
    else:
        past = [r for r in rs if not r["ends_at"] and r["starts_at"] <= when]
        r = past[-1] if past else None
    if not r:
        return home()
    try:
        return {**r, "tz": ZoneInfo(r["tz"])}
    except Exception:
        return home()


def tz(when: datetime | None = None) -> ZoneInfo:
    return at(when)["tz"]


def now() -> datetime:
    return datetime.now(tz())


def today() -> date:
    return now().date()


def home_today() -> date:
    """Today at home (settings.TZ), whatever the server's own time zone: the day of the spending cap, of the bank
    statements and of the costs."""
    return datetime.now(settings.TZ).date()


def local(naive: datetime) -> datetime:
    """Dictated time ("Thursday 2 pm"): local time of the place where they will be at that moment."""
    if naive.tzinfo:
        return naive
    return naive.replace(tzinfo=tz(naive.replace(tzinfo=settings.TZ)))


def offset(z, when: datetime | None = None) -> timedelta:
    return (when or datetime.now(UTC)).astimezone(z).utcoffset()


def gap(z, when: datetime | None = None) -> str:
    """"+1 h", "-7 h", "same time as <home>"."""
    d = (offset(z, when) - offset(settings.TZ, when)).total_seconds() / 3600
    if not d:
        return t("same time as {city}", city=settings.HOME_CITY)
    return t("{sign}{hours:g} h compared with {city}", sign="+" if d > 0 else "−", hours=abs(d), city=settings.HOME_CITY)


def city_of(tzname: str) -> str:
    return tzname.split("/")[-1].replace("_", " ")


def label(loc: dict) -> str:
    z = loc["tz"]
    return f"{loc['city'] or city_of(z.key)} ({z.key}, {gap(z)})"
