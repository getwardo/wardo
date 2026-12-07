"""Bank tables (read-only): `bank_sessions` (consents), `bank_accounts` (accounts, balance),
`bank_transactions` (transactions; status BOOK, PDNG, gone; category and its origin), `bank_categories`
(category per counterparty: key '+' or '-' followed by the normalized counterparty) and `bank_matches`
(transaction / follow-up matches, proposed by button).

Totals and aggregates are computed here, in SQL, never by the model.
"""
from collections.abc import Sequence
from datetime import date
from decimal import Decimal

from psycopg.types.json import Jsonb

# payment in a foreign currency: exchange rate given and different from 1
_FOREIGN = ("raw->'exchange_rate'->>'exchange_rate' IS NOT NULL "
            "AND abs((raw->'exchange_rate'->>'exchange_rate')::numeric - 1) > 0.001")


# --- sessions and accounts -------------------------------------------------------------------
def active_session(c) -> dict | None:
    return c.execute("SELECT * FROM bank_sessions WHERE status='active' ORDER BY created_at DESC LIMIT 1").fetchone()


def replace_active_sessions(c) -> None:
    c.execute("UPDATE bank_sessions SET status='replaced' WHERE status='active'")


def expire_active_sessions(c) -> None:
    c.execute("UPDATE bank_sessions SET status='expired' WHERE status='active'")


def upsert_session(c, session_id: str, *, aspsp: str, country: str, valid_until: str | None) -> None:
    c.execute("INSERT INTO bank_sessions(session_id, aspsp, country, valid_until) VALUES (%s,%s,%s,%s) "
              "ON CONFLICT (session_id) DO UPDATE SET status='active', valid_until=excluded.valid_until",
              (session_id, aspsp, country, valid_until))


def deactivate_accounts(c) -> None:
    c.execute("UPDATE bank_accounts SET active=false")


def upsert_account(c, ident_hash: str, *, uid: str, session_id: str, aspsp: str, name: str | None, iban: str | None,
                   currency: str | None, product: str | None) -> None:
    """Account of the new session (recognized by its identification hash): active."""
    c.execute(
        """INSERT INTO bank_accounts(ident_hash, uid, session_id, aspsp, name, iban, currency, product, active)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,true)
           ON CONFLICT (ident_hash) DO UPDATE SET uid=excluded.uid, session_id=excluded.session_id,
             name=excluded.name, iban=excluded.iban, currency=excluded.currency, product=excluded.product, active=true""",
        (ident_hash, uid, session_id, aspsp, name, iban, currency, product))


def session_accounts(c, session_id: str) -> list[dict]:
    return c.execute("SELECT * FROM bank_accounts WHERE active AND session_id=%s ORDER BY id",
                     (session_id,)).fetchall()


def active_accounts(c) -> list[dict]:
    return c.execute("SELECT * FROM bank_accounts WHERE active ORDER BY id").fetchall()


def active_accounts_with_balance(c) -> list[dict]:
    return c.execute("SELECT * FROM bank_accounts WHERE active AND balance IS NOT NULL").fetchall()


def set_balance(c, account_id: int, *, balance: Decimal | None, balance_type: str | None, history_from: date | None) -> None:
    """Balance read now, statement done now, start of the known history."""
    c.execute("UPDATE bank_accounts SET balance=%s, balance_type=%s, balance_at=now(), last_sync=now(), "
              "history_from=%s WHERE id=%s", (balance, balance_type, history_from, account_id))


def set_low_alerted(c, account_id: int, alerted: bool) -> None:
    c.execute("UPDATE bank_accounts SET low_alerted=%s WHERE id=%s", (alerted, account_id))


def history_start(c) -> date | None:
    """Start of the available history (active accounts)."""
    return c.execute("SELECT min(history_from) AS h FROM bank_accounts WHERE active").fetchone()["h"]


# --- transactions: statement ----------------------------------------------------------------
def _vals(t: dict) -> tuple:
    """Columns of a parsed transaction (bank.parse_tx), in the order of the queries below."""
    return (t["status"], t["amount"], t["currency"], t["orig_amount"], t["orig_currency"], t["booked"],
            t["value_date"], t["tx_date"], t["day"], t["counterparty"], t["label"], t["mcc"], t["bank_code"],
            t["key"], Jsonb(t["raw"]))


def update_by_ext_id(c, account_id: int, t: dict) -> int | None:
    """Transaction already known (same id): updated; returns its id, None if unknown."""
    r = c.execute(
        """UPDATE bank_transactions SET status=%s, amount=%s, currency=%s, orig_amount=%s, orig_currency=%s,
             booked=%s, value_date=%s, tx_date=%s, day=%s, counterparty=%s, label=%s, mcc=%s, bank_code=%s,
             counterparty_key=%s, raw=%s, updated_at=now()
           WHERE account_id=%s AND ext_id=%s RETURNING id""", _vals(t) + (account_id, t["ext_id"])).fetchone()
    return r["id"] if r else None


def pending_counterpart(c, account_id: int, t: dict) -> int | None:
    """Pending one (PDNG, or gone) that a booked transaction replaces: same amount, within 7 days, same
    counterparty (or unknown); the closest in date."""
    r = c.execute(
        """SELECT id FROM bank_transactions WHERE account_id=%s AND status IN ('PDNG','gone') AND amount=%s
             AND abs(day - %s::date) <= 7 AND (counterparty_key=%s OR counterparty_key='unknown' OR %s='unknown')
           ORDER BY abs(day - %s::date) LIMIT 1""",
        (account_id, t["amount"], t["day"], t["key"], t["key"], t["day"])).fetchone()
    return r["id"] if r else None


def replace_pending(c, tx_id: int, t: dict) -> None:
    """The pending one becomes the booked transaction (new id, same columns)."""
    c.execute(
        """UPDATE bank_transactions SET ext_id=%s, status=%s, amount=%s, currency=%s, orig_amount=%s,
             orig_currency=%s, booked=%s, value_date=%s, tx_date=%s, day=%s, counterparty=%s, label=%s,
             mcc=%s, bank_code=%s, counterparty_key=%s, raw=%s, updated_at=now() WHERE id=%s""",
        (t["ext_id"],) + _vals(t) + (tx_id,))


def insert_transaction(c, account_id: int, t: dict) -> int:
    return c.execute(
        """INSERT INTO bank_transactions(account_id, ext_id, status, amount, currency, orig_amount, orig_currency,
             booked, value_date, tx_date, day, counterparty, label, mcc, bank_code, counterparty_key, raw)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
        (account_id, t["ext_id"]) + _vals(t)).fetchone()["id"]


def mark_vanished_pending(c, account_id: int, *, since: date, seen_ext_ids: list[str]) -> None:
    """Pending ones since `since` missing from the statement: cancelled or booked differently."""
    c.execute("UPDATE bank_transactions SET status='gone', updated_at=now() WHERE account_id=%s AND status='PDNG' "
              "AND day >= %s AND NOT (ext_id = ANY(%s))", (account_id, since, seen_ext_ids))


def last_booked_day(c, account_id: int) -> date | None:
    return c.execute("SELECT max(day) AS d FROM bank_transactions WHERE account_id=%s AND status='BOOK'",
                     (account_id,)).fetchone()["d"]


def first_day(c, account_id: int) -> date | None:
    return c.execute("SELECT min(day) AS d FROM bank_transactions WHERE account_id=%s", (account_id,)).fetchone()["d"]


# --- categories ---------------------------------------------------------------------------------
def uncategorized(c) -> list[dict]:
    return c.execute("SELECT * FROM bank_transactions WHERE category IS NULL AND status <> 'gone' ORDER BY day").fetchall()


def known_categories(c) -> dict[str, str]:
    """Category per counterparty key."""
    return {r["key"]: r["category"] for r in c.execute("SELECT key, category FROM bank_categories").fetchall()}


def known_categories_with_source(c) -> dict[str, tuple[str, str]]:
    """(category, origin) per counterparty key."""
    return {r["key"]: (r["category"], r["source"])
            for r in c.execute("SELECT key, category, source FROM bank_categories").fetchall()}


def save_category(c, key: str, *, category: str, source: str, note: str | None) -> None:
    """Category found automatically; a correction by the user is never replaced."""
    c.execute("INSERT INTO bank_categories(key, category, source, note) VALUES (%s,%s,%s,%s) "
              "ON CONFLICT (key) DO UPDATE SET category=excluded.category, source=excluded.source, "
              "note=excluded.note, updated_at=now() WHERE bank_categories.source <> 'user'",
              (key, category, source, note))


def save_user_category(c, key: str, *, category: str) -> None:
    c.execute("INSERT INTO bank_categories(key, category, source) VALUES (%s,%s,'user') "
              "ON CONFLICT (key) DO UPDATE SET category=excluded.category, source='user', updated_at=now()",
              (key, category))


def set_category(c, tx_id: int, *, category: str, source: str) -> None:
    c.execute("UPDATE bank_transactions SET category=%s, category_src=%s WHERE id=%s", (category, source, tx_id))


def set_category_many(c, tx_ids: list[int], *, category: str, source: str) -> None:
    c.execute("UPDATE bank_transactions SET category=%s, category_src=%s WHERE id = ANY(%s)",
              (category, source, tx_ids))


def doubtful_others(c) -> list[dict]:
    """Transactions automatically categorized as "other" (not by the user), by date."""
    return c.execute("SELECT * FROM bank_transactions WHERE category='other' AND coalesce(category_src, '') <> "
                     "'user' AND status <> 'gone' ORDER BY day").fetchall()


def others_total(c) -> dict:
    """Transactions in "other": count (n) and sum (s)."""
    return c.execute("SELECT count(*) n, coalesce(sum(amount), 0) s FROM bank_transactions WHERE category='other'").fetchone()


def all_counterparties(c) -> list[dict]:
    """All transactions: id, counterparty, label (renormalization of the keys)."""
    return c.execute("SELECT id, counterparty, label FROM bank_transactions").fetchall()


def set_counterparty_key(c, tx_id: int, key: str) -> None:
    c.execute("UPDATE bank_transactions SET counterparty_key=%s WHERE id=%s", (key, tx_id))


def reset_auto_categories(c) -> None:
    """Forgets the automatic categorization (table and transactions); keeps the user's corrections."""
    c.execute("DELETE FROM bank_categories WHERE source <> 'user'")
    c.execute("UPDATE bank_transactions SET category=NULL, category_src=NULL WHERE coalesce(category_src, '') <> 'user'")


def count_by_category_source(c) -> list[dict]:
    """Transactions by origin of their category (category_src, n), the most frequent first."""
    return c.execute("SELECT category_src, count(*) n FROM bank_transactions GROUP BY 1 ORDER BY 2 DESC").fetchall()


def keys_like(c, key: str) -> list[dict]:
    """Counterparty keys equal to `key` or extending it (next word), with the direction (credit)."""
    return c.execute("SELECT DISTINCT counterparty_key, amount > 0 AS credit FROM bank_transactions "
                     "WHERE counterparty_key = %s OR counterparty_key LIKE %s", (key, key + " %")).fetchall()


def set_user_category_like(c, key: str, *, category: str) -> int:
    """The user's correction on all the transactions of this counterparty; returns their count."""
    return c.execute("UPDATE bank_transactions SET category=%s, category_src='user' "
                     "WHERE counterparty_key = %s OR counterparty_key LIKE %s", (category, key, key + " %")).rowcount


# --- alerts and matches ------------------------------------------------------------------------
def get_transaction(c, tx_id: int) -> dict | None:
    return c.execute("SELECT * FROM bank_transactions WHERE id=%s", (tx_id,)).fetchone()


def alive_by_ids(c, tx_ids: list[int]) -> list[dict]:
    return c.execute("SELECT * FROM bank_transactions WHERE id = ANY(%s) AND status <> 'gone' ORDER BY day, id",
                     (tx_ids,)).fetchall()


def recurring(c, key: str, *, before: date, amount_sign: int = -1) -> list[dict]:
    """Previous transactions of the counterparty, in the same direction (day, amount), 12 at most, latest first."""
    return c.execute(
        "SELECT day, amount FROM bank_transactions WHERE counterparty_key=%s AND status <> 'gone' AND day < %s "
        "AND sign(amount) = %s ORDER BY day DESC LIMIT 12", (key, before, amount_sign)).fetchall()


def duplicate_of(c, t: dict) -> dict | None:
    """Earlier transaction of the same account, same amount and same (known) counterparty, within 3 days."""
    return c.execute(
        "SELECT * FROM bank_transactions WHERE account_id=%s AND id<>%s AND amount=%s AND counterparty_key=%s "
        "AND counterparty_key<>'unknown' AND status<>'gone' AND abs(day - %s::date) <= 3 AND id < %s LIMIT 1",
        (t["account_id"], t["id"], t["amount"], t["counterparty_key"], t["day"], t["id"])).fetchone()


def mark_notified(c, tx_id: int) -> None:
    c.execute("UPDATE bank_transactions SET notified=true WHERE id=%s", (tx_id,))


def link_topic(c, tx_id: int, *, topic_id: int) -> None:
    c.execute("UPDATE bank_transactions SET topic_id=%s WHERE id=%s", (topic_id, tx_id))


def propose_match(c, tx_id: int, *, topic_id: int) -> int | None:
    """Match proposed; None if it already was."""
    r = c.execute("INSERT INTO bank_matches(tx_id, topic_id) VALUES (%s,%s) ON CONFLICT DO NOTHING RETURNING id",
                  (tx_id, topic_id)).fetchone()
    return r["id"] if r else None


def proposed_match(c, match_id: int) -> dict | None:
    return c.execute("SELECT * FROM bank_matches WHERE id=%s AND status='proposed'", (match_id,)).fetchone()


def set_match_status(c, match_id: int, status: str) -> None:
    """status: 'done' or 'rejected'."""
    c.execute("UPDATE bank_matches SET status=%s WHERE id=%s", (status, match_id))


# --- summaries ----------------------------------------------------------------------------------
def by_category(c, *, start: date, end: date, excluded: list[str]) -> list[dict]:
    """Totals in EUR per category over [start, end) (category, total, n), excluded categories left out, from the
    largest spending to the income."""
    return c.execute(
        """SELECT coalesce(category, 'other') AS category, sum(amount) AS total, count(*) AS n FROM bank_transactions
           WHERE status <> 'gone' AND day >= %s AND day < %s AND coalesce(category, '') <> ALL(%s) AND currency='EUR'
           GROUP BY 1 ORDER BY sum(amount)""", (start, end, excluded)).fetchall()


def spending_by_counterparty(c, *, start: date, end: date, excluded: list[str]) -> list[dict]:
    """Spending per counterparty over [start, end) (counterparty_key, name, amts and days from the latest to the
    oldest, months, category, n), for counterparties seen in at least 3 different months (subscriptions)."""
    return c.execute(
        """SELECT counterparty_key, max(counterparty) AS name, array_agg(amount ORDER BY day DESC) AS amts,
                  array_agg(day ORDER BY day DESC) AS days, count(DISTINCT date_trunc('month', day)) AS months,
                  max(category) AS category, count(*) AS n
           FROM bank_transactions WHERE amount < 0 AND status <> 'gone' AND day >= %s AND day <= %s
             AND counterparty_key <> 'unknown' AND coalesce(category, '') <> ALL(%s)
           GROUP BY counterparty_key HAVING count(DISTINCT date_trunc('month', day)) >= 3""",
        (start, end, excluded)).fetchall()


def of_day(c, day: date, excluded: list[str]) -> list[dict]:
    """Transactions of a day, excluded categories left out, from the largest spending to the income."""
    return c.execute("SELECT * FROM bank_transactions WHERE day=%s AND status<>'gone' AND category <> ALL(%s) "
                     "ORDER BY amount", (day, excluded)).fetchall()


def any_between(c, *, start: date, end: date) -> bool:
    return c.execute("SELECT 1 FROM bank_transactions WHERE day >= %s AND day < %s LIMIT 1",
                     (start, end)).fetchone() is not None


def top_spending(c, *, start: date, end: date, excluded: list[str], limit: int = 8) -> list[dict]:
    """Largest spending per counterparty over [start, end) (name, total, n)."""
    return c.execute(
        """SELECT coalesce(counterparty, '?') AS name, sum(amount) AS total, count(*) AS n FROM bank_transactions
           WHERE status<>'gone' AND day >= %s AND day < %s AND amount < 0 AND category <> ALL(%s)
           GROUP BY 1 ORDER BY 2 LIMIT %s""", (start, end, excluded, limit)).fetchall()


def settled_topics(c, *, start: date, end: date) -> list[dict]:
    """Follow-ups closed by a transaction of [start, end) (title, amount, day)."""
    return c.execute(
        """SELECT t.title, x.amount, x.day FROM bank_matches m JOIN topics t ON t.id=m.topic_id
           JOIN bank_transactions x ON x.id=m.tx_id WHERE m.status='done' AND x.day >= %s AND x.day < %s""",
        (start, end)).fetchall()


def search(c, *, since: date | None = None, until: date | None = None, category: str | None = None,
           direction: str | None = None, words: Sequence[str] = (), limit: int = 40) -> tuple[dict, list[dict], list[dict]]:
    """Transaction search (gone ones left out): period, category, direction ('debit' or 'credit'), words (each must
    appear in the key, the counterparty or the label). Returns (totals: n, d, cr, a, b, cur; the `limit` most
    recent; per category: category, n, s, only if there are more than 3 transactions). Filters as constant
    fragments, bound values."""
    where = ["status <> 'gone'"]
    args: list[object] = []
    if since:
        where.append("day >= %s")
        args.append(since)
    if until:
        where.append("day <= %s")
        args.append(until)
    if category:
        where.append("category = %s")
        args.append(category)
    if direction == "debit":
        where.append("amount < 0")
    elif direction == "credit":
        where.append("amount > 0")
    for w in words:
        where.append("(counterparty_key || ' ' || coalesce(counterparty, '') || ' ' || coalesce(label, '')) ILIKE %s")
        args.append(f"%{w}%")
    w = " AND ".join(where)
    tot = c.execute(f"SELECT count(*) n, coalesce(sum(amount) FILTER (WHERE amount<0),0) d, "
                    f"coalesce(sum(amount) FILTER (WHERE amount>0),0) cr, min(day) a, max(day) b, "
                    f"count(DISTINCT currency) cur FROM bank_transactions WHERE {w}", args).fetchone()
    rows = c.execute(f"SELECT * FROM bank_transactions WHERE {w} ORDER BY day DESC, id DESC LIMIT %s",
                     args + [limit]).fetchall()
    cats = c.execute(f"SELECT category, count(*) n, sum(amount) s FROM bank_transactions WHERE {w} "
                     f"GROUP BY 1 ORDER BY 3", args).fetchall() if tot["n"] > 3 else []
    return tot, rows, cats


# --- location hints (features/where.py) -------------------------------------------------------------------
def foreign_spending_days(c, since: date) -> list[dict]:
    """Days since `since` with spending in a foreign currency (day, names: distinct counterparties)."""
    return c.execute(f"""SELECT day, array_agg(DISTINCT counterparty) names FROM bank_transactions
                         WHERE status <> 'gone' AND amount < 0 AND day >= %s AND {_FOREIGN}
                         GROUP BY day ORDER BY day""", (since,)).fetchall()


def any_foreign_since(c, since: date) -> bool:
    """At least one transaction in a foreign currency since `since` (all, even gone ones or credits)."""
    return c.execute(f"SELECT 1 FROM bank_transactions WHERE day >= %s AND {_FOREIGN} LIMIT 1",
                     (since,)).fetchone() is not None
