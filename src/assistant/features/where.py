"""Where is the user? Timeline of their locations, entirely passive (nothing to do on the iPhone).

Sources (table `locations`, one row = "from this moment, they are in this time zone"):
- automatic switch: flights/trains/buses taken from emails (arrival), hotels (arrival), time zone sent by the Siri
  Shortcut, what they say ("I'm in Paris until Sunday": priority window), "back home" / "still there";
- hints, confirmed by button: an event they created themselves in Google Calendar in another country's time,
  payments in a foreign currency (country guessed by Haiku from the merchants).
With no row: home (settings.TZ, settings.HOME_CITY). No GPS coordinates: city, country, time zone.

Storage stays in home time (Google all-day events, sync, bank statements); what they see or dictate follows their
position: today's date, 08:00 review, night silence, reminders, calendar display, dictated times.
"""
import json
import logging
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from .. import clock, db
from ..channels.base import Button, Click, Command, Message, kb, notify
from ..connectors.gcal import client as gcal
from ..i18n import t
from ..llm import costs, tasks
from ..settings import settings
from . import reminders

log = logging.getLogger(__name__)

TRAVEL = ("flight", "train", "bus")
STALE_DAYS = 10          # abroad with no new signal since: we ask whether they are back

# reading the current location: clock.py (low layer); names kept here for the feature's callers
at, tz, now, today, local, gap, city_of, label = (clock.at, clock.tz, clock.now, clock.today, clock.local, clock.gap,
                                                  clock.city_of, clock.label)
invalidate, _offset = clock.invalidate, clock.offset


# --- signal collection --------------------------------------------------------------------------------
def _upsert(c, ref, starts_at, tzname, city, country, source, status="active", ends_at=None, note=None):
    ZoneInfo(tzname)
    db.locations.upsert(c, ref, starts_at=starts_at, tz=tzname, city=city, country=country, source=source,
                        status=status, ends_at=ends_at, note=note)


def _from_mails(c, budget: int = 10):
    """Flights/trains/buses (arrival) and hotels taken from emails. Time zones by Haiku, once (reminders._place)."""
    rows = db.events.of_kinds_latest_first(c, list(TRAVEL) + ["hotel"])
    for e in rows:
        ref = f"events:{e['id']}"
        if e["status"] == "cancelled":
            db.locations.reject_ref(c, ref, note="event cancelled")
            continue
        if e["place_v"] < reminders.PLACE_V or not e["tz"] or (e["place_of"] or "") != (e["location"] or ""):
            if budget <= 0:
                continue
            budget -= 1
            e = reminders._place(c, e)
            if e is None:
                continue
        try:
            if e["kind"] == "hotel":
                start = e["starts_at"] if e["has_time"] else datetime.combine(e["starts_at"].date(), time(15))
                _upsert(c, ref, start.replace(tzinfo=ZoneInfo(e["tz"])), e["tz"], e["city"], None, "hotel",
                        note=e["title"])
            elif e["arrival_tz"]:
                # arrival time, local to the arrival place
                start = (e["ends_at"].replace(tzinfo=ZoneInfo(e["arrival_tz"])) if e["ends_at"]
                         else reminders._abs(e))
                _upsert(c, ref, start, e["arrival_tz"], e["city"], None, "trip", note=e["title"])
        except Exception:
            log.exception("location of event %s", e["id"])


def _ask(c, row: dict, text: str):
    notify(Message(text, kb([(t("✅ Yes"), f"ly:{row['id']}"), (t("✖️ No"), f"ln:{row['id']}")])))


def _from_calendar(c, now: datetime):
    """Hint: an event they created themselves, in another time zone, with a location, within 14 days."""
    if not gcal.connected():
        return
    for e in db.gcal.own_located_with_tz_between(c, start=now, end=now + timedelta(days=14)):
        try:
            z = ZoneInfo(e["tz"])
        except Exception:
            continue
        if reminders.ONLINE.search(e["location"]) or _offset(z, e["starts_at"]) == _offset(tz(e["starts_at"]), e["starts_at"]):
            continue
        ref = f"gcal:{e['calendar_id']}:{e['event_id']}"
        if db.locations.exists_ref(c, ref):
            continue
        # a single hint per day and per time zone
        if db.locations.agenda_hint_on(c, e["tz"], e["starts_at"]):
            continue
        row = db.locations.propose_from_agenda(c, ref, starts_at=e["starts_at"] - timedelta(hours=2), tz=e["tz"], city=city_of(e["tz"]),
                                               note=e["summary"])
        when = e["starts_at"].astimezone(z)
        _ask(c, row, t("📍 You put “{summary}” ({location}) on {day} at {hour}, {city} time ({gap}).\n"
                       "Will you be there? I would then switch your reminders and your review to local time.",
                       summary=e["summary"], location=e["location"][:80], day=f"{when:%d/%m}", hour=f"{when:%H:%M}",
                       city=city_of(e["tz"]), gap=gap(z, e["starts_at"])))


def _from_bank(c, now: datetime):
    """Hint: foreign currency payments in the last 3 days while we think they are at home (or elsewhere)."""
    rows = db.bank.foreign_spending_days(c, now.date() - timedelta(days=3))
    # days already examined (once each), kept 10 days
    keep = (now.date() - timedelta(days=10)).isoformat()
    seen = [d for d in json.loads(db.job_state.get(c, "where", key="bank_days", default="[]")) if d >= keep]
    for r in rows:
        day = r["day"].isoformat()
        if day in seen:
            continue
        seen.append(day)
        db.job_state.put(c, "where", key="bank_days", value=json.dumps(sorted(seen)))
        noon = datetime.combine(r["day"], time(12), tzinfo=settings.TZ)
        names = [n for n in r["names"] if n][:15]
        try:
            g = tasks.guess_place(names)
            z = ZoneInfo(g.tz)
        except Exception as ex:
            if costs.transient(ex):  # retried on the next run
                seen.remove(day)
                db.job_state.put(c, "where", key="bank_days", value=json.dumps(sorted(seen)))
            log.warning("country of the payments of %s: %s", r["day"], ex)
            continue
        if not g.sure or _offset(z, noon) == _offset(tz(noon), noon):
            continue
        row = db.locations.propose_from_bank(c, f"bank:{r['day']}", starts_at=datetime.combine(r["day"], time(0), tzinfo=z), tz=g.tz,
                                             city=g.city, country=g.country, note=", ".join(names[:5]))
        if row:
            place = (t("in {city}", city=g.city) if g.city
                     else t("in {country}", country=g.country or city_of(g.tz)))
            _ask(c, row, t("💳 Foreign currency payments on {day} ({names}): are you {place}? I would switch to "
                           "local time ({tz}, {gap}).",
                           day=f"{r['day']:%d/%m}", names=", ".join(names[:4]), place=place, tz=g.tz, gap=gap(z)))


def _stale(c, now: datetime):
    """Abroad with no news for 10 days and no trip planned: we ask (once)."""
    cur = at(now)
    if cur["id"] is None or _offset(cur["tz"], now) == _offset(settings.TZ, now) or cur["ends_at"]:
        return
    last = db.locations.last_start_before(c, now)
    soon = db.locations.any_active_between(c, start=now, end=now + timedelta(days=30))
    pay = db.bank.any_foreign_since(c, now.date() - timedelta(days=STALE_DAYS))
    if soon or pay or not last or now - last < timedelta(days=STALE_DAYS):
        return
    if not db.locations.mark_stale_asked(c, cur["id"]):
        return  # already asked for this location
    notify(Message(t("📍 I still think you are in {place}, with no news since {day}. Is that still the case?",
                     place=label(cur), day=f"{last.astimezone(cur['tz']):%d/%m}"),
                   kb([(t("🏠 Back in {city}", city=settings.HOME_CITY), "lr:0"),
                       (t("📍 Still there"), f"lk:{cur['id']}")])))


def _changed(c, now: datetime):
    """Message when the time zone changes (once per change)."""
    cur = at(now)
    state = json.dumps({"tz": cur["tz"].key, "city": cur["city"]})
    old = db.job_state.get(c, "where", key="current")
    db.job_state.put(c, "where", key="current", value=state)
    if old is None:
        return
    o = json.loads(old)
    if _offset(ZoneInfo(o["tz"]), now) == _offset(cur["tz"], now):
        return
    if _offset(cur["tz"], now) == _offset(settings.TZ, now):
        notify(Message(t("🏠 Back in {city}: switching back to {country} time.",
                         city=settings.HOME_CITY, country=settings.HOME_COUNTRY)))
    else:
        notify(Message(t("🛬 You are in {place}: switching to local time (review at {hour:02d}:00, night silence, "
                         "reminders). If that's wrong, tell me.", place=label(cur), hour=settings.REVIEW_HOUR)))


def tick(now: datetime | None = None):
    now = now or datetime.now(UTC)
    with db.conn() as c:
        _from_mails(c)
        invalidate()
        _from_calendar(c, now)
        try:
            _from_bank(c, now)
        except Exception:
            log.exception("bank hints")
        _stale(c, now)
        _changed(c, now)


# --- answers and statements -----------------------------------------------------------------------------
def answer(rid: int, yes: bool) -> str:
    with db.conn() as c:
        r = db.locations.answer(c, rid, yes)
    invalidate()
    if not r:
        return t("already handled")
    return t("noted: {city}", city=r["city"] or city_of(r["tz"])) if yes else t("ok, I'll ignore it")


def back_home(now: datetime | None = None) -> str:
    now = now or datetime.now(UTC)
    with db.conn() as c:
        _upsert(c, f"return:{now.isoformat()}", now, settings.TZ.key, settings.HOME_CITY, settings.HOME_COUNTRY, "return")
    invalidate()
    return t("welcome to {city}", city=settings.HOME_CITY)


def still_there(rid: int, now: datetime | None = None) -> str:
    now = now or datetime.now(UTC)
    with db.conn() as c:
        r = db.locations.get(c, rid)
        if r:
            _upsert(c, f"user:{now.isoformat()}", now, r["tz"], r["city"], r["country"], "user",
                    note="still there")
    invalidate()
    return t("noted, I won't ask again for 10 days")


def declare(city: str, tzname: str | None, start: str | None, end: str | None) -> str:
    """"I'm in Paris until Sunday" (conversation action)."""
    if not tzname:
        raise ValueError(t("unknown time zone for the place"))
    z = ZoneInfo(tzname)

    def parse(v: str, end: bool = False) -> datetime:
        if len(v) <= 10:  # date only: from midnight, until the next midnight (last day included)
            return datetime.combine(date.fromisoformat(v) + timedelta(days=1 if end else 0), time(0), tzinfo=z)
        return datetime.fromisoformat(v).replace(tzinfo=z)

    s = parse(start) if start else datetime.now(UTC)
    e = parse(end, True) if end else None
    if e and e <= s:
        raise ValueError(t("the end is before the start"))
    with db.conn() as c:
        _upsert(c, f"user:{datetime.now(UTC).isoformat()}", s, tzname, city, None, "user",
                ends_at=e)
    invalidate()
    span = ""
    if start or e:
        span = t(" from {day}", day=f"{s.astimezone(z):%d/%m}")
        if e:
            span += t(" to {day}", day=f"{(e - timedelta(seconds=1)).astimezone(z):%d/%m}")
    return t("📍 Noted: {city} ({tz}, {gap}){span}.", city=city, tz=tzname, gap=gap(z, s), span=span)


def report(tzname: str, city: str | None = None) -> None:
    """Time zone sent by the Siri Shortcut: switch if it differs from the one we believe."""
    try:
        z = ZoneInfo(tzname)
    except Exception:
        return
    now = datetime.now(UTC)
    if _offset(z, now) == _offset(tz(now), now):
        return
    with db.conn() as c:
        _upsert(c, f"siri:{now.isoformat()}", now, tzname, city or city_of(tzname), None, "siri")
    invalidate()


# --- display --------------------------------------------------------------------------------------------
def source_label(src: str) -> str:
    """How a location's source is shown (`locations.source` values are database values)."""
    return {"trip": t("flight/train"), "hotel": t("hotel"), "siri": "Siri", "user": t("you"),
            "return": t("back home"), "calendar": t("calendar"), "bank": t("payments"), "home": t("home")}.get(src, src)


def context_line() -> str:
    cur = at()
    nxt = [r for r in clock.rows() if r["starts_at"] > datetime.now(UTC)][:3]
    s = (f"User's current location: {label(cur)} — source: {source_label(cur['source'])}. "
         "The times they give and the ones you give them are in the local time of where they are (or will be).")
    if nxt:
        s += "\nNext planned changes: " + "; ".join(
            f"{r['starts_at'].astimezone(ZoneInfo(r['tz'])):%d/%m %H:%M} {r['city'] or city_of(r['tz'])} ({r['tz']})"
            for r in nxt)
    return s


def listing() -> str:
    now = datetime.now(UTC)
    cur = at(now)
    with db.conn() as c:
        rows = db.locations.active_between(c, start=now - timedelta(days=60), end=now + timedelta(days=90))
    lines = [f"{'→ ' if r['starts_at'] > now else ''}{r['starts_at'].astimezone(ZoneInfo(r['tz'])):%d/%m %H:%M} "
             f"{r['city'] or city_of(r['tz'])} ({r['tz']}) — {source_label(r['source'])}"
             + (t(" until {day}", day=f"{(r['ends_at'] - timedelta(seconds=1)).astimezone(ZoneInfo(r['tz'])):%d/%m}")
                if r["ends_at"] else "")
             for r in rows]
    return (t("📍 Right now: {place} (source: {source}).", place=label(cur), source=source_label(cur["source"])) + "\n"
            + ("\n" + t("Last 60 days and upcoming:") + "\n" + "\n".join(lines) if lines
               else "\n" + t("No known trip."))
            + "\n\n" + t("I work it out from the flights and hotels in your emails; tell me “I'm in … until …” if "
                         "I'm wrong."))


# --- commands and buttons (full list: features/commands.py; the channel routes) ----------------------------
def _cmd_lieu(args: list[str]) -> None:
    notify(Message(listing()))


def _place_button(click: Click, action: str, n: int) -> None:
    """ly: / ln: location hint confirmed or not; lr: back home; lk: still there."""
    label = (answer(n, action == "ly") if action in ("ly", "ln") else
             back_home() if action == "lr" else still_there(n))
    click.ack(label[:190])
    click.close(label)


COMMANDS = (Command(("/location", "/lieu"), _cmd_lieu, lambda: t("Where I think you are")),)
BUTTONS = (Button(("ly", "ln", "lr", "lk"), _place_button),)
