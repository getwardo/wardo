"""`wardo setup [core|google|bank|voice]`: questions one at a time, each key tested as soon as it is typed, answers
written into .env. Nobody edits .env by hand.

Run by the `./wardo` script of the repository, in a throwaway container that has the .env file mounted (the
database is not needed). Only free calls: Telegram getMe, the list of Anthropic / OpenAI models, an IMAP login.
"""
import getpass
import imaplib
import os
import re
import secrets
import sys
from collections.abc import Callable
from contextlib import suppress
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx

from ..connectors import relay
from ..connectors.google import oauth

ENV_DEFAULT = "/setup/.env"
_http = httpx.Client(timeout=20)


# --- .env file -------------------------------------------------------------------------------------------------
class EnvFile:
    """.env read and rewritten in place (the file is a bind mount: no rename); comments and order are kept."""

    def __init__(self, path: str):
        self.path = path
        with open(path) as f:
            self.lines = f.read().splitlines()

    def get(self, key: str) -> str:
        for line in self.lines:
            if line.startswith(f"{key}="):
                return line.split("=", 1)[1].strip()
        return ""

    def set(self, key: str, value: str) -> None:
        if "\n" in value:
            raise ValueError(f"{key}: one line only")
        for i, line in enumerate(self.lines):
            if line.startswith(f"{key}=") or re.match(rf"#\s*{re.escape(key)}=", line):
                self.lines[i] = f"{key}={value}"
                break
        else:
            self.lines.append(f"{key}={value}")
        with open(self.path, "w") as f:  # written at each answer: an interrupted setup keeps what was typed
            f.write("\n".join(self.lines) + "\n")


# --- terminal ---------------------------------------------------------------------------------------------------
def say(text: str = "") -> None:
    print(text, flush=True)


def ask(question: str, default: str = "", secret: bool = False) -> str:
    hint = f" [{'kept' if secret else default}]" if default else ""
    while True:
        try:
            prompt = f"{question}{hint}: "
            # a secret is not shown while typed (nor left on the screen); pasting works as usual
            answer = (getpass.getpass(prompt) if secret and sys.stdin.isatty() else input(prompt)).strip()
        except EOFError:
            sys.exit("\nSetup interrupted.")
        if answer or default:
            return answer or default
        say("  (an answer is needed)")


def ask_checked(question: str, check: Callable[[str], str], default: str = "", secret: bool = False) -> str:
    """Asks until `check` accepts (it returns a short confirmation, or raises ValueError with what to do)."""
    while True:
        value = ask(question, default, secret)
        try:
            say(f"  ✓ {check(value)}")
            return value
        except ValueError as e:
            say(f"  ✗ {e}")
            default = ""


def yes(question: str, default: bool = True) -> bool:
    answer = ask(f"{question} ({'Y/n' if default else 'y/N'})", "y" if default else "n").lower()
    return answer.startswith(("y", "o"))  # yes / oui


# --- checks (free calls only) -------------------------------------------------------------------------------------
def check_telegram(token: str) -> str:
    try:
        r = _http.get(f"https://api.telegram.org/bot{token}/getMe").json()
    except httpx.HTTPError as e:
        raise ValueError(f"Telegram unreachable ({type(e).__name__}): check the server's internet access") from e
    if not r.get("ok"):
        raise ValueError("Telegram refuses this token: copy it again from @BotFather (/mybots → your bot → API Token)")
    return f"bot @{r['result']['username']}"


def check_anthropic(key: str) -> str:
    r = _http.get("https://api.anthropic.com/v1/models", headers={"x-api-key": key, "anthropic-version": "2023-06-01"})
    if r.status_code in (401, 403):
        raise ValueError("Anthropic refuses this key: create one on console.anthropic.com → API keys")
    if r.status_code >= 400:
        raise ValueError(f"Anthropic answered {r.status_code}: try again in a moment")
    return "key accepted (add a few dollars of credit on console.anthropic.com → Billing)"


def check_openai(key: str) -> str:
    r = _http.get("https://api.openai.com/v1/models", headers={"Authorization": f"Bearer {key}"})
    if r.status_code in (401, 403):
        raise ValueError("OpenAI refuses this key: create one on platform.openai.com → API keys")
    if r.status_code >= 400:
        raise ValueError(f"OpenAI answered {r.status_code}: try again in a moment")
    return "key accepted"


def check_gemini(key: str) -> str:
    r = _http.get("https://generativelanguage.googleapis.com/v1beta/models", headers={"x-goog-api-key": key})
    if r.status_code in (400, 401, 403):
        raise ValueError("Google refuses this key: create one on aistudio.google.com/apikey")
    if r.status_code >= 400:
        raise ValueError(f"Google answered {r.status_code}: try again in a moment")
    return "key accepted (check that its project has billing turned on)"


def check_gmail(user: str, password: str) -> str:
    try:
        imap = imaplib.IMAP4_SSL("imap.gmail.com", timeout=30)
    except OSError as e:
        raise ValueError(f"Gmail unreachable ({e}): check the server's internet access") from e
    try:
        imap.login(user, password.replace(" ", ""))
    except imaplib.IMAP4.error as e:
        raise ValueError(
            "Gmail refuses this address or app password. Check that: 2-step verification is on "
            "(myaccount.google.com/signinoptions/two-step-verification), the password was created on "
            "myaccount.google.com/apppasswords (16 letters, not your usual password), and IMAP is on "
            f"(Gmail → Settings → See all settings → Forwarding and POP/IMAP). Google said: {e}") from e
    finally:
        with suppress(Exception):
            imap.logout()
    return "mailbox opened (read only: nothing is marked as read)"


def _email(value: str) -> str:
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value):
        raise ValueError("this does not look like an email address")
    return "ok"


def _timezone(value: str) -> str:
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError) as e:
        raise ValueError("unknown time zone: use the Region/City form, e.g. Europe/Paris or America/New_York") from e
    return value


# --- sections -------------------------------------------------------------------------------------------------------
def core(env: EnvFile) -> None:
    say("\n== You")
    env.set("OWNER_NAME", ask("Your first name (the assistant calls you by it)", env.get("OWNER_NAME")))
    lang = ask("Language of the assistant: en or fr", env.get("LANGUAGE") or "en").lower()[:2]
    lang = lang if lang in ("en", "fr") else "en"
    env.set("LANGUAGE", lang)
    if not env.get("TEXT_SEARCH_CONFIG") or not os.environ.get("WARDO_INSTALLED"):  # fixed at the first start
        env.set("TEXT_SEARCH_CONFIG", "french" if lang == "fr" else "english")
    tz_default = env.get("TZ") if env.get("TZ") not in ("", "UTC") else os.environ.get("HOST_TZ", "UTC")
    env.set("TZ", ask_checked("Your time zone", _timezone, tz_default))
    env.set("HOME_CITY", ask("Your city", env.get("HOME_CITY")))
    env.set("HOME_COUNTRY", ask("Your country", env.get("HOME_COUNTRY")))

    say("\n== Telegram (where you talk with the assistant)")
    say("In Telegram, open @BotFather, send /newbot, choose a name and a username ending in “bot”.\n"
        "BotFather answers with a token like 123456:ABC-DEF…: paste it here.")
    token = ask_checked("Bot token", check_telegram, env.get("TELEGRAM_BOT_TOKEN"), secret=True)
    env.set("TELEGRAM_BOT_TOKEN", token)
    if not env.get("TELEGRAM_CHAT_ID") and not env.get("TELEGRAM_PAIR_CODE"):
        env.set("TELEGRAM_PAIR_CODE", secrets.token_urlsafe(12).replace("-", "x").replace("_", "y"))

    say("\n== Claude (the assistant's brain, billed per use by Anthropic)")
    say("Create a key on https://console.anthropic.com/settings/keys and add a few dollars of credit.")
    env.set("ANTHROPIC_API_KEY", ask_checked("Anthropic API key", check_anthropic, env.get("ANTHROPIC_API_KEY"),
                                             secret=True))
    budget = ask("Daily spending cap for background work, in $", env.get("LLM_DAILY_BUDGET") or "5")
    env.set("LLM_DAILY_BUDGET", budget if re.fullmatch(r"\d+(\.\d+)?", budget) else "5")

    say("\n== Gmail")
    say("The assistant reads your mailbox with an app password (it never sends an email; it only writes drafts).\n"
        "1. 2-step verification must be on: https://myaccount.google.com/signinoptions/two-step-verification\n"
        "2. Create an app password named “Wardo”: https://myaccount.google.com/apppasswords\n"
        "3. IMAP must be on: Gmail → Settings → See all settings → Forwarding and POP/IMAP → Enable IMAP.")
    while True:
        user = ask_checked("Gmail address", _email, env.get("GMAIL_USER")).lower()
        password = ask("App password (16 letters)", env.get("GMAIL_APP_PASSWORD"), secret=True).replace(" ", "")
        try:
            say(f"  ✓ {check_gmail(user, password)}")
            break
        except ValueError as e:
            say(f"  ✗ {e}")
    env.set("GMAIL_USER", user)
    env.set("GMAIL_APP_PASSWORD", password)

    say("\n== Your history")
    days = env.get("HISTORY_DAYS") or "730"
    if yes(f"Load your last {int(days) // 365 or 1} year(s) of emails at the first start, so the assistant knows your "
           "context from day one? (the cost is shown on Telegram first, with a pause button)", days != "0"):
        env.set("HISTORY_DAYS", days if days != "0" else "730")
    else:
        env.set("HISTORY_DAYS", "0")

    for key in ("ASSISTANT_ASK_TOKEN", "ASSISTANT_VOICE_TOKEN"):  # phone entry points (Siri, live voice)
        if not env.get(key):
            env.set(key, secrets.token_hex(32))


def google(env: EnvFile) -> None:
    say("\n== Google Calendar and Drive (optional, free, about 10 minutes, once)")
    say("Easiest: on Telegram, /connect → “Set up Google”: I guide you step by step, and you just send me the file "
        "Google gives you. Or here: create the client with the steps of /connect, then paste the content of the "
        "downloaded JSON file (or the client ID).")
    raw = ask("JSON content or client ID", env.get("GOOGLE_CLIENT_ID"))
    if raw.startswith("{"):
        try:
            client = oauth.read_client_file(raw.encode())
        except ValueError as e:
            sys.exit(str(e))
        cid, secret, redirect = client.id, client.secret, client.redirect
    else:
        cid, redirect = raw, ""
        secret = ask("Client secret", env.get("GOOGLE_CLIENT_SECRET"), secret=True)
    if not cid.endswith(".apps.googleusercontent.com"):
        sys.exit("This is not a Google client ID (it ends with .apps.googleusercontent.com).")
    env.set("GOOGLE_CLIENT_ID", cid)
    env.set("GOOGLE_CLIENT_SECRET", secret)
    env.set("GOOGLE_REDIRECT", "" if redirect == oauth.REDIRECT else redirect)
    say("  ✓ saved. Once the assistant has restarted, tap “Connect Google” in /connect on Telegram.")


def bank(env: EnvFile) -> None:
    say("\n== Bank, read only (optional, Europe, through Enable Banking: free for your own accounts)")
    say("Easiest: on Telegram, /connect → “Set up my bank”: I send you the certificate and the steps, and you pick "
        "your bank with buttons. Or here:")
    ret = relay.address("bank") if relay.reachable() else ""
    say("1. Create an account on https://enablebanking.com/sign-in/ then, in the Control Panel, "
        "Applications → Add a new application: environment “Production”, name “Wardo”.\n"
        + (f"2. Allowed redirect URL: {ret}\n" if ret else
           "2. Allowed redirect URL: your server's address followed by /bank/callback (with Tailscale: "
           "https://<machine>.<tailnet>.ts.net:8443/bank/callback).\n")
        + "3. Certificate: `./wardo bank-key` prints it; paste it in the application form. Then link your accounts "
        "(Applications → your app → Link accounts) and approve in your bank's app.")
    env.set("ENABLEBANKING_APP_ID", ask("Application ID", env.get("ENABLEBANKING_APP_ID")))
    env.set("BANK_COUNTRY", ask("Country of your bank (2 letters, e.g. FR, DE, ES)", env.get("BANK_COUNTRY")).upper()[:2])
    env.set("BANK_ASPSP", ask("Name of your bank, as Enable Banking lists it (e.g. Revolut, BNP Paribas)",
                              env.get("BANK_ASPSP")))
    if not ret:
        env.set("BANK_REDIRECT", ask("Redirect URL declared in the application", env.get("BANK_REDIRECT")))
    say("  ✓ saved. Once the assistant has restarted, tap “Connect my bank” in /connect on Telegram.")


def voice(env: EnvFile) -> None:
    say("\n== Voice (optional, billed per use)")
    say("Live voice (/voice on Telegram, about 2 cents a minute) runs on Gemini Live. Create a key on "
        "https://aistudio.google.com/apikey in a project with billing turned on: on the free tier, Google may use "
        "your conversations to improve its products.")
    if yes("Set up live voice?", default=not env.get("GEMINI_API_KEY")):
        env.set("GEMINI_API_KEY", ask_checked("Gemini API key", check_gemini, env.get("GEMINI_API_KEY"), secret=True))
        say("The voice page is reached from your phone through Tailscale (see docs/INSTALL.md), e.g. "
            "https://<machine>.<tailnet>.ts.net:8443/voice")
        env.set("VOICE_URL", ask("Address of the voice page (Enter to set it later)", env.get("VOICE_URL")))
        env.set("ASSISTANT_NAME", ask("Name of your assistant (you hang up with “thanks <name>”; /name on Telegram "
                                      "changes it later)", env.get("ASSISTANT_NAME") or "Wardo"))
        male = yes("Male voice? (otherwise female; buttons under /voice change it later)",
                   env.get("VOICE_GENDER") == "male")
        env.set("VOICE_GENDER", "male" if male else "female")
    say("Voice messages on Telegram are transcribed by OpenAI (a fraction of a cent a minute): "
        "https://platform.openai.com/api-keys")
    if yes("Set up voice messages?", default=not env.get("OPENAI_API_KEY")):
        env.set("OPENAI_API_KEY", ask_checked("OpenAI API key", check_openai, env.get("OPENAI_API_KEY"), secret=True))


SECTIONS = {"core": core, "google": google, "bank": bank, "voice": voice}


def main(section: str, path: str) -> None:
    if section not in SECTIONS:
        sys.exit(f"Unknown section {section!r}: {', '.join(SECTIONS)}")
    try:
        env = EnvFile(path)
    except OSError as e:
        sys.exit(f"Cannot read {path}: {e}")
    SECTIONS[section](env)
    if section == "core":
        say("\nOptional now or later (./wardo setup <name>): google (calendar, Drive), bank, voice.")
        for name in ("google", "voice", "bank"):
            if yes(f"Set up {name} now?", default=False):
                SECTIONS[name](env)
