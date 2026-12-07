"""Fixed messages in the user's language (settings.LANGUAGE, English by default).

The code holds the English text: `t("Spent today: {spent:.2f} $", spent=x)`. A catalog per language
(`i18n/<lang>/*.py`, one module per area, each exposing `MESSAGES: dict[str, str]`) maps that English text to its
translation, with the same `{placeholders}`. A missing entry falls back to English. Without keyword arguments the
text is returned as is (no `str.format`, so literal braces stay); with them, both texts are formatted.

tests/test_i18n.py checks statically that every `t("...")` of the code has its French entry with the same
placeholders, that no entry is unused, and that two areas never translate the same text differently.
"""
import importlib
import pkgutil
from functools import cache

from ..settings import settings

LANGUAGES = {"en": "English", "fr": "French"}  # names given to the models ("reply in French")


@cache
def catalog(lang: str) -> dict[str, str]:
    """English text -> translation, all areas of a language merged ({} for English or an unknown language)."""
    if lang == "en" or lang not in LANGUAGES:
        return {}
    pkg = importlib.import_module(f"{__name__}.{lang}")
    out: dict[str, str] = {}
    for m in pkgutil.iter_modules(pkg.__path__):
        out.update(importlib.import_module(f"{pkg.__name__}.{m.name}").MESSAGES)
    return out


def t(text: str, /, **kw: object) -> str:
    """`text` (English) in the user's language, formatted with `kw` if given."""
    out = catalog(settings.LANGUAGE).get(text, text)
    return out.format(**kw) if kw else out


def language_name() -> str:
    """Name of the user's language, in English, for the models' instructions."""
    return LANGUAGES.get(settings.LANGUAGE, "English")
