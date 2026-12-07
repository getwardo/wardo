"""Numbered schema migrations: db/migrations/NNNN_name.sql, or NNNN_name.py (data migration: function
`run(c)`, `c` = connection inside the migration's transaction).

- Table `schema_migrations(version, name, applied_at)`: what is already applied.
- Advisory lock during the whole application: the service and a command run by hand never migrate
  at the same time (the second waits, then finds nothing left to do).
- Each migration in its own transaction: a failure rolls back that migration only, the previous ones stay.

Run at the start of the commands (`db.migrate()`) and by `python -m assistant migrate [--status]`.

Extensions (extensions.py): their migrations are in the same number space (an extension takes its numbers from
1000 up) and are applied in number order together with the core's.
"""
import importlib.util
import logging
import re
from dataclasses import dataclass
from pathlib import Path

from .. import extensions
from . import pool

log = logging.getLogger(__name__)

DIR = Path(__file__).parent / "migrations"
LOCK = 73000  # advisory lock of the migrations (archive: 73010, facts: 73020)
_FILE = re.compile(r"^(\d{4})_([a-z0-9_]+)\.(sql|py)$")


class MigrationError(RuntimeError):
    pass


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    path: Path

    def apply(self, c) -> None:
        if self.path.suffix == ".sql":
            c.execute(self.path.read_text())
            return
        spec = importlib.util.spec_from_file_location(f"assistant.db.migrations.m{self.version:04d}", self.path)
        if spec is None or spec.loader is None:
            raise MigrationError(f"migration {self.path.name} unreadable")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        mod.run(c)


def available() -> list[Migration]:
    out: dict[int, Migration] = {}
    dirs = [DIR, *(e.migrations for e in extensions.loaded() if e.migrations)]
    for p in sorted((p for d in dirs for p in d.iterdir()), key=lambda p: p.name):
        m = _FILE.match(p.name)
        if not m:
            continue
        v = int(m.group(1))
        if v in out:
            raise MigrationError(f"two migrations have the number {v:04d}: {out[v].path.name}, {p.name}")
        out[v] = Migration(v, m.group(2), p)
    return [out[v] for v in sorted(out)]


def _bootstrap(c) -> None:
    with c.transaction():
        c.execute("""CREATE TABLE IF NOT EXISTS schema_migrations (
                       version int PRIMARY KEY,
                       name text NOT NULL,
                       applied_at timestamptz NOT NULL DEFAULT now())""")


def _applied(c) -> dict[int, dict]:
    return {r["version"]: r for r in c.execute("SELECT * FROM schema_migrations ORDER BY version").fetchall()}


def migrate(target: int | None = None) -> list[str]:
    """Applies the pending migrations (up to `target` included if given). Returns their names."""
    done = []
    with pool.connect_direct() as c:
        c.execute("SELECT pg_advisory_lock(%s)", (LOCK,))
        try:
            _bootstrap(c)
            applied = _applied(c)
            known = {m.version for m in available()}
            unknown = sorted(set(applied) - known)
            if unknown:  # code older than the database (rollback): carry on, undoing nothing
                log.warning("applied migrations unknown to this code: %s", unknown)
            for m in available():
                if m.version in applied or (target is not None and m.version > target):
                    continue
                with c.transaction():
                    m.apply(c)
                    c.execute("INSERT INTO schema_migrations(version, name) VALUES (%s, %s)", (m.version, m.name))
                log.info("migration %04d_%s applied", m.version, m.name)
                done.append(f"{m.version:04d}_{m.name}")
        finally:
            if not c.closed and not c.broken:
                c.execute("SELECT pg_advisory_unlock(%s)", (LOCK,))
    return done


def status() -> str:
    """Status of the migrations, changing nothing."""
    with pool.connect_direct() as c:
        exists = c.execute("SELECT to_regclass('public.schema_migrations') IS NOT NULL AS ok").fetchone()["ok"]
        applied: dict[int, dict] = _applied(c) if exists else {}
        state = "" if exists else "empty database"
    lines = [state] if state else []
    for m in available():
        r = applied.get(m.version)
        lines.append(f"{m.version:04d}_{m.name}: " + (f"applied on {r['applied_at']:%Y-%m-%d %H:%M}" if r else "pending"))
    lines += [f"{v:04d}_{r['name']}: applied, unknown to this code" for v, r in applied.items()
              if v not in {m.version for m in available()}]
    return "\n".join(lines)
