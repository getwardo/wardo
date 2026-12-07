"""Conversation actions (follow-ups, tasks, facts, reminders, location, bank, calendar...) and their confirmation.

Safeguard: the CONFIRM actions always go through a button (pending_actions, `ay:`/`an:`, single use, 2 days);
additions stay direct. Local writes in a transaction."""
import logging
from contextlib import nullcontext
from datetime import timedelta

from .. import clock, db
from ..channels.base import Button, Click, Message, kb
from ..connectors.bank import categorize
from ..i18n import t
from ..llm import schemas
from ..settings import settings
from . import agenda, banking, followups, reminders, travel, where
from .conversation import deep

log = logging.getLogger(__name__)


# Actions that erase, silence or change a setting. The model always sees third-party text, even without a tool call
# (calendar invitations anyone can send, follow-ups and events drawn from emails, bank counterparties), so a
# booby-trapped text may have suggested them: they always go through a button. The others (remember, note, task,
# reminder...) add without hiding anything: they stay direct.
CONFIRM = {"close_followup", "pause_followup", "followup_due", "todo_done", "forget", "bank_threshold",
                   "bank_category", "cancel_reminder", "place"}


def _describe(c, a) -> str:
    title = db.topics.title(c, a.topic_id) if a.topic_id else None
    ref = f"« {title} »" if title is not None else f"#{a.topic_id}"
    if a.type == "close_followup":
        return t("Close the follow-up {ref}", ref=ref)
    if a.type == "pause_followup":
        return t("Pause the follow-up {ref} ({days} d)", ref=ref, days=a.days or 3)
    if a.type == "followup_due":
        return t("New due date for the follow-up {ref}: {date}", ref=ref, date=a.date)
    if a.type == "todo_done":
        todo = db.todos.get(c, a.todo_id)
        return t("Mark the task done: {task}", task=todo["text"] if todo else a.todo_id)
    if a.type == "forget":
        f = db.facts.text(c, a.fact_id)
        return t("Forget: “{fact}”", fact=f if f is not None else a.fact_id)
    if a.type == "bank_threshold":
        if a.setting == "big_expense":
            return t("Large expense threshold: {amount} €", amount=a.amount)
        return t("Low balance threshold: {amount} €", amount=a.amount)
    if a.type == "bank_category":
        return t("Categorize “{text}” as {category}", text=a.text, category=a.category)
    if a.type == "cancel_reminder":
        return t("Cancel reminder #{reminder_id}", reminder_id=a.reminder_id)
    if a.type == "place":
        return t("Location: {text}", text=a.text) + (f" ({a.start} → {a.end})" if a.start or a.end else "")
    return a.type


def propose(a, read: bool = True) -> Message:
    with db.conn() as c:
        desc = _describe(c, a)
        pid = db.pending_actions.create(c, a.model_dump_json())
    text = (t("🔐 I read emails or documents to answer: I'd rather you confirm.\n{desc}", desc=desc) if read
            else t("🔐 Please confirm:\n{desc}", desc=desc))
    return Message(text,
                   kb([(t("✅ Confirm"), f"ay:{pid}"), (t("✖️ No"), f"an:{pid}")]))


def confirm_action(pid: int, yes: bool) -> str:
    """Button of a proposed action: single use, valid 2 days. The status and the action in the same transaction:
    if the action fails, it stays to be confirmed."""
    with db.tx() as c:
        row = db.pending_actions.resolve(c, pid, "done" if yes else "rejected")
        if not row:
            return t("already handled (or expired)")
        if not yes:
            return t("nothing is changed")
        a = schemas.Action.model_validate(row["action"])
        # confirmable actions (CONFIRM): database writes only, neither model nor API
        texts = [m.text for m in apply(a, None, False, c)]
    return " ".join(texts) or t("done ✅")


# Actions handed to another module (its own connection; some call an API or the model).
DELEGATED = {"bank_category", "bank_threshold", "reminder", "place", "track_parcel", "cancel_reminder", "calendar_add",
             "calendar_update", "calendar_delete"}


def apply(a, replied, read: bool = False, c=None) -> list[Message]:
    """Applies a conversation action. Local writes (follow-up, task, fact...) happen in a transaction: the caller's
    if `c` is given (confirmation of a pending action), otherwise their own."""
    if a.type == "draft":  # recipient and subject set by the code; it is never sent on its own
        if a.topic_id is None:
            raise ValueError(t("missing parameters"))
        replace = None
        with db.conn() as c:
            if not db.topics.exists(c, a.topic_id):
                raise ValueError(t("unknown follow-up {id}", id=a.topic_id))
            if replied and replied.get("draft_id"):
                d = db.drafts.get_active_for_topic(c, replied["draft_id"], topic_id=a.topic_id)
                replace = d["id"] if d else None
        text, draft_id = followups.make_draft(a.topic_id, instruction=a.text, replace_draft=replace)
        return [followups.draft_message(text, a.topic_id, draft_id)]
    with nullcontext(c) if c is not None else db.tx() as c:
        if a.topic_id is not None and not db.topics.exists(c, a.topic_id):
            raise ValueError(t("unknown follow-up {id}", id=a.topic_id))
        if a.type not in DELEGATED:
            return _apply_local(c, a, read)
    return _apply_delegated(a)


def _apply_local(c, a, read: bool) -> list[Message]:
    note = lambda txt: db.topics.add_note(c, a.topic_id, t("(user) {text}", text=txt))
    if a.type == "close_followup":
        db.topics.set_status(c, a.topic_id, "done")
        note(a.text or t("closed"))
    elif a.type == "pause_followup":
        db.topics.snooze(c, a.topic_id, clock.today() + timedelta(days=a.days or 3))
    elif a.type == "reopen_followup":
        db.topics.reopen(c, a.topic_id)
    elif a.type == "note_followup" and a.text:
        note(a.text)
        db.topics.touch(c, a.topic_id)
    elif a.type == "followup_due" and clock.parse_date(a.date):
        db.topics.set_expected_by(c, a.topic_id, clock.parse_date(a.date))
    elif a.type == "add_todo" and a.text:
        db.todos.add(c, a.text, clock.parse_date(a.date))
    elif a.type == "todo_done" and a.todo_id:
        db.todos.set_status(c, a.todo_id, "done")
    elif a.type == "remember" and a.text:
        cat = a.category if a.category in schemas.FACT_CATEGORIES else None
        db.facts.add_said(c, a.text, source="read" if read else "user", category=cat)
    elif a.type == "forget" and a.fact_id:
        db.facts.deactivate(c, a.fact_id)
    elif a.type == "dig_deeper" and a.text:
        did = db.deep_requests.create(c, a.text)
        return [Message(t("🔎 Deep search: “{text}” (Sonnet, up to {n} web searches, {cost}). Shall I start?",
                          text=a.text, n=settings.WEB_DEEP_MAX, cost=deep.deep_cost()),
                        kb([(t("🔎 Dig deeper"), f"cz:{did}")]))]
    else:
        raise ValueError(t("missing parameters"))
    return []


def _apply_delegated(a) -> list[Message]:
    if a.type == "bank_category" and a.text and a.category:
        return [Message(categorize.set_category(a.text, a.category))]
    if a.type == "bank_threshold" and a.setting and a.amount is not None:
        return [Message(banking.set_threshold(a.setting, a.amount))]
    if a.type == "reminder" and a.text:
        return [Message(reminders.add_request(a.text, a.start))]
    if a.type == "place" and a.text:
        return [Message(where.declare(a.text, a.tz, a.start, a.end))]
    if a.type == "track_parcel" and a.text:
        return [Message(travel.parcel_follow(a.text, a.topic_id, None))]
    if a.type == "cancel_reminder" and a.reminder_id:
        return [Message(reminders.cancel_request(a.reminder_id))]
    if a.type in ("calendar_add", "calendar_update", "calendar_delete"):
        op = {"calendar_add": "create", "calendar_update": "update", "calendar_delete": "delete"}[a.type]
        return [agenda.propose(op, gcal_id=a.gcal_id, title=a.title, start=a.start, end=a.end,
                               location=a.location, description=a.text)]
    raise ValueError(t("missing parameters"))


# --- commands and buttons (full list: features/commands.py; the channel routes) --------------------------
def _confirm_button(click: Click, action: str, n: int) -> None:
    """ay: / an: sensitive pending action (pending_actions), confirmed or refused."""
    label = confirm_action(n, action == "ay")
    click.ack(label[:190])
    click.close(label)


BUTTONS = (Button(("ay", "an"), _confirm_button),)
