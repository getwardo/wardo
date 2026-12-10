"""Follow-ups (orders, refunds, expected replies...) and reply drafts saved in Gmail."""
import re
from collections.abc import Callable
from datetime import timedelta
from email.utils import parseaddr
from typing import Any

from .. import clock, db
from ..channels.base import Button, Click, Command, Message, kb, notify
from ..connectors.gmail import client as gmail
from ..i18n import t
from ..llm import tasks
from . import facts

KIND_ICON = {
    "order": "📦", "return_refund": "💸", "awaiting_reply": "⏳", "reply_to_send": "✉️",
    "invoice_payment": "🧾", "appointment": "📅", "procedure": "🗂", "other": "📌",
}
NOREPLY = re.compile(r"no-?reply|ne-?pas-?repondre|donotreply|notification", re.I)


def open_topics(c) -> list[dict]:
    return db.topics.open_recent(c, 80)


def topic_full(c, topic_id: int) -> dict | None:
    topic = db.topics.get(c, topic_id)
    if topic:
        topic["events"] = db.topics.events(c, topic_id)
    return topic


# --- drafts ----------------------------------------------------------------------------------
def _addr(header: str) -> str:
    return (parseaddr(header)[1] or header).strip().lower()


def make_draft(topic_id: int, instruction: str | None = None, replace_draft: int | None = None) -> tuple[str, int]:
    with db.conn() as c:
        topic = topic_full(c, topic_id)
        if not topic:
            raise ValueError(t("follow-up not found"))
        topic["reason"] = topic["review_reason"]
        rows = db.messages.last_of_topic(c, topic_id, limit=8)
        previous = db.drafts.get(c, replace_draft) if replace_draft else None
    if not rows:
        raise ValueError(t("no email attached to this follow-up"))

    msgs = [{**r, "body": r["body"] or r["summary"] or ""} for r in rows]
    trusted = facts.list_facts(trusted_only=True)  # a draft relies only on what the user said themselves
    d = tasks.draft(topic, msgs, clock.today(), instruction, previous["body"] if previous else None, trusted)

    with gmail.session() as g:
        target = next((m for m in msgs if m["gm_msgid"] == d.reply_to_msgid), None)
        if target is None:  # the id must come from the given list: otherwise, last message from someone else
            target = next((m for m in reversed(msgs) if not m["is_mine"]), msgs[-1])
        to = target["to_addrs"].split(",")[0].strip() if target["is_mine"] else target["reply_to"] or target["from_addr"]
        subject = target["subject"] if re.match(r"(?i)^(re|tr|fwd?)\s*:", target["subject"]) else f"Re: {target['subject']}"

        if previous:
            g.delete_draft(previous["message_id_hdr"])
        mid = g.append_draft(to, subject, d.body, target["message_id_hdr"], target["references_hdr"])

    with db.tx() as c:
        if previous:
            db.drafts.set_status(c, previous["id"], "replaced")
        draft_id = db.drafts.insert(c, topic_id, to_addr=to, subject=subject, body=d.body, message_id_hdr=mid,
                                    in_reply_to=target["message_id_hdr"],
                                    references_hdr=target["references_hdr"])

    warn = "\n" + t("⚠️ Address that looks like a noreply: check the recipient.") if NOREPLY.search(to) else ""
    if not target["is_mine"] and target["reply_to"] and _addr(target["reply_to"]) != _addr(target["from_addr"]):
        # Reply-To is chosen by the sender: a phishing email can point it elsewhere
        warn += "\n" + t("⚠️ The email asks for replies to another address than its sender ({sender}): check the "
                          "recipient.", sender=target["from_addr"])
    remark = f"\n💡 {d.remark}" if d.remark else ""
    text = (t("📝 Draft saved in Gmail (Drafts)\nTo: {to}\nSubject: {subject}", to=to, subject=subject)
            + f"{warn}{remark}\n\n{d.body}")
    return text, draft_id


def draft_message(text: str, topic_id: int, draft_id: int) -> Message:
    """The draft as sent to Telegram: replying to it edits it."""
    return Message(text + "\n\n" + t("(reply to this message to edit it)"),
                   kb([(t("✏️ Edit"), f"e:{draft_id}"), (t("🗑 Delete"), f"x:{draft_id}")]),
                   topic_id=topic_id, draft_id=draft_id)


# --- actions triggered from Telegram ----------------------------------------------------------
def set_topic(topic_id: int, status: str | None = None, snooze_days: int | None = None):
    with db.tx() as c:
        if status:
            db.topics.set_status(c, topic_id, status)
        if snooze_days:
            db.topics.snooze(c, topic_id, clock.today() + timedelta(days=snooze_days))


def delete_draft(draft_id: int) -> bool:
    with db.conn() as c:
        d = db.drafts.get_active(c, draft_id)
    if not d:
        return False
    with gmail.session() as g:
        g.delete_draft(d["message_id_hdr"])
    with db.conn() as c:
        db.drafts.set_status(c, draft_id, "deleted")
    return True


def list_topics() -> str:
    with db.conn() as c:
        ts = db.topics.open_by_expected(c)
    if not ts:
        return t("No open follow-ups.")
    return t("Open follow-ups:") + "\n" + "\n".join(
        f"{KIND_ICON.get(tp['kind'], '📌')} #{tp['id']} {tp['title']}"
        + (t(" — expected on {day:%d/%m}", day=tp["expected_by"]) if tp["expected_by"] else "")
        + (t(" (paused until {day:%d/%m})", day=tp["snooze_until"])
           if tp["snooze_until"] and tp["snooze_until"] > clock.today() else "")
        for tp in ts
    )


# --- commands and buttons (full list: features/commands.py; the channel routes) -----------------------------
def _cmd_followups(args: list[str]) -> None:
    notify(Message(list_topics()))


def _draft_button(click: Click, action: str, n: int) -> None:
    """d: write a draft for follow-up n."""
    click.ack(t("Writing…"))
    click.close(t("draft in progress…"))
    text, draft_id = make_draft(n)
    click.close(t("draft ready"))
    notify(draft_message(text, n, draft_id))


def _edit_button(click: Click, action: str, n: int) -> None:
    """e: edit the draft (by replying to the message); can be used several times."""
    click.ack()
    notify(Message(t("Reply to the draft message with your instructions (e.g. “firmer, ask for a refund”)."),
                   reply_to=click.message_id))


def _delete_button(click: Click, action: str, n: int) -> None:
    ok = delete_draft(n)
    click.ack(t("Deleted") if ok else t("Already deleted"))
    click.close(t("draft deleted"))


# prefix -> (change, click answer, result under the message); texts translated at click time
_TOPIC_BUTTONS: dict[str, tuple[dict[str, Any], Callable[[], str], Callable[[], str]]] = {
    "s": ({"snooze_days": 3}, lambda: t("Paused for 3 days"), lambda: t("paused for 3 days")),
    "c": ({"status": "done"}, lambda: t("Closed"), lambda: t("closed")),
    "i": ({"status": "ignored"}, lambda: t("Will not be followed"), lambda: t("not followed")),
}


def _topic_button(click: Click, action: str, n: int) -> None:
    change, toast, status = _TOPIC_BUTTONS[action]
    set_topic(n, **change)
    click.ack(toast())
    click.close(status())


COMMANDS = (Command(("/followups", "/suivis"), _cmd_followups, lambda: t("Open follow-ups")),)
BUTTONS = (
    Button(("d",), _draft_button),
    Button(("e",), _edit_button, repeatable=True),
    Button(("x",), _delete_button),
    Button(tuple(_TOPIC_BUTTONS), _topic_button),
)
