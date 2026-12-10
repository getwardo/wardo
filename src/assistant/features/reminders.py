"""Proactive reminders: the assistant warns without being asked.

- eve of a departure (flight, train, bus taken from emails) at 18:00: time, terminal, seat, ticket attached, weather
  at arrival;
- 3 h before a flight (text only, no LLM), with the live status (delay, terminal, gate: connectors/flights);
- opening of a flight's online check-in (usually 24 h before, depending on the airline: CHECKIN_HOURS);
- 2 h before an in-person appointment (Google Calendar or email: with a location, not recurring): address, Maps link,
  documents to bring found in the emails;
- reminders asked for in conversation ("remind me Thursday at 2 pm to call the notary");
- in the 08:00 review (SQL only): birthdays today and in 7 days, deadlines today and tomorrow.

Table `reminders`: one reminder per (kind, event, start time) -> sent only once; if the time changes, a new reminder
(the old one is cancelled when due). Night silence (settings.QUIET_*): an automatic reminder falling at night goes out
at the end of the silence (or without sound if that would be too late). At most settings.REMINDERS_PER_DAY automatic
reminders per day, the next ones are grouped in one message. Haiku prepares the text; if the API is down, a plain
text goes out anyway.
"""
import logging
import re
import urllib.parse
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from .. import clock, db
from ..channels.base import Button, Click, Command, Message, Urgency, deliver, is_quiet, kb, notify
from ..connectors.flights import client as flights
from ..connectors.gcal import client as gcal
from ..connectors.weather import client as weather_api
from ..i18n import t
from ..llm import costs, tasks
from ..settings import settings
from .agenda import fmt_event
from .conversation import tools

log = logging.getLogger(__name__)

TRAVEL = ("flight", "train", "bus")
RDV_KINDS = ("appointment", "show", "other")
HORIZON = timedelta(days=3)
ONLINE = re.compile(r"https?://|meet\.google|zoom\.us|teams\.microsoft|webex|whereby|visio", re.I)
WEEKDAYS = clock.WEEKDAYS
# Online check-in opening, in hours before departure, by the airline's IATA code (24 h otherwise).
# Approximate: airlines change their rules; fix here if needed.
CHECKIN_HOURS = {"AF": 30, "KL": 30, "LH": 23, "LX": 23, "OS": 23, "SN": 23, "EK": 48, "QR": 48}
CHECKIN_DONE = re.compile(r"enregistrement (en ligne )?(effectu|fait|termin)|checked.in|carte d.embarquement|boarding pass", re.I)


def _now(now: datetime | None = None) -> datetime:
    now = now or datetime.now(settings.TZ)
    return now.astimezone(clock.tz(now))  # local time where they are


def _quiet_end(dt: datetime) -> datetime:
    """End of the next silence period (or the current one), local time where they are."""
    end = clock.parse_hm(settings.QUIET_END)
    z = clock.tz(dt)
    dt = dt.astimezone(z)
    d = dt.date() if dt.time() < end else dt.date() + timedelta(days=1)
    return datetime.combine(d, end, tzinfo=z)


def _shift(dt: datetime) -> datetime:
    return _quiet_end(dt) if is_quiet(dt) else dt


def _hhmm(dt: datetime) -> str:
    dt = dt.astimezone(clock.tz(dt))
    return f"{WEEKDAYS[dt.weekday()]} {dt:%d/%m %H:%M}"


# --- events taken from emails: local time of the place -> absolute time ------------------------
PLACE_V = 2  # 2: + arrival time zone (location while travelling)


def _place(c, e: dict) -> dict | None:
    """Time zone and city of an event taken from an email (Haiku, once per place). None: try again later."""
    where = e["location"] or ""
    if e["tz"] and (e["place_of"] or "") == where and e["place_v"] >= PLACE_V:
        return e
    try:
        p = tasks.place(e)
        tz = p.tz
        ZoneInfo(tz)
    except Exception as ex:
        if costs.transient(ex):
            log.warning("time zone of event %s: %s (retried on the next run)", e["id"], ex)
            return None
        log.warning("time zone of event %s not found (%s): %s", e["id"], ex, settings.TZ.key)
        tz, p = settings.TZ.key, None
    city = p.city if p else None
    arrival = p.arrival_tz if p and e["kind"] in TRAVEL else None
    try:
        ZoneInfo(arrival) if arrival else None
    except Exception:
        arrival = None
    db.events.set_place(c, e["id"], tz=tz, city=city, arrival_tz=arrival, place_of=where, place_v=PLACE_V)
    return {**e, "tz": tz, "city": city, "arrival_tz": arrival, "place_of": where, "place_v": PLACE_V}


def checkin_hours(e: dict) -> int:
    ident = flights.ident_of(e) or ""
    return CHECKIN_HOURS.get(ident[:2], 24)


def _abs(e: dict) -> datetime:
    return e["starts_at"].replace(tzinfo=ZoneInfo(e["tz"] or settings.TZ.key))


def _add(c, kind: str, src: str, src_id: int, start: datetime, due: datetime, expires: datetime, now: datetime):
    if due >= expires or now >= expires:
        return
    db.reminders.add_auto(c, f"{kind}:{src}:{src_id}:{start.isoformat()}", kind=kind, src=src, src_id=src_id,
                          starts_at=start, due_at=due, expires_at=expires)


def _is_travel(c, start: datetime, summary: str) -> bool:
    """Is the Google event a flight/train/bus already taken from the emails (e.g. flight added by Gmail)? The
    departure has its own reminders: no duplicate "appointment" reminder."""
    for e in db.events.active_of_kinds_between(c, list(TRAVEL), start=(start - timedelta(hours=20)).replace(tzinfo=None),
                                               end=(start + timedelta(hours=20)).replace(tzinfo=None)):
        d = abs(_abs(e) - start)
        if d <= timedelta(minutes=20) or (d <= timedelta(hours=6) and gcal._words(summary) & gcal._words(e["title"])):
            return True
    return False


def plan(c, now: datetime | None = None) -> None:
    """Creates the reminders for the events of the next 3 days (idempotent)."""
    now = _now(now)
    lo, hi = (now - timedelta(days=1)).replace(tzinfo=None), (now + HORIZON + timedelta(days=1)).replace(tzinfo=None)
    gc_on = gcal.connected()
    for e in db.events.active_between(c, start=lo, end=hi):
        travel = e["kind"] in TRAVEL
        rdv = e["kind"] in RDV_KINDS and e["has_time"] and e["location"]
        if not (travel or rdv):
            continue
        if rdv and gc_on and (e["gcal_id"] or gcal.has_similar(c, e["starts_at"], False, e["title"])):
            continue  # already in Google Calendar: the Google event gives the reminder
        e = _place(c, e)
        if e is None:
            continue
        start = _abs(e)
        if not now - timedelta(hours=1) < start < now + HORIZON:
            continue
        if travel:
            eve = clock.local(datetime.combine(e["starts_at"].date() - timedelta(days=1), time(settings.DEPART_EVE_HOUR)))
            _add(c, "departure_eve", "events", e["id"], start, eve,
                 start - timedelta(hours=3) if e["has_time"] else start, now)
            # morning flight: the 3 h reminder would fall at night, the eve is enough; night flight: they are up
            if e["kind"] == "flight" and e["has_time"] and (is_quiet(start) or not is_quiet(start - timedelta(hours=3))):
                _add(c, "departure_3h", "events", e["id"], start, start - timedelta(hours=3), start - timedelta(hours=1), now)
            if e["kind"] == "flight" and e["has_time"] and not CHECKIN_DONE.search(e["details"] or ""):
                _add(c, "checkin", "events", e["id"], start, _shift(start - timedelta(hours=checkin_hours(e))),
                     start - timedelta(hours=3), now)
        else:
            _add(c, "appointment", "events", e["id"], start, _shift(start - timedelta(minutes=settings.RDV_BEFORE_MIN)),
                 start - timedelta(minutes=30), now)
    if not gc_on:
        return
    for e in db.gcal.writable_located_between(c, start=now, end=now + HORIZON):
        if ONLINE.search(e["location"]) or _is_travel(c, e["starts_at"], e["summary"]):
            continue
        start = e["starts_at"]
        _add(c, "appointment", "gcal", e["id"], start, _shift(start - timedelta(minutes=settings.RDV_BEFORE_MIN)),
             start - timedelta(minutes=30), now)


# --- sending ----------------------------------------------------------------------------------------
def _source(c, r: dict) -> dict | None:
    """The reminder's event, if it still stands (not cancelled, moved or declined)."""
    if r["src"] == "events":
        e = db.events.get(c, r["src_id"])
        if not e or e["status"] == "cancelled" or _abs(e) != r["starts_at"]:
            return None
        return e
    e = db.gcal.selected_event(c, r["src_id"])
    if not e or e["my_response"] == "declined" or e["starts_at"] != r["starts_at"]:
        return None
    return e


def weather(city: str | None, day: date, days: int = 3) -> str | None:
    """Forecast at arrival (weather connector)."""
    return weather_api.forecast(city, day, days)


def _maps(location: str) -> str:
    return "https://www.google.com/maps/search/?api=1&query=" + urllib.parse.quote(location)


def _event_text(r: dict, e: dict) -> tuple[str, str]:
    """(short line, full description) of the event. The full description is for the model."""
    if r["src"] == "events":
        when = f"{e['starts_at']:%H:%M}" if e["has_time"] else ""
        if e["tz"] and e["has_time"]:
            when += f" local time ({e['tz']}) = {_hhmm(r['starts_at'])} where they are"
        short = fmt_event(e)
        here = clock.at(r["starts_at"] - timedelta(hours=3))  # where they are before the departure
        if e["tz"] and e["has_time"] and r["starts_at"].astimezone(ZoneInfo(e["tz"])).utcoffset() != \
                r["starts_at"].astimezone(here["tz"]).utcoffset():
            short += t(" — local time, i.e. {hour} in {place}", hour=f"{r['starts_at'].astimezone(here['tz']):%H:%M}",
                       place=here["city"] or t("your time"))
        full = short + (f"\nTime: {when}" if when else "") + (f"\nDetails: {e['details']}" if e["details"] else "")
        return short, full
    short = gcal.fmt(e)
    full = short + (f"\nWith: {e['attendees'][:300]}" if e["attendees"] else "") + \
        (f"\nDescription: {e['description'][:1500]}" if e["description"] else "")
    return short, full


def _extra(c, r: dict, e: dict) -> str:
    """Hints for Haiku: attachments of the source email, other parts of the trip."""
    parts = []
    if r["src"] == "events" and e["message_id"]:
        docs = db.documents.attachments_of_message(c, e["message_id"])
        m = db.messages.summary_line(c, e["message_id"])
        if m:
            parts.append(f"Source email: gm_msgid={m['gm_msgid']} “{m['subject']}” from {m['from_name']}")
        if docs:
            parts.append("Attachments of this email:\n" + "\n".join(
                f"- document_id={d['id']} “{d['filename']}”: {(d['summary'] or '')[:200]}" for d in docs))
    if r["kind"] == "departure_eve":
        near = db.events.active_near(c, exclude_id=r["src_id"], start=e["starts_at"] - timedelta(days=1),
                                     end=e["starts_at"] + timedelta(days=7))
        if near:
            parts.append("Other parts of the trip (taken from the emails):\n" + "\n".join(
                fmt_event(x) + (f" — {x['details']}" if x["details"] else "") for x in near[:10]))
    return "\n\n".join(parts)


def _day_word(r: dict, now: datetime) -> str:
    d = r["starts_at"].astimezone(now.tzinfo).date()
    if d == now.date():
        return t("today")
    return t("tomorrow") if d == now.date() + timedelta(days=1) else t("on {day}", day=f"{d:%d/%m}")


def _basic(r: dict, short: str, e: dict, now: datetime) -> str:
    if r["kind"] == "departure_eve":
        return t("🧳 Departure {when}: {event}", when=_day_word(r, now), event=short) + \
            (f"\n{e['details']}" if e.get("details") else "")
    if r["kind"] == "departure_3h":
        return t("✈️ Departure in 3 h: {event}", event=short) + (f"\n{e['details']}" if e.get("details") else "") + \
            "\n" + t("Time to leave for the airport.")
    if r["kind"] == "checkin":
        return (t("🛂 Online check-in should be open (usually {hours} h before): {event}",
                  hours=checkin_hours(e) if e else 24, event=short)
                + ("\n" + t("Reference: {reference}", reference=e["reference"]) if e and e.get("reference") else "")
                + "\n" + t("Name: {name}\n(airline website or app)", name=settings.OWNER_NAME))
    return t("📅 In {hours} h: {event}", hours=settings.RDV_BEFORE_MIN // 60, event=short)


def _compose(c, r: dict, e: dict, now: datetime) -> tuple[str, list[int]]:
    short, full = _event_text(r, e)
    text, docs = _basic(r, short, e, now), []
    if r["kind"] in ("departure_eve", "appointment"):
        label = f"departure {_day_word(r, now)}" if r["kind"] == "departure_eve" else \
            f"appointment in {round((r['starts_at'] - now).total_seconds() / 3600, 1)} h"
        try:
            note = tasks.reminder_note(label, full, _extra(c, r, e), f"{now:%A %Y-%m-%d %H:%M}",
                                       tool_defs=tools.read_only(), run_tool=tools.run)
            text = ("🧳 " if r["kind"] == "departure_eve" else "📅 ") + note.text.strip()
            if short not in text:
                text = f"{text}\n\n{short}"
            docs = note.document_ids[:2]
        except Exception as ex:  # API down: the reminder goes out anyway, plain
            log.warning("reminder %s without Haiku: %s", r["id"], ex)
    if r["kind"] == "appointment" and e.get("location"):
        text += f"\n📍 {e['location']}\n{_maps(e['location'])}"
    if r["kind"] in ("departure_eve", "departure_3h", "checkin") and r["src"] == "events" and e.get("kind") == "flight":
        live = flights.status_line(e)
        if live:
            text += "\n\n" + t("Live: {status}", status=live)
    if r["kind"] == "departure_eve" and r["src"] == "events":
        w = weather(e.get("city"), e["starts_at"].date())
        if w:
            text += f"\n\n{w}"
    return text, docs


def _send_docs(ids: list[int]):
    for d in ids:
        try:
            log.info("reminder: attachment %s", tools.send_attachment(None, "", document_id=d))
        except Exception:
            log.exception("attachment %s of the reminder", d)


def _mark(c, r, status, note=None, mid=None):
    db.reminders.mark(c, r["id"], status=status, note=note, tg_message_id=mid)


def send_due(c, now: datetime | None = None) -> int:
    now = _now(now)
    day0 = datetime.combine(now.date(), time(), tzinfo=now.tzinfo)
    sent_today = db.reminders.auto_sent_since(c, day0)
    overflow, n = [], 0
    for r in db.reminders.due(c, now):
        if r["kind"] == "request":
            late = now - r["due_at"] > timedelta(minutes=15)
            # requested reminder: always with sound, even at night
            text = t("⏰ Reminder: {text}", text=r["text"])
            if late:
                text += "\n" + t("(due {when})", when=_hhmm(r["due_at"]))
            mid = notify(Message(text, kb([("💤 1 h", f"rs:{r['id']}"), ("✅ OK", f"rk:{r['id']}")])), Urgency.URGENT)
            _mark(c, r, "sent", mid=mid)
            n += 1
            continue
        if r["expires_at"] and now > r["expires_at"]:
            _mark(c, r, "skipped", "too late")
            continue
        e = _source(c, r)
        if e is None:
            _mark(c, r, "cancelled", "event cancelled, moved or declined")
            continue
        if is_quiet(now) and not (r["expires_at"] and r["expires_at"] <= _quiet_end(now)):
            continue  # waits for the end of the silence (otherwise it goes out without sound)
        if sent_today >= settings.REMINDERS_PER_DAY:
            overflow.append((r, e))
            continue
        text, docs = _compose(c, r, e, now)
        # 3 h before a flight: always with sound (night flight); the others: no sound at night
        mid = notify(Message(text), Urgency.URGENT if r["kind"] == "departure_3h" else Urgency.NORMAL)
        _send_docs(docs)
        _mark(c, r, "sent", mid=mid)
        sent_today += 1
        n += 1
    if overflow:
        lines = [_basic(r, _event_text(r, e)[0], {}, now) for r, e in overflow]
        mid = notify(Message(t("🔔 Other reminders:") + "\n" + "\n".join(f"• {x}" for x in lines)))
        for r, _ in overflow:
            _mark(c, r, "sent", "grouped", mid)
        n += len(overflow)
    return n


def tick(now: datetime | None = None) -> int:
    with db.conn() as c:
        plan(c, now)
        return send_due(c, now)


# --- requested reminders ---------------------------------------------------------------------------
def parse_when(s: str | None, now: datetime | None = None) -> datetime | None:
    """'YYYY-MM-DDTHH:MM' (local time) or 'YYYY-MM-DD' (09:00)."""
    if not s:
        return None
    try:
        if len(s) <= 10:
            return clock.local(datetime.combine(date.fromisoformat(s), time(9)))
        return clock.local(datetime.fromisoformat(s))  # local time of the place where they will be
    except ValueError:
        return None


def add_request(text: str, when: str | None, now: datetime | None = None) -> str:
    now = _now(now)
    due = parse_when(when, now)
    if due is None:
        raise ValueError(t("unreadable reminder time: {when!r}", when=when))
    if due < now - timedelta(minutes=1):
        raise ValueError(t("{when} has already passed", when=_hhmm(due)))
    with db.conn() as c:
        rid = db.reminders.add_request(c, text, due)
    return t("⏰ Reminder #{id} set: {when} — {text}", id=rid, when=_hhmm(due), text=text)


def cancel_request(rid: int) -> str:
    with db.conn() as c:
        r = db.reminders.cancel_request(c, rid)
    return t("🗑 Reminder cancelled: {text}", text=r["text"]) if r else t("No pending reminder #{id}.", id=rid)


def snooze(rid: int, minutes: int = 60) -> str:
    with db.conn() as c:
        r = db.reminders.get(c, rid)
        if not r:
            return t("Unknown reminder")
        due = _now() + timedelta(minutes=minutes)
        db.reminders.add_request(c, r["text"], due)
    return t("I'll remind you at {hour}", hour=f"{due:%H:%M}")


def pending_requests(c) -> list[dict]:
    return db.reminders.pending_requests(c)


def context_lines(c) -> str:
    rows = pending_requests(c)
    return "Scheduled reminders (asked for by the user):\n" + ("\n".join(
        f"- reminder_id={r['id']} {_hhmm(r['due_at'])}: {r['text']}" for r in rows) or "(none)")


def listing() -> list[Message]:
    """/reminders: requested reminders (with a button to cancel) and planned automatic reminders."""
    with db.conn() as c:
        plan(c)
        mine = pending_requests(c)
        auto = db.reminders.pending_auto(c)
        out = [Message(f"⏰ {_hhmm(r['due_at'])} — {r['text']}", kb([(t("🗑 Cancel"), f"rx:{r['id']}")]))
               for r in mine[:20]]
        lines = []
        for r in auto[:20]:
            e = _source(c, r)
            if e:
                label = {"departure_eve": t("eve of departure"), "departure_3h": t("3 h before"),
                         "appointment": t("before the appointment"), "checkin": t("check-in")}.get(r["kind"], r["kind"])
                lines.append(f"• {_hhmm(r['due_at'])} ({label}) : {_event_text(r, e)[0]}")
    head = (t("{n} requested reminder(s).", n=len(mine)) if mine
            else t("No requested reminder (tell me “remind me…”)."))
    head += ("\n\n" + t("Planned automatic reminders (3 days):") + "\n" + "\n".join(lines)) if lines else \
        "\n" + t("No automatic reminder in the next 3 days (departures, appointments with a location).")
    head += "\n\n" + t("Night silence {start}–{end}; birthdays and deadlines: 08:00 review.",
                       start=settings.QUIET_START, end=settings.QUIET_END)
    return [Message(head)] + out


# --- morning review (SQL only) ----------------------------------------------------------------------
BDAY = re.compile(r"\s*[-–]\s*anniversaire\s*$|'s birthday\s*$|^anniversaire( de| d')?\s*", re.I)


def birthdays(c, d: date) -> list[str]:
    if not gcal.connected():
        return []
    out = []
    for offset, label in ((0, t("today")), (7, None)):
        day = d + timedelta(days=offset)  # all-day event: stored at midnight home time
        rows = db.gcal.birthdays_on(c, settings.TZ.key, day)
        names = sorted({BDAY.sub("", r["summary"]).strip() or r["summary"] for r in rows})
        if names:
            when = label or t("in 7 days ({day})", day=f"{WEEKDAYS[day.weekday()]} {day:%d/%m}")
            out.append(t("🎂 Birthday {when}: {names}", when=when, names=", ".join(names)))
    return out


def deadlines(c, d: date) -> list[str]:
    word = {d: t("today"), d + timedelta(days=1): t("tomorrow")}
    rows = [(x["expected_by"], x["title"])
            for x in db.topics.awake_expected_between(c, day=d, start=d, end=d + timedelta(days=1))]
    rows += [(x["due"], x["text"]) for x in db.todos.open_due_between(c, start=d, end=d + timedelta(days=1))]
    return [f"• {title} ({word[due]})" for due, title in rows]


def morning_lines(c, d: date) -> str | None:
    parts = birthdays(c, d)
    dl = deadlines(c, d)
    if dl:
        parts.append(t("⏰ Deadlines:") + "\n" + "\n".join(dl))
    here = clock.tz()
    day0 = datetime.combine(d, time(), tzinfo=here)
    mine = [r for r in pending_requests(c) if r["due_at"] < day0 + timedelta(days=1)]
    if mine:
        parts.append(t("⏰ Today's reminders:") + "\n" + "\n".join(f"• {r['due_at'].astimezone(here):%H:%M} {r['text']}"
                                                         for r in mine))
    return "\n\n".join(parts) or None


# --- commands and buttons (full list: features/commands.py; the channel routes) ----------------------------
def _cmd_rappels(args: list[str]) -> None:
    deliver(listing())


def _reminder_button(click: Click, action: str, n: int) -> None:
    """rs: remind again in 1 h; rx: cancel a requested reminder; rk: seen."""
    if action == "rs":
        label = snooze(n)
    elif action == "rx":
        label = cancel_request(n)
    else:
        label = "ok"
    click.ack(label[:190])
    click.close(label)


COMMANDS = (Command(("/reminders", "/rappels"), _cmd_rappels, lambda: t("Scheduled reminders")),)
BUTTONS = (Button(("rs", "rk", "rx"), _reminder_button),)
