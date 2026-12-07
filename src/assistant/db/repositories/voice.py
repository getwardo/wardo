"""Tables `voice_sessions` (live voice calls: model, allowed length, last heartbeat, questions asked, cumulative usage and
cost, end) and `voice_turns` (subtitles of a call, one per turn)."""
from datetime import datetime

from psycopg.types.json import Jsonb


def started_since(c, since: datetime) -> list[dict]:
    """Calls started since `since`: started_at, last_seen, max_seconds (length used)."""
    return c.execute("SELECT started_at, last_seen, max_seconds FROM voice_sessions WHERE started_at >= %s",
                     (since,)).fetchall()


def count_last_hour(c) -> int:
    return c.execute("SELECT count(*) AS n FROM voice_sessions WHERE started_at > now() - interval '1 hour'"
                     ).fetchone()["n"]


def create(c, model: str, max_seconds: int) -> int:
    return c.execute("INSERT INTO voice_sessions(model, max_seconds) VALUES (%s, %s) RETURNING id",
                     (model, max_seconds)).fetchone()["id"]


def cancel(c, session_id: int) -> None:
    """Call that could not start: ended, without length."""
    c.execute("UPDATE voice_sessions SET ended_at = now(), max_seconds = 0 WHERE id = %s", (session_id,))


def lock(c, session_id: int) -> dict | None:
    """The session, locked until the end of the transaction (simultaneous heartbeats)."""
    return c.execute("SELECT * FROM voice_sessions WHERE id = %s FOR UPDATE", (session_id,)).fetchone()


def seen(c, session_id: int) -> dict:
    """Heartbeat: last sign of life (capped at the allowed length); returns the session."""
    return c.execute("UPDATE voice_sessions SET last_seen = least(now(), started_at + make_interval(secs => max_seconds)) "
                     "WHERE id = %s RETURNING *", (session_id,)).fetchone()


def add_turn(c, session_id: int, *, idx: int, role: str, text: str) -> None:
    """One subtitle (already received: ignored)."""
    c.execute("INSERT INTO voice_turns(session_id, idx, role, text) VALUES (%s, %s, %s, %s) "
              "ON CONFLICT DO NOTHING", (session_id, idx, role, text))


def set_usage(c, session_id: int, *, usage: dict, cost: float) -> None:
    c.execute("UPDATE voice_sessions SET usage = %s, cost = %s WHERE id = %s", (Jsonb(usage), cost, session_id))


def count_ask(c, session_id: int, *, grace: int, max_asks: int) -> bool:
    """One more question during the call (still open, grace period included, under the cap); False otherwise."""
    return c.execute("UPDATE voice_sessions SET asks = asks + 1, last_seen = least(now(), started_at + "
                     "make_interval(secs => max_seconds)) WHERE id = %s AND ended_at IS NULL "
                     "AND now() < started_at + make_interval(secs => max_seconds + %s) AND asks < %s RETURNING id",
                     (session_id, grace, max_asks)).fetchone() is not None


def end(c, session_id: int) -> dict | None:
    """Ends the call; None if it already was."""
    return c.execute("UPDATE voice_sessions SET ended_at = now() WHERE id = %s AND ended_at IS NULL RETURNING *",
                     (session_id,)).fetchone()


def has_turns(c, session_id: int) -> bool:
    return c.execute("SELECT 1 FROM voice_turns WHERE session_id = %s LIMIT 1", (session_id,)).fetchone() is not None


def stale_ids(c, seconds: int) -> list[int]:
    """Open calls without a heartbeat for `seconds`."""
    return [r["id"] for r in c.execute(
        "SELECT id FROM voice_sessions WHERE ended_at IS NULL AND last_seen < now() - make_interval(secs => %s)",
        (seconds,)).fetchall()]


def this_month(c) -> list[dict]:
    """Calls of the month: started_at, last_seen, max_seconds, cost."""
    return c.execute("SELECT started_at, last_seen, max_seconds, cost FROM voice_sessions "
                     "WHERE started_at >= date_trunc('month', now())").fetchall()
