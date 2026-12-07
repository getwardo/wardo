"""Tables `gcal_calendars` (Google calendars, `selected` = followed, `sync_cursor`), `gcal_events` (local copy of
the events; status confirmed, tentative, cancelled) and `gcal_proposals` (proposed writes, done on click).

"Calendar" reads only see the followed calendars and the non-cancelled events (_BASE), with the calendar's name
(`cal_name`) and `is_primary`.
"""
from datetime import date, datetime

from psycopg.types.json import Jsonb

from .. import text_search

_BASE = """SELECT e.*, k.summary AS cal_name, k.is_primary FROM gcal_events e
           JOIN gcal_calendars k ON k.id = e.calendar_id WHERE k.selected AND e.status <> 'cancelled'"""


# --- gcal_calendars -----------------------------------------------------------------------------
def upsert_calendar(c, calendar_id: str, *, summary: str | None, is_primary: bool, access_role: str | None,
                    selected: bool) -> None:
    c.execute(
        """INSERT INTO gcal_calendars(id, summary, is_primary, access_role, selected) VALUES (%s,%s,%s,%s,%s)
           ON CONFLICT (id) DO UPDATE SET summary=excluded.summary, is_primary=excluded.is_primary,
             access_role=excluded.access_role, selected=excluded.selected""",
        (calendar_id, summary, is_primary, access_role, selected))


def unselect_others(c, calendar_ids: list[str]) -> None:
    """Calendars gone from the Google list: no longer followed."""
    c.execute("UPDATE gcal_calendars SET selected=false WHERE NOT (id = ANY(%s))", (calendar_ids,))


def selected_calendars(c) -> list[dict]:
    return c.execute("SELECT * FROM gcal_calendars WHERE selected ORDER BY is_primary DESC, id").fetchall()


def count_selected_calendars(c) -> int:
    return c.execute("SELECT count(*) n FROM gcal_calendars WHERE selected").fetchone()["n"]


def primary_id(c) -> str | None:
    r = c.execute("SELECT id FROM gcal_calendars WHERE is_primary").fetchone()
    return r["id"] if r else None


def set_cursor(c, calendar_id: str, cursor: datetime) -> None:
    c.execute("UPDATE gcal_calendars SET sync_cursor=%s WHERE id=%s", (cursor, calendar_id))


# --- gcal_events: writing -----------------------------------------------------------------------
def cancel_event(c, calendar_id: str, *, event_id: str) -> None:
    """Event deleted (and its occurrences, for a recurring event)."""
    c.execute("UPDATE gcal_events SET status='cancelled', synced_at=now() WHERE calendar_id=%s AND (event_id=%s OR recurring_id=%s)",
              (calendar_id, event_id, event_id))


def upsert_event(c, calendar_id: str, *, event_id: str, recurring_id: str | None, ical_uid: str | None, summary: str,
                 description: str | None, location: str | None, starts_at: datetime, ends_at: datetime | None,
                 all_day: bool, tz: str | None, status: str, organizer: str | None, organizer_self: bool,
                 attendees: str | None, my_response: str | None, html_link: str | None, updated: str | None,
                 raw: dict) -> dict:
    """Saves an event read from Google; the returned row carries `inserted` (new event)."""
    return c.execute(
        """INSERT INTO gcal_events(calendar_id, event_id, recurring_id, ical_uid, summary, description, location,
             starts_at, ends_at, all_day, tz, status, organizer, organizer_self, attendees, my_response, html_link,
             updated, raw, synced_at)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,now())
           ON CONFLICT (calendar_id, event_id) DO UPDATE SET recurring_id=excluded.recurring_id, ical_uid=excluded.ical_uid,
             summary=excluded.summary, description=excluded.description, location=excluded.location,
             starts_at=excluded.starts_at, ends_at=excluded.ends_at, all_day=excluded.all_day, tz=excluded.tz,
             status=excluded.status, organizer=excluded.organizer, organizer_self=excluded.organizer_self,
             attendees=excluded.attendees, my_response=excluded.my_response, html_link=excluded.html_link,
             updated=excluded.updated, raw=excluded.raw, synced_at=now()
           RETURNING *, (xmax = 0) AS inserted""",
        (calendar_id, event_id, recurring_id, ical_uid, summary, description, location, starts_at, ends_at, all_day,
         tz, status, organizer, organizer_self, attendees, my_response, html_link, updated, Jsonb(raw)),
    ).fetchone()


def cancel_missing(c, calendar_id: str, *, start: datetime, end: str | datetime, seen_ids: list[str]) -> None:
    """Events of the window [start, end) missing from the full reread: deleted at Google."""
    c.execute("""UPDATE gcal_events SET status='cancelled' WHERE calendar_id=%s AND status<>'cancelled'
                   AND starts_at >= %s AND starts_at < %s AND NOT (event_id = ANY(%s))""",
              (calendar_id, start, end, seen_ids))


# --- gcal_events: reading -----------------------------------------------------------------------
def count_active_events(c) -> int:
    return c.execute("SELECT count(*) n FROM gcal_events WHERE status<>'cancelled'").fetchone()["n"]


def get_active(c, row_id: int) -> dict | None:
    """A non-cancelled event (all calendars), by its internal key (gcal_id)."""
    return c.execute("SELECT * FROM gcal_events WHERE id=%s AND status<>'cancelled'", (row_id,)).fetchone()


def selected_event(c, row_id: int) -> dict | None:
    """A non-cancelled event of a followed calendar."""
    return c.execute(_BASE + " AND e.id=%s", (row_id,)).fetchone()


def between(c, *, start: datetime, end: datetime, limit: int = 200) -> list[dict]:
    """Events overlapping [start, end), declined invitations left out."""
    return c.execute(_BASE + " AND e.starts_at < %s AND coalesce(e.ends_at, e.starts_at) > %s "
                     "AND coalesce(e.my_response, '') <> 'declined' ORDER BY e.starts_at LIMIT %s",
                     (end, start, limit)).fetchall()


def search(c, q: str, *, start: datetime | None, end: datetime | None, limit: int = 60) -> list[dict]:
    """Search (full text, title, place, attendees) and/or period. With words: the latest
    first; without: in chronological order. Optional filters as constant fragments, bound values."""
    sql = _BASE
    args: list[object] = []
    if q.strip():
        sql += f""" AND (e.tsv @@ websearch_to_tsquery({text_search.config()}, %s) OR e.summary ILIKE %s OR e.location ILIKE %s
                        OR e.attendees ILIKE %s)"""
        like = f"%{q.strip()}%"
        args += [q, like, like, like]
    if start:
        sql += " AND coalesce(e.ends_at, e.starts_at) > %s"
        args.append(start)
    if end:
        sql += " AND e.starts_at < %s"
        args.append(end)
    sql += " ORDER BY e.starts_at DESC LIMIT %s" if q.strip() else " ORDER BY e.starts_at LIMIT %s"
    return c.execute(sql, args + [limit]).fetchall()


def writable_located_between(c, *, start: datetime, end: datetime) -> list[dict]:
    """Appointments at a fixed time, with a place, not recurring, not declined, from the calendars one writes to,
    starting strictly between start and end (reminders before an appointment)."""
    return c.execute(_BASE + """ AND k.access_role IN ('owner', 'writer') AND NOT e.all_day
                       AND e.recurring_id IS NULL AND coalesce(e.my_response, '') <> 'declined'
                       AND coalesce(e.location, '') <> '' AND e.starts_at > %s AND e.starts_at < %s
                       ORDER BY e.starts_at""", (start, end)).fetchall()


def own_located_with_tz_between(c, *, start: datetime, end: datetime) -> list[dict]:
    """Events organized by the user, at a fixed time, with a place and time zone, not declined, starting
    strictly between start and end (location hints)."""
    return c.execute(_BASE + """ AND e.organizer_self AND NOT e.all_day AND e.tz IS NOT NULL
                       AND coalesce(e.location, '') <> '' AND coalesce(e.my_response, '') <> 'declined'
                       AND e.starts_at > %s AND e.starts_at < %s ORDER BY e.starts_at""",
                     (start, end)).fetchall()


def birthdays_on(c, tz_name: str, day: date) -> list[dict]:
    """Birthdays (Google Contacts, the user's own left out) falling on that day in that time zone, by name."""
    return c.execute(_BASE + """ AND e.raw->>'eventType' = 'birthday'
                       AND coalesce(e.raw->'birthdayProperties'->>'type', '') <> 'self'
                       AND (e.starts_at AT TIME ZONE %s)::date = %s ORDER BY e.summary""",
                     (tz_name, day)).fetchall()


# --- gcal_proposals -------------------------------------------------------------------------------
def add_proposal(c, op: str, *, calendar_id: str, event_id: str | None, body: dict, source_event_id: int | None,
                 text: str) -> int:
    return c.execute(
        """INSERT INTO gcal_proposals(op, calendar_id, event_id, body, source_event_id, text)
           VALUES (%s,%s,%s,%s,%s,%s) RETURNING id""",
        (op, calendar_id, event_id, Jsonb(body), source_event_id, text)).fetchone()["id"]


def get_proposal(c, proposal_id: int) -> dict | None:
    return c.execute("SELECT * FROM gcal_proposals WHERE id=%s", (proposal_id,)).fetchone()


def proposal_done(c, proposal_id: int, event_id: str) -> None:
    c.execute("UPDATE gcal_proposals SET status='done', done_at=now(), event_id=%s WHERE id=%s",
              (event_id, proposal_id))


def reject_proposal(c, proposal_id: int) -> None:
    c.execute("UPDATE gcal_proposals SET status='rejected' WHERE id=%s AND status='proposed'", (proposal_id,))
