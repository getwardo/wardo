"""The assistant's name and voice, chosen by the user from Telegram (/name, voice buttons under /voice).

Kept in the database (`settings` table: `assistant_name`, `voice_gender`), so they win over the environment
(ASSISTANT_NAME, VOICE_GENDER) and change without a restart. `load()` (at startup) puts the saved name into
settings.ASSISTANT_NAME, read everywhere (messages, voice instructions).

Voices: two per provider, female and male, picked for a warm conversational tone (Gemini: 2,150 prebuilt voices,
`GET /v1beta/voices`, checked on 2026-12-10). GEMINI_VOICE / VOICE_VOICE in the environment force an exact voice,
until a voice is chosen from Telegram.
"""
import logging
import re

from .. import db
from .. import settings as settings_mod
from ..channels.base import Button, Click, Command, Message, notify
from ..i18n import t
from ..settings import settings

log = logging.getLogger(__name__)

GENDERS = ("female", "male")
GEMINI_VOICES = {"female": "sulafat", "male": "achird"}  # "warm, inviting" / "friendly, approachable, warm"
OPENAI_VOICES = {"female": "marin", "male": "cedar"}
NAME = re.compile(r"^\w[\w' .-]{0,23}$")  # a first name, letters of any alphabet; no markup, no line


def load() -> None:
    """At startup: the name chosen on Telegram, if any."""
    try:
        with db.conn() as c:
            name = db.app_settings.get(c, "assistant_name")
    except Exception:
        log.exception("assistant name")
        return
    if name:
        settings_mod.get_settings().ASSISTANT_NAME = str(name)  # read-only shortcut: the settings object itself


def _saved_gender() -> str:
    try:
        with db.conn() as c:
            g = db.app_settings.get(c, "voice_gender")
    except Exception:
        log.exception("voice gender")
        return ""
    return g if g in GENDERS else ""


def gender() -> str:
    g = _saved_gender() or settings.VOICE_GENDER
    return g if g in GENDERS else "female"


def voice_name(provider: str) -> str:
    """Voice of the next call: the one chosen on Telegram, else the one forced in the environment, else by gender."""
    chosen = _saved_gender()
    forced = settings.GEMINI_VOICE if provider == "gemini" else settings.VOICE_VOICE
    if forced and not chosen:
        return forced
    return (GEMINI_VOICES if provider == "gemini" else OPENAI_VOICES)[chosen or gender()]


def voice_buttons() -> list[tuple[str, str]]:
    """One row: female / male voice, the current one ticked (repeatable buttons vg:0 / vg:1)."""
    cur = gender()
    labels = {"female": t("Female voice"), "male": t("Male voice")}
    return [(("✓ " if g == cur else "") + labels[g], f"vg:{i}") for i, g in enumerate(GENDERS)]


def _choose_voice(click: Click, prefix: str, n: int) -> None:
    g = GENDERS[n] if 0 <= n < len(GENDERS) else GENDERS[0]
    with db.conn() as c:
        db.app_settings.put(c, "voice_gender", g)
    click.ack(t("Female voice from the next call") if g == "female" else t("Male voice from the next call"))
    click.again()


def set_name(name: str) -> str | None:
    """Saves the new name; None if it is not a plausible first name."""
    name = " ".join(str(name or "").split())
    if not NAME.match(name):
        return None
    with db.conn() as c:
        db.app_settings.put(c, "assistant_name", name)
    settings_mod.get_settings().ASSISTANT_NAME = name
    return name


def _cmd_name(args: list[str]) -> None:
    if not args:
        notify(Message(t("I'm called {name}. To change it: /name Friday (letters, 24 at most). Your bot's name in the "
                         "Telegram list is changed in @BotFather.", name=settings.ASSISTANT_NAME)))
        return
    name = set_name(" ".join(args))
    if not name:
        notify(Message(t("This name does not suit: letters, spaces or hyphens, 24 at most.")))
        return
    notify(Message(t("From now on I'm {name}: say “thanks {name}” to hang up a call. Your bot's name in the Telegram "
                     "list is changed in @BotFather.", name=name)))


COMMANDS = (Command(("/name", "/nom"), _cmd_name, lambda: t("My name")),)
BUTTONS = (Button(("vg",), _choose_voice, repeatable=True),)
