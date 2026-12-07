"""Table `reminders`: proactive reminders (departure, check-in, appointment: `src` events or gcal) and reminders
requested by the user (kind 'request'); status pending, sent, skipped, cancelled."""
from datetime import datetime


def get(c, reminder_id: int) -> dict | None:
    return c.execute("SELECT * FROM reminders WHERE id=%s", (reminder_id,)).fetchone()


def add_auto(c, key: str, *, kind: str, src: str, src_id: int, starts_at: datetime, due_at: datetime,
             expires_at: datetime) -> None:
    """Reminder of an event; only once per key (idempotent)."""
    c.execute("""INSERT INTO reminders(key, kind, src, src_id, starts_at, due_at, expires_at)
                 VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (key) DO NOTHING""",
              (key, kind, src, src_id, starts_at, due_at, expires_at))


def add_request(c, text: str, due_at: datetime) -> int:
    """Reminder requested by the user."""
    return c.execute("INSERT INTO reminders(kind, text, due_at) VALUES ('request', %s, %s) RETURNING id",
                     (text, due_at)).fetchone()["id"]


def cancel_request(c, reminder_id: int) -> dict | None:
    """Cancels a requested reminder still pending; None if there is none."""
    return c.execute("UPDATE reminders SET status='cancelled', note='cancelled by the user' "
                     "WHERE id=%s AND kind='request' AND status='pending' RETURNING *", (reminder_id,)).fetchone()


def mark(c, reminder_id: int, *, status: str, note: str | None = None, tg_message_id: int | None = None) -> None:
    """New status; sending date set if 'sent' (cleared otherwise)."""
    c.execute("UPDATE reminders SET status=%s, note=%s, tg_message_id=%s, sent_at=CASE WHEN %s='sent' THEN now() END "
              "WHERE id=%s", (status, note, tg_message_id, status, reminder_id))


def auto_sent_since(c, since: datetime) -> int:
    """Automatic reminders (requests left out) sent since `since` (daily cap)."""
    return c.execute("SELECT count(*) n FROM reminders WHERE status='sent' AND kind <> 'request' AND sent_at >= %s",
                     (since,)).fetchone()["n"]


def due(c, now: datetime) -> list[dict]:
    """Pending reminders whose time has passed, the oldest first."""
    return c.execute("SELECT * FROM reminders WHERE status='pending' AND due_at <= %s ORDER BY due_at",
                     (now,)).fetchall()


def pending_requests(c) -> list[dict]:
    return c.execute("SELECT * FROM reminders WHERE kind='request' AND status='pending' ORDER BY due_at").fetchall()


def pending_auto(c) -> list[dict]:
    return c.execute("SELECT * FROM reminders WHERE kind <> 'request' AND status='pending' ORDER BY due_at").fetchall()
