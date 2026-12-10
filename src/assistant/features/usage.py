"""/cost: this month's cost per model, and live voice calls (length of a call: also used by the caps of channels/voice)."""

from .. import clock, db
from ..channels.base import Command, Message, notify
from ..i18n import t
from ..llm import costs
from ..settings import settings


def voice_elapsed(r: dict) -> int:
    """Counted length of a voice call (s), by the server's clock, capped at its limit."""
    return max(0, min(int((r["last_seen"] - r["started_at"]).total_seconds()), r["max_seconds"]))


def voice_month_line() -> str | None:
    """/cost line: this month's voice calls (minutes, cost)."""
    try:
        with db.conn() as c:
            rows = db.voice.this_month(c)
    except Exception:
        return None
    rows = [r for r in rows if voice_elapsed(r)]
    if not rows:
        return None
    mins = sum(voice_elapsed(r) for r in rows) / 60
    cost = sum(float(r["cost"]) for r in rows)
    return t("🎙 {name}: {n} call(s), {mins:.0f} min ≈ {cost:.2f} $ (included in the total)",
             name=settings.ASSISTANT_NAME, n=len(rows), mins=mins, cost=cost)


def usage_report() -> str:
    with db.conn() as c:
        rows = db.usage.month_by_model(c)
    total, lines = 0.0, []
    for r in rows:
        cost, label = costs.row_cost(r)
        total += cost
        lines.append(f"• {label}")
    extra = voice_month_line()
    return (t("This month's cost:") + "\n" + ("\n".join(lines) or t("• nothing")) + "\n"
            + t("Total ≈ {total:.2f} $", total=total) + (f"\n{extra}" if extra else ""))


# --- commands and buttons (full list: features/commands.py; the channel routes) ----------------------------
def _cmd_cost(args: list[str]) -> None:
    notify(Message(usage_report()))


def _cmd_budget(args: list[str]) -> None:
    """/budget: today's cap; /budget 10: change it (0 to 200 $)."""
    arg = args[0].replace(",", ".").replace("$", "") if args else ""
    with db.conn() as c:
        if arg:
            try:
                v = float(arg)
                if not 0 < v <= 200:
                    raise ValueError(v)
            except ValueError:
                notify(Message(t("Give an amount in dollars between 0 and 200, e.g. /budget 10")))
                return
            with c.transaction():
                db.app_settings.put(c, "llm_budget_day", v)
                db.sync_state.delete(c, "llm", key="budget_alert")
            costs.reset_budget_cache()
        spent, limit = costs.day_cost(c, clock.home_today()), costs.daily_limit(c)
    notify(Message(t("💸 Today: {spent:.2f} $ out of a cap of {limit:.2f} $ per day (sorting, indexing, bank, "
                     "reminders). Conversation, drafts and the review are never blocked.\nChange it: /budget 10",
                     spent=spent, limit=limit)))


COMMANDS = (
    Command(("/cost", "/cout"), _cmd_cost, lambda: t("This month's cost")),
    Command(("/budget",), _cmd_budget, lambda: t("Daily spending cap")),
)
