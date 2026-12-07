"""Tables `topics` (follow-ups: order, refund, expected reply...; status open, done, ignored) and
`topic_events` (their history: notes taken from emails, from the user, from the bank)."""
from datetime import date, datetime


# --- topics ---------------------------------------------------------------------------------------
def get(c, topic_id: int) -> dict | None:
    return c.execute("SELECT * FROM topics WHERE id=%s", (topic_id,)).fetchone()


def exists(c, topic_id: int) -> bool:
    return c.execute("SELECT 1 FROM topics WHERE id=%s", (topic_id,)).fetchone() is not None


def title(c, topic_id: int) -> str | None:
    r = c.execute("SELECT title FROM topics WHERE id=%s", (topic_id,)).fetchone()
    return r["title"] if r else None


def open_recent(c, limit: int = 80) -> list[dict]:
    """Open follow-ups, the most recently modified first (sorting of an email)."""
    return c.execute("SELECT * FROM topics WHERE status='open' ORDER BY updated_at DESC LIMIT %s", (limit,)).fetchall()


def open_by_expected(c) -> list[dict]:
    """Open follow-ups, closest due date first (/followups)."""
    return c.execute("SELECT * FROM topics WHERE status='open' ORDER BY expected_by NULLS LAST, id").fetchall()


def awake_ids(c, day: date) -> list[int]:
    """Open follow-ups not paused that day, from the oldest to the latest (morning review)."""
    return [r["id"] for r in c.execute(
        "SELECT id FROM topics WHERE status='open' AND (snooze_until IS NULL OR snooze_until <= %s) "
        "ORDER BY created_at", (day,)).fetchall()]


def open_or_recent(c) -> list[dict]:
    """Follow-ups open or modified in the last 30 days (context of a conversation)."""
    return c.execute(
        "SELECT * FROM topics WHERE status='open' OR updated_at > now() - interval '30 days' ORDER BY id"
    ).fetchall()


def awake_expected_between(c, *, day: date, start: date, end: date) -> list[dict]:
    """Open follow-ups, not paused on `day`, whose due date falls between start and end (included)."""
    return c.execute(
        "SELECT * FROM topics WHERE status='open' AND (snooze_until IS NULL OR snooze_until <= %s) "
        "AND expected_by BETWEEN %s AND %s ORDER BY expected_by", (day, start, end)).fetchall()


def open_of_kinds_created_before(c, kinds: list[str], day: date) -> list[dict]:
    """Open follow-ups of these kinds, created at most 2 days after `day` (bank matching)."""
    return c.execute("SELECT * FROM topics WHERE status='open' AND kind = ANY(%s) AND created_at::date <= %s + 2",
                     (kinds, day)).fetchall()


def open_orders_without_parcel(c) -> list[dict]:
    """Open orders and returns without a tracked parcel (id, title)."""
    return c.execute("""SELECT t.id, t.title FROM topics t WHERE t.status='open'
                        AND t.kind IN ('order', 'return_refund')
                        AND NOT EXISTS (SELECT 1 FROM parcels p WHERE p.topic_id=t.id)""").fetchall()


def expected_and_last_news(c, topic_id: int) -> dict | None:
    """Due date of a follow-up and date of its last note (expected_by, last_news)."""
    return c.execute("""SELECT t.expected_by, (SELECT max(at) FROM topic_events e WHERE e.topic_id=t.id) AS last_news
                        FROM topics t WHERE t.id=%s""", (topic_id,)).fetchone()


def create(c, *, kind: str, title: str, counterpart: str | None, expected_by: date | None, created_at: datetime) -> int:
    return c.execute(
        "INSERT INTO topics(kind, title, counterpart, expected_by, created_at) VALUES (%s,%s,%s,%s,%s) RETURNING id",
        (kind, title, counterpart, expected_by, created_at),
    ).fetchone()["id"]


def update_from_mail(c, topic_id: int, *, expected_by: date | None, close: bool) -> None:
    """An email moves the follow-up forward: new due date (if given), modified now, closed if `close`."""
    c.execute(
        """UPDATE topics SET expected_by = COALESCE(%s, expected_by), updated_at = now(),
             status = CASE WHEN %s THEN 'done' ELSE status END WHERE id=%s""",
        (expected_by, close, topic_id),
    )


def set_status(c, topic_id: int, status: str) -> None:
    """New status (done, ignored, open), modified now."""
    c.execute("UPDATE topics SET status=%s, updated_at=now() WHERE id=%s", (status, topic_id))


def reopen(c, topic_id: int) -> None:
    c.execute("UPDATE topics SET status='open', snooze_until=NULL, updated_at=now() WHERE id=%s", (topic_id,))


def snooze(c, topic_id: int, until: date) -> None:
    c.execute("UPDATE topics SET snooze_until=%s WHERE id=%s", (until, topic_id))


def touch(c, topic_id: int) -> None:
    c.execute("UPDATE topics SET updated_at=now() WHERE id=%s", (topic_id,))


def set_expected_by(c, topic_id: int, expected_by: date) -> None:
    """New due date; the pause is lifted."""
    c.execute("UPDATE topics SET expected_by=%s, snooze_until=NULL WHERE id=%s", (expected_by, topic_id))


def set_review_reason(c, topic_id: int, reason: str) -> None:
    c.execute("UPDATE topics SET review_reason=%s WHERE id=%s", (reason, topic_id))


# --- topic_events ---------------------------------------------------------------------------------
def events(c, topic_id: int) -> list[dict]:
    """History of a follow-up (at, note), from the oldest to the latest."""
    return c.execute("SELECT at, note FROM topic_events WHERE topic_id=%s ORDER BY at", (topic_id,)).fetchall()


def last_events(c, topic_id: int, *, limit: int = 4) -> list[dict]:
    """The last notes of a follow-up (at, note), from the oldest to the latest."""
    return c.execute("SELECT at, note FROM topic_events WHERE topic_id=%s ORDER BY at DESC LIMIT %s",
                     (topic_id, limit)).fetchall()[::-1]


def notes(c, topic_id: int) -> list[str]:
    """Notes of a follow-up, in chronological order."""
    return [r["note"] for r in c.execute("SELECT note FROM topic_events WHERE topic_id=%s ORDER BY at",
                                         (topic_id,)).fetchall()]


def notes_any_order(c, topic_id: int) -> list[str]:
    """Notes of a follow-up, in no guaranteed order (search for amounts and names)."""
    return [r["note"] for r in c.execute("SELECT note FROM topic_events WHERE topic_id=%s", (topic_id,)).fetchall()]


def add_event(c, topic_id: int, *, message_id: int | None, at: datetime, note: str) -> None:
    """Note taken from an email, dated by the email."""
    c.execute("INSERT INTO topic_events(topic_id, message_id, at, note) VALUES (%s,%s,%s,%s)",
              (topic_id, message_id, at, note))


def add_note(c, topic_id: int, note: str) -> None:
    """Note dated now (user, bank)."""
    c.execute("INSERT INTO topic_events(topic_id, note) VALUES (%s, %s)", (topic_id, note))
