"""Sends direct answers to Telegram (commands, buttons, conversation): same ringing rule as the
notifications (NORMAL: no ringing during the night silence)."""
from dataclasses import replace

from ..base import Message, Urgency
from .notifier import NOTIFIER


def send(message: Message | str, urgency: Urgency = Urgency.NORMAL, reply_to: int | None = None) -> int | None:
    m = Message(message) if isinstance(message, str) else message
    if reply_to is not None:
        m = replace(m, reply_to=reply_to)
    return NOTIFIER.notify(m, urgency)


def deliver(outs: list[Message], reply_to: int | None = None):
    """Sends what the brain produced (answer, proposals with buttons, drafts). The first answer
    (unless it is a draft) replies to `reply_to`."""
    for i, m in enumerate(outs):
        send(m, reply_to=reply_to if i == 0 and m.draft_id is None and reply_to else None)
