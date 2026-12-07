"""Repositories: all of the assistant's SQL, behind named functions (`c` as first parameter: the caller
carries the transaction). Rows returned as dicts (dict_row) or simple values; totals and aggregates
computed in SQL. Annotated parameters; beyond the obvious argument (id, key), keyword-only (after `*`) as soon as
there are more than two after `c` or two of the same type: swapping arguments is impossible.
No line of SQL outside `db/` (checked by tests/test_sql_in_db_layer.py).

One module per area: state (settings, sync_state, job_state), document memory (messages, documents, chunks with
hybrid search), entities (businesses, parties, party_links), and the domains (topics, todos, drafts, events, facts,
tg_messages, chat_log, deep_requests, pending_actions, usage, gcal, drive_files, bank, flights, parcels, reminders,
locations, voice).
"""
