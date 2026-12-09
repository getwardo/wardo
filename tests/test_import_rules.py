"""Dependency rules (docs/ARCHITECTURE.md), checked without running anything (AST analysis of the `import`s).

Layers, from the lowest to the highest; a module only imports its own layer or a layer below:
  settings (+ extensions and i18n, which only depend on the settings) < db < clock < llm < memory < connectors <
  features < channels < entry points (cli, web, scheduler, __main__)
Plus:
- features only see `channels.base` of channels (the interface: Message, Urgency, notify), never a concrete channel;
  `channels.base` therefore counts in the features layer (it only imports clock and settings);
- `channels.base` imports no other module of channels;
- a connector does not import another connector (except `connectors.base`, the shared Google authorization
  `connectors.google`, the return relay of the authorizations `connectors.relay`, and the registry that lists them
  all);
- no import inside a function, except heavy dependencies loaded on demand (LAZY_OK);
- no cycle between modules of the package.
An exception must be justified in EXCEPTIONS; the list is empty.
"""
import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
PKG = SRC / "assistant"

LAYERS = ["settings", "db", "clock", "llm", "memory", "connectors", "features", "channels", "entry"]
ENTRY = {"cli", "web", "scheduler", "__main__"}

# (importing module, imported module) -> reason; ideally empty
EXCEPTIONS: dict[tuple[str, str], str] = {}

# imports allowed inside a function: heavy (or optional) dependencies loaded only when used
LAZY_OK = {
    "pypdf": "reading PDFs (memory)", "PIL": "images (memory)", "docx": "Word (memory)",
    "openpyxl": "spreadsheets (memory)", "fastembed": "embedding model (loaded at first use)",
    "jwt": "bank token (only if the bank is configured)",
    "assistant.cli": "__main__: the healthcheck (every 60 s) only loads the settings",
}


def modules() -> dict[str, Path]:
    out = {}
    for p in sorted(PKG.rglob("*.py")):
        parts = list(p.relative_to(SRC).with_suffix("").parts)
        if parts[-1] == "__init__":
            parts = parts[:-1]
        out[".".join(parts)] = p
    return out


MODS = modules()


def layer(mod: str) -> int:
    if mod == "assistant.channels.base":  # the channels' contract: at the level of the features using it
        return LAYERS.index("features")
    parts = mod.split(".")
    top = parts[1] if len(parts) > 1 else ""
    if top in ("extensions", "i18n"):  # extensions, translations: read by every layer, only depend on the settings
        return LAYERS.index("settings")
    if top in ENTRY:
        return LAYERS.index("entry")
    if top in LAYERS:
        return LAYERS.index(top)
    if top == "":
        return LAYERS.index("entry")  # root package (empty)
    raise AssertionError(f"module outside the known layers: {mod} (add it to LAYERS or ENTRY)")


def _package(mod: str) -> str:
    return mod if MODS[mod].name == "__init__.py" else mod.rsplit(".", 1)[0]


def imports(mod: str) -> list[tuple[str, int, bool]]:
    """(imported module, line, inside a function); modules of the package (resolved) and third-party (top name)."""
    tree = ast.parse(MODS[mod].read_text(), str(MODS[mod]))
    inner: set[int] = set()
    for f in ast.walk(tree):
        if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef)):
            inner |= {id(n) for n in ast.walk(f) if n is not f}
    out = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            out += [(a.name, n.lineno, id(n) in inner) for a in n.names]
        elif isinstance(n, ast.ImportFrom):
            if n.level:
                base = _package(mod).split(".")
                base = base[:len(base) - (n.level - 1)]
                target = ".".join(base + ([n.module] if n.module else []))
            else:
                target = n.module or ""
            for a in n.names:
                sub = f"{target}.{a.name}"
                out.append((sub if sub in MODS else target, n.lineno, id(n) in inner))
    return out


def internal(name: str) -> bool:
    return name == "assistant" or name.startswith("assistant.")


def _connector(mod: str) -> str | None:
    parts = mod.split(".")
    return parts[2] if len(parts) > 2 and parts[1] == "connectors" else None


def violations() -> list[str]:
    bad = []
    for mod in MODS:
        for target, line, lazy in imports(mod):
            where = f"{mod}:{line} -> {target}"
            if (mod, target) in EXCEPTIONS:
                continue
            if lazy:
                head = target if internal(target) else target.split(".")[0]
                if head not in LAZY_OK:
                    bad.append(f"{where}: import inside a function")
                continue
            if not internal(target) or target not in MODS:
                continue
            if layer(target) > layer(mod):
                bad.append(f"{where}: layer {LAYERS[layer(mod)]} -> {LAYERS[layer(target)]} (higher)")
            top, ttop = mod.split(".")[1:2], target.split(".")[1:2]
            if top == ["features"] and ttop == ["channels"] and target != "assistant.channels.base":
                bad.append(f"{where}: a feature only sees channels.base")
            if mod == "assistant.channels.base" and ttop == ["channels"]:
                bad.append(f"{where}: channels.base imports no channel")
            a, b = _connector(mod), _connector(target)
            if a and b and a != b and a != "registry" and b not in ("base", "google", "relay"):
                bad.append(f"{where}: a connector does not import another connector")
    return sorted(set(bad))


def test_dependency_rules():
    bad = violations()
    assert not bad, "import rules broken (docs/ARCHITECTURE.md):\n" + "\n".join(f"  {b}" for b in bad)


def test_no_cycle():
    graph = {m: {t for t, _, lazy in imports(m) if not lazy and t in MODS and t != m} for m in MODS}
    state: dict[str, int] = {}
    stack: list[str] = []
    cycles = []

    def visit(m):
        state[m] = 1
        stack.append(m)
        for t in sorted(graph[m]):
            if state.get(t) == 1:
                cycles.append(" -> ".join(stack[stack.index(t):] + [t]))
            elif t not in state:
                visit(t)
        stack.pop()
        state[m] = 2

    for m in sorted(MODS):
        if m not in state:
            visit(m)
    assert not cycles, "import cycles:\n" + "\n".join(cycles)


def test_the_checker_sees_the_faults(tmp_path):
    """Fake package: a feature importing a concrete channel, a connector importing a feature, a lazy import of a
    module of the package."""
    pkg = tmp_path / "assistant"
    for d in ("features", "connectors/gmail", "channels/telegram"):
        (pkg / d).mkdir(parents=True)
    for f in ("__init__.py", "features/__init__.py", "connectors/__init__.py", "connectors/gmail/__init__.py",
              "channels/__init__.py", "channels/base.py", "channels/telegram/__init__.py"):
        (pkg / f).write_text("")
    (pkg / "features/triage.py").write_text("from ..channels.telegram import client\n")
    (pkg / "channels/telegram/client.py").write_text("")
    (pkg / "connectors/gmail/client.py").write_text("from ...features import triage\n\n\ndef f():\n"
                                                    "    from ... import features\n")
    global SRC, PKG, MODS
    old = SRC, PKG, MODS
    SRC, PKG = tmp_path, pkg
    MODS = modules()
    try:
        found = violations()
    finally:
        SRC, PKG, MODS = old
    text = "\n".join(found)
    assert "assistant.features.triage:1 -> assistant.channels.telegram.client: a feature only sees channels.base" \
        in text
    assert "assistant.connectors.gmail.client:1 -> assistant.features.triage: layer connectors -> features" in text
    assert "import inside a function" in text


def test_exceptions_exist():
    for a, b in EXCEPTIONS:
        assert a in MODS and b in MODS, (a, b)


def test_anthropic_sdk_only_in_the_provider():
    """The rest of the code goes through llm (tasks, costs): changing provider only touches llm/provider.py."""
    users = sorted(m for m in MODS for t, _, _ in imports(m) if t.split(".")[0] == "anthropic")
    assert users == ["assistant.llm.provider"], users
