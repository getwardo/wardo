"""Variable context of an exchange: location, follow-ups, calendar, bank, reminders, tasks, message being replied to.

Text seen by the model; the facts are in the instructions (cached)."""
import logging
from datetime import datetime, timedelta

from ... import clock, db, extensions
from ...connectors.gcal import client as gcal
from .. import banking, reminders, where
from ..agenda import agenda_lines, fmt_event

log = logging.getLogger(__name__)


def build(c, replied: dict | None) -> str:
    """Variable context of an exchange (the facts are in the instructions, cached: llm.tasks.chat_system)."""
    d = clock.today()
    parts = []
    topics = db.topics.open_or_recent(c)
    lines = []
    for t in topics:
        evs = db.topics.last_events(c, t["id"], limit=4)
        state = t["status"] + (f", paused until {t['snooze_until']}" if t["snooze_until"] and t["snooze_until"] > d else "")
        lines.append(f"- id={t['id']} [{t['kind']}] {t['title']} ({state}) counterpart: {t['counterpart'] or '?'}, "
                     f"expected by: {t['expected_by'] or '-'}\n" + "\n".join(f"    {e['at']:%Y-%m-%d}: {e['note']}" for e in evs))
    parts.append("Follow-ups (open, or changed in the last 30 days):\n" + ("\n".join(lines) or "(none)"))
    now = clock.now().replace(tzinfo=None)
    if gcal.connected():
        day0 = datetime.combine(d, datetime.min.time())
        lines = agenda_lines(c, day0 - timedelta(days=3), day0 + timedelta(days=21), ids=True)
        parts.append("Calendar, Google Calendar and events drawn from emails (3 days ago to 3 weeks ahead; the rest: "
                     "search_calendar tool):\n" + ("\n".join(lines[:150]) or "(empty)"))
        later = db.events.active_not_in_gcal_between(c, start=day0 + timedelta(days=21), end=now + timedelta(days=180))
        if later:
            parts.append("Later (drawn from emails):\n" + "\n".join(fmt_event(e) for e in later))
    else:
        evs = db.events.around_now(c)
        parts.append("Calendar drawn from emails (30 days ago to 6 months ahead; Google Calendar not connected):\n"
                     + ("\n".join(fmt_event(e) + (f" — {e['details']}" if e["details"] else "") for e in evs)
                        or "(empty)"))
    parts.insert(0, where.context_line())
    line = banking.context_line()
    if line:
        parts.append(line)
    parts.append(reminders.context_lines(c))
    todos = db.todos.open_by_id(c)
    parts.append("Open tasks:\n" + ("\n".join(
        f"- todo_id={t['id']} {t['text']}" + (f" (before {t['due']})" if t["due"] else "") for t in todos) or "(none)"))
    for ext in extensions.loaded():
        try:
            extra = ext.context(c) if ext.context else None
        except Exception:  # an extension never breaks the conversation
            log.exception("context of extension %s", ext.name)
            extra = None
        if extra:
            parts.append(extra)
    if replied:
        parts.append(f"The user is replying to this message you sent him (topic_id={replied.get('topic_id')}, "
                     f"draft_id={replied.get('draft_id')}, todo_id={replied.get('todo_id')}):\n{replied['text']}")
    return "\n\n".join(parts)
