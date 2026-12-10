"""Bank, user side: alerts on new transactions (refunded follow-up or paid invoice, duplicate, big expense, new
direct debit, subscription going up, low balance), consent (connection, import, expiry), /bank, review line,
conversation context and tools (search_transactions, bank_summary).
The connector (connectors/bank) reads the bank and categorizes; here we decide what to say."""
import logging
import re
import statistics
import threading
from contextlib import suppress
from datetime import date, datetime, timedelta
from decimal import Decimal

from .. import clock, db
from ..channels.base import Button, Click, Command, Intercept, Message, kb, notify
from ..connectors import relay
from ..connectors.bank import client as bank
from ..connectors.bank.common import EXCLUDED, NON_COURANT, category_label, eur, norm
from ..connectors.base import Alert
from ..i18n import t
from ..settings import settings

log = logging.getLogger(__name__)


# --- consent: connection, initial import, expiry ---------------------------------------------------
def finish_auth(url_or_query: str) -> str:
    """Return from the bank (tailnet page or address pasted back into Telegram). Starts the full import right away:
    at Revolut, history beyond 90 days is only readable for 5 minutes after the approval."""
    text, connected = bank.finish_auth(url_or_query)
    if connected:
        threading.Thread(target=_initial_import, daemon=True, name="banque-import").start()
    return text


def _initial_import():
    try:
        st = bank.sync(on_alert, full=True)
        notify(Message(t("🏦 {bank} import finished: {accounts} account(s), {new} transactions ",
                         bank=bank.aspsp(), accounts=st["accounts"], new=st["new"])
                       + (t("since {since:%d/%m/%Y}", since=st["since"]) if st.get("since") else "") + ".\n"
                       + accounts_text() + "\n\n" + t("I check your accounts 4 times a day; /bank for details.")))
    except Exception as e:
        log.exception("initial bank import")
        with suppress(Exception):
            notify(Message(t("⚠️ {bank} import interrupted ({error}). I'll try again at the next check (over the "
                             "last 90 days only if the 5-minute window has passed).",
                             bank=bank.aspsp(), error=f"{type(e).__name__}: {e}")))


def on_alert(a: Alert) -> None:
    """Events of the bank connector (except the month over: features/review.py)."""
    if a.kind == "synced":
        if a.data["new_ids"]:
            alerts(a.data["new_ids"])
        low_balance_check()
    elif a.kind == "gone":
        notify(Message(t("🏦 Access to {bank} has expired or been withdrawn: I no longer check your accounts (the "
                         "history is kept). To resume: /bank connect.", bank=bank.aspsp())))
    elif a.kind == "expiring":
        stage, until = a.data["stage"], a.data["valid_until"]
        local = until.astimezone(settings.TZ)
        when = t("today") if stage == 0 else t("on {day} at {time}", day=f"{local:%d/%m}", time=f"{local:%H:%M}")
        notify(Message(t("🏦 Your {bank} access expires {when} (180-day rule). To renew it (2 min, approval in the "
                         "bank's app): /bank connect. Nothing is lost otherwise: I just stop checking.",
                         bank=bank.aspsp(), when=when)))


# --- alerts -------------------------------------------------------------------------------------
def _settings(c) -> dict:
    return {"gros": Decimal(db.app_settings.get(c, "bank_big", "300")),
            "solde": Decimal(db.app_settings.get(c, "bank_low", "200"))}


def set_threshold(kind: str, amount: float) -> str:
    k = {"big_expense": "bank_big", "low_balance": "bank_low"}.get(kind)
    if not k or amount is None or amount < 0:
        raise ValueError("unknown setting (big_expense or low_balance) or invalid amount")
    with db.conn() as c:
        db.app_settings.put(c, k, str(Decimal(str(amount)).quantize(Decimal("0.01"))))
    label = t("big expense") if kind == "big_expense" else t("low balance")
    return t("“{label}” threshold: {amount:.0f} €.", label=label, amount=amount)


def fmt_tx(tx: dict, ids: bool = False) -> str:
    amt = eur(tx["amount"], sign=True) + f" {tx['currency']}"
    foreign = tx.get("orig_amount") and tx.get("orig_currency") != tx["currency"]
    orig = f" ({eur(tx['orig_amount'])} {tx['orig_currency']})" if foreign else ""
    pend = f" ({t('pending')})" if tx["status"] == "PDNG" else ""
    who = tx["counterparty"] or tx["label"] or "?"
    lab = f" — {tx['label'][:80]}" if tx.get("label") and tx["label"] != tx["counterparty"] else ""
    cat = f" [{tx['category']}]" if tx.get("category") else ""
    return f"{'tx=' + str(tx['id']) + ' ' if ids else ''}{tx['day']:%d/%m/%Y} {amt}{orig} {who}{lab}{cat}{pend}"


def _amounts_in(text: str) -> set[Decimal]:
    out = set()
    for m in re.finditer(r"(?<![\d.,])(\d{1,3}(?:[  .]\d{3})*|\d+)(?:[.,](\d{2}))?\s?(?:€|eur|euros?)", text, re.I):
        with suppress(Exception):
            out.add(Decimal(re.sub(r"[  .]", "", m.group(1)) + "." + (m.group(2) or "00")))
    return out


def _match_topics(c, tx: dict) -> list[tuple[int, dict, str]]:
    """Follow-ups a transaction can close: refund received (credit) or invoice paid (debit)."""
    kinds = ("return_refund",) if tx["amount"] > 0 else ("invoice_payment",)
    out = []
    words = set(w for w in tx["counterparty_key"].split() if len(w) > 2)
    for top in db.topics.open_of_kinds_created_before(c, list(kinds), tx["day"]):
        notes = " ".join(db.topics.notes_any_order(c, top["id"]))
        amts = _amounts_in(f"{top['title']} {notes}")
        name = norm(f"{top['counterpart'] or ''} {top['title']}")
        name_ok = bool(words & set(name.split()))
        amount_ok = abs(tx["amount"]) in amts
        if amount_ok and name_ok:
            out.append((3, top, t("amount and counterparty")))
        elif name_ok or (amount_ok and abs(tx["amount"]) >= 20):
            out.append((1, top, t("counterparty") if name_ok else t("amount")))
    out.sort(key=lambda x: -x[0])
    return out[:1]


def recurring(c, key: str, before: date, amount_sign: int = -1) -> list[dict]:
    return db.bank.recurring(c, key, before=before, amount_sign=amount_sign)


def alerts(ids: list[int]):
    """Immediate alerts on new transactions (never on the history import)."""
    with db.conn() as c:
        s = _settings(c)
        rows = db.bank.alive_by_ids(c, ids)
        cutoff = clock.home_today() - timedelta(days=5)
        for tx in rows:
            if tx["day"] < cutoff or tx["notified"]:
                continue
            msgs = []
            # 1. refund / invoice follow-up
            for _score, top, why in _match_topics(c, tx):
                m = db.bank.propose_match(c, tx["id"], topic_id=top["id"])
                if m is not None:
                    verb = t("Refund received") if tx["amount"] > 0 else t("Payment")
                    q = t("Shall I close the follow-up?") if tx["amount"] > 0 else t("Invoice paid: shall I close the follow-up?")
                    notify(Message(t("💸 {verb}: {tx}\nMatches the follow-up “{title}” ({why}). {question}",
                                     verb=verb, tx=fmt_tx(tx), title=top["title"], why=why, question=q),
                                   kb([(t("✅ Yes, close"), f"by:{m}"), (t("No"), f"bn:{m}")]), topic_id=top["id"]))
            if tx["amount"] < 0 and tx["category"] not in EXCLUDED:
                # 2. duplicate
                dup = db.bank.duplicate_of(c, tx)
                if dup:
                    msgs.append(t("👯 Possible duplicate: same amount, same counterparty as the transaction of "
                                  "{day:%d/%m}.", day=dup["day"]))
                # 3. big expense
                if -tx["amount"] >= s["gros"]:
                    msgs.append(t("💳 Big expense (threshold {threshold:.0f} €).", threshold=s["gros"]))
                prev = recurring(c, tx["counterparty_key"], tx["day"])
                is_dd = bool(re.search(r"direct debit|prelevement|prlv|sepa dd|mandat", norm(f"{tx['label']} {tx['bank_code']}", 40)))
                if tx["counterparty_key"] != "unknown":
                    # 4. new direct debit
                    if is_dd and not prev:
                        msgs.append(t("🆕 New direct debit: the first time this creditor debits you."))
                    # 5. subscription going up: fixed amount (+5 %) or nearly fixed (+20 %), 3 times in a row
                    elif len(prev) >= 3:
                        base = statistics.median(-p["amount"] for p in prev[:6])
                        spread = max(abs(-p["amount"] - base) for p in prev[:3]) / base if base else 1
                        jump = Decimal("1.05") if spread <= Decimal("0.02") else Decimal("1.2")
                        if spread <= Decimal("0.1") and -tx["amount"] > base * jump:
                            msgs.append(t("📈 Amount going up: usually {usual} €.", usual=eur(base)))
            if msgs:
                notify(Message(f"🏦 {fmt_tx(tx)}\n" + "\n".join(msgs)))
            db.bank.mark_notified(c, tx["id"])


def low_balance_check():
    with db.conn() as c:
        s = _settings(c)
        for a in db.bank.active_accounts_with_balance(c):
            low = a["balance"] < s["solde"] and (a["currency"] or "EUR") == "EUR"
            if low and not a["low_alerted"]:
                db.bank.set_low_alerted(c, a["id"], True)
                notify(Message(t("🪫 Low balance on {name}: {balance} € (threshold {threshold:.0f} €).",
                                 name=a["name"] or t("your account"), balance=eur(a["balance"]), threshold=s["solde"])))
            elif not low and a["low_alerted"]:
                db.bank.set_low_alerted(c, a["id"], False)


def answer_match(match_id: int, yes: bool) -> str:
    with db.tx() as c:  # match, transaction, closed follow-up and note: together
        m = db.bank.proposed_match(c, match_id)
        if not m:
            return t("already handled")
        if not yes:
            db.bank.set_match_status(c, match_id, "rejected")
            return t("no: the follow-up stays open")
        tx = db.bank.get_transaction(c, m["tx_id"])
        db.bank.set_match_status(c, match_id, "done")
        db.bank.link_topic(c, m["tx_id"], topic_id=m["topic_id"])
        db.topics.set_status(c, m["topic_id"], "done")
        note = (t("(bank) received: {tx}", tx=fmt_tx(tx)) if tx["amount"] > 0
                else t("(bank) paid: {tx}", tx=fmt_tx(tx)))
        db.topics.add_note(c, m["topic_id"], note)
    return t("follow-up closed")


# --- reading: /bank, reviews, tools -------------------------------------------------------------
def accounts_text() -> str:
    with db.conn() as c:
        accs = db.bank.active_accounts(c)
    lines = []
    for a in accs:
        bal = f"{eur(a['balance'])} {a['currency'] or ''}" if a["balance"] is not None else "?"
        when = " " + t("(as of {at:%d/%m %H:%M})", at=a["balance_at"].astimezone(settings.TZ)) if a["balance_at"] else ""
        name = a["name"] or a["product"] or t("Account")
        lines.append(f"• {name}{' ' + a['iban'][-4:].rjust(8, '•') if a['iban'] else ''} : {bal}{when}")
    return "\n".join(lines) or t("(no account)")


def month_bounds(d: date) -> tuple[date, date]:
    start = d.replace(day=1)
    return start, (start + timedelta(days=32)).replace(day=1)


def by_category(c, start: date, end: date) -> list[dict]:
    return db.bank.by_category(c, start=start, end=end, excluded=list(EXCLUDED))


def overview() -> str:
    """/bank"""
    if not bank.ready():
        return t("The bank is not set up yet: /connect → “Set up my bank”, I guide you (about 10 minutes, once).")
    with db.conn() as c:
        sess = bank._session(c)
        last = db.sync_state.get(c, "bank", key="last_sync")
        start, end = month_bounds(clock.home_today())
        cats = by_category(c, start, end)
    if not sess:
        return t("🏦 {bank} is not connected (or the access has expired). /bank connect to link it.",
                 bank=bank.aspsp())
    out = [f"🏦 {bank.aspsp()}\n" + accounts_text()]
    spent = sum(-r["total"] for r in cats if r["total"] < 0 and r["category"] not in NON_COURANT)
    if cats:
        out.append(t("This month (as of {today:%d/%m}): {spent} € of everyday spending", today=clock.home_today(),
                     spent=eur(spent, 0)) + "\n" + "\n".join(
            "  " + t("{label}: {amount} € ({n})", label=category_label(r["category"]), amount=eur(-r["total"], 0),
                     n=r["n"])
            + (" — " + t("excluding everyday spending") if r["category"] in NON_COURANT else "")
            for r in cats if r["total"] < 0)[:2500])
    until = sess["valid_until"].astimezone(settings.TZ) if sess["valid_until"] else None
    hours = ", ".join(f"{h} h" for h in settings.BANK_HOURS)
    out.append((t("Access valid until {until:%d/%m/%Y}", until=until) if until else t("Access active"))
               + (t("; last check: {last:%d/%m %H:%M}", last=datetime.fromisoformat(last)) if last else "")
               + t(" (checks at {hours}).", hours=hours))
    return "\n\n".join(out)


def subscriptions(c, today: date | None = None) -> list[dict]:
    """Recurring spending (subscriptions, direct debits, regular transfers): same counterparty, at least 3 different
    months out of the last 6, about once a month, nearly identical amounts."""
    today = today or clock.home_today()
    rows = db.bank.spending_by_counterparty(c, start=today - timedelta(days=190), end=today, excluded=list(EXCLUDED + NON_COURANT))
    out = []
    for r in rows:
        amts = [-a for a in r["amts"]]
        med = statistics.median(amts)
        if med <= 0 or r["n"] > r["months"] * 1.5:
            continue  # frequent purchases at the same merchant, not a subscription
        if statistics.pstdev([float(a) for a in amts]) > float(med) * 0.1:
            continue  # variable amounts (groceries, restaurants...)
        out.append({"name": r["name"], "key": r["counterparty_key"], "last": amts[0], "median": med,
                    "last_day": r["days"][0], "active": (today - r["days"][0]).days <= 40, "category": r["category"]})
    out.sort(key=lambda x: -x["median"])
    return out


def morning_line() -> str | None:
    """One line for the 08:00 review: yesterday's transactions, only if there are any."""
    if not bank.configured():
        return None
    y = clock.home_today() - timedelta(days=1)
    with db.conn() as c:
        if not bank._session(c):
            return None
        rows = db.bank.of_day(c, y, list(EXCLUDED + NON_COURANT))
    if not rows:
        return None
    spent = sum(-r["amount"] for r in rows if r["amount"] < 0)
    got = sum(r["amount"] for r in rows if r["amount"] > 0)
    top = ", ".join(f"{r['counterparty'] or '?'} {eur(-r['amount'])} €" for r in rows if r["amount"] < 0)[:200]
    return (t("💳 Yesterday: {n} transaction(s), {spent} € spent", n=len(rows), spent=eur(spent))
            + (t(", {got} € received", got=eur(got)) if got else "")
            + (f" ({top})" if top else ""))


def context_line() -> str | None:
    if not bank.configured():
        return None
    with db.conn() as c:
        if not bank._session(c):
            return None
    return (f"Bank ({bank.aspsp()}, read only; transactions: tools search_transactions / bank_summary):\n"
            + accounts_text())


def search(query: str, date_from: str | None, date_to: str | None, category: str | None, direction: str | None,
           limit: int = 40) -> str:
    if not bank.configured():
        return "The bank is not configured."
    since = date.fromisoformat(date_from) if date_from else None
    until = date.fromisoformat(date_to) if date_to else None
    words = norm(query, 8).split()  # each word must appear (counterparty, label or normalized key)
    with db.conn() as c:
        tot, rows, cats = db.bank.search(c, since=since, until=until, category=category, direction=direction, words=words,
                                         limit=limit)
        hist = db.bank.history_start(c)
    if not tot["n"]:
        return ("No transaction found." + (f" History available since {hist}." if hist else "")
                + " Try without keywords with a category, or another merchant name.")
    head = (f"{tot['n']} transaction(s) from {tot['a']} to {tot['b']}: spending {-tot['d']:.2f}, income {tot['cr']:.2f}"
            + (" (several currencies: totals in each account's currency)" if tot["cur"] > 1 else " EUR")
            + ". Totals computed by the database: quote them as they are."
            + (f" Bank history available since {hist}." if hist else ""))
    if cats and len(cats) > 1:
        head += "\nBy category: " + ", ".join(f"{r['category']} {r['s']:.2f} ({r['n']})" for r in cats)
    more = f"\n(the {limit} most recent only)" if tot["n"] > limit else ""
    return head + "\n" + "\n".join(fmt_tx(r, ids=True) for r in rows) + more


def summary(date_from: str, date_to: str) -> str:
    if not bank.configured():
        return "The bank is not configured."
    start, end = date.fromisoformat(date_from), date.fromisoformat(date_to) + timedelta(days=1)
    with db.conn() as c:
        cats = by_category(c, start, end)
        subs = subscriptions(c)
    spent = sum(-r["total"] for r in cats if r["total"] < 0 and r["category"] not in NON_COURANT)
    income = sum(r["total"] for r in cats if r["total"] > 0 and r["category"] not in NON_COURANT)
    out = [f"From {date_from} to {date_to} (EUR, excluding transfers between accounts and real estate): everyday spending "
           f"{spent:.2f}, income {income:.2f}.",
           "By category: " + ", ".join(f"{r['category']} {r['total']:.2f} ({r['n']} tx)" for r in cats),
           "Balances:\n" + accounts_text()]
    if subs:
        out.append("Recurring spending detected (last 6 months):\n" + "\n".join(
            f"- {s['name']}: ~{s['median']:.2f} per month, last {s['last']:.2f} on {s['last_day']}"
            + ("" if s["active"] else " (not debited for 40 days: probably stopped)") for s in subs))
    return "\n".join(out)


# --- commands and buttons (full list: features/commands.py; the channel routes) ----------------------------
CONNECT_WORDS = ("connect", "connection", "renew", "connecter", "connexion", "renouveler")


def connected() -> bool:
    """A bank consent is active."""
    with db.conn() as c:
        return db.bank.active_session(c) is not None


def start_connect() -> None:
    """Sends the consent link (/bank connect, /connect button)."""
    if not bank.ready():
        notify(Message(overview()))
        return
    url = bank.auth_url()
    redirect = bank.redirect()
    if relay.handles(redirect):
        notify(Message(t("Open this link on your phone and approve in your bank's app ({bank}: read-only access, up "
                         "to 180 days). I'll confirm here and import your history.", bank=bank.aspsp())
                       + "\n\n" + url))
        state = bank.pending_state()
        if state:
            relay.wait(state, redirect, lambda s: bank.pending_state() == s, _bank_return)
        return
    notify(Message(t("1. Open this link on your phone and approve in your bank's app ({bank}: read-only access, "
                     "up to 180 days).\n"
                     "2. You come back to a “connected” page: that's it. If it doesn't show up, copy its full "
                     "address and paste it here, quickly (valid 30 min; some banks only give the full history in "
                     "the first minutes).", bank=bank.aspsp())
                   + "\n\n" + url))


def _cmd_bank(args: list[str]) -> None:
    arg = args[0].lower() if args else ""
    if arg in CONNECT_WORDS:
        start_connect()
    else:
        notify(Message(overview()))


def _bank_return(text: str) -> None:
    """Bank return address pasted back into the chat: never sent to the model."""
    notify(Message(finish_auth(text) if bank.looks_like_redirect(text) else t("Incomplete address: copy it in full.")))


def _match_button(click: Click, action: str, n: int) -> None:
    """by: / bn: does a transaction settle a follow-up (refund, invoice)?"""
    label = answer_match(n, action == "by")
    click.ack(label)
    click.close(label)


COMMANDS = (Command(("/bank", "/banque"), _cmd_bank, lambda: t("Accounts and this month's spending")),)
BUTTONS = (Button(("by", "bn"), _match_button),)
INTERCEPTS = (Intercept(bank.mentions_redirect, _bank_return),)
