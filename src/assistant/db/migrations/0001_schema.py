"""Schema of the assistant (db/schema.sql), with the full-text search configuration of the instance.

The `vector` extension (pgvector) is not "trusted": the application role (owner of the database, without superuser
rights) cannot create it. It must already be installed, by a superuser, once; otherwise the migration stops with the
command to run.
"""
from pathlib import Path

from assistant.settings import settings

SCHEMA = Path(__file__).parent.parent / "schema.sql"
MIN_VECTOR = (0, 8)  # halfvec, hnsw.iterative_scan

MISSING = (
    "The pgvector extension (`vector`) is not installed in this database, and the assistant's role cannot create it "
    "(extension reserved to superusers). Run once, as a superuser, in the assistant's database, then start again: "
    "CREATE EXTENSION vector; (with Docker Compose: docker compose exec postgres psql -U postgres -d <database> -c "
    "'CREATE EXTENSION vector;'). The Postgres server must provide pgvector 0.8 or later (image pgvector/pgvector). "
    "Nothing was changed."
)


def _version(s: str) -> tuple[int, ...]:
    return tuple(int(x) for x in s.split(".")[:2] if x.isdigit())


def run(c) -> None:
    ext = c.execute("SELECT extversion FROM pg_extension WHERE extname = 'vector'").fetchone()
    if not ext:
        raise RuntimeError(MISSING)
    if _version(ext["extversion"]) < MIN_VECTOR:
        raise RuntimeError(f"pgvector {ext['extversion']} is too old: 0.8 or later is needed. Nothing was changed.")
    # TEXT_SEARCH_CONFIG is validated by settings: letters, digits and underscores only
    c.execute(SCHEMA.read_text().replace("{search_config}", settings.TEXT_SEARCH_CONFIG))
