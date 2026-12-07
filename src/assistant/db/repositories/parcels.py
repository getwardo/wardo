"""Table `parcels`: tracked parcels (unique number, linked follow-up, carrier), state at 17TRACK, next check,
alerts already sent, end of tracking (`done_at`)."""
from datetime import datetime


def add(c, number: str, *, topic_id: int | None, carrier: str | None, asked: bool) -> int:
    """Memorizes a number (idempotent: fills in the follow-up and the carrier if they were missing; a request from
    the user has it checked right away and reopens it, unless it is delivered or expired). Returns its id."""
    return c.execute("""INSERT INTO parcels(number, topic_id, carrier, asked) VALUES (%s,%s,%s,%s)
                        ON CONFLICT (number) DO UPDATE SET topic_id = coalesce(parcels.topic_id, excluded.topic_id),
                          carrier = coalesce(parcels.carrier, excluded.carrier),
                          asked = parcels.asked OR excluded.asked, next_at = CASE WHEN excluded.asked THEN NULL
                            ELSE parcels.next_at END,
                          done_at = CASE WHEN parcels.status IN ('Delivered','Expired') THEN parcels.done_at END
                        RETURNING id""", (number, topic_id, carrier, asked)).fetchone()["id"]


def month_registered(c) -> int:
    """Parcels registered at 17TRACK this month (quota)."""
    return c.execute("SELECT count(*) n FROM parcels WHERE registered_at >= date_trunc('month', now())").fetchone()["n"]


def register_failed(c, number: str, *, error: str) -> None:
    """Registration refused: error noted, new try in a day."""
    c.execute("UPDATE parcels SET error=%s, next_at=now() + interval '1 day' WHERE number=%s", (error, number))


def registered(c, number: str, carrier_code: int | None) -> None:
    c.execute("UPDATE parcels SET registered_at=now(), carrier_code=coalesce(%s, carrier_code), error=NULL "
              "WHERE number=%s", (carrier_code, number))


def close_finished(c, max_days: int) -> None:
    """End of tracking: follow-up closed, parcel too old, or never seen by the carrier 10 days after registration."""
    c.execute("""UPDATE parcels p SET done_at=now() FROM topics t
                 WHERE p.topic_id=t.id AND t.status <> 'open' AND p.done_at IS NULL""")
    c.execute("UPDATE parcels SET done_at=now() WHERE done_at IS NULL AND created_at < now() - %s * interval '1 day'",
              (max_days,))
    c.execute("""UPDATE parcels SET done_at=now(), error='introuvable chez le transporteur'
                 WHERE done_at IS NULL AND status='NotFound' AND registered_at < now() - interval '10 days'""")


def due(c, now: datetime, limit: int = 40) -> list[dict]:
    """Tracked parcels to check now (never checked ones first)."""
    return c.execute("SELECT * FROM parcels WHERE done_at IS NULL AND (next_at IS NULL OR next_at <= %s) "
                     "ORDER BY next_at NULLS FIRST LIMIT %s", (now, limit)).fetchall()


def set_next(c, parcel_id: int, next_at: datetime) -> None:
    c.execute("UPDATE parcels SET next_at=%s WHERE id=%s", (next_at, parcel_id))


def save_status(c, parcel_id: int, *, st: dict, events_json: str, checked_at: datetime, next_at: datetime,
                alerted: str | None, stuck: bool, final: bool) -> None:
    """Checked state (st: status, sub_status, last_event, last_event_at, carrier_code); `alerted`: alert sent
    (None: none, the old one stays); `stuck`: "stuck" alert sent; `final`: tracking over."""
    c.execute("""UPDATE parcels SET status=%s, sub_status=%s, last_event=%s, last_event_at=%s, events=%s::jsonb,
                   carrier_code=coalesce(%s, carrier_code), checked_at=%s, next_at=%s,
                   alerted=CASE WHEN %s THEN %s ELSE alerted END, stuck_alerted = stuck_alerted OR %s,
                   done_at=CASE WHEN %s THEN now() ELSE done_at END, error=NULL WHERE id=%s""",
              (st["status"], st["sub_status"], st["last_event"], st["last_event_at"], events_json,
               st["carrier_code"], checked_at, next_at, alerted is not None, alerted, stuck, final, parcel_id))


def refresh_status(c, parcel_id: int, *, st: dict, events_json: str) -> None:
    """State checked on demand (without touching the schedule or the alerts)."""
    c.execute("""UPDATE parcels SET status=%s, sub_status=%s, last_event=%s, last_event_at=%s,
                   events=%s::jsonb, checked_at=now() WHERE id=%s""",
              (st["status"], st["sub_status"], st["last_event"], st["last_event_at"], events_json, parcel_id))


def search(c, *, number: str, q: str, limit: int = 5) -> list[dict]:
    """Parcels by exact number, or by title / contact of the follow-up, or carrier (empty q: all); ongoing
    first, then the latest."""
    return c.execute("""SELECT p.* FROM parcels p LEFT JOIN topics t ON t.id=p.topic_id
                        WHERE (%s <> '' AND p.number = %s) OR t.title ILIKE %s OR t.counterpart ILIKE %s
                           OR p.carrier ILIKE %s OR %s = ''
                        ORDER BY p.done_at NULLS FIRST, p.created_at DESC LIMIT %s""",
                     (number, number, f"%{q}%", f"%{q}%", f"%{q}%", q, limit)).fetchall()


def by_number(c, number: str) -> list[dict]:
    return c.execute("SELECT * FROM parcels WHERE number=%s", (number,)).fetchall()


def by_ids(c, ids: list[int]) -> list[dict]:
    """Ongoing first, then the latest."""
    return c.execute("SELECT * FROM parcels WHERE id = ANY(%s) ORDER BY done_at NULLS FIRST, created_at DESC",
                     (ids,)).fetchall()
