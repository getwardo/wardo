"""SQL only lives in src/assistant/db/ (repositories, migrations, pool): no query anywhere else.

Static check (no database): `.execute(` / `.executemany(` calls outside db/, and strings (or f-strings) that start
like a query (SELECT ... FROM, INSERT INTO, UPDATE x SET, DELETE FROM, WITH x AS). An exception must be justified
here; the list is empty.
"""
import ast
import re
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src" / "assistant"
DB = SRC / "db"

# file relative to src/assistant -> reason; ideally empty
EXCEPTIONS: dict[str, str] = {}

SQL = re.compile(r"""^\s*(SELECT\b.*\bFROM\b|INSERT\s+INTO\b|UPDATE\s+\w+(\s+\w+)?\s+SET\b|DELETE\s+FROM\b
                     |WITH\s+\w+(\s*\([^)]*\))?\s+AS\b)""", re.I | re.S | re.X)
CALLS = {"execute", "executemany"}


def _text(node: ast.AST) -> str | None:
    """Text of a string; for an f-string, its constant parts (the values replaced by {})."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(v.value if isinstance(v, ast.Constant) else "{}" for v in node.values)
    return None


def offences(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(), str(path))
    inner = {id(v) for n in ast.walk(tree) if isinstance(n, ast.JoinedStr) for v in n.values}  # seen with their f-string
    out = []
    for node in ast.walk(tree):
        if id(node) in inner:
            continue
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in CALLS:
            out.append(f"{node.lineno}: call .{node.func.attr}(")
        text = _text(node)
        if text and SQL.search(text):
            out.append(f"{node.lineno}: query {text.strip()[:60]!r}")
    return out


def test_no_sql_outside_db():
    found = {}
    for path in sorted(SRC.rglob("*.py")):
        if DB in path.parents:
            continue
        rel = str(path.relative_to(SRC))
        if rel in EXCEPTIONS:
            continue
        if bad := offences(path):
            found[rel] = bad
    assert not found, "SQL outside src/assistant/db/ (move it to a repository in db/repositories/):\n" + "\n".join(
        f"  {f}:{line}" for f, lines in found.items() for line in lines)


def test_the_detector_sees_the_sql(tmp_path):
    p = tmp_path / "x.py"
    p.write_text('c.execute("x")\n'
                 'q = "SELECT * FROM topics"\n'
                 'r = f"""  update topics SET a={1}"""\n'
                 'BASE = """SELECT e.* FROM gcal_events e WHERE x"""\n'
                 'raise RuntimeError("SELECT All Mail failed")\n'   # IMAP command, not SQL
                 's = "Select a date"\n')
    found = offences(p)
    assert sorted(f.split(":")[0] for f in found) == ["1", "2", "3", "4"], found


def test_exceptions_exist():
    for rel in EXCEPTIONS:
        assert (SRC / rel).exists(), rel


# repositories with a test of each function: each public function is run by tests/test_db_repositories.py (at
# least named there)
TESTED = ["bank", "chat_log", "deep_requests", "drafts", "drive_files", "events", "facts", "flights", "gcal",
          "locations", "parcels", "pending_actions", "reminders", "tg_messages", "todos", "topics", "usage", "voice"]


def test_each_repository_function_is_tested():
    tests = (Path(__file__).parent / "test_db_repositories.py").read_text()
    missing = []
    for mod in TESTED:
        tree = ast.parse((DB / "repositories" / f"{mod}.py").read_text())
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and not node.name.startswith("_") \
                    and f"db.{mod}.{node.name}(" not in tests:
                missing.append(f"{mod}.{node.name}")
    assert not missing, f"repository functions never called by tests/test_db_repositories.py: {missing}"


def test_repository_parameters_named_and_annotated():
    """More than two parameters after `c`, or two of the same type: at most one positional (the obvious argument), the
    others keyword-only (after `*`); all annotated. Swapping arguments in a call is impossible."""
    bad = []
    for path in sorted((DB / "repositories").glob("*.py")):
        for node in ast.parse(path.read_text()).body:
            if not isinstance(node, ast.FunctionDef) or node.name.startswith("_"):
                continue
            a = node.args
            pos = a.posonlyargs + a.args
            if not pos or pos[0].arg != "c":
                continue
            params = pos[1:] + a.kwonlyargs
            name = f"{path.stem}.{node.name}"
            bad += [f"{name}({p.arg}) without annotation" for p in params if p.annotation is None]
            types = [ast.unparse(p.annotation) for p in params if p.annotation is not None]
            if (len(params) > 2 or len(types) != len(set(types))) and len(pos) > 2:
                bad.append(f"{name}: {len(pos) - 1} positional parameters")
    assert not bad, bad
