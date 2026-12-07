""""🔎 Dig deeper": a question taken up again by Sonnet with more searches (web, memory), only once."""
import logging
import threading

from ... import clock, db
from ...channels.base import Button, Click, Message, notify
from ...i18n import t
from ...llm import tasks
from ...settings import settings
from .. import facts
from . import context as context_mod
from . import tools

log = logging.getLogger(__name__)

# An answer that came from a search can be taken further (button "🔎 Dig deeper": Sonnet, more searches).
SEARCH_TOOLS = {"web_search", "web_fetch", "search_memory", "search_gmail", "search_calendar", "find_file",
                "read_document", "search_transactions"}


def deep_cost() -> str:
    return t("≈ 20 to {max:.0f} ct", max=(settings.DEEP_MAX_COST + 0.15) * 100)


def deep_run(did: int) -> str:
    """Button "🔎 Dig deeper": takes the question up again with Sonnet and more searches (only once)."""
    with db.conn() as c:
        d = db.deep_requests.start(c, did)
        if not d:
            return t("Search already done (or expired): ask the question again.")
        context = context_mod.build(c, None)
        history = db.chat_log.last(c, 10)
    stats: dict = {}
    try:
        r = tasks.deep_chat(d["question"], context, history, f"{clock.now():%A %Y-%m-%d %H:%M}", stats, facts.facts_text(),
                            tool_defs=tools.TOOLS, run_tool=tools.run)
    except Exception:
        with db.conn() as c:
            db.deep_requests.finish(c, did, status="failed", cost=stats.get("cost"))
        raise
    foot = t("\n\n🔎 Deep search: {searches} web search(es), {fetches} page(s) read, {cost:.0f} ct.",
             searches=stats.get("searches", 0), fetches=stats.get("fetches", 0), cost=stats.get("cost", 0) * 100)
    with db.conn() as c:
        db.deep_requests.finish(c, did, status="done", cost=stats.get("cost"))
        db.chat_log.add(c, "assistant", text=r.answer, channel="telegram")
    return r.answer + foot


# --- cz: button (full list: features/commands.py) ------------------------------------------------
def _deep_search(click: Click, did: int) -> None:
    """May take a few minutes: in a separate thread (the channel does not wait)."""
    try:
        text = deep_run(did)
        click.close(t("deep search done"))
        notify(Message(text, reply_to=click.message_id))
    except Exception as e:
        log.exception("deep search %s", did)
        click.close(t("deep search failed"))
        notify(Message(t("⚠️ Deep search failed: {error}", error=e), reply_to=click.message_id))


def _deep_button(click: Click, action: str, n: int) -> None:
    click.ack(t("Digging… (one to three minutes)"))
    click.close(t("deep search in progress…"))
    threading.Thread(target=_deep_search, args=(click, n), daemon=True, name="deep-search").start()


BUTTONS = (Button(("cz",), _deep_button),)
