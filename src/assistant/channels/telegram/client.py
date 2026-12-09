"""Telegram: client of the Bot API (sending, buttons, long polling; no open port).

Low level: whether a message rings is decided by the caller (notifier.py, from the urgency and the night silence)."""
import logging

import httpx

from ...settings import settings
from . import owner
from .format import to_html

log = logging.getLogger(__name__)
_http = httpx.Client(timeout=70)


def _url(method: str) -> str:
    return f"https://api.telegram.org/bot{settings.TELEGRAM_BOT_TOKEN}/{method}"


def api(method: str, **params):
    r = _http.post(_url(method), json=params)
    data = r.json()
    if not data.get("ok"):
        raise RuntimeError(f"Telegram {method}: {data.get('description')}")
    return data["result"]


class NotPaired(RuntimeError):
    """Nobody is paired yet (see owner.py): there is nobody to send to."""


def _owner() -> int:
    cid = owner.chat_id()
    if not cid:
        raise NotPaired("Telegram: no owner yet (open the pairing link given by `wardo pair`)")
    return cid


def send(text: str, markup=None, reply_to: int | None = None, silent: bool = False) -> int:
    """silent: without ringing (the message still arrives). The text is formatted (to_html); if Telegram
    rejects the HTML, it is sent as is."""
    text = text[:4000]
    params = {"chat_id": _owner(), "text": to_html(text), "parse_mode": "HTML",
              "disable_web_page_preview": True, "disable_notification": silent}
    if markup:
        params["reply_markup"] = markup
    if reply_to:
        params["reply_parameters"] = {"message_id": reply_to, "allow_sending_without_reply": True}
    try:
        return api("sendMessage", **params)["message_id"]
    except RuntimeError as e:
        if "parse entities" not in str(e):
            raise
        log.warning("HTML rejected by Telegram, sending plain text: %s", e)
        del params["parse_mode"]
        return api("sendMessage", **{**params, "text": text})["message_id"]


def answer(callback_id: str, text: str = ""):
    try:
        api("answerCallbackQuery", callback_query_id=callback_id, text=text[:190])
    except Exception:
        log.exception("answerCallbackQuery")


def close_buttons(message_id: int, status: str, original: dict):
    """Removes the buttons and appends the action's result below the message (original: the Telegram message received
    with the click; its entities keep the formatting, the result being added at the end)."""
    text = original.get("text", "")
    extra = {"entities": original["entities"]} if original.get("entities") and len(text) <= 3800 else {}
    try:
        api("editMessageText", chat_id=_owner(), message_id=message_id,
            text=f"{text[:3800]}\n\n→ {status}", disable_web_page_preview=True, **extra)
    except Exception:
        log.exception("editMessageText")


def updates(offset: int | None):
    return api("getUpdates", offset=offset, timeout=50, allowed_updates=["message", "callback_query"])


def download(file_id: str) -> tuple[bytes, str]:
    """Content of a received file (voice, audio...): 20 MB at most (Bot API limit)."""
    path = api("getFile", file_id=file_id)["file_path"]
    r = _http.get(f"https://api.telegram.org/file/bot{settings.TELEGRAM_BOT_TOKEN}/{path}")
    if r.status_code != 200:  # no raise_for_status: its message contains the URL, hence the bot token
        raise RuntimeError(f"Telegram: file download refused (HTTP {r.status_code})")
    return r.content, path.rsplit("/", 1)[-1]


def send_document(filename: str, content: bytes, caption: str = "", silent: bool = False) -> int:
    r = _http.post(_url("sendDocument"), data={"chat_id": _owner(), "caption": caption[:1000],
                                       "disable_notification": str(silent).lower()},
                   files={"document": (filename, content)})
    data = r.json()
    if not data.get("ok"):
        raise RuntimeError(f"Telegram sendDocument: {data.get('description')}")
    return data["result"]["message_id"]
