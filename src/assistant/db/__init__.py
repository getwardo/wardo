"""Database: connections (pool, transactions, locks), migrations, repositories.

    with db.tx() as c: ...           transaction (all or nothing)
    with db.conn() as c: ...         read (autocommit)
    with db.advisory_lock(k) as ok:  a single task at a time (dedicated connection)
    db.migrate()                     pending migrations (at startup); db.migrate_status(): status
    db.<repo>.<function>(c, ...)     all the SQL (db/repositories/, one module per table or group of tables):
      app_settings / sync_state / job_state   tables `settings`, `sync_state`, `job_state`
      messages / documents / chunks / entities   emails, documents, passages (search), entities
      topics / todos / drafts / events / facts   follow-ups, tasks, drafts, events from emails, facts
      tg_messages / chat_log / deep_requests / pending_actions / usage   conversation and consumption
      gcal / drive_files / bank / flights / parcels / reminders / locations / voice   connectors and features
"""
from .migrate import migrate
from .migrate import status as migrate_status
from .pool import advisory_lock, close, conn, tx
from .repositories import (
    bank,
    chat_log,
    chunks,
    deep_requests,
    documents,
    drafts,
    drive_files,
    entities,
    events,
    facts,
    flights,
    gcal,
    job_state,
    locations,
    messages,
    parcels,
    pending_actions,
    reminders,
    sync_state,
    tg_messages,
    todos,
    topics,
    usage,
    voice,
)
from .repositories import settings as app_settings

__all__ = ["advisory_lock", "app_settings", "bank", "chat_log", "chunks", "close", "conn", "deep_requests",
           "documents", "drafts", "drive_files", "entities", "events", "facts", "flights", "gcal", "job_state",
           "locations", "messages", "migrate", "migrate_status", "parcels", "pending_actions", "reminders",
           "sync_state", "tg_messages", "todos", "topics", "tx", "usage", "voice"]
