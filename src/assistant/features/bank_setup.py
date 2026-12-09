"""Setting up the bank from Telegram, nothing in a terminal (/connect → “Set up my bank”):

1. Wardo creates its key and sends the certificate as a file, with the steps on Enable Banking (account, application,
   return address = the relay, certificate);
2. the user sends the application id: checked right away (id + key), kept in the settings table;
3. link the accounts in the Enable Banking panel (restricted mode: only linked accounts are readable);
4. country, then bank, chosen with buttons (the bank by its name, searched in Enable Banking's list);
5. consent link (features/banking.start_connect), return fetched through the relay.

Values in .env (ENABLEBANKING_APP_ID, BANK_ASPSP, BANK_COUNTRY) win over those chosen here. Steps waiting for a text
(application id, bank name) last one hour; the free text is only taken when it looks like the expected answer.
"""
import json
import logging
import re
import time
import unicodedata

from .. import db
from ..channels.base import Button, Click, Intercept, Message, kb, notify
from ..connectors import relay
from ..connectors.bank import client as bank
from ..i18n import t
from . import banking

log = logging.getLogger(__name__)

# countries reached by Enable Banking (EEA + United Kingdom)
COUNTRIES = ("FR", "DE", "ES", "IT", "BE", "NL", "PT", "IE", "AT", "LU", "FI", "SE", "DK", "NO", "PL", "CZ", "SK",
             "SI", "HR", "HU", "RO", "BG", "GR", "CY", "MT", "EE", "LV", "LT", "IS", "LI", "GB")
APP_ID = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I)
STEP_SECONDS = 3600
MAX_CHOICES = 8


def _flag(code: str) -> str:
    return "".join(chr(0x1F1E6 + ord(ch) - ord("A")) for ch in code)


def _fold(text: str) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(ch))


def _step() -> str | None:
    """Step waiting for a text. Read for the intercepts, before every free text: an error never blocks the
    conversation (no step then)."""
    try:
        with db.conn() as c:
            raw = db.sync_state.get(c, "bank", key="setup_step")
    except Exception:
        log.exception("bank setup: step")
        return None
    if not raw:
        return None
    step = json.loads(raw)
    return step["step"] if time.time() - step["at"] < STEP_SECONDS else None


def _set_step(step: str | None, **extra) -> None:
    with db.conn() as c:
        if step is None:
            db.sync_state.delete(c, "bank", key="setup_step")
        else:
            db.sync_state.put(c, "bank", key="setup_step", value=json.dumps({"step": step, "at": time.time(), **extra}))


def _step_data() -> dict:
    with db.conn() as c:
        return json.loads(db.sync_state.get(c, "bank", key="setup_step", default="{}") or "{}")


def _save(key: str, value: str) -> None:
    with db.conn() as c:
        db.app_settings.put(c, key, value)


# --- 1. key, certificate and steps -------------------------------------------------------------------------------
def start() -> None:
    """/connect → Set up my bank (or /bank connect while nothing is configured)."""
    if bank.configured():
        ask_country()
        return
    cert = bank.ensure_key()
    redirect = bank.redirect()
    notify(Message(t(
        "💳 To read your bank (read only, it can never move money), I go through Enable Banking, a licensed European "
        "aggregator, free for your own accounts. Once, about 10 minutes, on a computer:\n"
        "1. Create your account: https://enablebanking.com/sign-in/\n"
        "2. Control Panel → Applications → Register a new application: environment Production, name Wardo, your "
        "email; allowed redirect URL: `{redirect}`; privacy and terms addresses: https://getwardo.com.\n"
        "3. For the key, choose to upload a certificate and give the file I send below (wardo-certificate.pem).\n"
        "4. Send me here the application ID it shows (it looks like 1a2b3c4d-5e6f-…).", redirect=redirect)))
    notify(Message(t("Certificate of your Wardo for Enable Banking (public: no secret in it)."),
                   attachment=("wardo-certificate.pem", cert.encode())))
    _set_step("app_id")


# --- 2. application id ---------------------------------------------------------------------------------------------
def _is_app_id(text: str) -> bool:
    return bool(APP_ID.search(text)) and _step() == "app_id"


def _app_id(text: str) -> None:
    m = APP_ID.search(text)
    if not m:
        return
    app = m.group(0).lower()
    with db.conn() as c:
        previous = db.app_settings.get(c, "bank_app_id", default="")
        db.app_settings.put(c, "bank_app_id", app)
    bank.reset_token()
    try:
        info = bank.application()
    except Exception as e:
        with db.conn() as c:  # not kept: a wrong id must not replace a working one
            if previous:
                db.app_settings.put(c, "bank_app_id", previous)
            else:
                db.app_settings.delete(c, "bank_app_id")
        bank.reset_token()
        log.warning("bank setup: application refused: %s", e)
        notify(Message(t("⚠️ Enable Banking does not recognize this application with my certificate. Check the ID, "
                         "and that the certificate uploaded is the file wardo-certificate.pem I sent. Then send the ID "
                         "again.")))
        return
    notify(Message(t("✅ Application “{name}” recognized.\n"
                     "Last step on Enable Banking: open the application → Link accounts, choose your bank and approve "
                     "in its app (in this mode, only the linked accounts can be read). Then pick your bank's country "
                     "below.", name=info.get("name") or "Wardo")))
    ask_country()


# --- 3. country and bank -------------------------------------------------------------------------------------------
def ask_country() -> None:
    rows = [[(f"{_flag(code)} {code}", f"bc:{i}") for i, code in enumerate(COUNTRIES[k:k + 5], start=k)]
            for k in range(0, len(COUNTRIES), 5)]
    notify(Message(t("🏦 Country of your bank?"), kb(*rows)))
    _set_step(None)


def _country_button(click: Click, action: str, n: int) -> None:
    if not 0 <= n < len(COUNTRIES):
        click.ack()
        return
    code = COUNTRIES[n]
    _save("bank_country", code)
    click.ack(code)
    click.close(f"{_flag(code)} {code}")
    _set_step("name")
    notify(Message(t("Type your bank's name (e.g. Revolut, BNP Paribas, ING).")))


def _is_bank_name(text: str) -> bool:
    return (2 <= len(text.strip()) <= 50 and "?" not in text and "://" not in text
            and not relay.handles(text.strip()) and _step() == "name")


def _bank_name(text: str) -> None:
    query = _fold(text.strip())
    try:
        names = bank.banks(bank.country())
    except Exception as e:
        log.warning("bank setup: list of banks: %s", e)
        notify(Message(t("⚠️ I couldn't get the list of banks from Enable Banking ({error}). Type the name again in "
                         "a moment.", error=type(e).__name__)))
        return
    found = [n for n in names if query in _fold(n)]
    found.sort(key=lambda n: (not _fold(n).startswith(query), len(n)))
    if not found:
        notify(Message(t("No bank named “{query}” in {country} at Enable Banking. Try another spelling (or the name "
                         "of the group).", query=text.strip(), country=bank.country())))
        return
    found = found[:MAX_CHOICES]
    _set_step("name", choices=found)
    notify(Message(t("Which one?"), kb(*[[(name[:60], f"bb:{i}")] for i, name in enumerate(found)])))


def _bank_button(click: Click, action: str, n: int) -> None:
    choices = _step_data().get("choices") or []
    if not 0 <= n < len(choices):
        click.ack(t("Type the name again"))
        return
    name = choices[n]
    _save("bank_aspsp", name)
    _set_step(None)
    click.ack(name)
    click.close(name)
    banking.start_connect()


BUTTONS = (Button(("bc",), _country_button, repeatable=True), Button(("bb",), _bank_button))
INTERCEPTS = (Intercept(_is_app_id, _app_id), Intercept(_is_bank_name, _bank_name))
