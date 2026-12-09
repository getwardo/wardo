"""Memory of the history: archive of past mails (summary, indexing, no follow-up nor notification), and
catch-up of the indexing of mails for which it failed."""
import logging
import re
from collections.abc import Callable
from datetime import date, timedelta

from .. import clock, db
from ..connectors.gmail import client as gmail
from ..llm import costs, tasks
from ..memory import rag

log = logging.getLogger(__name__)

ARCHIVE_LOCK = 73010  # Postgres lock: one archive at a time (service or manual command)


def schedule_archive(days: int):
    """Requests the archive of the last `days` days. The service does it (and resumes it after a restart)."""
    with db.tx() as c:
        db.job_state.put(c, "archive", key="since", value=(clock.today() - timedelta(days=days)).isoformat())
        db.job_state.delete(c, "archive", key="done")


def archive_done() -> bool:
    """The requested archive is finished (or none was requested)."""
    with db.conn() as c:
        since = db.job_state.get(c, "archive", key="since")
        return not since or db.job_state.get(c, "archive", key="done") == since


def archive_job(stop: Callable[[], None] | None = None) -> dict | None:
    """Does or resumes the requested archive, if it is not finished and nobody else is doing it.
    A transient failure (API, Gmail) interrupts the work with an exception: it will resume later. `stop` is called
    between two emails and may raise to interrupt it (pause of the history)."""
    with db.conn() as c:
        since = db.job_state.get(c, "archive", key="since")
        if not since or db.job_state.get(c, "archive", key="done") == since:
            return None
    with db.advisory_lock(ARCHIVE_LOCK) as ok:  # held during the whole archive (dedicated connection)
        if not ok:
            return None
        st = archive(date.fromisoformat(since), stop)
        with db.conn() as c:
            db.job_state.put(c, "archive", key="done", value=since)
        return st


def archive(since: date, stop: Callable[[], None] | None = None) -> dict:
    """Remembers the history (no follow-up, task, event nor notification) and indexes mails and attachments.
    Resumable: what is already indexed is skipped."""
    st: dict[str, float] = {"vus": 0, "archives": 0, "ignores": 0, "indexes": 0, "passages": 0, "erreurs": 0}
    with db.conn() as c:
        usage0 = costs.total_cost(c)
    with gmail.session() as g:
        g.select_all()
        uids = g._search("X-GM-RAW", f'"after:{since:%Y/%m/%d} -in:spam -in:trash -in:chats -in:drafts"')
    log.info("archive: %d messages since %s", len(uids), since)
    for start in range(0, len(uids), 200):  # one IMAP session per batch (long connections are fragile)
        with gmail.session() as g, db.conn() as c:
            g.select_all()
            for uid in uids[start:start + 200]:
                if stop:
                    stop()
                st["vus"] += 1
                try:
                    _archive_one(c, g, uid, st)
                except Exception as e:
                    if costs.transient(e):
                        raise  # stop without skipping anything; resumed later
                    st["erreurs"] += 1
                    log.warning("archive uid %s: %s: %s", uid, type(e).__name__, e)
                if st["vus"] % 25 == 0:
                    log.info("archive %d/%d %s", st["vus"], len(uids), st)
    with db.conn() as c:
        st["cout_usd"] = round(costs.total_cost(c) - usage0, 3)
    return st


def catch_up(limit: int = 20) -> int:
    """Catches up the indexing of mails for which it failed (API unavailable...). 3 tries per mail."""
    with db.conn() as c:
        archive_done = db.job_state.get(c, "archive", key="done") is not None
        rows = db.messages.to_index(c, archive_done, limit)
    if not rows:
        return 0
    n = 0
    with gmail.session() as g, db.conn() as c:
        g.select_all()
        for r in rows:
            raw = g.fetch_raw(r["gm_msgid"])
            msg = gmail.parse_message(raw, 0, r["thread_id"], r["gm_msgid"]) if raw else {**r, "parts": []}
            msg["body"] = r["body"] or msg.get("body")
            try:
                rag.index_message(c, msg, r["summary"])
                n += 1
            except Exception as e:
                if costs.transient(e):
                    raise
                fails = db.messages.add_index_failure(c, r["id"])
                log.warning("reindexing %s (try %d): %s: %s", r["gm_msgid"], fails, type(e).__name__, e)
    if n:
        log.info("catch-up: %d mail(s) indexed", n)
    return n


def _archive_one(c, g, uid: int, st: dict):
    typ, data = g.imap.uid("FETCH", str(uid), "(X-GM-MSGID)")
    m = re.search(rb"X-GM-MSGID (\d+)", data[0] if data and isinstance(data[0], bytes) else b"")
    row = db.messages.index_state_gmail(c, int(m.group(1))) if m else None
    if row and (row["indexed_at"] or row["importance"] == "ignore"):
        return
    msg = g.fetch(uid)
    if not msg:
        return
    if row:  # already sorted by the assistant (normal flow): only the indexing is missing
        summary = row["summary"]
    else:
        note = tasks.archive_note(msg)
        summary = note.summary
        db.messages.insert_gmail(c, msg, importance="ignore" if note.importance == "ignore" else "info",
                                 summary=summary, body=None if note.importance == "ignore" else msg["body"],
                                 archived=True)
        st["archives"] += 1
        if note.importance == "ignore":
            st["ignores"] += 1
            return
    st["passages"] += rag.index_message(c, msg, summary)
    st["indexes"] += 1
