"""History loaded on its own at the first start (settings.HISTORY_DAYS, 2 years by default; 0 = off), so the assistant
is useful from day one:

1. announce: count the emails (IMAP search, free), estimated cost, ⏸ Pause button (once the owner is paired on
   Telegram: nothing starts before);
2. follow-ups: the last RECENT_DAYS days sorted once, without notification (ongoing orders, refunds, replies);
3. memory: archive of the whole span (summaries, search index: features/archive);
4. learned facts: initial pass over that memory (features/facts), with a cap derived from the estimate.

The calendar is already read over 2 years by its connector, the bank imports all the history its consent allows,
Drive is chosen by the user. Paid work stays under the daily cap (LLM_DAILY_BUDGET): a large mailbox is spread over
several days; everything resumes on its own after a restart (job_state history: stage, paused).

An instance that already loaded its history by hand (`wardo archive`) is left alone.
"""
import logging
import math
from datetime import timedelta

from .. import clock, db
from ..channels.base import Button, Click, Command, Message, kb, notify
from ..connectors.gmail import client as gmail
from ..i18n import t
from ..settings import settings
from . import archive, facts, triage

log = logging.getLogger(__name__)

RECENT_DAYS = 60  # follow-ups still open: sorted like new emails, without notification
# measured order of magnitude, $ per email (Haiku summary + attachments; sorting; learned facts by Sonnet)
ARCHIVE_COST, TRIAGE_COST, FACTS_COST = 0.001, 0.001, 0.0009
STAGES = ("announce", "followups", "archive", "facts", "done")


class Paused(Exception):
    """The user paused the history: the long job stops where it is (resumed by ▶️)."""


def _get(c, key: str) -> str | None:
    return db.job_state.get(c, "history", key=key)


def _put(c, key: str, value) -> None:
    db.job_state.put(c, "history", key=key, value=value)


def stage() -> str:
    """Current stage; an instance whose history was loaded by hand (archive requested or facts pass done before this
    feature) is 'done'."""
    with db.conn() as c:
        st = _get(c, "stage")
        if st:
            return st
        if (settings.HISTORY_DAYS <= 0 or db.job_state.get(c, "archive", key="since")
                or db.job_state.get(c, "facts_import", key="done")):
            _put(c, "stage", "done")
            return "done"
    return "announce"


def is_paused() -> bool:
    with db.conn() as c:
        return _get(c, "paused") is not None


def check_paused() -> None:
    """Called by the long jobs between two batches."""
    if is_paused():
        raise Paused()


def estimate() -> dict:
    """Emails over the span and the last RECENT_DAYS days (free), estimated cost in $ and days at the daily cap."""
    since = clock.today() - timedelta(days=settings.HISTORY_DAYS)
    with gmail.session() as g:
        g.select_all()
        n_all = len(g._search("X-GM-RAW", f'"after:{since:%Y/%m/%d} -in:spam -in:trash -in:chats -in:drafts"'))
        n_recent = len(g.search_recent(min(RECENT_DAYS, settings.HISTORY_DAYS)))
    cost = n_all * (ARCHIVE_COST + FACTS_COST) + n_recent * TRIAGE_COST
    return {"emails": n_all, "recent": n_recent, "cost": cost,
            "days": max(1, math.ceil(cost / settings.LLM_DAILY_BUDGET)) if settings.LLM_DAILY_BUDGET > 0 else 1}


def _years(days: int) -> str:
    if days % 365 == 0:
        return t("{n} year(s)", n=days // 365)
    if days % 30 == 0:
        return t("{n} month(s)", n=days // 30)
    return t("{n} day(s)", n=days)


def history_job() -> str | None:
    """Advances the history by one stage (archive thread of the service). Returns the stage reached, None if
    nothing to do (done, paused, or the owner not paired yet: the first message cannot be sent)."""
    st = stage()
    if st == "done" or is_paused():
        return None
    if st == "announce":
        est = estimate()
        notify(Message(t(
            "📚 I'm loading your last {span} so that I know your context from today: {emails} emails (and their "
            "attachments), your follow-ups of the last {recent} days, then what I learn about you.\n"
            "Estimated cost ≈ {cost:.2f} $ (Anthropic API), at most {budget:g} $ a day: about {days} day(s). "
            "I'll tell you when it's done. Your calendar and bank come with their connection (/connect).",
            span=_years(settings.HISTORY_DAYS), emails=est["emails"], recent=min(RECENT_DAYS, settings.HISTORY_DAYS),
            cost=est["cost"], budget=settings.LLM_DAILY_BUDGET, days=est["days"]),
            kb([(t("⏸ Pause"), "hp:0")])))  # raises while nobody is paired: retried later
        with db.tx() as c:
            _put(c, "estimate", round(est["cost"], 2))
            _put(c, "stage", "followups")
        st = "followups"
    if st == "followups":
        n = triage.backfill(min(RECENT_DAYS, settings.HISTORY_DAYS), stop=check_paused)
        log.info("history: %d recent emails sorted", n)
        archive.schedule_archive(settings.HISTORY_DAYS)
        with db.tx() as c:
            _put(c, "stage", "archive")
        st = "archive"
    if st == "archive":
        if not archive.archive_done():
            return None  # archive.archive_job (same thread) does it
        with db.conn() as c:
            spent_est = float(_get(c, "estimate") or 0)
        facts.schedule(max(facts.DEFAULT_BUDGET, round(spent_est, 1)))
        with db.tx() as c:
            _put(c, "stage", "facts")
        st = "facts"
    if st == "facts":
        if not facts.import_done():
            return None
        with db.tx() as c:
            _put(c, "stage", "done")
        notify(Message(t("✅ Your history is loaded: ask me anything about your last {span} (“what did the plumber say "
                         "in March?”, “when does my lease end?”). /memory shows what I learnt about you.",
                         span=_years(settings.HISTORY_DAYS))))
        return "done"
    return st


def status_line() -> str:
    """One line for /connect and /history."""
    st = stage()
    if settings.HISTORY_DAYS <= 0:
        return t("📚 History: off (HISTORY_DAYS=0)")
    if st == "done":
        return t("📚 History: loaded")
    if is_paused():
        return t("📚 History: paused")
    return t("📚 History: loading ({stage})", stage={"announce": t("starting"), "followups": t("recent follow-ups"),
                                                     "archive": t("emails and attachments"),
                                                     "facts": t("learning about you")}.get(st, st))


def _cmd_history(args: list[str]) -> None:
    st = stage()
    buttons = None
    if st != "done" and settings.HISTORY_DAYS > 0:
        buttons = kb([(t("▶️ Resume"), "hr:0")] if is_paused() else [(t("⏸ Pause"), "hp:0")])
    notify(Message(status_line(), buttons))


def _pause_button(click: Click, action: str, n: int) -> None:
    with db.tx() as c:
        if action == "hp":
            _put(c, "paused", clock.today().isoformat())
        else:
            db.job_state.delete(c, "history", key="paused")
    if action == "hp":
        click.ack(t("Paused"))
        click.close(t("paused: /history to resume"))
    else:
        click.ack(t("Resumed"))
        click.close(t("resumed"))


COMMANDS = (Command(("/history", "/historique"), _cmd_history, lambda: t("Loading of your old emails")),)
BUTTONS = (Button(("hp", "hr"), _pause_button, repeatable=True),)
