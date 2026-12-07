"""Questions coming from a channel other than Telegram (Siri: /ask; live voice: /voice/ask): put to the brain, copied
into Telegram."""
import logging

from ..features.conversation import brain
from ..i18n import t
from .base import Message
from .telegram.outbox import deliver, send

log = logging.getLogger(__name__)


def ask(text: str, channel: str) -> str:
    """Puts the question to the brain, copies the exchange into Telegram, returns the answer's text.
    Live voice (voice channel): the exchange stays on its page; only the proposals to
    confirm (buttons, drafts) and the errors go to Telegram."""
    quiet = channel == "voice"
    mid = None
    if not quiet:
        try:
            mid = send(t("🗣 {channel}: “{text}”", channel=channel.capitalize(), text=text))
        except Exception:
            log.exception("telegram copy of the question")
    try:
        outs = brain.converse(text, None, channel=channel)
    except Exception as e:
        log.exception("/ask")
        try:
            q = t(" (“{text}”)", text=text[:300]) if quiet else ""
            send(Message(t("⚠️ {channel} question not handled{q}: {error}", channel=channel, q=q,
                           error=f"{type(e).__name__}: {e}"), reply_to=mid))
        except Exception:
            pass
        return t("I can't think right now, try again in a few minutes.")
    try:
        deliver(to_telegram(outs, channel), reply_to=mid)
    except Exception:
        log.exception("telegram copy of the answer")
    return outs[0].text


def to_telegram(outs: list[Message], channel: str) -> list[Message]:
    """What goes to Telegram. By voice: neither the answer (spoken and shown on the page, its "Dig deeper" button
    included) nor plain confirmations; only what asks for an action (button, draft) or an error."""
    if channel != "voice":
        return outs
    return [m for m in outs[1:] if m.buttons is not None or m.text.startswith("⚠️")]
