"""Google Calendar: local copy of the events, writing on validation (authorization: connectors/google/oauth.py).

- Reading: all calendars shown in Google Calendar, from -2 years to +13 months, copied into gcal_events
  (the memory is ours). Incremental re-read (updatedMin) at each pass, full refresh of the upcoming window once
  a day (catches the occurrences of recurring events that enter the window).
- Writing: only through a proposal (gcal_proposals) that the user validates with a button.
- Events emitted (never a message): import done, new invitation, authorization withdrawn.
"""
import logging
import re
import unicodedata
from datetime import date, datetime, time, timedelta
from urllib.parse import quote
from zoneinfo import ZoneInfo

from ... import clock, db
from ...i18n import t
from ...settings import settings
from ..base import Alert, Emit
from ..google.oauth import GoogleError, Revoked, connected
from ..google.oauth import api as _api

log = logging.getLogger(__name__)

PAST_DAYS, FUTURE_DAYS = 730, 400
WEEKDAYS = clock.WEEKDAYS


# --- local copy -------------------------------------------------------------------------------
def _when(v: dict | None) -> tuple[datetime | None, bool]:
    if not v:
        return None, False
    if "dateTime" in v:
        d = datetime.fromisoformat(v["dateTime"])
        if d.tzinfo is None:  # Google normally gives the offset; otherwise, the event's time zone
            d = d.replace(tzinfo=ZoneInfo(v["timeZone"]) if v.get("timeZone") else settings.TZ)
        return d, False
    if "date" in v:
        return datetime.combine(date.fromisoformat(v["date"]), time(), tzinfo=settings.TZ), True
    return None, False


def _upsert(c, cal_id: str, ev: dict) -> tuple[dict | None, bool]:
    """Saves an event returned by the API; returns (row, new)."""
    if ev.get("status") == "cancelled":
        db.gcal.cancel_event(c, cal_id, event_id=ev["id"])
        return None, False
    start, all_day = _when(ev.get("start"))
    end, _ = _when(ev.get("end"))
    if start is None:
        return None, False
    me = next((a for a in ev.get("attendees", []) if a.get("self")), None)
    attendees = ", ".join(
        (a.get("displayName") or a.get("email", ""))
        + ("" if a.get("responseStatus") in (None, "accepted") else f" ({a['responseStatus']})")
        for a in ev.get("attendees", []) if not a.get("self") and not a.get("resource"))
    org = ev.get("organizer", {})
    row = db.gcal.upsert_event(
        c, cal_id, event_id=ev["id"], recurring_id=ev.get("recurringEventId"), ical_uid=ev.get("iCalUID"),
        summary=ev.get("summary") or t("(untitled)"), description=(ev.get("description") or "")[:20000] or None,
        location=ev.get("location"), starts_at=start, ends_at=end, all_day=all_day,
        tz=(ev.get("start") or {}).get("timeZone"), status=ev.get("status", "confirmed"),
        organizer=org.get("displayName") or org.get("email"), organizer_self=bool(org.get("self")),
        attendees=attendees or None, my_response=me.get("responseStatus") if me else None,
        html_link=ev.get("htmlLink"), updated=ev.get("updated"), raw=ev)
    return row, row["inserted"]


def _list(cal_id: str, **params):
    page = None
    while True:
        p = {"singleEvents": "true", "maxResults": 2500, **params}
        if page:
            p["pageToken"] = page
        data = _api("GET", f"/calendars/{quote(cal_id, safe='')}/events", p)
        yield from data.get("items", [])
        page = data.get("nextPageToken")
        if not page:
            return


def _iso(d: datetime) -> str:
    return d.astimezone(settings.TZ).isoformat()


def _calendars(c) -> list[dict]:
    items, page = [], None
    while True:
        data = _api("GET", "/users/me/calendarList", {"pageToken": page} if page else None)
        items += data.get("items", [])
        page = data.get("nextPageToken")
        if not page:
            break
    for cal in items:
        db.gcal.upsert_calendar(
            c, cal["id"], summary=cal.get("summaryOverride") or cal.get("summary"), is_primary=bool(cal.get("primary")),
            access_role=cal.get("accessRole"),
            # “Week numbers”: a display setting that the API presents as a calendar (noise)
            selected=bool(cal.get("selected") or cal.get("primary")) and "#weeknum@" not in cal["id"])
    ids = [cal["id"] for cal in items]
    db.gcal.unselect_others(c, ids)
    return db.gcal.selected_calendars(c)


def sync(emit: Emit) -> None:
    """One sync pass: ('gcal', 'imported'), then one ('gcal', 'invitation') per new invitation; ('gcal', 'revoked')
    if the authorization no longer works (once, sync suspended)."""
    if not connected():
        return
    with db.conn() as c:
        if db.sync_state.get(c, "google", key="revoked"):
            return
        try:
            invitations = _sync(c, emit)
        except Revoked as e:
            db.sync_state.put(c, "google", key="revoked", value="1")
            emit(Alert("gcal", "revoked", {"error": str(e)}))
            return
    for row in invitations:
        emit(Alert("gcal", "invitation", {"event": row}))


def _sync(c, emit: Emit | None = None) -> list[dict]:
    """Per calendar: read the changes (API), then one batch written in a transaction with its cursor
    (gcal_calendars.sync_cursor): a failure in the middle does not leave a cursor ahead of the events."""
    now = datetime.now(settings.TZ)
    window = {"timeMin": _iso(now - timedelta(days=PAST_DAYS)), "timeMax": _iso(now + timedelta(days=FUTURE_DAYS))}
    first_run = db.sync_state.get(c, "gcal", key="imported_at") is None
    full_day = db.sync_state.get(c, "gcal", key="full_day") != now.date().isoformat()
    invitations = []
    for cal in _calendars(c):
        last = cal["sync_cursor"]
        started = datetime.now(settings.TZ)
        changed, refresh, start = [], None, now - timedelta(days=2)
        if last is None:  # first import of this calendar
            changed = list(_list(cal["id"], **window))
        else:
            try:
                since = last - timedelta(minutes=5)
                changed = list(_list(cal["id"], updatedMin=_iso(since), showDeleted="true", **window))
            except GoogleError as e:
                if e.status != 410:  # 410: too old for updatedMin -> full re-read below
                    raise
                full_day = True
            if full_day:
                # refresh of the upcoming window: catches new occurrences and deletions
                refresh = list(_list(cal["id"], timeMin=_iso(start), timeMax=window["timeMax"]))
        with db.tx() as tx:
            for ev in changed:
                row, new = _upsert(tx, cal["id"], ev)
                if last is not None and new and row and _is_invitation(row, now):
                    invitations.append(row)
            if refresh is not None:
                for ev in refresh:
                    _upsert(tx, cal["id"], ev)
                db.gcal.cancel_missing(tx, cal["id"], start=start, end=window["timeMax"], seen_ids=[ev["id"] for ev in refresh])
            db.gcal.set_cursor(tx, cal["id"], started)
    if full_day:
        db.sync_state.put(c, "gcal", key="full_day", value=now.date().isoformat())
    if first_run:
        db.sync_state.put(c, "gcal", key="imported_at", value=now.isoformat())
        n = db.gcal.count_active_events(c)
        cals = db.gcal.count_selected_calendars(c)
        if emit:
            emit(Alert("gcal", "imported", {"events": n, "calendars": cals}))
    return invitations


def _is_invitation(row: dict, now: datetime) -> bool:
    return row["my_response"] == "needsAction" and not row["organizer_self"] and row["starts_at"] > now


# --- reading ----------------------------------------------------------------------------------
def fmt(e: dict, ids: bool = False) -> str:
    here = clock.tz()  # shown at the time of where the user is; all-day events: home date
    show = settings.TZ if e["all_day"] else here
    s = e["starts_at"].astimezone(show)
    end = e["ends_at"].astimezone(show) if e["ends_at"] else None
    if e["all_day"]:
        when = f"{WEEKDAYS[s.weekday()]} {s:%d/%m}"
        if end and (end - s).days > 1:
            last = end - timedelta(days=1)
            when += f" → {WEEKDAYS[last.weekday()]} {last:%d/%m}"
    else:
        when = f"{WEEKDAYS[s.weekday()]} {s:%d/%m %H:%M}"
        if end:
            when += f"–{end:%H:%M}" if end.date() == s.date() else f" → {WEEKDAYS[end.weekday()]} {end:%d/%m %H:%M}"
        if e["tz"]:  # event set in another time zone: its local time as well
            try:
                loc = e["starts_at"].astimezone(ZoneInfo(e["tz"]))
                if loc.utcoffset() != s.utcoffset():
                    when += t(" (local time {at:%H:%M} {tz})", at=loc, tz=e["tz"])
            except Exception:
                pass
    out = f"🗓 {when} — {e['summary']}"
    if e["location"]:
        out += f" ({e['location'][:80]})"
    if e["my_response"] == "needsAction":
        out += t(" [unanswered invitation]")
    elif e["my_response"] == "tentative":
        out += t(" [maybe]")
    elif e["my_response"] == "declined":
        out += t(" [declined]")
    if e["status"] == "cancelled":
        out = t("❌ CANCELLED · ") + out
    if ids:
        out += f" · gcal_id={e['id']}"
        if e["attendees"]:
            out += t(" · with: {attendees}", attendees=e["attendees"][:200])
        if e.get("cal_name") and not e.get("is_primary"):
            out += t(" · calendar “{name}”", name=e["cal_name"])
    return out


def between(c, start: datetime, end: datetime, limit: int = 200) -> list[dict]:
    return db.gcal.between(c, start=start, end=end, limit=limit)


def search(c, q: str, start: datetime | None, end: datetime | None, limit: int = 60) -> list[dict]:
    return db.gcal.search(c, q, start=start, end=end, limit=limit)


def _words(s: str) -> set[str]:
    s = unicodedata.normalize("NFKD", s.lower()).encode("ascii", "ignore").decode()
    return {w for w in re.findall(r"[a-z0-9]{4,}", s)}


def has_similar(c, start: datetime, all_day: bool, title: str) -> bool:
    """Is there already an equivalent event in Google Calendar (e.g. flight added by Gmail)?"""
    if start.tzinfo is None:
        start = start.replace(tzinfo=settings.TZ)
    span = timedelta(hours=12) if all_day else timedelta(hours=3)
    for e in between(c, start - span, start + span, 50):
        if not all_day and not e["all_day"] and abs(e["starts_at"] - start) <= timedelta(minutes=20):
            return True
        if _words(title) & _words(e["summary"]):
            return True
    return False


# --- writing on validation ----------------------------------------------------------------------
def _parse_local(s: str | None) -> tuple[datetime | None, bool]:
    if not s:
        return None, False
    s = s.strip()
    try:
        if len(s) <= 10:
            return datetime.combine(date.fromisoformat(s), time(), tzinfo=settings.TZ), True
        d = datetime.fromisoformat(s)
        return (d if d.tzinfo else clock.local(d)), False  # local time of where the user will be
    except ValueError:
        return None, False


def _gtime(d: datetime, all_day: bool) -> dict:
    if all_day:
        return {"date": d.date().isoformat()}
    z = clock.tz(d)
    return {"dateTime": d.astimezone(z).replace(tzinfo=None).isoformat(timespec="minutes") + ":00", "timeZone": z.key}


def _desc_when(start: datetime, end: datetime | None, all_day: bool) -> str:
    if all_day:
        s = f"{WEEKDAYS[start.weekday()]} {start:%d/%m/%Y}" + t(" (all day)")
        if end and (end - start).days > 1:
            last = end - timedelta(days=1)
            s += f" → {WEEKDAYS[last.weekday()]} {last:%d/%m}"
        return s
    return f"{WEEKDAYS[start.weekday()]} {start:%d/%m/%Y %H:%M}" + (f"–{end:%H:%M}" if end and end.date() == start.date() else
                                                              f" → {end:%d/%m %H:%M}" if end else "")


def prepare(op: str, gcal_id: int | None = None, title: str | None = None, start: str | None = None,
            end: str | None = None, location: str | None = None, description: str | None = None,
            source_event_id: int | None = None) -> tuple[int, str, str]:
    """Saves a write proposal; returns (id, text, button label)."""
    if not connected():
        raise ValueError(t("Google Calendar is not connected (command /google)"))
    with db.tx() as c:  # event read and proposal saved together
        cur = None
        if op in ("update", "delete"):
            cur = db.gcal.get_active(c, gcal_id)
            if not cur:
                raise ValueError(t("event gcal_id={gcal_id} not found", gcal_id=gcal_id))
        s, all_day = _parse_local(start)
        e, _ = _parse_local(end)
        if op == "create":
            if not s or not title:
                raise ValueError(t("a title and a date are needed at least"))
            if not e:
                e = s + (timedelta(days=1) if all_day else timedelta(hours=1))
            body = {"summary": title, "start": _gtime(s, all_day), "end": _gtime(e, all_day),
                    "extendedProperties": {"private": {settings.GCAL_MARK: "1"}}}
            if location:
                body["location"] = location
            if description:
                body["description"] = description
            text = (t("📅 Add to Google Calendar?") + f"\n{title}\n{_desc_when(s, e, all_day)}"
                    + (f"\n📍 {location}" if location else ""))
            label = t("📅 Add")
        elif op == "update":
            body, changes = {}, []
            if title and title != cur["summary"]:
                body["summary"] = title
                changes.append(t("title: {title}", title=title))
            if s:
                old_s, old_e = cur["starts_at"], cur["ends_at"] or cur["starts_at"]
                if not e:
                    e = s + (old_e - old_s)
                body["start"], body["end"] = _gtime(s, all_day), _gtime(e, all_day)
                changes.append(t("when: {when}", when=_desc_when(s, e, all_day)))
            elif e:
                body["end"] = _gtime(e, cur["all_day"])
                changes.append(t("end: {end:%d/%m %H:%M}", end=e))
            if location is not None and location != (cur["location"] or ""):
                body["location"] = location
                changes.append(t("place: {place}", place=location or t("(no location)")))
            if description:
                body["description"] = ((cur["description"] or "") + "\n\n" + description).strip()
                changes.append(t("note added to the description"))
            if not body:
                raise ValueError(t("no change given"))
            text = t("✏️ Change in Google Calendar?") + f"\n{fmt(cur)}\n→ " + "\n→ ".join(changes)
            if cur["attendees"] and cur["organizer_self"]:
                text += "\n" + t("(the guests will be notified by Google)")
            label = t("✅ Change")
        elif op == "delete":
            body = {}
            text = t("🗑 Delete from Google Calendar?") + f"\n{fmt(cur)}"
            if cur["recurring_id"]:
                text += "\n" + t("(this occurrence only)")
            if cur["attendees"] and not cur["organizer_self"]:
                text += "\n" + t("(you are not the organizer: the event only disappears from your calendar)")
            label = t("🗑 Delete")
        else:
            raise ValueError(f"unknown operation: {op}")
        pid = db.gcal.add_proposal(c, op, calendar_id=cur["calendar_id"] if cur else "primary", event_id=cur["event_id"] if cur else None,
                                   body=body, source_event_id=source_event_id, text=text)
    return pid, text, label


def apply(pid: int) -> str:
    """Runs a proposal validated by the user. Returns the result to show."""
    with db.conn() as c:
        p = db.gcal.get_proposal(c, pid)
    if not p or p["status"] != "proposed":
        return t("already handled")
    path = f"/calendars/{quote(p['calendar_id'], safe='')}/events"
    if p["op"] == "create":
        ev = _api("POST", path, body=p["body"])
    elif p["op"] == "update":
        ev = _api("PATCH", f"{path}/{quote(p['event_id'], safe='')}", {"sendUpdates": "all"}, p["body"])
    else:
        try:
            _api("DELETE", f"{path}/{quote(p['event_id'], safe='')}", {"sendUpdates": "all"})
        except GoogleError as e:
            if e.status != 410:  # already deleted
                raise
        ev = {"id": p["event_id"], "status": "cancelled"}
    with db.tx() as c:  # local copy, proposal done and link to the event taken from the mail: together
        cal_id = p["calendar_id"]
        if cal_id == "primary":  # rows are stored under the real id of the primary calendar
            prim = db.gcal.primary_id(c)
            cal_id = prim if prim is not None else (ev.get("organizer") or {}).get("email", "primary")
        row, _ = _upsert(c, cal_id, ev)
        db.gcal.proposal_done(c, pid, ev["id"])
        if p["source_event_id"] and row:
            db.events.set_gcal_id(c, p["source_event_id"], gcal_id=row["id"])
    if p["op"] == "create":
        return t("added to Google Calendar")
    return t("changed in Google Calendar") if p["op"] == "update" else t("deleted from Google Calendar")


def reject(pid: int):
    with db.conn() as c:
        db.gcal.reject_proposal(c, pid)


def check() -> str:
    with db.conn() as c:
        cals = _calendars(c)
    return t("{n} calendar(s): ", n=len(cals)) + ", ".join(k["summary"] or k["id"] for k in cals)
