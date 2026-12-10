"""Agenda: events taken from mails and Google Calendar merged (display), proposals to write to Google Calendar
(buttons), and messages for the Google Calendar connector's events (import, invitations, authorization)."""
from datetime import date, datetime, timedelta

from .. import clock, db
from ..channels.base import Button, Click, Command, Intercept, Message, kb, notify
from ..connectors import relay
from ..connectors.base import Alert
from ..connectors.gcal import client as gcal
from ..connectors.google import oauth
from ..i18n import t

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


def start_google() -> None:
    """Sends the Google authorization link (/google, /connect button), or the guide to create the client."""
    _cmd_google([])


def google_guide() -> str:
    """Creating the user's own Google client, step by step (direct links); ends with: send the JSON file here."""
    uri = relay.address("google") if relay.reachable() else ""  # relay down or off: desktop client, pasted return
    kind = (t("type “Web application”; under “Authorized redirect URIs”, Add URI and paste `{uri}`; Create",
              uri=uri) if uri else t("type “Desktop app”; Create"))
    return t(
        "📅 To read your calendar and Drive, Google needs a client of your own (free, about 10 minutes, once; you are "
        "its only user). On a computer, signed in to your Google account:\n"
        "1. Create a project named Wardo: https://console.cloud.google.com/projectcreate\n"
        "2. Enable the two APIs (Wardo project selected at the top), button Enable on each page:\n"
        "https://console.cloud.google.com/apis/library/calendar-json.googleapis.com\n"
        "https://console.cloud.google.com/apis/library/drive.googleapis.com\n"
        "3. Consent screen: https://console.cloud.google.com/auth/branding → Get started: name Wardo, your email, "
        "audience External, Create. Then Audience → Publish app → Confirm (otherwise the access ends after 7 days).\n"
        "4. Client: https://console.cloud.google.com/auth/clients → Create client, {kind}. Then download its JSON "
        "file (⬇ button).\n"
        "5. Send me that file here (📎 → File). I'll answer with the link to allow access.", kind=kind)


def _cmd_google(args: list[str]) -> None:
    if not oauth.configured():
        notify(Message(google_guide()))
        return
    url = oauth.auth_url()
    if oauth.via_relay():
        notify(Message(t("Open this link and allow access (on the “Google hasn't verified this app” screen: "
                         "Advanced → Go to Wardo; it is your own client). I'll confirm here.") + "\n\n" + url))
        state = oauth.pending_state()
        if state:
            client = oauth.client()
            relay.wait(state, client.redirect if client else "", lambda s: oauth.pending_state() == s,
                       _relay_return)
        return
    notify(Message(t("1. Open this link and allow access (on the “Google hasn't verified this app” screen: "
                     "Advanced → Go to…; it is your own client).\n"
                     "2. Your browser lands on a page that does not load (127.0.0.1): that is expected. "
                     "Copy the full address of that page and paste it here (valid for 30 min).")
                   + "\n\n" + url))


def _relay_return(text: str) -> None:
    """Return fetched from the relay: same as a pasted address."""
    notify(Message(oauth.finish_auth(text)))


def receive_client_file(raw: bytes) -> bool:
    """A JSON file received on Telegram: a Google client? Saved, then the authorization link. False: not one."""
    if b"client_secret" not in raw or b"client_id" not in raw:
        return False
    try:
        client = oauth.read_client_file(raw)
    except ValueError as e:
        notify(Message(f"⚠️ {e}"))
        return True
    oauth.save_client(client)
    notify(Message(t("✅ Google client saved (I removed the file from this chat).")))
    _cmd_google([])
    return True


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


COMMANDS = (
    Command(("/agenda",), _cmd_agenda, lambda: t("The next 30 days")),
    Command(("/google",), _cmd_google, lambda: t("Connect Google (Calendar, Drive)")),
)
BUTTONS = (Button(("gy", "gn"), _gcal_button),)
INTERCEPT = Intercept(oauth.mentions_redirect, _oauth_return)
