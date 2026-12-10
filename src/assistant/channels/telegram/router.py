"""Telegram, incoming side: long polling (`loop`), then routing of messages and clicks.

Order, for each update:
1. only the user is obeyed: a message must come from the owner (`TELEGRAM_CHAT_ID`, or the chat paired with a code:
   owner.py) (chat.id AND from.id), a click from from.id; before the pairing, only `/start <code>` is read;
2. a voice message is transcribed then handled as a text; a photo goes to the feature that handles them
   (commands.PHOTO: screenshot of a post to comment on);
3. a reply (text or voice) to a message that carries a declared object (commands.REPLIES: post draft) goes to
   its feature, without the conversation;
4. a free text that contains an authorization return address (bank, Google) is intercepted: never sent
   to the model (features/commands.INTERCEPTS);
5. "/x" command -> the feature that declares it (features/commands.COMMANDS; /help is here);
6. otherwise, conversation (features/conversation/brain).
Clicks: data prefix "xx:<n>" -> the declared button (features/commands.BUTTONS); a double click does nothing
more (except `repeatable` buttons).
"""
import logging
import re
import time

from ... import db
from ...connectors.stt import client as stt
from ...features import commands
from ...features.conversation import brain
from ...i18n import t
from ...settings import settings
from ..base import Button, Command
from . import client, owner
from .outbox import deliver, send

log = logging.getLogger(__name__)

def help_text() -> str:
    """The /help text, in the user's language."""
    return t(
        "Commands:\n"
        "/connect — your connections: calendar, documents, bank, voice\n"
        "/history — loading of your past emails (pause, resume)\n"
        "/followups — open follow-ups\n"
        "/tasks — open tasks\n"
        "/agenda — the next 30 days (Google Calendar + flights, trains, hotels, appointments taken from "
        "emails)\n"
        "/google — connect Google (Calendar, Drive read-only)\n"
        "/bank — accounts and this month's spending (/bank connect: link or renew the access, read-only)\n"
        "/location — where I think you are (time zone followed from your trips)\n"
        "/reminders — scheduled reminders (“remind me Thursday at 2 pm to call the notary” to add one)\n"
        "/review — take stock again now\n"
        "/cost — this month's cost\n"
        "/budget — today's spending cap for background work (/budget 10 to change it)\n"
        "The buttons under each message let you act (draft, pause, close…).\n"
        "You can also write to me freely, or reply to one of my messages: “got it”, “chase them politely”,\n"
        "“remember that I prefer formal address”…\n"
        "/memory — what I know about you (by category: delete, confirm)\n"
        "🌐 I also search the web (opening hours, practical info); “🔎 Dig deeper” under an answer for a deeper "
        "search.\n"
        "✈️📦 I watch your flights (delay, gate) and your parcels (delivery) taken from emails; ask me “where "
        "is my parcel?”.\n"
        "/name — my name (/name Friday to change it)\n"
        "🎙 /voice — talk with me live (voice call opened from Telegram). You can also send me a voice message, or "
        "talk to me from your phone: “Hey Siri, {name}”.", name=settings.ASSISTANT_NAME)


def _help(args: list[str]) -> None:
    text = help_text()
    send(f"{text}\n{commands.HELP}" if commands.HELP else text)


HELP = Command(("/help", "/aide", "/start"), _help, lambda: t("What I can do, and the commands"))
COMMANDS: dict[str, Command] = {name: cmd for cmd in (HELP, *commands.COMMANDS) for name in cmd.names}
MENU_NAME = re.compile(r"^[a-z0-9_]{1,32}$")  # what Telegram accepts in setMyCommands


def menu() -> list[dict[str, str]]:
    """Command menu of the bot (the "/" button), in the user's language: every command with a description, French
    name in French (names[1]), help last."""
    fr = settings.LANGUAGE == "fr"
    out = []
    for cmd in (*commands.COMMANDS, HELP):
        name = (cmd.names[1] if fr and len(cmd.names) > 1 else cmd.names[0]).lstrip("/")
        if cmd.describe and MENU_NAME.match(name):
            out.append({"command": name, "description": " ".join(cmd.describe().split())[:256]})
    return out[:100]


def publish_menu() -> None:
    """Sent at each startup: a new or renamed command shows up in Telegram's menu by itself."""
    try:
        client.api("setMyCommands", commands=menu())
    except Exception as e:
        log.warning("Telegram command menu not updated: %s", e)
BUTTONS: dict[str, Button] = {p: b for b in commands.BUTTONS for p in b.prefixes}

_clicked: set[tuple] = set()  # (message, button) already handled: a double click does nothing more


class TelegramClick:
    """channels.base.Click for a Telegram click (callback_query)."""

    def __init__(self, cb: dict):
        self.callback_id = cb["id"]
        self.data = cb.get("data", "")
        self.original = cb.get("message") or {}  # clicked message: text and formatting
        self.message_id = self.original.get("message_id")

    def ack(self, text: str = "") -> None:
        client.answer(self.callback_id, text)

    def close(self, status: str) -> None:
        client.close_buttons(self.message_id, status, self.original)

    def again(self) -> None:
        _clicked.discard((self.message_id, self.data))


def handle_callback(cb: dict):
    me = owner.chat_id()
    if not me or cb["from"]["id"] != me:
        return
    click = TelegramClick(cb)
    data, mid = click.data, click.message_id
    action, _, arg = data.partition(":")
    n = int(arg) if arg.isdigit() else 0
    button = BUTTONS.get(action)
    if not (button and button.repeatable):  # "edit the draft" can be used several times
        if (mid, data) in _clicked:
            client.answer(cb["id"], t("Already done"))
            return
        if len(_clicked) > 5000:  # bounded memory: very old clicks are forgotten
            _clicked.clear()
        _clicked.add((mid, data))
    try:
        if button is None:
            client.answer(cb["id"])
        else:
            button.run(click, action, n)
    except Exception as e:
        log.exception("callback %s", data)
        _clicked.discard((mid, data))  # failed: the button can be tapped again
        client.answer(cb["id"], t("Error"))
        send(t("⚠️ Action failed: {error}", error=e))


def handle_voice(m: dict):
    """Voice message (or audio file, round video): transcription, then conversation as for a text."""
    media = m.get("voice") or m.get("audio") or m.get("video_note")
    if not stt.configured():
        send(t("🎙 I can't listen to voice messages yet: OPENAI_API_KEY is missing from {env_file}. "
               "Write to me in the meantime.", env_file=settings.ENV_FILE), reply_to=m["message_id"])
        return
    seconds = media.get("duration") or 0
    if seconds > stt.MAX_SECONDS or (media.get("file_size") or 0) > 20_000_000:
        send(t("🎙 Voice message too long for me (10 min at most)."), reply_to=m["message_id"])
        return
    client.api("sendChatAction", chat_id=owner.chat_id(), action="typing")
    audio, name = client.download(media["file_id"])
    if name.endswith(".oga"):  # extension of Telegram voice messages (Opus): the API expects .ogg
        name = name[:-4] + ".ogg"
    text = stt.transcribe(audio, name, seconds)
    if not text:
        send(t("🎙 I heard nothing in this voice message."), reply_to=m["message_id"])
        return
    mid = send(t("🎙 I understood: “{text}”", text=text), reply_to=m["message_id"])
    if handle_reply(m.get("reply_to_message"), text):
        return
    deliver(brain.converse(text, m.get("reply_to_message"), channel="voice_message"), reply_to=mid)


def handle_reply(reply_to: dict | None, text: str) -> bool:
    """Reply to a message that carries an object declared by a feature (commands.REPLIES): handled by it."""
    if not reply_to:
        return False
    with db.conn() as c:
        tracked = db.tg_messages.get(c, reply_to["message_id"]) or {}
    for r in commands.REPLIES:
        if tracked.get("ref_kind") == r.kind and tracked.get("ref_id"):
            client.api("sendChatAction", chat_id=owner.chat_id(), action="typing")
            r.run(tracked["ref_id"], text)
            return True
    return False


def handle_photo(m: dict):
    """Photo (the largest size sent by Telegram, always JPEG): to the feature that handles them."""
    if commands.PHOTO is None:
        send(t("📷 I don't know what to do with a photo yet."), reply_to=m["message_id"])
        return
    client.api("sendChatAction", chat_id=owner.chat_id(), action="typing")
    data, _ = client.download(m["photo"][-1]["file_id"])
    commands.PHOTO.run(data, "image/jpeg", (m.get("caption") or "").strip())


def handle_document(m: dict):
    """File received: to the first feature that takes it (commands.DOCUMENTS: Google client file). A file that
    holds a secret is removed from the chat once read."""
    doc = m["document"]
    name = doc.get("file_name") or ""
    if (doc.get("file_size") or 0) > 1_000_000:
        send(t("📎 This file is too big for me."), reply_to=m["message_id"])
        return
    raw, _ = client.download(doc["file_id"])
    for handler in commands.DOCUMENTS:
        if handler(raw, name):
            try:
                client.api("deleteMessage", chat_id=owner.chat_id(), message_id=m["message_id"])
            except Exception:
                log.warning("could not remove the file from the chat")
            return
    send(t("📎 I don't know what to do with this file yet."), reply_to=m["message_id"])


def handle_message(m: dict):
    if owner.try_pair(m):
        welcome_next = t("Tap /connect to link your calendar, documents, bank and voice. /help lists everything I can do.")
        send(t("👋 Hi {name}, I'm {assistant}: from now on I only obey you, here.\n\n{help}",
               name=settings.OWNER_NAME, assistant=settings.ASSISTANT_NAME, help=welcome_next))
        return
    me = owner.chat_id()
    if not me or m.get("chat", {}).get("id") != me or m.get("from", {}).get("id") != me:
        return
    if m.get("voice") or m.get("audio") or m.get("video_note"):
        try:
            handle_voice(m)
        except Exception as e:
            log.exception("voice message")
            send(t("⚠️ Voice message not handled: {error}", error=e), reply_to=m.get("message_id"))
        return
    if m.get("document"):
        try:
            handle_document(m)
        except Exception as e:
            log.exception("document")
            send(t("⚠️ File not handled: {error}", error=e), reply_to=m.get("message_id"))
        return
    if m.get("photo"):
        try:
            handle_photo(m)
        except Exception as e:
            log.exception("photo")
            send(t("⚠️ Photo not handled: {error}", error=e), reply_to=m.get("message_id"))
        return
    text = (m.get("text") or "").strip()
    cmd = text.split()[0].split("@")[0].lower() if text.startswith("/") else ""
    try:
        if text and not cmd:
            for intercept in commands.INTERCEPTS:  # return addresses: never sent to the model
                if intercept.matches(text):
                    intercept.run(text)
                    return
            if handle_reply(m.get("reply_to_message"), text):
                return
            client.api("sendChatAction", chat_id=owner.chat_id(), action="typing")
            deliver(brain.converse(text, m.get("reply_to_message")))
        elif cmd in COMMANDS:
            COMMANDS[cmd].run(text.split()[1:])
    except Exception as e:
        log.exception("message")
        send(t("⚠️ Error: {error}", error=e))


def loop():
    """Long polling (getUpdates); the offset is kept in the database (sync_state telegram/offset)."""
    publish_menu()
    with db.conn() as c:
        offset = db.sync_state.get(c, "telegram", key="offset")
    if not owner.paired():
        try:
            log.warning("Telegram: nobody paired yet. Open this link on your phone: %s",
                        owner.pairing_link(client.api("getMe")["username"]))
        except Exception as e:
            log.warning("Telegram: nobody paired yet (%s)", e)
    while True:
        try:
            for u in client.updates(int(offset) if offset else None):
                offset = u["update_id"] + 1
                with db.conn() as c:
                    db.sync_state.put(c, "telegram", key="offset", value=offset)
                if "callback_query" in u:
                    handle_callback(u["callback_query"])
                elif "message" in u:
                    handle_message(u["message"])
        except Exception as e:
            if "Unauthorized" in str(e) or "Not Found" in str(e):  # wrong token: one clear line, not a traceback
                log.error("Telegram refuses the bot token: check TELEGRAM_BOT_TOKEN in %s (from @BotFather), "
                          "then restart. Retrying in 5 min.", settings.ENV_FILE)
                time.sleep(300)
                continue
            log.exception("telegram loop")
            time.sleep(10)
