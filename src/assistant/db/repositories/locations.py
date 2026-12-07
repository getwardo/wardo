"""Table `locations`: where the user is (time zone, city) from when; source utilisateur, voyage (emails),
agenda, banque; status active, proposed (to confirm by button), rejected. `ref` unique per origin."""
from datetime import datetime


def get(c, location_id: int) -> dict | None:
    return c.execute("SELECT * FROM locations WHERE id=%s", (location_id,)).fetchone()


def active(c) -> list[dict]:
    """Kept locations, from the oldest to the latest."""
    return c.execute("SELECT * FROM locations WHERE status='active' ORDER BY starts_at, id").fetchall()


def active_between(c, *, start: datetime, end: datetime) -> list[dict]:
    return c.execute("""SELECT * FROM locations WHERE status='active' AND starts_at BETWEEN %s AND %s
                        ORDER BY starts_at""", (start, end)).fetchall()


def upsert(c, ref: str, *, starts_at: datetime, tz: str, city: str | None, country: str | None, source: str,
           status: str = "active", ends_at: datetime | None = None, note: str | None = None) -> None:
    """Creates or updates the location of an origin (unless it was refused: it stays refused)."""
    c.execute("""INSERT INTO locations(ref, starts_at, ends_at, tz, city, country, source, status, note)
                 VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
                 ON CONFLICT (ref) DO UPDATE SET starts_at=excluded.starts_at, ends_at=excluded.ends_at, tz=excluded.tz,
                   city=excluded.city, country=excluded.country, note=excluded.note
                 WHERE locations.status <> 'rejected'""",
              (ref, starts_at, ends_at, tz, city, country, source, status, note))


def reject_ref(c, ref: str, *, note: str) -> None:
    c.execute("UPDATE locations SET status='rejected', note=%s WHERE ref=%s", (note, ref))


def exists_ref(c, ref: str) -> bool:
    return c.execute("SELECT 1 FROM locations WHERE ref=%s", (ref,)).fetchone() is not None


def agenda_hint_on(c, tz: str, day: datetime) -> bool:
    """Does a calendar hint already exist for this time zone on that day?"""
    return c.execute("""SELECT 1 FROM locations WHERE source='calendar' AND tz=%s AND starts_at::date=%s::date""",
                     (tz, day)).fetchone() is not None


def propose_from_agenda(c, ref: str, *, starts_at: datetime, tz: str, city: str | None, note: str) -> dict:
    return c.execute("""INSERT INTO locations(ref, starts_at, tz, city, source, status, note)
                        VALUES (%s,%s,%s,%s,'calendar','proposed',%s) RETURNING *""",
                     (ref, starts_at, tz, city, note)).fetchone()


def propose_from_bank(c, ref: str, *, starts_at: datetime, tz: str, city: str | None, country: str | None,
                      note: str) -> dict | None:
    """None if this origin is already known."""
    return c.execute("""INSERT INTO locations(ref, starts_at, tz, city, country, source, status, note)
                        VALUES (%s,%s,%s,%s,%s,'bank','proposed',%s) ON CONFLICT (ref) DO NOTHING RETURNING *""",
                     (ref, starts_at, tz, city, country, note)).fetchone()


def last_start_before(c, now: datetime) -> datetime | None:
    """Start of the last kept location started before `now`."""
    return c.execute("SELECT max(starts_at) m FROM locations WHERE status='active' AND starts_at <= %s",
                     (now,)).fetchone()["m"]


def any_active_between(c, *, start: datetime, end: datetime) -> bool:
    """Does a kept location start strictly between start and end?"""
    return c.execute("SELECT 1 FROM locations WHERE status='active' AND starts_at > %s AND starts_at < %s",
                     (start, end)).fetchone() is not None


def mark_stale_asked(c, location_id: int) -> bool:
    """Notes that we asked whether they are still there; False if it was already done."""
    return c.execute("UPDATE locations SET stale_asked=true WHERE id=%s AND NOT stale_asked RETURNING id",
                     (location_id,)).fetchone() is not None


def answer(c, location_id: int, accepted: bool) -> dict | None:
    """Answer to a proposal: active or rejected; None if already handled."""
    return c.execute("UPDATE locations SET status=%s WHERE id=%s AND status='proposed' RETURNING *",
                     ("active" if accepted else "rejected", location_id)).fetchone()
