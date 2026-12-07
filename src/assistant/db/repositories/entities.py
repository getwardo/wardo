"""Entities: `businesses` (the user's activities), `parties` (people and organizations, with their email
addresses and domains in `party_addresses`) and `party_links` (link from an entity to an email, a follow-up, a bank
transaction, a document or an activity, with an optional role).

Addresses and domains stored in lower case; an address or a domain belongs to only one entity (otherwise
psycopg.errors.UniqueViolation). No automatic filling here: the caller decides.
"""
from collections.abc import Iterable

# target of a link -> column of party_links
TARGETS = {"message": "message_id", "topic": "topic_id", "transaction": "transaction_id", "document": "document_id",
           "business": "business_id"}
_TARGET_COLS = ", ".join(TARGETS.values())


def _clean(s: str) -> str:
    return s.strip().lower()


# --- activities -----------------------------------------------------------------------------------------
def create_business(c, name: str, *, description: str | None = None, status: str = "active") -> int:
    return c.execute("INSERT INTO businesses(name, description, status) VALUES (%s, %s, %s) RETURNING id",
                     (name.strip(), description, status)).fetchone()["id"]


def get_business(c, business_id: int) -> dict | None:
    return c.execute("SELECT * FROM businesses WHERE id = %s", (business_id,)).fetchone()


def business_by_name(c, name: str) -> dict | None:
    return c.execute("SELECT * FROM businesses WHERE lower(name) = %s", (_clean(name),)).fetchone()


def list_businesses(c, status: str | None = None) -> list[dict]:
    return c.execute("SELECT * FROM businesses WHERE %(s)s::text IS NULL OR status = %(s)s ORDER BY lower(name)",
                     {"s": status}).fetchall()


def set_business_status(c, business_id: int, status: str) -> None:
    c.execute("UPDATE businesses SET status = %s, updated_at = now() WHERE id = %s", (status, business_id))


# --- people and organizations ------------------------------------------------------------------------------
def create_party(c, kind: str, *, name: str, emails: Iterable[str] = (), domains: Iterable[str] = (),
                 notes: str | None = None) -> int:
    pid = c.execute("INSERT INTO parties(kind, name, notes) VALUES (%s, %s, %s) RETURNING id",
                    (kind, name.strip(), notes)).fetchone()["id"]
    for e in emails:
        add_address(c, pid, email=e)
    for d in domains:
        add_address(c, pid, domain=d)
    return pid


def add_address(c, party_id: int, *, email: str | None = None, domain: str | None = None) -> None:
    """Adds an email address or a domain (already this entity's: no effect)."""
    if (email is None) == (domain is None):
        raise ValueError("an email address or a domain, not both")
    kind, value = ("email", _clean(email)) if email is not None else ("domain", _clean(domain).lstrip("@"))
    r = c.execute("SELECT party_id FROM party_addresses WHERE kind = %s AND value = %s", (kind, value)).fetchone()
    if r and r["party_id"] != party_id:
        raise ValueError(f"{value} already belongs to another entity ({r['party_id']})")
    if not r:
        c.execute("INSERT INTO party_addresses(party_id, kind, value) VALUES (%s, %s, %s)", (party_id, kind, value))


def get_party(c, party_id: int) -> dict | None:
    p = c.execute("SELECT * FROM parties WHERE id = %s", (party_id,)).fetchone()
    if p:
        rows = c.execute("SELECT kind, value FROM party_addresses WHERE party_id = %s ORDER BY kind, value",
                         (party_id,)).fetchall()
        p["emails"] = [r["value"] for r in rows if r["kind"] == "email"]
        p["domains"] = [r["value"] for r in rows if r["kind"] == "domain"]
    return p


def find_by_email(c, email: str) -> dict | None:
    """Entity of an address: the exact address first, otherwise the organization that owns its domain."""
    addr = _clean(email)
    r = c.execute("SELECT party_id FROM party_addresses WHERE kind = 'email' AND value = %s", (addr,)).fetchone()
    if not r and "@" in addr:
        r = c.execute("SELECT party_id FROM party_addresses WHERE kind = 'domain' AND value = %s",
                      (addr.rsplit("@", 1)[1],)).fetchone()
    return get_party(c, r["party_id"]) if r else None


def find_by_domain(c, domain: str) -> dict | None:
    r = c.execute("SELECT party_id FROM party_addresses WHERE kind = 'domain' AND value = %s",
                  (_clean(domain).lstrip("@"),)).fetchone()
    return get_party(c, r["party_id"]) if r else None


def list_parties(c, kind: str | None = None) -> list[dict]:
    return c.execute("SELECT * FROM parties WHERE %(k)s::text IS NULL OR kind = %(k)s ORDER BY lower(name), id",
                     {"k": kind}).fetchall()


# --- links -----------------------------------------------------------------------------------------------
def link(c, party_id: int, *, target: str, target_id: int, role: str | None = None) -> int:
    """Links an entity to an object (target: message, topic, transaction, document, business). Idempotent: the same
    link (object and role) returns its existing id."""
    col = TARGETS[target]
    r = c.execute(f"""INSERT INTO party_links(party_id, {col}, role) VALUES (%s, %s, %s)
                      ON CONFLICT DO NOTHING RETURNING id""", (party_id, target_id, role)).fetchone()
    if r:
        return r["id"]
    return c.execute(f"""SELECT id FROM party_links WHERE party_id = %s AND {col} = %s
                           AND role IS NOT DISTINCT FROM %s""", (party_id, target_id, role)).fetchone()["id"]


def unlink(c, link_id: int) -> None:
    c.execute("DELETE FROM party_links WHERE id = %s", (link_id,))


def _target(r: dict) -> dict:
    kind = next(k for k, col in TARGETS.items() if r[col] is not None)
    return {"id": r["id"], "party_id": r["party_id"], "target": kind, "target_id": r[TARGETS[kind]], "role": r["role"],
            "created_at": r["created_at"]}


def links_of(c, party_id: int, target: str | None = None) -> list[dict]:
    """Links of an entity (all, or to one type of object), from the oldest to the latest."""
    where = f" AND {TARGETS[target]} IS NOT NULL" if target else ""
    rows = c.execute(f"SELECT id, party_id, {_TARGET_COLS}, role, created_at FROM party_links "
                     f"WHERE party_id = %s{where} ORDER BY created_at, id", (party_id,)).fetchall()
    return [_target(r) for r in rows]


def parties_of(c, target: str, target_id: int) -> list[dict]:
    """Entities linked to an object, with the link's role."""
    col = TARGETS[target]
    return c.execute(f"""SELECT p.*, l.role, l.id AS link_id FROM party_links l JOIN parties p ON p.id = l.party_id
                         WHERE l.{col} = %s ORDER BY l.created_at, l.id""", (target_id,)).fetchall()
