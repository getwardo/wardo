"""The Telegram channel behind channels.base.Notifier (only implementation): ringing by urgency and night silence,
buttons, attachment, and memory of what each message is about (tg_messages: context of a reply)."""
from ... import db
from .. import base
from ..base import Message, Urgency
from . import client
from .format import keyboard


class TelegramNotifier:
    def notify(self, message: Message, urgency: Urgency = Urgency.NORMAL) -> int | None:
        silent = not base.rings(urgency)
        if message.attachment:
            name, content = message.attachment
            mid = client.send_document(name, content, message.text, silent=silent)
        else:
            mid = client.send(message.text, keyboard(message.buttons), reply_to=message.reply_to, silent=silent)
        if mid and (message.topic_id or message.draft_id or message.todo_id or message.ref):
            with db.conn() as c:
                db.tg_messages.track(c, mid, topic_id=message.topic_id, draft_id=message.draft_id,
                                     todo_id=message.todo_id, ref=message.ref)
        return mid


NOTIFIER = TelegramNotifier()
