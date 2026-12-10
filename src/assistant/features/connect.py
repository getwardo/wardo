"""/connect: what is connected, and the next step for each service, with a button when the connection happens in
Telegram. No network call: only the settings and the stored tokens are read (`wardo check` tests for real)."""
from ..channels.base import Button, Click, Command, Message, kb, notify
from ..connectors.bank import client as bank
from ..connectors.google import oauth
from ..i18n import t
from ..settings import settings
from . import agenda, bank_setup, banking, history


def overview() -> Message:
    lines = [t("🔌 Your connections"), "", t("✅ Email (Gmail): {address}", address=settings.GMAIL_USER),
             history.status_line()]
    buttons: list[tuple[str, str]] = []
    if oauth.connected():
        lines.append(t("✅ Google Calendar and Drive"))
    elif oauth.configured():
        lines.append(t("➕ Google Calendar and Drive: tap the button, allow access, done."))
        buttons.append((t("📅 Connect Google"), "cn:1"))
    else:
        lines.append(t("➕ Google Calendar and Drive: a Google client of your own to create once (free, about 10 "
                       "minutes): I guide you."))
        buttons.append((t("📅 Set up Google"), "cn:1"))
    if bank.ready():
        lines.append(t("✅ Bank (read only): /bank for your accounts") if banking.connected() else
                     t("➕ Bank (read only): tap the button and approve in your bank's app."))
        if not banking.connected():
            buttons.append((t("💳 Connect my bank"), "cn:2"))
    else:
        lines.append(t("➕ Bank (read only, Europe): set it up with me, about 10 minutes, once."))
        buttons.append((t("💳 Set up my bank"), "cn:3"))
    lines.append(t("✅ Live voice: /voice") if settings.VOICE_API_KEY and settings.VOICE_TOKEN else
                 t("➕ Live voice: needs a Gemini key, `./wardo setup voice` on the server."))
    lines.append(t("✅ Voice messages") if settings.OPENAI_API_KEY else
                 t("➕ Voice messages: need an OpenAI key, `./wardo setup voice` on the server."))
    if settings.ASK_TOKEN or settings.VOICE_TOKEN:
        lines.append(t("📱 Siri and the live voice page: reachable from your phone through Tailscale (see the install "
                       "guide)."))
    return Message("\n".join(lines), kb(buttons) if buttons else None)


def _cmd_connect(args: list[str]) -> None:
    notify(overview())


def _button(click: Click, action: str, n: int) -> None:
    click.ack()
    if n == 1:
        agenda.start_google()
    elif n == 2:
        banking.start_connect()
    elif n == 3:
        bank_setup.start()


COMMANDS = (Command(("/connect", "/connecter"), _cmd_connect, lambda: t("Your connections")),)
BUTTONS = (Button(("cn",), _button, repeatable=True),)
