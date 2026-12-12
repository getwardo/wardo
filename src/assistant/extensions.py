"""Extensions: Python packages outside the core that add features (ASSISTANT_EXTENSIONS="package1,package2").

Each package exposes `EXTENSION = Extension(...)`. They are imported at first use (`loaded()`), not when this module
is imported: it is in the lowest layer (it only depends on the settings) so that every hook can read it without
breaking the import rules (docs/ARCHITECTURE.md). An extension, for its part, can import the whole core; the core
never imports an extension (tests/test_import_rules.py).

Hooks (all optional):
- commands, buttons, intercepts, replies, photo: what the user drives (features/commands.py);
- help: lines added to the help (/help);
- context: function(connection) -> text or None, added to the variable context of each conversation
  (features/conversation/context.py): what the extension sent the user lately, so that the brain understands it;
- connectors: connectors added to the registry (connectors/registry.py: tasks and `check`);
- jobs: function that returns periodic tasks (features/jobs.py);
- migrations: folder of NNNN_name.sql|py migrations, numbered in the same space as the core's
  (db/migrate.py; an extension takes its numbers from 1000 up so as not to collide with the core);
- prompts: folder of `<name>.md` instructions (llm/prompts);
- prices, budget_exempt: prices of external APIs and usages never blocked by the circuit breaker (llm/costs.py);
- pages: web pages protected by token and Tailscale identity (web/app.py);
- cli: function that adds subcommands (cli/__init__.py; `cmd(name, function, help, aliases=())` returns the
  subparser).
The types are `Any`: this module cannot import the layers that define them.
"""
import importlib
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Any

from .settings import settings


@dataclass(frozen=True)
class Page:
    """Web page of an extension: static files under `path` (index.html at the root) and
    POST `path`/api/<action> -> api(action, JSON data) -> JSON dict ("error" key: 400 refusal).
    token(): expected token (Authorization: Bearer); empty = the API refuses everything."""
    path: str
    directory: Path
    files: dict[str, str]                       # file name -> MIME type; "index.html" serves `path`
    token: Callable[[], str]
    api: Callable[[str, dict], dict]


@dataclass(frozen=True)
class Extension:
    name: str
    commands: tuple[Any, ...] = ()
    buttons: tuple[Any, ...] = ()
    intercepts: tuple[Any, ...] = ()
    replies: tuple[Any, ...] = ()
    photo: Any = None
    help: str = ""
    context: Callable[[Any], str | None] | None = None
    connectors: tuple[Any, ...] = ()
    jobs: Callable[[], tuple[Any, ...]] | None = None
    migrations: Path | None = None
    prompts: Path | None = None
    prices: dict[str, float] = field(default_factory=dict)
    budget_exempt: frozenset[str] = frozenset()
    pages: tuple[Page, ...] = ()
    cli: Callable[[Any, Callable[..., Any]], None] | None = None


@cache
def loaded() -> tuple[Extension, ...]:
    """Extensions declared in ASSISTANT_EXTENSIONS, imported once (in order)."""
    out = []
    for name in settings.EXTENSIONS:
        ext = getattr(importlib.import_module(name), "EXTENSION", None)
        if not isinstance(ext, Extension):
            raise RuntimeError(f"extension {name}: no EXTENSION object (assistant.extensions.Extension)")
        out.append(ext)
    return tuple(out)


def collect(attr: str) -> tuple[Any, ...]:
    """Concatenates a tuple hook of all the extensions (e.g. collect("commands"))."""
    return tuple(x for ext in loaded() for x in getattr(ext, attr))
