"""Who the assistant obeys on Telegram: TELEGRAM_CHAT_ID if it is set, otherwise the chat paired with a code.

Pairing (no chat id to look up by hand): `wardo setup` (or `wardo pair`) shows the link
https://t.me/<bot>?start=<code>. The first private chat that sends this code becomes the owner (sync_state
telegram/owner) and the code is deleted: nobody else can pair afterwards. Unpair: delete the row, or set
TELEGRAM_CHAT_ID.
"""
import hmac
import logging
import secrets
import threading

from ... import db
from ...settings import settings

log = logging.getLogger(__name__)

_lock = threading.Lock()
_owner = 0  # cache of the paired chat (never changes once set, except by hand)


def chat_id() -> int:
    """The owner's chat id, 0 while nobody is paired."""
    global _owner
    if settings.TELEGRAM_CHAT_ID:
        return settings.TELEGRAM_CHAT_ID
    if _owner:
        return _owner
    with db.conn() as c:
        value = db.sync_state.get(c, "telegram", key="owner")
    with _lock:
        _owner = int(value) if value else 0
    return _owner


def paired() -> bool:
    return chat_id() != 0


def pairing_code() -> str:
    """The pairing code: the one `wardo setup` wrote in .env, otherwise created in the database at first use. Useless
    once someone is paired (try_pair only works before)."""
    if settings.TELEGRAM_PAIR_CODE:
        return settings.TELEGRAM_PAIR_CODE
    with db.tx() as c:
        code = db.sync_state.get(c, "telegram", key="pair_code")
        if not code:
            code = secrets.token_urlsafe(12).replace("-", "x").replace("_", "y")  # deep links accept [A-Za-z0-9_-]
            db.sync_state.put(c, "telegram", key="pair_code", value=code)
    return code


def pairing_link(bot_username: str) -> str:
    return f"https://t.me/{bot_username}?start={pairing_code()}"


def try_pair(m: dict) -> bool:
    """`/start <code>` in a private chat while nobody is paired: this chat becomes the owner. True if paired."""
    global _owner
    if paired():
        return False
    chat, sender = m.get("chat") or {}, m.get("from") or {}
    parts = (m.get("text") or "").split()
    if chat.get("type") != "private" or chat.get("id") != sender.get("id") or len(parts) != 2:
        return False
    if parts[0].split("@")[0].lower() != "/start":
        return False
    with db.tx() as c:
        code = settings.TELEGRAM_PAIR_CODE or db.sync_state.get(c, "telegram", key="pair_code")
        if not code or not hmac.compare_digest(parts[1], code):
            return False
        db.sync_state.put(c, "telegram", key="owner", value=chat["id"])
        db.sync_state.delete(c, "telegram", key="pair_code")
    with _lock:
        _owner = int(chat["id"])
    log.info("telegram: paired with chat %s", chat["id"])
    return True


def reset_cache() -> None:
    """Tests."""
    global _owner
    _owner = 0
