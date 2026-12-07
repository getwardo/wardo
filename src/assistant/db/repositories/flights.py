"""Table `flight_status`: last known state of a flight taken from emails (FlightAware), per event: data,
next check, alerts already sent, last error."""
from datetime import datetime


def upcoming_with_status(c, *, start: datetime, end: datetime) -> list[dict]:
    """Non-cancelled flights, with a time, departing between start and end, with their state (s_ident, s_data, s_next,
    s_alerted; NULL if never checked)."""
    return c.execute("""SELECT e.*, s.ident AS s_ident, s.data AS s_data, s.next_at AS s_next, s.alerted AS s_alerted
                        FROM events e LEFT JOIN flight_status s ON s.event_id = e.id
                        WHERE e.kind='flight' AND e.status <> 'cancelled' AND e.has_time
                          AND e.starts_at BETWEEN %s AND %s ORDER BY e.starts_at""",
                     (start, end)).fetchall()


def get(c, event_id: int) -> dict | None:
    return c.execute("SELECT * FROM flight_status WHERE event_id=%s", (event_id,)).fetchone()


def save_error(c, event_id: int, *, ident: str, next_at: datetime, error: str) -> None:
    """Failed check: new try at next_at (data and alerts kept)."""
    c.execute("""INSERT INTO flight_status(event_id, ident, next_at, error) VALUES (%s,%s,%s,%s)
                 ON CONFLICT (event_id) DO UPDATE SET next_at=excluded.next_at, error=excluded.error""",
              (event_id, ident, next_at, error))


def save(c, event_id: int, *, ident: str, data_json: str | None, checked_at: datetime, next_at: datetime,
         alerted_json: str) -> None:
    """Successful check: data, next check, alerts sent; the error is cleared."""
    c.execute("""INSERT INTO flight_status(event_id, ident, data, checked_at, next_at, alerted, error)
                 VALUES (%s,%s,%s::jsonb,%s,%s,%s::jsonb,NULL)
                 ON CONFLICT (event_id) DO UPDATE SET ident=excluded.ident, data=excluded.data,
                   checked_at=excluded.checked_at, next_at=excluded.next_at, alerted=excluded.alerted, error=NULL""",
              (event_id, ident, data_json, checked_at, next_at, alerted_json))


def save_data(c, event_id: int, *, ident: str, data_json: str) -> None:
    """On-demand check (departure reminder): touches neither the schedule nor the alerts."""
    c.execute("""INSERT INTO flight_status(event_id, ident, data, checked_at) VALUES (%s,%s,%s::jsonb,now())
                 ON CONFLICT (event_id) DO UPDATE SET data=excluded.data, checked_at=now(), ident=excluded.ident""",
              (event_id, ident, data_json))
