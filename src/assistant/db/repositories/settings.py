"""Table `settings`: settings changeable while running (bank thresholds, today's budget, Drive scope).

Values as text (converted by the caller); a missing key = the code's default value.
"""
from typing import Any


def get(c, key: str, default: Any = None) -> Any:
    r = c.execute("SELECT value FROM settings WHERE key=%s", (key,)).fetchone()
    return r["value"] if r else default


def put(c, key: str, value: Any) -> None:
    c.execute("INSERT INTO settings(key, value) VALUES (%s, %s) "
              "ON CONFLICT (key) DO UPDATE SET value=excluded.value, updated_at=now()", (key, str(value)))


def delete(c, key: str) -> None:
    c.execute("DELETE FROM settings WHERE key=%s", (key,))
