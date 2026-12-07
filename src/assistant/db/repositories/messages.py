"""Table `messages`: the memorized emails. Internal key `id`; origin `(source, external_id)`.

Id boundary: the Gmail connector talks in gm_msgid / thread_id (Gmail integers), the database in
`id` (internal key, target of the foreign keys) and `external_id` / `thread_external_id` (text). The rows returned
here also carry `gm_msgid` and `thread_id` (integers, NULL outside Gmail): those are what the model (tools
read_email, send_attachment, drafts) and Gmail see; links between tables go through `id`.
"""
from datetime import date
from typing import Any

from psycopg.types.json import Jsonb

from .. import text_search

GMAIL = "gmail"

# Gmail columns taken from the origin (alias m)
GMAIL_IDS = ("CASE WHEN m.source = 'gmail' THEN m.external_id::bigint END AS gm_msgid, "
             "CASE WHEN m.source = 'gmail' THEN m.thread_external_id::bigint END AS thread_id")
_SELECT = f"SELECT m.*, {GMAIL_IDS} FROM messages m"


def id_for_gmail(c, gm_msgid: int) -> int | None:
    r = c.execute("SELECT id FROM messages WHERE source = %s AND external_id = %s", (GMAIL, str(gm_msgid))).fetchone()
    return r["id"] if r else None


def by_gmail(c, gm_msgid: int) -> dict | None:
    return c.execute(f"{_SELECT} WHERE m.source = %s AND m.external_id = %s", (GMAIL, str(gm_msgid))).fetchone()


def get(c, message_id: int) -> dict | None:
    return c.execute(f"{_SELECT} WHERE m.id = %s", (message_id,)).fetchone()


def insert_gmail(c, msg: dict, *, importance: str, summary: str | None, body: str | None,
                 topic_id: int | None = None, fact_hints: str | None = None, archived: bool = False) -> int:
    """Saves an email read by the Gmail connector (dict from gmail.parse_message); returns its id. Already there:
    nothing is changed, its id is returned."""
    r = c.execute(
        """INSERT INTO messages(source, external_id, thread_external_id, sent_at, from_addr, from_name, reply_to,
             to_addrs, subject, message_id_hdr, references_hdr, is_mine, importance, summary, body, attachments,
             topic_id, fact_hints, archived)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
           ON CONFLICT (source, external_id) DO NOTHING RETURNING id""",
        (GMAIL, str(msg["gm_msgid"]), None if msg.get("thread_id") is None else str(msg["thread_id"]),
         msg["sent_at"], msg["from_addr"], msg["from_name"], msg["reply_to"], msg["to_addrs"], msg["subject"],
         msg["message_id_hdr"], msg["references_hdr"], msg["is_mine"], importance, summary, body, msg["attachments"],
         topic_id, fact_hints, archived)).fetchone()
    return r["id"] if r else id_for_gmail(c, msg["gm_msgid"])


def index_state_gmail(c, gm_msgid: int) -> dict | None:
    """Where an email stands for the archive: importance, summary, indexed or not (None: never seen)."""
    return c.execute("SELECT id, importance, summary, indexed_at FROM messages WHERE source = %s AND external_id = %s",
                     (GMAIL, str(gm_msgid))).fetchone()


def senders_of_topic(c, topic_id: int) -> list[dict]:
    """Threads and addresses of a follow-up's emails (features/triage.related: does this email come from the same
    person?)."""
    return c.execute(f"SELECT m.from_addr, m.reply_to, {GMAIL_IDS} FROM messages m WHERE m.topic_id = %s",
                     (topic_id,)).fetchall()


def last_of_topic(c, topic_id: int, *, limit: int = 8) -> list[dict]:
    """Last emails of a follow-up, from the oldest to the latest."""
    return c.execute(f"{_SELECT} WHERE m.topic_id = %s ORDER BY m.sent_at DESC NULLS LAST LIMIT %s",
                     (topic_id, limit)).fetchall()[::-1]


def to_index(c, archive_done: bool, limit: int) -> list[dict]:
    """Emails whose indexing failed (to catch up): 30 min after sorting, 3 tries at most; those of the archive
    only once the archive is finished (it takes care of them)."""
    return c.execute(
        f"""{_SELECT} WHERE m.indexed_at IS NULL AND m.importance <> 'ignore'
              AND m.processed_at < now() - interval '30 minutes'
              AND (NOT m.archived OR %s) AND m.index_failures < 3
            ORDER BY m.sent_at DESC NULLS LAST LIMIT %s""", (archive_done, limit)).fetchall()


def mark_indexed(c, message_id: int) -> None:
    c.execute("UPDATE messages SET indexed_at = now() WHERE id = %s", (message_id,))


def add_index_failure(c, message_id: int) -> int:
    return c.execute("UPDATE messages SET index_failures = index_failures + 1 WHERE id = %s RETURNING index_failures",
                     (message_id,)).fetchone()["index_failures"]


def summary_line(c, message_id: int) -> dict | None:
    """Subject, sender and date of an email (reminders: the email an event comes from)."""
    return c.execute(f"SELECT m.subject, m.from_name, m.sent_at, {GMAIL_IDS} FROM messages m WHERE m.id = %s",
                     (message_id,)).fetchone()


# --- facts (facts.py) --------------------------------------------------------------------------------
def skip_facts_without_hints(c) -> None:
    """As they come: the emails where sorting found no fact are marked read without a call."""
    c.execute("UPDATE messages SET facts_at = now() WHERE facts_at IS NULL AND fact_hints IS NULL")


def unread_for_facts(c, limit: int) -> list[dict[str, Any]]:
    """Emails not yet read for the facts, from the oldest to the latest (format shared with the documents)."""
    return c.execute(
        """SELECT 'm' AS kind, id, id AS message_id, NULL::bigint AS document_id, sent_at AS at, from_name, from_addr,
                  is_mine, subject, summary, fact_hints, NULL AS filename, NULL AS source_path
           FROM messages WHERE facts_at IS NULL AND summary IS NOT NULL AND importance <> 'ignore'
           ORDER BY sent_at NULLS FIRST LIMIT %s""", (limit,)).fetchall()


def mark_facts_read(c, ids: list[int]) -> None:
    c.execute("UPDATE messages SET facts_at = now() WHERE id = ANY(%s)", (ids,))


def facts_backlog(c) -> dict:
    """Emails still to read for the facts: count (n) and approximate size in characters (ch) (cost estimate)."""
    return c.execute("""SELECT count(*) n, coalesce(sum(length(summary) + length(coalesce(subject, '')) + 60), 0) ch
                        FROM messages WHERE facts_at IS NULL AND summary IS NOT NULL AND importance <> 'ignore'""").fetchone()


# --- bank (connectors/bank) ----------------------------------------------------------------------------------
def mentioning(c, words: str, *, near: date, limit: int = 2) -> list[dict]:
    """Emails that mention these words (full text), the closest to a date first (sent_at, from_name,
    subject, summary): hints to categorize a bank counterparty. Same expression as the messages_fts index."""
    cfg = text_search.config()
    return c.execute(
        f"""SELECT sent_at, from_name, subject, summary FROM messages
           WHERE to_tsvector({cfg}, coalesce(subject, '') || ' ' || coalesce(from_name, '') || ' ' ||
             coalesce(from_addr, '') || ' ' || coalesce(summary, '') || ' ' || coalesce(body, ''))
             @@ plainto_tsquery({cfg}, %s)
           ORDER BY abs(extract(epoch FROM sent_at - %s::date)) LIMIT %s""", (words, near, limit)).fetchall()


def set_notice(c, message_id: int, notice: dict | None) -> None:
    """Telegram notice still to send for this email (None: sent, or nothing to send)."""
    c.execute("UPDATE messages SET notice = %s WHERE id = %s", (None if notice is None else Jsonb(notice), message_id))


def pending_notice(c, message_id: int) -> dict | None:
    r = c.execute("SELECT notice FROM messages WHERE id = %s", (message_id,)).fetchone()
    return r["notice"] if r else None
