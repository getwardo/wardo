"""Reviews: morning review (follow-ups to look at, agenda, bank, reminders, tasks, learned facts) and monthly bank
review (figures in SQL + a few sentences from Sonnet)."""
import logging
from datetime import date, datetime, timedelta

from .. import clock, db
from ..channels.base import Command, Message, kb, notify
from ..connectors.bank.common import EXCLUDED, NON_COURANT, category_label, eur
from ..i18n import t
from ..llm import tasks
from ..settings import settings
from . import banking, facts, reminders
from .agenda import agenda_lines
from .followups import KIND_ICON, topic_full

log = logging.getLogger(__name__)


# --- morning review ---------------------------------------------------------------------
def action_label(action: str) -> str:
    """Suggested action of the review (llm.schemas.TopicReview.action), as words for the user."""
    labels = {"follow_up": t("send a reminder"), "reply": t("reply to them"), "pay": t("pay it"),
              "wait": t("wait a little longer"), "close": t("close it"), "other": t("take a look")}
    return labels.get(action, action)


LOCK = 73030  # advisory lock: the scheduled review and a /review typed at the same moment never both run


def morning_review(manual: bool = False) -> None:
    with db.advisory_lock(LOCK) as ok:
        if not ok:
            return
        _morning_review(manual)


def _morning_review(manual: bool) -> None:
    d = clock.today()
    with db.conn() as c:
        topics = [topic_full(c, tid) for tid in db.topics.awake_ids(c, d)]
        todos = db.todos.open_by_due(c)
        day0 = datetime.combine(d, datetime.min.time())
        soon = agenda_lines(c, day0, day0 + timedelta(days=2))
        attention = []
        for i in range(0, len(topics), 30):
            chunk = topics[i:i + 30]
            res = tasks.review(chunk, d)
            by_id = {tp["id"]: tp for tp in chunk}
            attention += [(by_id[r.topic_id], r) for r in res.items if r.attention and r.topic_id in by_id]

    head = t("☀️ Review for {day:%d/%m}: {n} topic(s) to look at out of {total} open follow-up(s).",
             day=d, n=len(attention), total=len(topics))
    try:
        money = banking.morning_line()
    except Exception:
        log.exception("bank line of the review")
        money = None
    if money:
        head += "\n\n" + money
    if soon:
        head += "\n\n" + t("🗓 Today and tomorrow:") + "\n" + "\n".join(soon)
    try:
        with db.conn() as c:
            extra = reminders.morning_lines(c, d)  # birthdays, due dates, today's reminders (SQL only)
    except Exception:
        log.exception("reminders of the review")
        extra = None
    if extra:
        head += "\n\n" + extra
    if todos:
        head += "\n\n" + t("☑️ Tasks:") + "\n" + "\n".join(
            f"• {td['text']}" + (t(" (before {due:%d/%m})", due=td["due"]) if td["due"] else "") for td in todos[:15]
        )
    if attention or todos or soon or money or extra or manual:
        notify(Message(head + ("" if attention or todos or soon or money or extra
                               else "\n\n" + t("Nothing to report."))))
    if not manual:  # done for today once its head is sent; a manual /review leaves the scheduled one in place
        with db.conn() as c:
            db.job_state.put(c, "review", key="last_day", value=d.isoformat())
    try:
        learned = facts.morning_message()  # facts learned (or changed) since yesterday, ↩️ button to undo
        if learned:
            notify(learned)
    except Exception:
        log.exception("facts of the review")
    for tp, r in attention:
        buttons = [(t("✍️ Draft"), f"d:{tp['id']}")] if r.action in ("follow_up", "reply", "other") else []
        done = t("📦 Received") if tp["kind"] in ("order", "return_refund") else t("✅ Closed")
        buttons += [(t("💤 3 d"), f"s:{tp['id']}"), (done, f"c:{tp['id']}")]
        notify(Message(f"{KIND_ICON.get(tp['kind'], '📌')} {tp['title']}\n{r.reason}\n\n"
                       + t("Suggestion: {action}\n(reply to this message to tell me what to do)", action=action_label(r.action)),
                       kb(buttons), topic_id=tp["id"]))
        with db.tx() as c:
            db.topics.set_review_reason(c, tp["id"], r.reason)


def review_due() -> bool:
    now = clock.now()
    with db.conn() as c:
        return now.hour >= settings.REVIEW_HOUR and db.job_state.get(c, "review", key="last_day") != now.date().isoformat()


# --- monthly bank review (on the 1st: connector event ('bank', 'month')) ------------------------
def monthly(start: date) -> None:
    notify(Message(monthly_report(start)))


def month_name(month: int) -> str:
    """Name of a month (1-12) in the user's language."""
    return (t("January"), t("February"), t("March"), t("April"), t("May"), t("June"), t("July"), t("August"),
            t("September"), t("October"), t("November"), t("December"))[month - 1]


def monthly_report(start: date) -> str:
    start, end = banking.month_bounds(start)
    pstart, _ = banking.month_bounds(start - timedelta(days=1))
    with db.conn() as c:
        cur = {r["category"]: r for r in banking.by_category(c, start, end)}
        prev = {r["category"]: r for r in banking.by_category(c, pstart, start)}
        top = db.bank.top_spending(c, start=start, end=end, excluded=list(EXCLUDED + NON_COURANT), limit=8)
        subs = [s for s in banking.subscriptions(c, end - timedelta(days=1)) if s["active"]]
        paid = db.bank.settled_topics(c, start=start, end=end)
    spent = sum(-r["total"] for k, r in cur.items() if r["total"] < 0 and k not in NON_COURANT)
    pspent = sum(-r["total"] for k, r in prev.items() if r["total"] < 0 and k not in NON_COURANT)
    income = sum(r["total"] for k, r in cur.items() if r["total"] > 0 and k not in NON_COURANT)
    lines = [t("📊 Bank review for {month} {year}", month=month_name(start.month), year=start.year),
             t("Spending: {spent} €", spent=eur(spent, 0))
             + (t(" (previous month: {prev} €)", prev=eur(pspent, 0)) if pspent else "")
             + t("; income: {income} €", income=eur(income, 0))]
    lines.append("\n" + t("By category:"))
    for k, r in sorted(cur.items(), key=lambda x: x[1]["total"]):
        if r["total"] >= 0 or k in NON_COURANT:
            continue
        p = prev.get(k)
        delta = f" ({eur(p['total'] - r['total'], 0, sign=True)} €)" if p and p["total"] < 0 else ""
        lines.append(t("  {category}: {amount} €{delta}", category=category_label(k), amount=eur(-r["total"], 0),
                       delta=delta))
    for k in NON_COURANT:
        if k in cur:
            lines.append("\n" + t("{category}, outside everyday spending: {total} € ({n} transaction(s))",
                                  category=category_label(k), total=eur(cur[k]["total"], 0, sign=True), n=cur[k]["n"]))
    if top:
        lines.append("\n" + t("Largest counterparties: ")
                     + ", ".join(f"{x['name']} {eur(-x['total'], 0)} €" for x in top))
    if subs:
        lines.append("\n" + t("🔁 Ongoing recurring spending (about {total} €/month):",
                              total=eur(sum(s["median"] for s in subs), 0)))
        lines += [t("  {name}: {amount} € (last on {day:%d/%m})", name=s["name"], amount=eur(s["last"]),
                    day=s["last_day"]) for s in subs[:20]]
    if paid:
        lines.append("\n" + t("✅ Follow-ups settled by the bank: ")
                     + ", ".join(f"{p['title']} ({eur(p['amount'], sign=True)} €)" for p in paid))
    text = "\n".join(lines)
    try:
        comment = tasks.bank_comment(text)
        if comment:
            text += "\n\n💡 " + comment
    except Exception as e:
        log.warning("monthly review comment: %s", e)
    return text


# --- commands and buttons (full list: features/commands.py; the channel routes) ----------------------------
def _cmd_review(args: list[str]) -> None:
    notify(Message(t("Reviewing…")))
    morning_review(manual=True)


COMMANDS = (Command(("/review", "/bilan"), _cmd_review, lambda: t("Take stock again now")),)
