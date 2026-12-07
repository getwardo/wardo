"""Table `documents`: email attachments (`message_id`, source 'gmail') and Drive files (source 'drive',
`external_id` = the file's id, `source_path` = folders/name). Extracted text, summary, local copy (`path`).

Rows returned with their email (`get`) carry `gm_msgid` (Gmail id of the email, NULL otherwise):
that is what the model and Gmail see.
"""
from datetime import datetime
from typing import Any

from .messages import GMAIL_IDS

DRIVE = "drive"
GMAIL = "gmail"


def get(c, document_id: int) -> dict | None:
    """Document and, for an attachment, its email (date, sender, subject, gm_msgid)."""
    return c.execute(
        f"""SELECT d.*, m.sent_at, m.from_name, m.from_addr, m.subject, {GMAIL_IDS}
            FROM documents d LEFT JOIN messages m ON m.id = d.message_id WHERE d.id = %s""",
        (document_id,)).fetchone()


def exists_attachment(c, message_id: int, filename: str) -> bool:
    return c.execute("SELECT 1 FROM documents WHERE message_id = %s AND filename = %s",
                     (message_id, filename)).fetchone() is not None


def text_by_sha(c, sha256: str) -> dict | None:
    """Same file already read elsewhere (another email): its text, without a new extraction."""
    return c.execute("SELECT text, pages, method FROM documents WHERE sha256 = %s AND text IS NOT NULL LIMIT 1",
                     (sha256,)).fetchone()


def insert_attachment(c, message_id: int, *, filename: str, mime: str | None, size: int, sha256: str, path: str,
                      pages: int | None, method: str, text: str | None, summary: str | None) -> int:
    return c.execute(
        """INSERT INTO documents(source, message_id, filename, mime, size, sha256, path, pages, method, text, summary)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
        (GMAIL, message_id, filename, mime, size, sha256, path, pages, method, text, summary)).fetchone()["id"]


def delete_unindexed_attachments(c, message_id: int) -> None:
    """Attachments saved but without passages (interrupted indexing): to redo."""
    c.execute("""DELETE FROM documents d WHERE message_id = %s AND text IS NOT NULL
                 AND NOT EXISTS (SELECT 1 FROM chunks ch WHERE ch.document_id = d.id)""", (message_id,))


def readable_of_message(c, message_id: int) -> list[dict]:
    """Readable attachments of an email (read_document)."""
    return c.execute("SELECT id, filename, pages, summary FROM documents WHERE message_id = %s AND text IS NOT NULL",
                     (message_id,)).fetchall()


def attachments_of_message(c, message_id: int) -> list[dict]:
    """Attachments of an email, records left out (reminders: tickets, notices to attach)."""
    return c.execute("SELECT id, filename, summary FROM documents WHERE message_id = %s AND method <> 'reference'",
                     (message_id,)).fetchall()


def local_copies_of_message(c, message_id: int) -> list[dict]:
    return c.execute("SELECT filename, path FROM documents WHERE message_id = %s AND path IS NOT NULL",
                     (message_id,)).fetchall()


# --- files of an external source (Drive) -------------------------------------------------------------
def replace_external(c, source: str, *, external_id: str, source_path: str, modified_at: datetime | None,
                     filename: str,
                     mime: str | None = None, size: int | None = None, sha256: str | None = None,
                     path: str | None = None, pages: int | None = None, method: str, text: str | None = None,
                     summary: str | None = None) -> int:
    """New version of a file: the old one is deleted (its passages with it), the new one inserted."""
    delete_external(c, source, external_id=external_id)
    return c.execute(
        """INSERT INTO documents(source, external_id, source_path, modified_at, filename, mime, size, sha256, path,
                                 pages, method, text, summary)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
        (source, external_id, source_path, modified_at, filename, mime, size, sha256, path, pages, method, text,
         summary)).fetchone()["id"]


def delete_external(c, source: str, *, external_id: str) -> None:
    c.execute("DELETE FROM documents WHERE source = %s AND external_id = %s", (source, external_id))


def external_present(c, source: str, *, external_id: str, source_path: str) -> None:
    """File still there (or back from the trash), maybe moved."""
    c.execute("UPDATE documents SET gone_at = NULL, source_path = %s WHERE source = %s AND external_id = %s",
              (source_path, source, external_id))


def external_gone(c, source: str, *, external_id: str) -> None:
    """File deleted from the source: memory kept, disappearance date noted."""
    c.execute("UPDATE documents SET gone_at = now() WHERE source = %s AND external_id = %s AND gone_at IS NULL",
              (source, external_id))


# --- facts (facts.py) --------------------------------------------------------------------------------
def unread_for_facts(c, limit: int) -> list[dict[str, Any]]:
    """Documents not yet read for the facts, from the oldest to the latest (format shared with the emails)."""
    return c.execute(
        """SELECT 'd' AS kind, d.id, d.message_id, d.id AS document_id,
                  coalesce(m.sent_at, d.modified_at, d.created_at) AS at, m.from_name, m.from_addr,
                  coalesce(m.is_mine, false) AS is_mine, m.subject, d.summary, NULL AS fact_hints, d.filename,
                  d.source_path
           FROM documents d LEFT JOIN messages m ON m.id = d.message_id
           WHERE d.facts_at IS NULL AND d.summary IS NOT NULL AND d.method NOT IN ('reference', 'error', 'empty')
           ORDER BY 5 NULLS FIRST LIMIT %s""", (limit,)).fetchall()


def mark_facts_read(c, ids: list[int]) -> None:
    c.execute("UPDATE documents SET facts_at = now() WHERE id = ANY(%s)", (ids,))


def facts_backlog(c) -> dict:
    """Documents still to read for the facts: count (n) and approximate size in characters (ch)."""
    return c.execute("""SELECT count(*) n, coalesce(sum(length(summary) + 80), 0) ch FROM documents
                        WHERE facts_at IS NULL AND summary IS NOT NULL AND method NOT IN ('reference', 'error', 'empty')""").fetchone()


def pdf_stats(c) -> dict:
    """Memorized PDFs: count (n), of which scanned (scans, read by transcription) and their average page count."""
    return c.execute(
        """SELECT count(*) AS n, count(*) FILTER (WHERE method = 'transcription') AS scans,
                  avg(pages) FILTER (WHERE method = 'transcription') AS pages
           FROM documents WHERE mime = 'application/pdf' OR filename ILIKE '%%.pdf'""").fetchone()
