"""Full-text search in the instance's language (TEXT_SEARCH_CONFIG, applied by migration 0001): the `tsv` columns and
the messages_fts index use it. English and French are both checked."""
import pytest

from assistant import db

pytestmark = pytest.mark.db


def _configs(c) -> dict[str, str]:
    cols = {r["table_name"]: r["generation_expression"] for r in c.execute(
        "SELECT table_name, generation_expression FROM information_schema.columns WHERE column_name = 'tsv'")}
    cols["messages_fts"] = c.execute("SELECT pg_get_indexdef('messages_fts'::regclass) AS d").fetchone()["d"]
    return cols


@pytest.mark.parametrize("config", ["english", "french"])
def test_index_in_the_instance_language(fresh, cfg, monkeypatch, config):
    monkeypatch.setattr(cfg, "TEXT_SEARCH_CONFIG", config)
    db.migrate()
    with db.conn() as c:
        defs = _configs(c)
        assert set(defs) == {"chunks", "gcal_events", "messages_fts"}
        assert all(f"'{config}'" in d for d in defs.values()), defs
        c.execute("INSERT INTO messages(source, external_id, subject) VALUES ('gmail', '1', 'running shoes')")
        q = f"to_tsvector('{config}', coalesce(subject, '')) @@ websearch_to_tsquery('{config}', 'run')"
        assert c.execute(f"SELECT count(*) AS n FROM messages WHERE {q}").fetchone()["n"] == (1 if config == "english" else 0)
