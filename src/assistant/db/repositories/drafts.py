"""Table `drafts`: reply drafts placed in Gmail (status active, replaced, deleted)."""


def get(c, draft_id: int) -> dict | None:
    return c.execute("SELECT * FROM drafts WHERE id=%s", (draft_id,)).fetchone()


def get_active(c, draft_id: int) -> dict | None:
    return c.execute("SELECT * FROM drafts WHERE id=%s AND status='active'", (draft_id,)).fetchone()


def get_active_for_topic(c, draft_id: int, *, topic_id: int) -> dict | None:
    return c.execute("SELECT * FROM drafts WHERE id=%s AND status='active' AND topic_id=%s",
                     (draft_id, topic_id)).fetchone()


def insert(c, topic_id: int, *, to_addr: str, subject: str, body: str, message_id_hdr: str, in_reply_to: str | None,
           references_hdr: str | None) -> int:
    return c.execute(
        """INSERT INTO drafts(topic_id, to_addr, subject, body, message_id_hdr, in_reply_to, references_hdr)
           VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
        (topic_id, to_addr, subject, body, message_id_hdr, in_reply_to, references_hdr),
    ).fetchone()["id"]


def set_status(c, draft_id: int, status: str) -> None:
    """status: 'replaced' or 'deleted'."""
    c.execute("UPDATE drafts SET status=%s WHERE id=%s", (status, draft_id))
