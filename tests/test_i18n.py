"""Translations (assistant/i18n): static check of the core's `t("...")` calls and of the French catalog.

- the text passed to t() is a string literal (never an f-string or a variable: it would have no entry otherwise);
- each text has its French entry, with the same {fields}, and the call's keyword arguments cover them;
- no unused entry; two modules of the catalog never translate the same text differently.
"""
import ast
import importlib
import pkgutil
import string
from pathlib import Path

from assistant import i18n
from assistant.i18n import fr

SRC = Path(__file__).resolve().parents[1] / "src" / "assistant"


def _fields(text: str) -> set[str]:
    return {f.split(".")[0].split("[")[0] for _, f, _, _ in string.Formatter().parse(text) if f}


def calls() -> list[tuple[str, int, ast.Call]]:
    out = []
    for path in sorted(SRC.rglob("*.py")):
        if "i18n" in path.parts:
            continue
        for n in ast.walk(ast.parse(path.read_text())):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "t":
                out.append((str(path.relative_to(SRC)), n.lineno, n))
    return out


def areas() -> dict[str, dict[str, str]]:
    return {m.name: importlib.import_module(f"{fr.__name__}.{m.name}").MESSAGES for m in pkgutil.iter_modules(fr.__path__)}


def test_calls_and_catalog():
    cat = i18n.catalog("fr")
    used, bad = set(), []
    for where, line, n in calls():
        loc = f"{where}:{line}"
        if not n.args or not (isinstance(n.args[0], ast.Constant) and isinstance(n.args[0].value, str)):
            bad.append(f"{loc}: t() expects a literal text")
            continue
        text = n.args[0].value
        used.add(text)
        kws = {k.arg for k in n.keywords}
        if text not in cat:
            bad.append(f"{loc}: no French entry for {text[:70]!r}")
        elif _fields(text) != _fields(cat[text]):
            bad.append(f"{loc}: different fields between {text[:50]!r} and its translation")
        if (kws or _fields(text)) and kws != _fields(text):
            bad.append(f"{loc}: arguments {sorted(kws)} != fields {sorted(_fields(text))}")
    bad += [f"unused entry: {k[:70]!r}" for k in sorted(set(cat) - used)]
    assert not bad, "\n".join(bad)


def test_no_contradictory_translations():
    seen: dict[str, tuple[str, str]] = {}
    bad = []
    for area, msgs in areas().items():
        for k, v in msgs.items():
            if k in seen and seen[k][1] != v:
                bad.append(f"{k[:60]!r}: {seen[k][0]} and {area} differ")
            seen.setdefault(k, (area, v))
    assert not bad, bad


def test_english_by_default_and_fallback(cfg, monkeypatch):
    assert i18n.t("Total ≈ {total:.2f} $", total=1.5) == "Total ≈ 1.50 $"
    assert i18n.language_name() == "English"
    monkeypatch.setattr(cfg, "LANGUAGE", "fr")
    assert i18n.t("Text with no translation") == "Text with no translation"
    assert i18n.language_name() == "French"


def test_french_catalog(cfg, monkeypatch):
    """An instance in French (deliberately French): texts translated, fields filled in."""
    monkeypatch.setattr(cfg, "LANGUAGE", "fr")
    assert i18n.t("Access denied.") == "Accès refusé."
    assert i18n.t("⏰ Reminder: {text}", text="appeler le notaire") == "⏰ Rappel : appeler le notaire"
