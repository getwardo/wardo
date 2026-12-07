"""Instructions for the models, one per file (`<name>.md`), read once.

Placeholders: `{owner_name}`, `{gmail_user}`, `{home_city}`, `{tz}` (instance settings), `{language}` (name of the
user's language, i18n.language_name) and `{guard}` (shared safeguard, guard.md). The rendered text is sent as is:
one changed byte = prompt cache lost. The file's last newline is not part of it. No
literal braces in the files (str.format). Extensions (extensions.py) can add a folder of instructions: a name
missing here is looked up there.
"""
from functools import cache
from pathlib import Path

from ... import extensions
from ...i18n import language_name
from ...settings import settings

DIR = Path(__file__).parent


@cache
def load(name: str) -> str:
    """Raw text of an instructions file (without its last newline)."""
    path = DIR / f"{name}.md"
    if not path.exists():  # an extension's instructions (never for the core's, read when modules are imported)
        path = next((e.prompts / f"{name}.md" for e in extensions.loaded()
                     if e.prompts and (e.prompts / f"{name}.md").exists()), path)
    text = path.read_text(encoding="utf-8")
    return text[:-1] if text.endswith("\n") else text


@cache
def render(name: str) -> str:
    """Instructions rendered with the instance settings (read at the first rendering)."""
    return load(name).format(owner_name=settings.OWNER_NAME, gmail_user=settings.GMAIL_USER,
                             home_city=settings.HOME_CITY, tz=settings.TZ.key, language=language_name(),
                             guard=load("guard"))
