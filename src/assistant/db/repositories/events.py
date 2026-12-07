"""Table `events`: events taken from emails (flights, trains, hotels, appointments...; status confirmed, cancelled),
with their resolved place (time zone, city: reminders and location) and their possible copy in Google Calendar
(`gcal_id`)."""
from datetime import date, datetime


def get(c, event_id: int) -> dict | None:
    return c.execute("SELECT * FROM events WHERE id=%s", (event_id,)).fetchone()


def find_by_reference(c, reference: str, *, kind: str, title: str, start: datetime) -> dict | None:
    """Same booking: same reference and kind, and same title or same day."""
    return c.execute(
        """SELECT * FROM events WHERE reference=%s AND kind=%s
           AND (title=%s OR starts_at::date=%s::date) ORDER BY id LIMIT 1""",
        (reference, kind, title, start),
    ).fetchone()


def find_by_title_start(c, title: str, start: datetime) -> dict | None:
    return c.execute("SELECT * FROM events WHERE title=%s AND starts_at=%s", (title, start)).fetchone()


def insert(c, fields: tuple) -> dict:
    """fields = (kind, title, starts_at, ends_at, has_time, location, reference, details, status, message_id,
    flight_no); returns the row."""
    return c.execute(
        """INSERT INTO events(kind, title, starts_at, ends_at, has_time, location, reference, details, status,
             message_id, flight_no) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *""",
        fields,
    ).fetchone()


def update_from_mail(c, event_id: int, fields: tuple) -> None:
    """Same fields as insert; empty fields do not replace those already known."""
    c.execute(
        """UPDATE events SET kind=%s, title=%s, starts_at=%s, ends_at=COALESCE(%s, ends_at), has_time=%s,
             location=COALESCE(%s, location), reference=%s, details=COALESCE(%s, details), status=%s,
             message_id=%s, flight_no=COALESCE(%s, flight_no), updated_at=now() WHERE id=%s""",
        fields + (event_id,),
    )


def set_place(c, event_id: int, *, tz: str | None, city: str | None, arrival_tz: str | None, place_of: str | None,
              place_v: int) -> None:
    """Resolved place (departure time zone, city, arrival time zone), and for which `location` and which version."""
    c.execute("UPDATE events SET tz=%s, city=%s, arrival_tz=%s, place_of=%s, place_v=%s WHERE id=%s",
              (tz, city, arrival_tz, place_of, place_v, event_id))


def set_gcal_id(c, event_id: int, *, gcal_id: int) -> None:
    c.execute("UPDATE events SET gcal_id=%s WHERE id=%s", (gcal_id, event_id))


def active_between(c, *, start: datetime, end: datetime) -> list[dict]:
    """Non-cancelled events starting in [start, end), by date."""
    return c.execute(
        """SELECT * FROM events WHERE status <> 'cancelled'
             AND starts_at >= %s AND starts_at < %s ORDER BY starts_at""",
        (start, end),
    ).fetchall()


def active_not_in_gcal_between(c, *, start: datetime, end: datetime) -> list[dict]:
    """Non-cancelled events, missing from Google Calendar, starting in [start, end)."""
    return c.execute("SELECT * FROM events WHERE status <> 'cancelled' AND gcal_id IS NULL AND starts_at >= %s "
                     "AND starts_at < %s ORDER BY starts_at", (start, end)).fetchall()


def around_now(c) -> list[dict]:
    """All the events (even cancelled) from 30 days ago to 6 months ahead."""
    return c.execute(
        "SELECT * FROM events WHERE starts_at > now() - interval '30 days' AND starts_at < now() + interval '180 days' "
        "ORDER BY starts_at"
    ).fetchall()


def active_of_kinds_between(c, kinds: list[str], *, start: datetime, end: datetime) -> list[dict]:
    """Non-cancelled events of these kinds starting between start and end (included), unordered."""
    return c.execute("SELECT * FROM events WHERE kind = ANY(%s) AND status <> 'cancelled' AND starts_at BETWEEN %s AND %s",
                     (kinds, start, end)).fetchall()


def active_near(c, *, exclude_id: int, start: datetime, end: datetime) -> list[dict]:
    """Non-cancelled events, except one, starting between start and end (included): the rest of a trip."""
    return c.execute("SELECT * FROM events WHERE status <> 'cancelled' AND id <> %s AND starts_at BETWEEN %s AND %s "
                     "ORDER BY starts_at", (exclude_id, start, end)).fetchall()


def of_kinds_latest_first(c, kinds: list[str]) -> list[dict]:
    """All the events of these kinds (even cancelled), the latest first."""
    return c.execute("SELECT * FROM events WHERE kind = ANY(%s) ORDER BY starts_at DESC", (kinds,)).fetchall()


def recent_flights(c) -> list[dict]:
    """Non-cancelled flights, with a time, departed less than 2 days ago or upcoming."""
    return c.execute("SELECT * FROM events WHERE kind='flight' AND status <> 'cancelled' AND has_time "
                     "AND starts_at > now() - interval '2 days' ORDER BY starts_at").fetchall()


def agenda_hints_around(c, day: date) -> list[dict]:
    """Events from the emails and from Google Calendar (with a place) around a day (t: title, l: place), 3 at most
    (hints to categorize a bank transaction)."""
    return c.execute(
        """SELECT title AS t, location AS l FROM events WHERE status <> 'cancelled'
             AND starts_at::date <= %s AND coalesce(ends_at, starts_at)::date >= %s - 1
           UNION ALL
           SELECT summary, location FROM gcal_events WHERE status <> 'cancelled' AND location IS NOT NULL
             AND starts_at::date <= %s AND coalesce(ends_at, starts_at)::date >= %s LIMIT 3""",
        (day, day, day, day)).fetchall()
