"""Table `todos`: tasks (proposed by the sorting of an email, added in conversation; status proposed, open, done)."""
from datetime import date


def get(c, todo_id: int) -> dict | None:
    return c.execute("SELECT * FROM todos WHERE id=%s", (todo_id,)).fetchone()


def propose_from_mail(c, text: str, *, due: date | None, message_id: int) -> int:
    """Task taken from an email (the table's default status: to confirm by button)."""
    return c.execute(
        "INSERT INTO todos(text, due, message_id) VALUES (%s,%s,%s) RETURNING id",
        (text, due, message_id),
    ).fetchone()["id"]


def add(c, text: str, due: date | None) -> None:
    """Task requested by the user: open right away."""
    c.execute("INSERT INTO todos(text, due, status) VALUES (%s, %s, 'open')", (text, due))


def set_status(c, todo_id: int, status: str) -> None:
    """status: 'open' (proposed task accepted) or 'done'."""
    c.execute("UPDATE todos SET status=%s WHERE id=%s", (status, todo_id))


def open_by_due(c) -> list[dict]:
    """Open tasks, closest due date first (without due date at the end)."""
    return c.execute("SELECT * FROM todos WHERE status='open' ORDER BY due NULLS LAST, id").fetchall()


def open_by_id(c) -> list[dict]:
    return c.execute("SELECT * FROM todos WHERE status='open' ORDER BY id").fetchall()


def open_due_between(c, *, start: date, end: date) -> list[dict]:
    """Open tasks whose due date falls between start and end (included)."""
    return c.execute("SELECT * FROM todos WHERE status='open' AND due BETWEEN %s AND %s ORDER BY due",
                     (start, end)).fetchall()
