"""Table `sync_state`: technical state per external component (connector, provider, channel): sync
cursors, authorization in progress, quota or expiry alerts already sent.

Components: gmail, google, gcal, gdrive, bank, flights, parcels, telegram, llm.
"""
from typing import Any


def get(c, connector: str, *, key: str, default: Any = None) -> Any:
    r = c.execute("SELECT value FROM sync_state WHERE connector=%s AND key=%s", (connector, key)).fetchone()
    return r["value"] if r else default


def put(c, connector: str, *, key: str, value: Any) -> None:
    c.execute("INSERT INTO sync_state(connector, key, value) VALUES (%s, %s, %s) "
              "ON CONFLICT (connector, key) DO UPDATE SET value=excluded.value, updated_at=now()",
              (connector, key, str(value)))


def delete(c, connector: str, *, key: str) -> None:
    c.execute("DELETE FROM sync_state WHERE connector=%s AND key=%s", (connector, key))
