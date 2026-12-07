"""Agenda: events taken from mails and Google Calendar merged (display), proposals to write to Google Calendar
(buttons), and messages for the Google Calendar connector's events (import, invitations, authorization)."""
from datetime import date, datetime, timedelta

from .. import clock, db
from ..channels.base import Button, Click, Command, Intercept, Message, kb, notify
from ..connectors.base import Alert
from ..connectors.gcal import client as gcal
from ..connectors.google import oauth
from ..i18n import t
from ..settings import settings

EVENT_ICON = {"flight": "✈️", "train": "🚆", "bus": "🚌", "hotel": "🏨", "rental": "🚗",
              "appointment": "📅", "show": "🎟", "other": "📅"}


def _when(s: str | None):
    """'YYYY-MM-DDTHH:MM' -> (datetime, True); 'YYYY-MM-DD' -> (datetime at midnight, False)."""
    if not s:
        return None, False
    try:
        if len(s) <= 10:
            return datetime.combine(date.fromisoformat(s), datetime.min.time()), False
        return datetime.fromisoformat(s).replace(tzinfo=None), True
    except ValueError:
        return None, False


def fmt_event(e: dict) -> str:
    when = f"{e['starts_at']:%d/%m %H:%M}" if e["has_time"] else f"{e['starts_at']:%d/%m}"
    s = f"{EVENT_ICON.get(e['kind'], '📅')} {when} — {e['title']}"
    if e["location"]:
        s += f" ({e['location']})"
    if e["reference"]:
        s += t(" · ref. {reference}", reference=e["reference"])
    if e["status"] == "cancelled":
        s = t("❌ CANCELLED · ") + s
    return s


def upcoming_events(c, days: int) -> list[dict]:
    now = clock.now().replace(tzinfo=None)
    return db.events.active_between(c, start=datetime.combine(now.date(), datetime.min.time()), end=now + timedelta(days=days))


def agenda_lines(c, start: datetime, end: datetime, ids: bool = False) -> list[str]:
    """Merged agenda: Google Calendar + events taken from mails (no duplicates)."""
    items, here = [], clock.tz()
    gc = gcal.between(c, start.replace(tzinfo=here), end.replace(tzinfo=here)) if gcal.connected() else []
    for e in gc:
        items.append((e["starts_at"].astimezone(here).replace(tzinfo=None), gcal.fmt(e, ids)))
    for e in db.events.active_between(c, start=start, end=end):
        if gc and (e["gcal_id"] or gcal.has_similar(c, e["starts_at"], not e["has_time"], e["title"])):
            continue
        line = fmt_event(e) + (t(" (from a mail)") if gc else "")
        if ids and e["details"]:
            line += f" — {e['details']}"
        items.append((e["starts_at"], line))
    return [line for _, line in sorted(items, key=lambda x: x[0])]


def agenda(days: int = 30) -> str:
    start = datetime.combine(clock.today(), datetime.min.time())
    with db.conn() as c:
        lines = agenda_lines(c, start, start + timedelta(days=days))
    if not lines:
        return t("Nothing in the agenda.") + ("" if gcal.connected()
                                              else "\n" + t("(Google Calendar not connected: /google)"))
    more = "\n" + t("… and {n} more", n=len(lines) - 60) if len(lines) > 60 else ""
    return t("Agenda ({days} days):", days=days) + "\n" + "\n".join(lines[:60]) + more


def propose(op: str, **kw) -> Message:
    """Prepares a write; returns the message with buttons. Nothing is written before the button is clicked."""
    pid, text, label = gcal.prepare(op, **kw)
    return Message(text, kb([(label, f"gy:{pid}"), (t("✖️ No"), f"gn:{pid}")]))


# --- Google Calendar connector events ------------------------------------------------------------------------
def on_alert(a: Alert) -> None:
    if a.kind == "imported":
        notify(Message(t("📅 Google Calendar imported: {events} events in {calendars} calendar(s). "
                         "You can ask me “what do I have this week?”, “when am I free on Thursday?”, "
                         "“add…”, “move…”.", events=a.data["events"], calendars=a.data["calendars"])))
    elif a.kind == "revoked":
        notify(Message(t("⚠️ Google Calendar: the authorization no longer works ({error}). Run /google again to "
                         "reconnect.", error=a.data["error"])))
    elif a.kind == "invitation":
        e = a.data["event"]
        notify(Message(t("📨 Invitation from {organizer}:", organizer=e["organizer"] or "?") + f"\n{gcal.fmt(e)}"
                       + ("\n" + t("With: {attendees}", attendees=e["attendees"][:300]) if e["attendees"] else "")
                       + "\n" + t("(answer it in Google Calendar; ask me if it overlaps with anything)")))


# --- commands and buttons (full list: features/commands.py; the channel routes) -----------------------------
def _cmd_agenda(args: list[str]) -> None:
    notify(Message(agenda()))


def _cmd_google(args: list[str]) -> None:
    if not oauth.configured():
        notify(Message(t("Google is not configured: GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET are missing from "
                         "{env_file} (see docs/CONNECTORS.md).", env_file=settings.ENV_FILE)))
    else:
        notify(Message(t("1. Open this link and allow access (on the “Google hasn't verified this app” screen: "
                         "Advanced → Go to…; it is your own client).\n"
                         "2. Your browser lands on a page that does not load (127.0.0.1): that is expected. "
                         "Copy the full address of that page and paste it here (valid for 30 min).")
                       + "\n\n" + oauth.auth_url()))


def _oauth_return(text: str) -> None:
    """Google authorization return address pasted into the chat: never sent to the model."""
    notify(Message(oauth.finish_auth(text) if oauth.looks_like_redirect(text) else
                   t("Incomplete address: copy it in full.")))


def _gcal_button(click: Click, action: str, n: int) -> None:
    """gy: / gn:: proposal to write to Google Calendar accepted or declined."""
    if action == "gy":
        click.ack(t("Google Calendar…"))
        click.close(gcal.apply(n))
    else:
        gcal.reject(n)
        click.ack(t("Nothing changed"))
        click.close(t("no"))


COMMANDS = (Command(("/agenda",), _cmd_agenda), Command(("/google",), _cmd_google))
BUTTONS = (Button(("gy", "gn"), _gcal_button),)
INTERCEPT = Intercept("127.0.0.1:8765", _oauth_return)
