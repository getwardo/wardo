"""Helpers for the integration tests (marker `db`): throwaway Postgres of scripts/check.sh (TEST_DATABASE_URL).

The `make_db` and `fresh` fixtures are in conftest.py; without TEST_DATABASE_URL, the tests using them are skipped.
"""
import os

import psycopg
from psycopg.rows import dict_row

ADMIN = os.environ.get("TEST_DATABASE_URL")


def admin():
    return psycopg.connect(ADMIN, autocommit=True)


def sql(url: str, query: str, params=None):
    with psycopg.connect(url, autocommit=True, row_factory=dict_row) as c:
        cur = c.execute(query, params)
        return cur.fetchall() if cur.description else None
