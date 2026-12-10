"""Channels: what the features see of the channels (the only module of channels/ they import).

- `Message`: text, buttons, attachment, the message it replies to, and what it is about (follow-up, draft, task:
  the channel remembers it to understand a reply to this message).
- `Urgency`: SILENT (never rings), NORMAL (rings except during the night silence), URGENT (always).
- `notify(message, urgency)`: sends through the channel installed at startup (`install`, done by cli.main; a single
  implementation: Telegram, channels/telegram/notifier.py). Returns the id of the sent message.
- `is_quiet`: night silence (settings.QUIET_START / QUIET_END, local time where the user is), applied here to every
  NORMAL send; reminders also use it to wait for the end of the silence.
- `Command`, `Button`, `Intercept`, `Reply`, `Photo`: what a feature declares to be driven by the user
  ("/x" command, button by data prefix "xx:<n>", free text to keep away from the model, reply to a message that
  carries an object, photo); full list in
  features/commands.py, the channel (Telegram: channels/telegram/router.py) only routes. `Click`: what a
  button can do with the clicked message (answer the click, remove the buttons).

No dependency on features nor on a concrete channel (otherwise a cycle).
"""
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from enum import Enum
from typing import Protocol

from .. import clock
from ..settings import settings

Keyboard = list[list[tuple[str, str]]]  # rows of buttons (label, data sent back on click)


class Urgency(Enum):
    SILENT = "silent"
    NORMAL = "normal"
    URGENT = "urgent"


@dataclass(frozen=True)
class Message:
    text: str
    buttons: Keyboard | None = None              # None: no keyboard; []: empty keyboard (sent as is)
    attachment: tuple[str, bytes] | None = None   # (name, content): document sent, `text` as caption
    reply_to: int | None = None
    topic_id: int | None = None
    draft_id: int | None = None
    todo_id: int | None = None
    ref: tuple[str, int] | None = None            # an extension's object (kind, id): see Reply


def kb(*rows: Sequence[tuple[str, str]]) -> Keyboard:
    """kb([("Text", "data"), ...], ...): rows of buttons (empty rows are left out)."""
    return [list(row) for row in rows if row]


# Buttons that open a page instead of sending data back: the data carries a marker that no feature prefix can have.
LINK = "\x1flink:"  # opens the address (browser)
APP = "\x1fapp:"    # opens the address inside the channel (Telegram: Mini App), or as a link elsewhere


def link_button(label: str, url: str) -> tuple[str, str]:
    return label, LINK + url


def app_button(label: str, url: str) -> tuple[str, str]:
    return label, APP + url


def is_quiet(dt: datetime | None = None) -> bool:
    """Quiet hours (local time where the user is), e.g. 22:30 -> 07:30."""
    dt = dt or datetime.now(UTC)
    tm = dt.astimezone(clock.tz(dt)).time()
    a, b = clock.parse_hm(settings.QUIET_START), clock.parse_hm(settings.QUIET_END)
    return (tm >= a or tm < b) if a > b else (a <= tm < b)


def rings(urgency: Urgency, now: datetime | None = None) -> bool:
    """Does the message ring?"""
    if urgency is Urgency.URGENT:
        return True
    if urgency is Urgency.SILENT:
        return False
    return not is_quiet(now)


class Notifier(Protocol):
    def notify(self, message: Message, urgency: Urgency = Urgency.NORMAL) -> int | None: ...


_notifier: Notifier | None = None


def install(notifier: Notifier | None) -> None:
    global _notifier
    _notifier = notifier


def notify(message: Message, urgency: Urgency = Urgency.NORMAL) -> int | None:
    if _notifier is None:
        raise RuntimeError("no notification channel installed (channels.base.install)")
    return _notifier.notify(message, urgency)


def deliver(outs: Sequence[Message], reply_to: int | None = None) -> None:
    """Sends what the brain produced (answer, proposals with buttons, drafts). The first answer
    (unless it is a draft) replies to `reply_to`."""
    for i, m in enumerate(outs):
        notify(replace(m, reply_to=reply_to) if i == 0 and m.draft_id is None and reply_to else m)


# --- commands and buttons (declared by the features, routed by the channel) ----------------------------------
class Click(Protocol):
    """Click on a button, as seen by the feature that handles it."""
    message_id: int | None   # message carrying the button (to reply to it: Message(reply_to=...))

    def ack(self, text: str = "") -> None: ...      # short answer to the click (small bubble)
    def close(self, status: str) -> None: ...       # removes the message's buttons, appends "→ status"
    def again(self) -> None: ...                    # this click can be done again (otherwise: "Already done")


@dataclass(frozen=True)
class Command:
    """Command "/name": run(arguments) sends its answers itself (notify). names[0] in English, names[1] (if any) in
    French. describe(): one short line for the channel's command menu (Telegram: setMyCommands, sent at startup),
    in the user's language; None: left out of the menu (still routed)."""
    names: tuple[str, ...]
    run: Callable[[list[str]], None]
    describe: Callable[[], str] | None = None


@dataclass(frozen=True)
class Button:
    """Button whose data starts with "prefix:": run(click, prefix, number after the colon, 0 otherwise).
    repeatable: can be used several times (otherwise a double click does nothing more)."""
    prefixes: tuple[str, ...]
    run: Callable[[Click, str, int], None]
    repeatable: bool = False


@dataclass(frozen=True)
class Intercept:
    """Free text (not a command) handled without the model, e.g. the return address of an authorization: `marker` in
    the text (or marker(text) true, for a test that depends on the settings) -> run(text). Never sent to the model."""
    marker: str | Callable[[str], bool]
    run: Callable[[str], None]

    def matches(self, text: str) -> bool:
        return self.marker(text) if callable(self.marker) else self.marker in text


@dataclass(frozen=True)
class Reply:
    """The user's reply to a message that carries an extension's object (Message.ref = (kind, id)):
    run(id, text) handles it without going through the conversation (e.g. rewriting a draft)."""
    kind: str
    run: Callable[[int, str], None]


@dataclass(frozen=True)
class Photo:
    """Photo sent by the user: run(content, media type, caption)."""
    run: Callable[[bytes, str, str], None]
