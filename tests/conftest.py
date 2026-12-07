"""Fake settings for every test (independent of the machine's environment); throwaway databases for the integration
tests (marker db, see pg.py)."""
import uuid

import pytest
from psycopg.conninfo import make_conninfo

import pg
from assistant import settings as settings_module
from assistant.db import pool

# test instance: fictitious user living in Nicosia (time zone Asia/Nicosia: the date tests depend on it), in English
# (the source language: messages are compared with the texts passed to t()). Tests of the French catalog or of French
# full-text search switch to French themselves (monkeypatch.setattr(cfg, "LANGUAGE", "fr"), see FRENCH).
TEST_ENV = {"GMAIL_USER": "me@example.com", "TELEGRAM_CHAT_ID": "42", "OWNER_NAME": "Alex Martin", "LANGUAGE": "en",
            "ASSISTANT_NAME": "Wardo",
            "TEXT_SEARCH_CONFIG": "english",
            "TZ": "Asia/Nicosia", "HOME_CITY": "Nicosia", "HOME_COUNTRY": "Cyprus", "BANK_ASPSP": "Revolut",
            "BANK_COUNTRY": "FR"}
# settings of an instance in French
FRENCH = {"LANGUAGE": "fr", "TEXT_SEARCH_CONFIG": "french", "HOME_COUNTRY": "Chypre"}


@pytest.fixture
def test_env() -> dict[str, str]:
    """Environment the test settings are read from; a directory's conftest.py can override it (e.g. an instance in
    French: {**TEST_ENV, **FRENCH})."""
    return TEST_ENV


@pytest.fixture(autouse=True)
def cfg(monkeypatch, test_env):
    """Test settings (change them with monkeypatch.setattr(cfg, ...))."""
    s = settings_module.Settings.from_env(test_env)
    monkeypatch.setattr(settings_module, "get_settings", lambda: s)
    return s


# --- integration: throwaway Postgres (marker db) ---------------------------------------------------------
@pytest.fixture
def make_db():
    """Factory of empty databases; returns the DSN. All dropped at the end of the test. The pgvector extension is
    created in them as superuser (as in production, once, before the first migration), unless vector=False."""
    if not pg.ADMIN:
        pytest.skip("TEST_DATABASE_URL not set (throwaway Postgres: scripts/check.sh)")
    names = []

    def make(vector: bool = True) -> str:
        name = f"t_{uuid.uuid4().hex[:12]}"
        with pg.admin() as a:
            a.execute(f"CREATE DATABASE {name}")
        names.append(name)
        url = make_conninfo(pg.ADMIN, dbname=name)
        if vector:
            pg.sql(url, "CREATE EXTENSION vector")
        return url

    yield make
    pool.use(None)
    with pg.admin() as a:
        for name in names:
            a.execute(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")


@pytest.fixture
def fresh(make_db):
    """Empty database, the assistant's pool connected to it."""
    url = make_db()
    pool.use(url)
    return url
