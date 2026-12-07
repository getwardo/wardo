"""The brain: a free message, whatever the channel (telegram, voice_message, siri, voice) -> answer and actions.

Safeguards: an exchange that read external content (tools: emails, documents, calendar, transactions, web), or by
voice, cannot erase, silence or change a setting without a button (actions.CONFIRM_IF_READ)."""
import logging

from ... import clock, db
from ...channels.base import Message, kb
from ...i18n import t
from ...llm import tasks
from .. import actions, facts
from . import context as context_mod
from . import deep, tools

log = logging.getLogger(__name__)


def exchange_read(read: bool, channel: str) -> bool:
    """Does the exchange count as "external content read"? Yes if a tool read emails, documents...
    And always for live voice (voice channel): the question is rephrased by the voice model, which may have heard (or
    read back) external content. Every sensitive action then goes through a button, and a remembered fact stays a
    hint."""
    return read or channel == "voice"


def converse(text: str, reply_to: dict | None, channel: str = "telegram") -> list[Message]:
    """The brain: handles a free message, whatever the channel (telegram, voice_message, siri, voice).
    Returns the messages to send on Telegram; the first one is the answer."""
    with db.conn() as c:
        replied = None
        if reply_to:
            replied = db.tg_messages.get(c, reply_to["message_id"]) or {}
            replied = {**replied, "text": (reply_to.get("text") or "")[:3000]}
        context = context_mod.build(c, replied)
        history = db.chat_log.last(c, 10)
        db.chat_log.add(c, "user", text=text, channel=channel)
    now = clock.now()
    r, read, used = tasks.chat(text, context, history, clock.today(), f"{now:%A %Y-%m-%d %H:%M}", channel,
                               facts.facts_text(), tool_defs=tools.TOOLS, run_tool=tools.run)
    read = exchange_read(read, channel)
    out: list[Message] = [Message(r.answer)]
    if set(used) & deep.SEARCH_TOOLS and not any(a.type == "dig_deeper" for a in r.actions):
        with db.conn() as c:
            did = db.deep_requests.create_answered(c, text, first_answer=r.answer, channel=channel)
        out[0] = Message(r.answer, kb([(t("🔎 Dig deeper"), f"cz:{did}")]))
    for a in r.actions:
        try:
            if a.type in actions.CONFIRM:
                out.append(actions.propose(a, read))
            else:
                out += actions.apply(a, replied, read)
        except Exception as e:
            log.exception("action %s", a)
            out.append(Message(t("⚠️ Action “{action}” failed: {error}", action=a.type, error=e)))
    with db.conn() as c:
        db.chat_log.add(c, "assistant", text=r.answer, channel=channel)
    return out
