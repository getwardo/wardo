"""Table `tg_messages`: Telegram messages sent by the assistant and the object they are about (follow-up, draft,
task, an extension's object: ref_kind, ref_id), to understand a reply from the user to one of them."""


def track(c, message_id: int, *, topic_id: int | None = None, draft_id: int | None = None,
          todo_id: int | None = None, ref: tuple[str, int] | None = None) -> None:
    kind, ref_id = ref or (None, None)
    c.execute(
        "INSERT INTO tg_messages(message_id, topic_id, draft_id, todo_id, ref_kind, ref_id) VALUES (%s,%s,%s,%s,%s,%s) "
        "ON CONFLICT (message_id) DO NOTHING", (message_id, topic_id, draft_id, todo_id, kind, ref_id),
    )


def get(c, message_id: int) -> dict | None:
    return c.execute("SELECT * FROM tg_messages WHERE message_id=%s", (message_id,)).fetchone()
