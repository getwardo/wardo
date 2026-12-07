"""Table `deep_requests`: questions to dig into ("🔎 Dig deeper" button: Sonnet, more searches), once."""


def create(c, question: str) -> int:
    """Requested by the model (dig_deeper action): no first answer yet."""
    return c.execute("INSERT INTO deep_requests(question) VALUES (%s) RETURNING id", (question,)).fetchone()["id"]


def create_answered(c, question: str, *, first_answer: str, channel: str) -> int:
    """Proposed after an answer coming from a search."""
    return c.execute("INSERT INTO deep_requests(question, first_answer, channel) VALUES (%s,%s,%s) RETURNING id",
                     (question, first_answer, channel)).fetchone()["id"]


def start(c, request_id: int) -> dict | None:
    """Marks as running a pending request younger than 2 days; None if already done or expired."""
    return c.execute("UPDATE deep_requests SET status='running' WHERE id=%s AND status='pending' "
                     "AND created_at > now() - interval '2 days' RETURNING *", (request_id,)).fetchone()


def finish(c, request_id: int, *, status: str, cost: float | None) -> None:
    """status: 'done' or 'failed'."""
    c.execute("UPDATE deep_requests SET status=%s, cost=%s WHERE id=%s", (status, cost, request_id))
