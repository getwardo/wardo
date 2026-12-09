"""Read-only bank (PSD2 via Enable Banking): accounts and transactions copied into the database.

- No action possible on the bank side: the Enable Banking application only has the AIS service (read) and this code
  calls no payment endpoint.
- Authorization: /bank connect -> link -> approval in the bank's app -> back on
  https://<tailnet>:8443/bank/callback (web/app.py) or address pasted back into Telegram. Some banks (Revolut) only
  give the full history for 5 minutes after the approval: the feature starts the full import right away
  ("longest" strategy).
- Sync at the hours settings.BANK_HOURS (PSD2 quotas without the user); categories: categorize.py.
- Events raised (messages decided by features/banking.py and features/review.py): sync done (new transactions),
  consent expiring soon (D-14, D-3, day D), consent lost, month over (monthly review).
Application private key: settings.ENABLEBANKING_KEY_FILE (600, uid 10001, backed up by restic).
"""
import hashlib
import json
import logging
import os
import secrets
import threading
import time as _time
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from urllib.parse import parse_qs, urlparse

import httpx
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

from ... import clock, db
from ...i18n import t
from ...llm import costs
from ...settings import settings
from .. import relay
from ..base import Alert, Emit
from .categorize import categorize_pending
from .common import app_id, aspsp, country, norm

log = logging.getLogger(__name__)

REMIND_DAYS = (14, 3, 0)


_http = httpx.Client(timeout=90)
_lock = threading.Lock()   # one sync at a time (loop + initial import)
_jwt: tuple[str, float] | None = None


class BankError(RuntimeError):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(f"Enable Banking {status} {code}: {message}")
        self.status, self.code = status, code


class SessionGone(BankError):
    """Consent expired, revoked or closed: /bank connect must be done again."""


GONE_CODES = {"EXPIRED_SESSION", "REVOKED_SESSION", "CLOSED_SESSION", "SESSION_DOES_NOT_EXIST", "WRONG_SESSION_STATUS"}
TRANSIENT_CODES = {"ASPSP_ERROR", "ASPSP_TIMEOUT", "ASPSP_RATE_LIMIT_EXCEEDED"}


def configured() -> bool:
    return bool(app_id()) and os.path.exists(settings.ENABLEBANKING_KEY_FILE)


def ready() -> bool:
    """Configured and the bank chosen: the consent link can be made."""
    return configured() and bool(aspsp()) and bool(country())


def transient(e: BaseException) -> bool:
    if isinstance(e, BankError):
        return e.code in TRANSIENT_CODES or e.status >= 500 or e.status in (408, 429)
    return costs.transient(e)


# --- API --------------------------------------------------------------------------------------
def reset_token() -> None:
    """The application changed (id chosen on Telegram): the next call signs a new token."""
    global _jwt
    _jwt = None


def application() -> dict:
    """The Enable Banking application (name, active...): checks the id and the key together."""
    return _api("GET", "/application")


def banks(country_code: str) -> list[str]:
    """Names of the banks Enable Banking reaches in a country."""
    return [a["name"] for a in _api("GET", "/aspsps", {"country": country_code}).get("aspsps", []) if a.get("name")]


def _token() -> str:
    global _jwt
    if _jwt and _jwt[1] > _time.time():
        return _jwt[0]
    import jwt
    with open(settings.ENABLEBANKING_KEY_FILE) as f:
        key = f.read()
    now = int(_time.time())
    tok = jwt.encode({"iss": "enablebanking.com", "aud": "api.enablebanking.com", "iat": now, "exp": now + 3600},
                     key, algorithm="RS256", headers={"kid": app_id()})
    _jwt = (tok, now + 3000)
    return tok


def _api(method: str, path: str, params=None, body=None) -> dict:
    r = _http.request(method, settings.ENABLEBANKING_API + path, params=params, json=body,
                      headers={"Authorization": f"Bearer {_token()}", "Accept": "application/json"})
    if r.status_code >= 400:
        try:
            d = r.json()
        except ValueError:
            d = {}
        code = str(d.get("error") or "")
        msg = str(d.get("message") or r.text[:300])
        if d.get("detail"):
            msg += f" ({str(d['detail'])[:300]})"
        raise (SessionGone if code in GONE_CODES else BankError)(r.status_code, code, msg)
    return r.json() if r.content else {}


def ensure_key() -> str:
    """Creates the application's key pair once (RSA 4096, private key in ENABLEBANKING_KEY_FILE, 600) and returns the
    self-signed certificate (PEM) to paste into the Enable Banking application. Never replaces an existing key."""
    path = settings.ENABLEBANKING_KEY_FILE
    if os.path.exists(path):
        with open(path, "rb") as f:
            key = serialization.load_pem_private_key(f.read(), password=None)
    else:
        key = rsa.generate_private_key(public_exponent=65537, key_size=4096)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                      serialization.NoEncryption()))
    if not isinstance(key, rsa.RSAPrivateKey):
        raise RuntimeError(f"{path} is not an RSA key")
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "wardo")])
    now = datetime.now(UTC)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(days=1))
            .not_valid_after(now + timedelta(days=3650)).sign(key, hashes.SHA256()))
    return cert.public_bytes(serialization.Encoding.PEM).decode()


# --- authorization ------------------------------------------------------------------------------
def auth_url() -> str:
    asp = next((a for a in _api("GET", "/aspsps", {"country": country()}).get("aspsps", [])
                if a["name"].lower() == aspsp().lower()), None)
    if not asp:
        raise RuntimeError(f"{aspsp()} ({country()}) not found at Enable Banking")
    validity = min(int(asp.get("maximum_consent_validity") or 90 * 86400), 180 * 86400)
    until = datetime.now(UTC) + timedelta(seconds=validity - 3600)
    state = secrets.token_urlsafe(24)
    r = _api("POST", "/auth", body={
        "access": {"valid_until": until.isoformat(), "balances": True, "transactions": True},
        "aspsp": {"name": asp["name"], "country": country()}, "state": state, "redirect_url": redirect(),
        "psu_type": "personal", "language": settings.LANGUAGE})
    with db.conn() as c:
        db.sync_state.put(c, "bank", key="oauth_pending", value=json.dumps({"state": state, "at": _time.time()}))
    return r["url"]


CALLBACK_PATH = "/bank/callback"


def redirect() -> str:
    """Return address of the consent, declared in the Enable Banking application: BANK_REDIRECT, otherwise the relay
    (https://getwardo.com/oauth/bank: the same for everyone, no address of your own needed)."""
    return settings.BANK_REDIRECT or relay.address("bank")


def pending_state() -> str | None:
    with db.conn() as c:
        pending = json.loads(db.sync_state.get(c, "bank", key="oauth_pending", default="{}") or "{}")
    return pending.get("state")


def redirect_paths() -> tuple[str, ...]:
    """Paths of the consent return: /bank/callback, and the path of BANK_REDIRECT when it uses another one (the
    address registered at Enable Banking is the one that counts)."""
    own = urlparse(redirect()).path.rstrip("/")
    return tuple(dict.fromkeys(p for p in (CALLBACK_PATH, own) if p))


def mentions_redirect(text: str) -> bool:
    """The text contains a consent return address, complete or not (never sent to the model)."""
    return any(path in text for path in redirect_paths())


def looks_like_redirect(text: str) -> bool:
    return mentions_redirect(text) and "state=" in text


def finish_auth(url_or_query: str) -> tuple[str, bool]:
    """Return from the bank (tailnet page or address pasted back into Telegram). Returns (message, connected);
    connected: the feature starts the full import right away (at Revolut, history beyond 90 days is only readable
    for 5 minutes after the approval)."""
    raw = url_or_query.strip().split()[0]
    q = parse_qs(urlparse(raw).query if "?" in raw else raw.lstrip("?"))
    with db.tx() as c:
        pending = json.loads(db.sync_state.get(c, "bank", key="oauth_pending", default="{}") or "{}")
        if not pending or q.get("state", [""])[0] != pending.get("state") or _time.time() - pending["at"] > 1800:
            return t("Unknown, already used or expired authorization link: do /bank connect again."), False
        db.sync_state.delete(c, "bank", key="oauth_pending")
    if "error" in q or "code" not in q:
        return t("Authorization refused or cancelled by the bank ({error}).", error=q.get("error", ["?"])[0]), False
    s = _api("POST", "/sessions", body={"code": q["code"][0]})
    until = s.get("access", {}).get("valid_until")
    with db.tx() as c:  # new session and its accounts: all or nothing
        db.bank.replace_active_sessions(c)
        db.bank.upsert_session(c, s["session_id"], aspsp=s.get("aspsp", {}).get("name", aspsp()),
                               country=s.get("aspsp", {}).get("country", country()), valid_until=until)
        db.bank.deactivate_accounts(c)
        n = 0
        for a in s.get("accounts", []):
            ident = a.get("account_id") or {}
            iban = ident.get("iban") or (ident.get("other") or {}).get("identification")
            db.bank.upsert_account(c, a.get("identification_hash") or a["uid"], uid=a["uid"], session_id=s["session_id"],
                                   aspsp=s.get("aspsp", {}).get("name", aspsp()),
                                   name=a.get("name") or a.get("product") or a.get("details"), iban=iban, currency=a.get("currency"),
                                   product=a.get("product"))
            n += 1
        db.sync_state.delete(c, "bank", key="gone_notified")
        db.sync_state.delete(c, "bank", key="reminded")
    end = " " + t("until {until:%d/%m/%Y}", until=datetime.fromisoformat(until)) if until else ""
    return t("✅ {bank} connected ({n} account(s), read-only access{end}). I'm importing all the available history: "
             "I'll let you know when it's done.", bank=aspsp(), n=n, end=end), True


def _amount(a: dict | None) -> Decimal | None:
    try:
        return Decimal(str(a["amount"])) if a and a.get("amount") is not None else None
    except Exception:
        return None


def parse_tx(tx: dict) -> dict:
    debit = tx.get("credit_debit_indicator") == "DBIT"
    amt = _amount(tx.get("transaction_amount")) or Decimal(0)
    amt = -abs(amt) if debit else (abs(amt) if tx.get("credit_debit_indicator") == "CRDT" else amt)
    party = (tx.get("creditor") if amt < 0 else tx.get("debtor")) or {}
    rem = [x for x in (tx.get("remittance_information") or []) if x]
    label = " | ".join(rem)
    counterparty = party.get("name") or (rem[0] if rem else None) or (tx.get("bank_transaction_code") or {}).get("description")
    day = tx.get("transaction_date") or tx.get("booking_date") or tx.get("value_date") or clock.home_today().isoformat()
    ex = tx.get("exchange_rate") or {}
    orig = _amount(ex.get("instructed_amount"))
    btc = tx.get("bank_transaction_code") or {}
    return {
        "status": tx.get("status") or "BOOK", "amount": amt,
        "currency": (tx.get("transaction_amount") or {}).get("currency") or "EUR",
        "orig_amount": orig, "orig_currency": (ex.get("instructed_amount") or {}).get("currency") if orig else None,
        "booked": tx.get("booking_date"), "value_date": tx.get("value_date"), "tx_date": tx.get("transaction_date"),
        "day": day, "counterparty": counterparty, "label": label or None,
        "mcc": tx.get("merchant_category_code"),
        "bank_code": " ".join(x for x in (btc.get("description"), btc.get("code"), btc.get("sub_code")) if x) or None,
        "key": norm(counterparty) or norm(label) or "unknown", "entry_reference": tx.get("entry_reference"),
        "raw": tx,
    }


def _ext_ids(txs: list[dict]) -> None:
    """Stable identifier: entry_reference; otherwise a hash (+ rank for two identical transactions on the same day)."""
    seen = defaultdict(int)
    for tx in txs:
        if tx["entry_reference"]:
            tx["ext_id"] = "r:" + tx["entry_reference"]
            continue
        h = hashlib.sha1(f"{tx['status']}|{tx['day']}|{tx['amount']}|{tx['currency']}|{tx['counterparty']}|{tx['label']}"
                         .encode()).hexdigest()[:20]
        seen[h] += 1
        tx["ext_id"] = f"h:{h}:{seen[h]}"


# --- sync -----------------------------------------------------------------------------------------
def _session(c) -> dict | None:
    return db.bank.active_session(c)


def _store(c, acc: dict, txs: list[dict], date_from: date | None) -> list[int]:
    """Stores the transactions; returns the ids of the new ones (a pending one that got booked is not new)."""
    _ext_ids(txs)
    new, seen = [], set()
    for tx in txs:
        seen.add(tx["ext_id"])
        if db.bank.update_by_ext_id(c, acc["id"], tx) is not None:
            continue
        if tx["status"] == "BOOK":  # pending (PDNG) booked under another identifier: same row
            p = db.bank.pending_counterpart(c, acc["id"], tx)
            if p is not None:
                db.bank.replace_pending(c, p, tx)
                continue
        new.append(db.bank.insert_transaction(c, acc["id"], tx))
    if date_from is not None:  # pending ones gone from the bank (cancelled or booked differently)
        db.bank.mark_vanished_pending(c, acc["id"], since=date_from, seen_ext_ids=list(seen))
    return new


def _fetch_transactions(uid: str, date_from: date | None, longest: bool) -> list[dict]:
    out, key, params = [], None, {}
    if longest:
        params["strategy"] = "longest"
    if date_from:
        params["date_from"] = date_from.isoformat()
    for _ in range(500):
        p = dict(params, **({"continuation_key": key} if key else {}))
        d = _api("GET", f"/accounts/{uid}/transactions", p)
        out += [parse_tx(x) for x in d.get("transactions", []) if x.get("status") not in ("RJCT", "CNCL")]
        key = d.get("continuation_key")
        if not key:
            break
    return out


def _balance(uid: str) -> tuple[Decimal | None, str | None]:
    bals = _api("GET", f"/accounts/{uid}/balances").get("balances", [])
    order = ["ITAV", "CLAV", "XPCD", "ITBD", "CLBD", "OTHR", "INFO"]
    bals.sort(key=lambda b: order.index(b.get("balance_type")) if b.get("balance_type") in order else 99)
    for b in bals:
        a = _amount(b.get("balance_amount"))
        if a is not None:
            return a, b.get("balance_type")
    return None, None


def sync(emit: Emit, full: bool = False) -> dict | None:
    """Sync of all the accounts of the active session. full: all the available history (after a consent).
    None if a sync is already running (the initial import waits for it to end). Once the sync is done (and still
    inside the lock): ('bank', 'synced', {'new_ids'}) (new transactions, never those of a history import).
    Consent lost: sessions expired, ('bank', 'gone') once, then SessionGone."""
    st: dict = {"accounts": 0, "new": 0, "since": None}
    if not (_lock.acquire(timeout=600) if full else _lock.acquire(blocking=False)):
        if full:
            raise RuntimeError("bank sync already running")
        return None
    try:
        with db.conn() as c:
            sess = _session(c)
            if not sess:
                return st
            accounts = db.bank.session_accounts(c, sess["session_id"])
        new_ids = []
        for acc in accounts:
            with db.conn() as c:
                last = db.bank.last_booked_day(c, acc["id"])
            if full or not last:
                date_from, longest = None, True
            else:  # 10-day overlap: pending ones booked, transactions dated late
                date_from, longest = min(last, clock.home_today()) - timedelta(days=10), False
            txs = _fetch_transactions(acc["uid"], date_from, longest)
            bal, btype = _balance(acc["uid"])
            with db.tx() as c:  # sync of one account (transactions, vanished pending ones, balance): all or nothing
                old_hist = acc["history_from"]
                ids = _store(c, acc, txs, date_from if date_from else (min((date.fromisoformat(x["day"]) for x in txs), default=None)))
                first = db.bank.first_day(c, acc["id"])
                db.bank.set_balance(c, acc["id"], balance=bal, balance_type=btype, history_from=first)
                if not (full or old_hist is None):
                    new_ids += ids
            st["accounts"] += 1
            st["new"] += len(ids)
            st["since"] = min(filter(None, [st["since"], first])) if first else st["since"]
        with db.conn() as c:
            try:
                categorize_pending(c)
            except Exception as e:  # no category today: caught up at the next sync
                log.warning("categorization: %s: %s", type(e).__name__, e)
            db.sync_state.put(c, "bank", key="last_sync", value=datetime.now(settings.TZ).isoformat())
        emit(Alert("bank", "synced", {"new_ids": new_ids}))
        return st
    except SessionGone:
        with db.conn() as c:
            db.bank.expire_active_sessions(c)
        _gone(emit)
        raise
    finally:
        _lock.release()


def _gone(emit: Emit):
    with db.conn() as c:
        if db.sync_state.get(c, "bank", key="gone_notified"):
            return
        db.sync_state.put(c, "bank", key="gone_notified", value="1")
    emit(Alert("bank", "gone"))


def due_slot(now: datetime | None = None) -> str | None:
    now = now or datetime.now(settings.TZ)
    past = [h for h in settings.BANK_HOURS if h <= now.hour]
    return f"{now:%Y-%m-%d} {max(past):02d}" if past else None


def tick(emit: Emit) -> None:
    """Called at each pass of the loop (5 min): consent expiring soon, sync if a slot is due, month over (monthly
    review)."""
    if not configured():
        return
    with db.conn() as c:
        sess = _session(c)
        done = db.sync_state.get(c, "bank", key="slot")
        retry = float(db.sync_state.get(c, "bank", key="retry_at", default="0"))
    remind(sess, emit)
    if sess:
        slot = due_slot()
        if slot and slot != done and _time.time() >= retry:
            try:
                if sync(emit) is None:
                    return
                with db.tx() as c:
                    db.sync_state.put(c, "bank", key="slot", value=slot)
                    db.sync_state.delete(c, "bank", key="retry_at")
            except SessionGone:
                pass
            except Exception as e:
                with db.conn() as c:  # no more than one try per half hour (bank quotas)
                    db.sync_state.put(c, "bank", key="retry_at", value=_time.time() + 1800)
                if isinstance(e, BankError) and e.code == "ASPSP_RATE_LIMIT_EXCEEDED":
                    log.warning("bank quota reached: next slot")
                    with db.conn() as c:
                        db.sync_state.put(c, "bank", key="slot", value=slot)
                    return
                raise
    month_closed(emit)


def remind(sess: dict | None, emit: Emit):
    """Consent expiring soon (D-14, D-3, day D): ('bank', 'expiring', {stage, valid_until}), once per stage."""
    if not sess or not sess["valid_until"]:
        return
    left = (sess["valid_until"] - datetime.now(UTC)).total_seconds() / 86400
    stages = [d for d in REMIND_DAYS if left <= d]
    if not stages:
        return
    stage = min(stages)
    with db.conn() as c:  # a single message per stage, even if several are crossed at once
        if str(stage) in (db.sync_state.get(c, "bank", key="reminded") or "").split(","):
            return
        db.sync_state.put(c, "bank", key="reminded", value=",".join(str(d) for d in REMIND_DAYS if d >= stage))
    emit(Alert("bank", "expiring", {"stage": stage, "valid_until": sess["valid_until"]}))



# --- month over ---------------------------------------------------------------------------------
def _month(d: date) -> tuple[date, date]:
    start = d.replace(day=1)
    return start, (start + timedelta(days=32)).replace(day=1)


def month_closed(emit: Emit):
    """On the 1st (at the first pass of the month): ('bank', 'month', {start}) if the previous month has
    transactions."""
    today = clock.home_today()
    with db.conn() as c:
        if not _session(c) or db.sync_state.get(c, "bank", key="month_report") == f"{today:%Y-%m}":
            return
        start, end = _month(today - timedelta(days=today.day))
        if not db.bank.any_between(c, start=start, end=end):
            db.sync_state.put(c, "bank", key="month_report", value=f"{today:%Y-%m}")
            return
        db.sync_state.put(c, "bank", key="month_report", value=f"{today:%Y-%m}")
    emit(Alert("bank", "month", {"start": start}))
