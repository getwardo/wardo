"""Table `pending_actions`: conversation actions to confirm by button (exchange that read external content)."""


def create(c, action_json: str) -> int:
    return c.execute("INSERT INTO pending_actions(action) VALUES (%s::jsonb) RETURNING id",
                     (action_json,)).fetchone()["id"]


def resolve(c, action_id: int, status: str) -> dict | None:
    """Single use, valid 2 days: sets a pending action to `status` ('done' or 'rejected') and returns it
    (column `action`); None if already handled or expired."""
    return c.execute("""UPDATE pending_actions SET status=%s WHERE id=%s AND status='pending'
                        AND created_at > now() - interval '2 days' RETURNING action""",
                     (status, action_id)).fetchone()
