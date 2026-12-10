"""Opening the voice page from Telegram (/voice), without a permanent token in a link.

Two ways in, both on top of the Tailscale identity checked by web/app.py:
- Telegram Mini App (web_app button): Telegram signs `initData` with the bot token (HMAC, documented at
  core.telegram.org/bots/webapps#validating-data-received-via-the-mini-app); the page sends it to /voice/open and the
  server checks the signature, its age and that the user is the owner.
- Single-use link (url button, the backup) of /voice: `#c=<code>` in the fragment (never sent by the browser), valid
  CODE_TTL seconds, used once.
Both give the page a pass (random, in memory, valid PASS_TTL seconds) used as its Bearer token on /voice/*.
The long ASSISTANT_VOICE_TOKEN (iOS Shortcut) still works.

Codes and passes live in memory: one process serves Telegram and the web; a restart only forces a new /voice.
"""
import hashlib
import hmac
import json
import secrets
import threading
import time
from urllib.parse import parse_qsl

from ..channels.base import Command, Message, app_button, kb, link_button, notify
from ..i18n import t
from ..settings import settings
from . import profile

CODE_TTL = 300        # s: a /voice link
PASS_TTL = 4 * 3600   # s: the page, once opened (reloads included)
INIT_MAX_AGE = 3600   # s: age of the Telegram signature (the Mini App is opened just before)
_MAX = 50             # codes or passes kept at most (oldest dropped)

_lock = threading.Lock()
_codes: dict[str, float] = {}   # sha256(code) -> expiry
_passes: dict[str, float] = {}  # sha256(pass) -> expiry


def _h(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def _put(store: dict[str, float], ttl: int, now: float) -> str:
    for k in [k for k, exp in store.items() if exp <= now]:
        del store[k]
    while len(store) >= _MAX:
        del store[min(store, key=store.__getitem__)]
    value = secrets.token_urlsafe(24)
    store[_h(value)] = now + ttl
    return value


def new_code(now: float | None = None) -> str:
    with _lock:
        return _put(_codes, CODE_TTL, time.time() if now is None else now)


def new_pass(now: float | None = None) -> str:
    with _lock:
        return _put(_passes, PASS_TTL, time.time() if now is None else now)


def redeem(code: str, now: float | None = None) -> bool:
    """Single-use code still valid? (consumed either way)"""
    now = time.time() if now is None else now
    with _lock:
        exp = _codes.pop(_h(code), 0) if code else 0
    return exp > now


def valid_pass(token: str, now: float | None = None) -> bool:
    now = time.time() if now is None else now
    with _lock:
        return bool(token) and _passes.get(_h(token), 0) > now


def check_init_data(init_data: str, bot_token: str, owner_id: int, now: float | None = None) -> bool:
    """Telegram Mini App initData: valid signature, signed less than INIT_MAX_AGE ago, by the owner."""
    if not (init_data and bot_token and owner_id) or len(init_data) > 4096:
        return False
    fields = dict(parse_qsl(init_data, keep_blank_values=True))
    got = fields.pop("hash", "")
    check = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    want = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    if not (got and hmac.compare_digest(got, want)):
        return False
    try:
        age = (time.time() if now is None else now) - int(fields.get("auth_date") or 0)
        user = json.loads(fields.get("user") or "{}")
    except ValueError:
        return False
    return 0 <= age + 60 <= INIT_MAX_AGE + 60 and isinstance(user, dict) and user.get("id") == owner_id


def open_page(code: str = "", init_data: str = "", owner_id: int = 0, now: float | None = None) -> str | None:
    """/voice/open: a pass for the page, or None (refused)."""
    ok = (redeem(code, now) if code else
          check_init_data(init_data, settings.TELEGRAM_BOT_TOKEN, owner_id, now) if init_data else False)
    return new_pass(now) if ok else None


def _cmd_voice(args: list[str]) -> None:
    if not (settings.VOICE_URL and settings.VOICE_TOKEN and settings.VOICE_API_KEY):
        notify(Message(t("The voice call is not set up (VOICE_URL, ASSISTANT_VOICE_TOKEN or the key of the voice "
                         "model missing).")))
        return
    url = settings.VOICE_URL
    notify(Message(t("🎙 Talk to {name}: tap the button (Tailscale connected). The link in the second button works "
                     "once, for 5 minutes.", name=settings.ASSISTANT_NAME),
                   buttons=kb([app_button(t("🎙 Talk"), url)],
                              [link_button(t("Open in the browser"), f"{url}#c={new_code()}")],
                              profile.voice_buttons())))


COMMANDS = (Command(("/voice", "/voix"), _cmd_voice, lambda: t("Talk with me live")),)
