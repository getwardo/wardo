"""Postgres full-text search configuration (settings.TEXT_SEARCH_CONFIG, `french` by default).

Inserted as an SQL constant (not bound): the expression index `messages_fts` is only used if the query's
expression is identical to its own. The name is validated by settings (letters, digits, `_`). The generated `tsv`
columns and the index are built with it by the migrations (0001, then 0010): changing the setting later needs a
migration.
"""
from ..settings import settings


def config() -> str:
    """SQL literal of the configuration, e.g. `'french'`."""
    return f"'{settings.TEXT_SEARCH_CONFIG}'"
