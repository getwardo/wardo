"""Tables `facts` (what the assistant knows about the user: source utilisateur, lecture or email; active or not;
`confirmed` = confirmed by them; `proposed_for` = proposed replacement of a fact they said) and `fact_changes`
(changes taken from emails, announced in the review and undoable)."""
from datetime import date, datetime

# facts to rely on (drafts, bank): said by the user or confirmed by them
TRUSTED = "(source = 'user' OR confirmed)"


def _category_filter(category: str | None, known: list[str]) -> tuple[str, tuple]:
    """Filter of a /memory category; None = misc (none of the known categories)."""
    if category is None:
        return "(category IS NULL OR NOT category = ANY(%s))", (known,)
    return "category = %s", (category,)


# --- reading ------------------------------------------------------------------------------------
def get(c, fact_id: int) -> dict | None:
    return c.execute("SELECT * FROM facts WHERE id=%s", (fact_id,)).fetchone()


def text(c, fact_id: int) -> str | None:
    r = c.execute("SELECT text FROM facts WHERE id=%s", (fact_id,)).fetchone()
    return r["text"] if r else None


def active(c) -> list[dict]:
    """Active facts (full rows), by category then subject (known facts, given to Sonnet)."""
    return c.execute("SELECT * FROM facts WHERE active ORDER BY category NULLS LAST, subject, id").fetchall()


def active_summary(c, trusted_only: bool = False) -> list[dict]:
    """Active facts (id, text, source, category, confirmed, valid_until); trusted_only: only those said or
    confirmed by the user and still true."""
    return c.execute("SELECT id, text, source, category, confirmed, valid_until FROM facts WHERE active"
                     + (f" AND {TRUSTED} AND valid_until IS NULL" if trusted_only else "")
                     + " ORDER BY category NULLS LAST, subject NULLS FIRST, id").fetchall()


def trusted_current_texts(c) -> list[str]:
    """Texts of the trusted facts that are still true, oldest first (bank categorization)."""
    return [r["text"] for r in c.execute(
        "SELECT text FROM facts WHERE active AND (source = 'user' OR confirmed) "
        "AND valid_until IS NULL ORDER BY id").fetchall()]


def active_provenance(c) -> list[dict]:
    """Active facts: category, source, confirmed (/memory)."""
    return c.execute("SELECT category, source, confirmed FROM facts WHERE active").fetchall()


def active_in_category(c, category: str | None, known: list[str]) -> list[dict]:
    where, params = _category_filter(category, known)
    return c.execute(f"SELECT * FROM facts WHERE active AND {where} ORDER BY valid_until NULLS FIRST, subject, id",
                     params).fetchall()


def count_by_category(c) -> dict[str, int]:
    """Active facts per category (None = misc), from the fullest to the emptiest."""
    return {r["category"] or "misc": r["n"] for r in c.execute(
        "SELECT category, count(*) n FROM facts WHERE active GROUP BY 1 ORDER BY 2 DESC").fetchall()}


def proposal_exists(c, fact_id: int, text: str) -> bool:
    return c.execute("SELECT 1 FROM facts WHERE proposed_for=%s AND active=false AND text=%s",
                     (fact_id, text)).fetchone() is not None


# --- writing ------------------------------------------------------------------------------------
def add_said(c, text: str, *, source: str, category: str | None) -> None:
    """Fact kept in conversation (source 'user' or 'read')."""
    c.execute("INSERT INTO facts(text, source, category, seen_at, updated_at) VALUES (%s, %s, %s, now(), now())",
              (text, source, category))


def add_from_source(c, text: str, *, category: str | None, subject: str | None, message_id: int | None,
                    document_id: int | None, seen_at: datetime | None) -> int:
    """Fact taken from an email or a document (source 'email')."""
    return c.execute("""INSERT INTO facts(text, source, category, subject, message_id, document_id, seen_at,
                                          updated_at) VALUES (%s,'email',%s,%s,%s,%s,%s,now()) RETURNING id""",
                     (text, category, subject, message_id, document_id, seen_at)).fetchone()["id"]


def add_proposal(c, text: str, *, category: str | None, subject: str | None, message_id: int | None,
                 document_id: int | None, seen_at: datetime | None, proposed_for: int) -> int:
    """Proposed replacement of a fact said by the user: inactive until they accept it."""
    return c.execute("""INSERT INTO facts(text, source, category, subject, message_id, document_id, seen_at, active,
                                          proposed_for, updated_at)
                        VALUES (%s,'email',%s,%s,%s,%s,%s,false,%s,now()) RETURNING id""",
                     (text, category, subject, message_id, document_id, seen_at, proposed_for)).fetchone()["id"]


def refine(c, fact_id: int, *, text: str, category: str | None, subject: str | None, message_id: int | None,
           document_id: int | None, seen_at: datetime | None) -> None:
    """New version of a fact taken from emails (to confirm again)."""
    c.execute("""UPDATE facts SET text=%s, category=coalesce(%s, category), subject=coalesce(%s, subject),
                   message_id=%s, document_id=%s, seen_at=%s, confirmed=false, updated_at=now() WHERE id=%s""",
              (text, category, subject, message_id, document_id, seen_at, fact_id))


def end(c, fact_id: int, until: date | None) -> None:
    """The fact is no longer true since `until` (None: still true)."""
    c.execute("UPDATE facts SET valid_until=%s, updated_at=now() WHERE id=%s", (until, fact_id))


def restore(c, fact_id: int, *, text: str, seen_at: datetime | None, message_id: int | None, document_id: int | None,
            confirmed: bool | None) -> None:
    """Restores a previous version (undoing a refinement)."""
    c.execute("""UPDATE facts SET text=%s, seen_at=%s, message_id=%s, document_id=%s, confirmed=coalesce(%s, false),
                   updated_at=now() WHERE id=%s""",
              (text, seen_at, message_id, document_id, confirmed, fact_id))


def deactivate(c, fact_id: int) -> None:
    """"Forget" action in conversation (modification date unchanged)."""
    c.execute("UPDATE facts SET active=false WHERE id=%s", (fact_id,))


def retire(c, fact_id: int) -> None:
    """Undoing an addition taken from emails."""
    c.execute("UPDATE facts SET active=false, updated_at=now() WHERE id=%s", (fact_id,))


def forget(c, fact_id: int) -> str | None:
    """🗑 button of /memory: the text of the forgotten fact, None if it already was."""
    r = c.execute("UPDATE facts SET active=false, updated_at=now() WHERE id=%s AND active RETURNING text",
                  (fact_id,)).fetchone()
    return r["text"] if r else None


def accept_proposal(c, fact_id: int) -> None:
    c.execute("UPDATE facts SET active=true, proposed_for=NULL, confirmed=true, updated_at=now() WHERE id=%s",
              (fact_id,))


def delete(c, fact_id: int) -> None:
    c.execute("DELETE FROM facts WHERE id=%s", (fact_id,))


def confirm_category(c, category: str | None, known: list[str]) -> int:
    """Confirms the facts taken from emails of a category; returns their count."""
    where, params = _category_filter(category, known)
    return c.execute(f"UPDATE facts SET confirmed=true, updated_at=now() WHERE active AND source <> 'user' "
                     f"AND NOT confirmed AND {where}", params).rowcount


# --- fact_changes -------------------------------------------------------------------------------
def add_change(c, fact_id: int, *, kind: str, prev: dict | None) -> None:
    """kind: ajout, precision, fin, proposition; prev: the previous version (text, seen_at, message_id, document_id,
    confirmed)."""
    p = prev or {}
    c.execute("""INSERT INTO fact_changes(fact_id, kind, prev_text, prev_seen_at, prev_message_id, prev_document_id,
                                          prev_confirmed) VALUES (%s,%s,%s,%s,%s,%s,%s)""",
              (fact_id, kind, p.get("text"), p.get("seen_at"), p.get("message_id"), p.get("document_id"),
               p.get("confirmed")))


def unannounced_changes(c) -> list[dict]:
    """Changes not yet announced nor undone, with the fact (text, valid_until, proposed_for) and, for a
    proposal, the text of the fact it would replace (old_text)."""
    return c.execute(
        """SELECT ch.*, f.text, f.valid_until, f.proposed_for, o.text AS old_text
           FROM fact_changes ch JOIN facts f ON f.id = ch.fact_id LEFT JOIN facts o ON o.id = f.proposed_for
           WHERE NOT ch.announced AND NOT ch.undone ORDER BY ch.id""").fetchall()


def mark_announced(c, change_ids: list[int]) -> None:
    c.execute("UPDATE fact_changes SET announced=true WHERE id = ANY(%s)", (change_ids,))


def undo_change(c, change_id: int) -> dict | None:
    """Marks a change (not a proposal) as undone and returns it; None if it already was."""
    return c.execute("UPDATE fact_changes SET undone=true WHERE id=%s AND NOT undone AND kind <> 'proposal' "
                     "RETURNING *", (change_id,)).fetchone()


def close_proposal(c, change_id: int) -> int | None:
    """Marks a proposal as handled; returns the proposed fact, None if already handled."""
    r = c.execute("UPDATE fact_changes SET undone=true WHERE id=%s AND NOT undone AND kind='proposal' "
                  "RETURNING fact_id", (change_id,)).fetchone()
    return r["fact_id"] if r else None
