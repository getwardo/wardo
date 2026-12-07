"""Table `job_state`: state of the background tasks, long ones (archive, facts and Drive imports, parcel
catch-up) or daily ones (review, facts of the day, location): request, progress, done on, paused.
"""
from typing import Any


def get(c, job: str, *, key: str, default: Any = None) -> Any:
    r = c.execute("SELECT value FROM job_state WHERE job=%s AND key=%s", (job, key)).fetchone()
    return r["value"] if r else default


def put(c, job: str, *, key: str, value: Any) -> None:
    c.execute("INSERT INTO job_state(job, key, value) VALUES (%s, %s, %s) "
              "ON CONFLICT (job, key) DO UPDATE SET value=excluded.value, updated_at=now()", (job, key, str(value)))


def delete(c, job: str, *, key: str) -> None:
    c.execute("DELETE FROM job_state WHERE job=%s AND key=%s", (job, key))
