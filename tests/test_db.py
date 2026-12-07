"""Integration tests of the database (marker `db`): migrations, transactions, settings / sync_state / job_state tables.

Throwaway database: TEST_DATABASE_URL (e.g. "host=pg-test user=postgres password=test dbname=postgres", Postgres
started by scripts/check.sh); each test has its own empty database, dropped at the end. Without the variable, the
tests are skipped.
"""
import importlib

import psycopg
import pytest

from assistant import db
from pg import sql

migrate_mod = importlib.import_module("assistant.db.migrate")  # the module (db.migrate is the function)

pytestmark = pytest.mark.db

def _versions(url: str) -> list[int]:
    return [r["version"] for r in sql(url, "SELECT version FROM schema_migrations ORDER BY 1")]


def _has_table(url: str, name: str) -> bool:
    return sql(url, "SELECT to_regclass(%s) IS NOT NULL AS ok", (f"public.{name}",))[0]["ok"]


# --- migrations -----------------------------------------------------------------------------------
def test_empty_database_to_latest_version(fresh):
    done = db.migrate()
    assert done == [f"{m.version:04d}_{m.name}" for m in migrate_mod.available()]
    assert _versions(fresh) == [m.version for m in migrate_mod.available()]
    for t in ("settings", "sync_state", "job_state"):
        assert _has_table(fresh, t)
    assert db.migrate() == []  # nothing left to do
    assert "pending" not in db.migrate_status()


def test_check_refuses_a_value_outside_the_list(fresh):
    db.migrate()
    with db.conn() as c:
        c.execute("INSERT INTO topics(kind, title) VALUES ('order', 'ok')")
        with pytest.raises(psycopg.errors.CheckViolation):
            c.execute("INSERT INTO topics(kind, title, status) VALUES ('order', 'x', 'finished')")
        with pytest.raises(psycopg.errors.CheckViolation):
            c.execute("INSERT INTO reminders(kind, due_at, src) VALUES ('request', now(), 'elsewhere')")
        c.execute("INSERT INTO reminders(kind, due_at) VALUES ('checkin', now())")  # src NULL allowed


def test_parallel_migrations_only_once(fresh):
    import threading
    out: list = []
    ts = [threading.Thread(target=lambda: out.append(db.migrate())) for _ in range(3)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert sorted(len(x) for x in out) == [0, 0, len(migrate_mod.available())]


# --- transactions, locks ------------------------------------------------------------------------
def test_tx_commits_or_rolls_back(fresh):
    db.migrate()
    with db.tx() as c:
        db.app_settings.put(c, "a", 1)
        db.sync_state.put(c, "gmail", key="last_uid", value=10)
    with pytest.raises(ZeroDivisionError), db.tx() as c:
        db.app_settings.put(c, "a", 2)
        db.sync_state.put(c, "gmail", key="last_uid", value=11)
        raise ZeroDivisionError
    with db.conn() as c:
        assert db.app_settings.get(c, "a") == "1"
        assert db.sync_state.get(c, "gmail", key="last_uid") == "10"
    with db.tx() as c:  # savepoint: the inner failure does not roll back the rest
        db.app_settings.put(c, "b", "x")
        with pytest.raises(ZeroDivisionError), c.transaction():
            db.app_settings.put(c, "c", "y")
            raise ZeroDivisionError
    with db.conn() as c:
        assert (db.app_settings.get(c, "b"), db.app_settings.get(c, "c")) == ("x", None)


def test_advisory_lock(fresh):
    with db.advisory_lock(42) as ok1, db.advisory_lock(42) as ok2:
        assert ok1 and not ok2
    with db.advisory_lock(42) as ok3:  # released when leaving the block
        assert ok3


# --- repositories ---------------------------------------------------------------------------------------
def test_settings_sync_job_repositories(fresh):
    db.migrate()
    with db.conn() as c:
        for repo, scope in ((db.sync_state, ("bank",)), (db.job_state, ("archive",)), (db.app_settings, ())):
            assert repo.get(c, *scope, key="k") is None
            assert repo.get(c, *scope, key="k", default="fallback") == "fallback"
            repo.put(c, *scope, key="k", value=1.5)
            assert repo.get(c, *scope, key="k") == "1.5"
            repo.put(c, *scope, key="k", value="two")  # replaces
            assert repo.get(c, *scope, key="k") == "two"
            repo.delete(c, *scope, key="k")
            assert repo.get(c, *scope, key="k") is None
            repo.delete(c, *scope, key="k")  # already gone: no error
        db.sync_state.put(c, "bank", key="slot", value="a")
        db.sync_state.put(c, "gmail", key="slot", value="b")  # same key, other component
        assert (db.sync_state.get(c, "bank", key="slot"), db.sync_state.get(c, "gmail", key="slot")) == ("a", "b")


# --- Google Calendar sync: one batch per calendar, written with its cursor -------------------------------
def test_calendar_sync_batch_and_cursor(fresh, monkeypatch):
    from assistant.connectors.gcal import client as gcal
    db.migrate()
    monkeypatch.setattr(gcal, "_api", lambda *a, **k: {"items": [{"id": "me", "primary": True, "selected": True,
                                                                   "accessRole": "owner", "summary": "Me"}]})
    evs = [{"id": f"e{i}", "summary": f"Appointment {i}", "status": "confirmed",
            "start": {"dateTime": f"2030-01-0{i}T10:00:00+02:00"}, "end": {"dateTime": f"2030-01-0{i}T11:00:00+02:00"}}
           for i in (1, 2)]
    monkeypatch.setattr(gcal, "_list", lambda cal_id, **p: iter(evs))
    with db.conn() as c:
        gcal._sync(c)
        cursor = c.execute("SELECT sync_cursor FROM gcal_calendars WHERE id='me'").fetchone()["sync_cursor"]
        assert cursor is not None and db.sync_state.get(c, "gcal", key="imported_at")
        assert c.execute("SELECT count(*) n FROM gcal_events").fetchone()["n"] == 2

        def broken(cal_id, **p):  # failure in the middle of the reading: nothing is written, the cursor does not move
            yield {**evs[0], "summary": "changed"}
            raise gcal.GoogleError(500, "outage")

        monkeypatch.setattr(gcal, "_list", broken)
        with pytest.raises(gcal.GoogleError):
            gcal._sync(c)
        assert c.execute("SELECT sync_cursor FROM gcal_calendars WHERE id='me'").fetchone()["sync_cursor"] == cursor
        assert c.execute("SELECT summary FROM gcal_events WHERE event_id='e1'").fetchone()["summary"] == "Appointment 1"


# --- triage of an email: follow-up, message, events, task in one transaction --------------------------
def _mail(gm: int) -> dict:
    return {"gm_msgid": gm, "thread_id": gm, "sent_at": None, "from_addr": "shop@example.com",
            "from_name": "Shop", "reply_to": None, "to_addrs": "me@example.com", "subject": "Order 42",
            "message_id_hdr": f"<{gm}@x>", "references_hdr": None, "is_mine": False, "body": "Your order",
            "attachments": [], "parts": []}


def test_triage_of_an_email_all_or_nothing(fresh, monkeypatch):
    from assistant.channels import base
    from assistant.channels.telegram import client as tg
    from assistant.channels.telegram.notifier import NOTIFIER
    from assistant.connectors.gcal import client as gcal
    from assistant.features import triage as agent
    from assistant.llm import schemas, tasks
    from assistant.memory import rag
    db.migrate()
    tri = schemas.Triage.model_validate({
        "importance": "action", "summary": "Order placed", "reply_needed": False, "facts": ["lives in Nicosia"],
        "topic": {"op": "create", "topic_id": None, "kind": "order", "title": "Order 42", "counterpart": "Shop",
                  "expected_by": None, "note": None, "tracking_number": None, "carrier": None},
        "events": [{"kind": "appointment", "title": "Pickup", "start": "2030-01-02T10:00", "end": None,
                    "location": None, "reference": None, "status": "confirmed", "details": None, "number": None}],
        "todo": "Pay", "todo_due": None})
    monkeypatch.setattr(tasks, "triage", lambda *a, **k: tri)
    monkeypatch.setattr(tg, "send", lambda *a, **k: 77)
    monkeypatch.setattr(base, "_notifier", NOTIFIER)  # real Telegram channel (simulated sending): it records the follow-up
    monkeypatch.setattr(gcal, "connected", lambda: False)
    indexed = []
    monkeypatch.setattr(rag, "index_message", lambda c, msg, s: indexed.append(c.info.transaction_status))
    real_save = agent.save_events

    def broken(*a, **k):
        raise RuntimeError("failure in the middle")

    counts = "SELECT (SELECT count(*) FROM topics) t, (SELECT count(*) FROM messages) m, (SELECT count(*) FROM todos) d"
    with db.conn() as c:
        monkeypatch.setattr(agent, "save_events", broken)
        with pytest.raises(RuntimeError):
            agent.process(c, _mail(1), notify=True)
        assert c.execute(counts).fetchone() == {"t": 0, "m": 0, "d": 0}  # nothing kept: the email will be sorted again
        monkeypatch.setattr(agent, "save_events", real_save)
        agent.process(c, _mail(1), notify=True)
        assert c.execute(counts).fetchone() == {"t": 1, "m": 1, "d": 1}
        assert c.execute("SELECT fact_hints FROM messages").fetchone()["fact_hints"] == "lives in Nicosia"
        assert c.execute("SELECT count(*) n FROM events").fetchone()["n"] == 1
        assert c.execute("SELECT count(*) n FROM tg_messages").fetchone()["n"] == 1
    # indexing after the transaction (it may call the model): connection outside a transaction
    assert indexed == [psycopg.pq.TransactionStatus.IDLE]
