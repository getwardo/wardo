"""Table `drive_files`: files seen in Google Drive and what became of them (pending, indexed, referenced, proposed,
refused, skipped, unsupported, error, gone; `approved` = in the scope or accepted by the user).

`base` = (name, path, mime, size, modified_at), as read from Google.
"""


def get(c, file_id: str) -> dict | None:
    return c.execute("SELECT * FROM drive_files WHERE file_id=%s", (file_id,)).fetchone()


def upsert_referenced(c, file_id: str, *, base: tuple, note: str | None) -> None:
    """Record without content (name, location, link)."""
    c.execute("""INSERT INTO drive_files(file_id, name, path, mime, size, modified_at, status, note)
                 VALUES (%s,%s,%s,%s,%s,%s,'referenced',%s)
                 ON CONFLICT (file_id) DO UPDATE SET name=excluded.name, path=excluded.path, mime=excluded.mime,
                   size=excluded.size, modified_at=excluded.modified_at, status='referenced', note=excluded.note,
                   updated_at=now()""", (file_id, *base, note))


def update_approved(c, file_id: str, *, base: tuple, status: str) -> None:
    """Kept file seen again: metadata and status; tries reset if it goes back to pending."""
    c.execute("""UPDATE drive_files SET name=%s, path=%s, mime=%s, size=%s, modified_at=%s, status=%s,
                 tries=CASE WHEN %s='pending' AND status<>'pending' THEN 0 ELSE tries END, updated_at=now()
                 WHERE file_id=%s""", (*base, status, status, file_id))


def upsert_pending(c, file_id: str, base: tuple) -> None:
    """File to index (in the scope)."""
    c.execute("""INSERT INTO drive_files(file_id, name, path, mime, size, modified_at, approved, status, note)
                 VALUES (%s,%s,%s,%s,%s,%s,true,'pending',NULL)
                 ON CONFLICT (file_id) DO UPDATE SET name=excluded.name, path=excluded.path, mime=excluded.mime,
                   size=excluded.size, modified_at=excluded.modified_at, approved=true, status='pending', tries=0,
                   note=NULL, updated_at=now()""", (file_id, *base))


def update_seen(c, file_id: str, *, base: tuple, status: str, note: str | None) -> None:
    """File already seen, not kept: metadata, status and note refreshed."""
    c.execute("UPDATE drive_files SET name=%s, path=%s, mime=%s, size=%s, modified_at=%s, status=%s, note=%s, "
              "updated_at=now() WHERE file_id=%s", (*base, status, note, file_id))


def insert(c, file_id: str, *, base: tuple, status: str, note: str | None) -> None:
    c.execute("INSERT INTO drive_files(file_id, name, path, mime, size, modified_at, status, note) "
              "VALUES (%s,%s,%s,%s,%s,%s,%s,%s)", (file_id, *base, status, note))


def mark_gone(c, file_id: str) -> None:
    c.execute("UPDATE drive_files SET status='gone', updated_at=now() WHERE file_id=%s AND status<>'gone'", (file_id,))


def present_ids(c) -> list[str]:
    """Files not yet noted as gone."""
    return [r["file_id"] for r in c.execute("SELECT file_id FROM drive_files WHERE status <> 'gone'").fetchall()]


def to_ask(c) -> list[dict]:
    """Files to propose to the user (message not sent yet), by path."""
    return c.execute("SELECT * FROM drive_files WHERE status='proposed' AND note='a_demander' ORDER BY path").fetchall()


def set_note(c, numbers: list[int], note: str | None) -> None:
    """Note of the files (key `n`): 'lot:<n>' for a batch proposed at once, NULL once asked."""
    c.execute("UPDATE drive_files SET note=%s WHERE n = ANY(%s)", (note, numbers))


def answer(c, n: int, accepted: bool) -> int:
    """Answer to a proposal (file `n` or batch 'lot:<n>'): to index, or refused. Returns the number of
    files concerned."""
    rows = c.execute(
        f"""UPDATE drive_files SET {"approved=true, status='pending', tries=0" if accepted else "status='refused'"},
              updated_at=now()
            WHERE (n=%s OR note=%s) AND status='proposed' RETURNING n""", (n, f"lot:{n}")).fetchall()
    return len(rows)


def failed(c, file_id: str, *, tries: int, status: str, note: str) -> None:
    c.execute("UPDATE drive_files SET tries=%s, status=%s, note=%s, updated_at=now() WHERE file_id=%s",
              (tries, status, note, file_id))


def indexed(c, file_id: str) -> None:
    c.execute("UPDATE drive_files SET status='indexed', indexed_modified=modified_at, tries=0, note=NULL, "
              "updated_at=now() WHERE file_id=%s", (file_id,))


def next_pending(c) -> dict | None:
    """The next file to index (the most recently modified)."""
    return c.execute("SELECT * FROM drive_files WHERE status='pending' ORDER BY modified_at DESC NULLS LAST "
                     "LIMIT 1").fetchone()


def count_pending(c) -> int:
    return c.execute("SELECT count(*) n FROM drive_files WHERE status='pending'").fetchone()["n"]


def any_pending(c) -> bool:
    return c.execute("SELECT 1 FROM drive_files WHERE status='pending' LIMIT 1").fetchone() is not None


def import_counts(c) -> dict:
    """Import summary: files indexed (ok) and in error (err)."""
    return c.execute("""SELECT count(*) FILTER (WHERE status='indexed') AS ok,
                               count(*) FILTER (WHERE status='error') AS err FROM drive_files""").fetchone()
