# Architecture

A generic core (AGPL), separate from what belongs to one instance (extensions, settings). Multi-user is **not**
handled yet (model still open: `user_id` everywhere or one database per user): nothing is wired one way or the other.

## Dependency rules

```
web, channels, cli          (entry points: HTTP, Telegram, command line; scheduler at the same level)
        │
     features               (use cases: email sorting, follow-ups, review, reminders, location, facts, conversation)
        │                    + channels.base, the channel contract (Message, Urgency, notify)
   connectors               (external sources)
        │
     memory                 (document memory: passages, embeddings, search)
        │
      llm                   (models: provider, costs and circuit breaker, schemas, instructions, tasks)
        │
     clock                  (current time and place: time zone from the locations table)
        │
       db                   (connection, migrations, SQL repositories)
        │
     settings               (+ extensions and i18n, which only depend on the settings)
```

Exact order: `settings (+ extensions, i18n) < db < clock < llm < memory < connectors < features < channels <
entry points` (entry points: `cli`, `web`, `scheduler`, `__main__`). llm, connectors and memory are ordered because
they use each other: memory calls the model (transcription, document summaries), the Drive puts its files in
memory. Checked by `tests/test_import_rules.py` (analysis of every module's imports):
- a feature only sees `channels.base` from `channels`, never a concrete channel; `channels.base` imports no channel
  (it counts in the features layer);
- a connector does not import another connector, except `connectors.base`, `connectors.relay` (return relay of the
  authorizations) and `connectors.google` (OAuth shared by the calendar and the Drive); only the registry imports
  them all;
- no import inside a function, except heavy dependencies loaded on demand (pypdf, PIL, docx, openpyxl, fastembed,
  jwt) and `__main__`, which only loads `cli` for real commands (the healthcheck only reads the settings);
- no cycle: a layer only imports the layers **below** it, so there is never an import inside a function to work
  around a cycle.

- **SQL only lives in `db/repositories/`.** Other modules call named functions (`topics.open_list(c)`,
  `reminders.mark(c, rid, status="sent")`: beyond the obvious argument, keyword-only parameters). The connection
  `c` is passed explicitly: it carries the transaction. No query outside `db/` (`tests/test_sql_in_db_layer.py`), every
  repository function run on a migrated database (`tests/test_db_repositories.py`).
- **A connector never talks to the user.** It reads its source, writes to the database, and returns events
  (`connectors.base.Alert`: source, type, data); the feature decides whether to notify, through
  `channels.base.notify`. A connector job receives `emit` and passes its events to it; `features/alerts.py` routes
  them to the feature (agenda, drive, banking, review, travel).
- A connector does not call the model itself: it receives the functions it needs (or goes through a feature).
  Tolerated exception: bank categorisation, isolated in `connectors/bank/categorize.py`. Connectors import
  `llm.costs` to count their requests (`costs.log_count`) and for the circuit breaker (`costs.check_budget`).
- Conversation tools specific to a source (`search_transactions`, `get_flight_status`, `get_parcel_status`...) are declared with
  the others in `features/conversation/tools.py`, not by the connector: the list and its order are part of the cached
  instructions (one changed byte = cache lost), and a tool formats for the model what the connector reads. The
  connector provides the reading, the feature the text.
- Periodic jobs: `Connector.jobs()` (calendar, Drive, bank, flights) and `features/jobs.py` (email polling and
  sorting, location, reminders, parcels, indexing catch-up, facts, review) declare `Job`s (name, function, interval
  or hours, rank). The scheduler (`scheduler.py`) runs each one at its interval, isolated (see "Scheduler" below).

## Layout

```
<repository>/
  pyproject.toml              package `assistant`; dependencies read from requirements.in (Renovate)
  requirements.in / .txt      lock file with hashes (pip-compile)
  Dockerfile                  multi-stage: front end (Node) then Python
  src/assistant/
    settings.py               typed settings (pydantic), read once; no `SystemExit` at import
    extensions.py             loading of extensions (ASSISTANT_EXTENSIONS), read by every layer
    i18n/                     fixed messages in the user's language: t("English text"), catalogs i18n/<lang>/*.py
    db/
      pool.py                 psycopg_pool; `with db.tx() as c:` (transaction) / `db.conn()` (reads)
      migrate.py              numbered migrations (`schema_migrations`, advisory lock), extensions' ones included
      migrations/NNNN_name.sql (or .py for a data migration)
      repositories/<table>.py the only place where SQL is written
    llm/
      provider.py             `Provider` interface (+ `AnthropicProvider`, the only module importing the SDK):
                              structured call, tool loop, document reading, two-step web search, ping
      costs.py                prices, `llm_usage` log, daily budget (circuit breaker), errors, `transient`
      schemas.py              pydantic models of the outputs (Triage, Reply, Action...)
      prompts/*.md            instructions in English, placeholders `{owner_name}`, `{language}`..., loaded once
      tasks.py                thin business functions: triage(), review(), draft()...
    clock.py                  current time and place (reads `locations`), short weekday names
    memory/                   rag (passages, embeddings, hybrid pgvector search), embedmodel, text (HTML -> text)
    connectors/
      base.py                 `Connector` (name, configured(), status(), jobs()), `Job`, `Alert`, `Status`
      registry.py             the list of connectors: the scheduler (jobs) and `check` (status) walk through it
      google/                 shared Google OAuth (calendar and Drive)
      gmail/ gcal/ gdrive/ bank/ (client, categorize, common) flights/ parcels/ weather/ stt/
                              each: __init__.py (CONNECTOR declaration) and client.py (the code)
    features/                 triage (emails -> follow-ups/events/tasks), followups (follow-ups, drafts), agenda,
                              review (morning review, monthly bank report), reminders, where (location), facts,
                              conversation/ (brain, context, deep, tools), actions (applying, confirmations),
                              archive, banking, travel (flights, parcels), drive, usage (/cost, /budget), todos
                              (/tasks), alerts (event routing), jobs (features' periodic jobs), commands
                              (commands, buttons and interceptions declared by the features and extensions)
    channels/
      base.py                 `Notifier`: notify(Message, urgency); Message = text + buttons + attachment +
                              reference to an extension's object; contract of commands and buttons (`Command`,
                              `Button`, `Intercept`, `Click`, `Reply`, `Photo`)
      telegram/               client, formatting (format), notifier, outbox (direct replies), router (long
                              polling, routing of commands and clicks)
      voice.py                live voice sessions (Gemini Live or OpenAI Realtime), server side: single-use
                              token with the session locked inside, briefing, tools, caps
      relay.py                Siri and live voice questions put to the brain, copied to Telegram
    scheduler.py              periodic jobs, each with its own interval, isolated (a slow one does not block)
    web/app.py                FastAPI: /ask, /voice, /voice/*, /bank/callback, /health, /healthz, extensions'
                              pages (/voix and /banque/retour remain as aliases); serves the compiled front end
    cli/                      `wardo <command>`, same as `python -m assistant <command>` (argparse, one function
                              per command: commands.py; the service: service.py)
  web/                        TypeScript front end (Vite, no framework): voice page (gemini.ts: WebSocket and
                              Web Audio; link.ts: WebRTC), compiled into the image
  tests/                      unit (no network) + integration (throwaway Postgres, marker `db`)
```

## Core and instance

What belongs to one user is not in the core's code:
- identity, time zone, city, language (`LANGUAGE`), full-text search configuration (`TEXT_SEARCH_CONFIG`), bank
  (`BANK_ASPSP`, `BANK_COUNTRY`, `BANK_REDIRECT`), Drive scope, thresholds: settings (`settings.py`, environment,
  no personal default value) or the `settings` table (changed in conversation);
- the instructions talk about "the user" and use `{owner_name}`, `{home_city}`, `{language}`;
- everything specific to an instance (its own features, evaluations on its real data, writing style...) lives in an
  **extension**: a Python package outside `assistant`, loaded through `ASSISTANT_EXTENSIONS`, which exposes
  `EXTENSION = assistant.extensions.Extension(...)` (commands, buttons, replies to a message, photo, help lines,
  connectors, jobs, migrations numbered from 1000, instructions, API prices, purposes exempt from the circuit
  breaker, web pages protected by the core, subcommands). The core never imports an extension.

## Languages

- Code, instructions for the models, logs, comments and documentation are in English.
- Fixed messages sent to the user go through `t("English text", field=value)` (`i18n/`): the code holds the English
  text, a catalog per language (`i18n/fr/*.py`) holds its translations with the same `{fields}`; a missing entry
  falls back to English. `tests/test_i18n.py` checks every `t(...)` has its French entry.
- The models write what the user reads in the user's language (`{language}` in the instructions).
- Telegram commands have English names, and French names on an instance in French; CLI subcommands are in English.
- Full-text search uses `TEXT_SEARCH_CONFIG` (the `tsv` columns and the messages index are built with it).
- Values stored in the database and contracts with the models (statuses, categories, tool and action names) are
  English identifiers, whatever the instance's language.

## Database

- Numbered, versioned migrations (`db/migrate.py`); `0001` is the base schema. An existing database whose schema
  matches is marked `0001` without running anything. Applied migrations are never edited (only their comments);
  a schema change is a new migration. Numbers 0007 and 0008 are reserved (unused); extensions number theirs from
  1000.
- Multi-step writes in **one transaction** (`db.tx()`): processing an email, applying an action...
- Generic source identifiers: `(source, external_id)` (e.g. `('gmail', '1789...')`), internal `bigint` keys; no
  source-specific columns in shared tables. The model still sees Gmail identifiers, translated by the `messages`
  repository.
- State lives in `settings` (changeable settings), `sync_state` (cursors and states per connector) and `job_state`
  (long jobs: archive, imports). A one-off data fix is a data migration, unless it calls the model or an API (then a
  one-off job recorded in `job_state`, e.g. the parcels backfill).
- Statuses constrained by `CHECK`.
- Embeddings: `halfvec(768)` (pgvector), HNSW index on the **inner product** (`halfvec_ip_ops`) rather than cosine:
  the vectors are normalised by the model, so the inner product equals the cosine with less computation; hybrid
  search (RRF) in one SQL query, iterative index scan for
  filtered searches. The extension is created once by a superuser (it is not "trusted").
- Entities: `parties` (people, organisations, with `kind`), `party_addresses` (their email addresses and domains,
  one address = one entity), `businesses` (the user's businesses), `party_links` (link from an entity to an email, a
  follow-up, a transaction, a document, a business, with an optional role): the future "record per project, client,
  supplier and money flow". Tables and repository exist; nothing fills them automatically yet.
- `tg_messages`: what a Telegram message is about (follow-up, draft, task, or an extension's object:
  `ref_kind`/`ref_id`), to understand a reply to it.

## Channels and notifications

No phone call for now: voice conversation **on demand** through the web page, Telegram notifications for urgent
matters. `Notifier.notify(message, urgency)` with `urgency` in `silent` (no sound), `normal` (sound except at
night), `urgent` (always with sound). Night silence lives in `channels.base` (`is_quiet`, applied to every `normal`
send), not in each feature.

One implementation (Telegram, `channels/telegram/notifier.py`), installed at startup by `cli.main`. Urgencies
(fixed by `tests/test_notification_urgency.py`): `urgent` for a requested reminder, the reminder 3 h before a flight
and a flight change within 3 h of departure; `silent` for the end-of-call summary of live voice; `normal` for
everything else (direct replies and attachments included). The cap of automatic reminders per day and their grouping
live in `features/reminders.py` (specific to reminders, they also decide when to send).

Telegram commands, buttons (by `callback_data` prefix) and interceptions are registries declared by the features
and extensions; `channels/telegram/router.py` routes them (`tests/test_telegram_routing.py`: every command and
prefix routed, every button written in the code has its handler, sender checked and return addresses intercepted
before any routing). A click is checked on `from.id`; a message on `chat.id` and `from.id`.

## Confirmation of actions

Actions the model requests in conversation are applied by `features/actions.py`. Additions (a task, a fact, a
reminder...) are applied directly. Sensitive actions (the `CONFIRM` set in `features/actions.py`: closing or pausing
a follow-up, forgetting a fact, bank thresholds...) always go through a confirmation button (`pending_actions`,
`ay:`/`an:`, single use, valid 2 days), because the conversation context always contains third-party text (calendar
invitations, follow-ups drawn from emails) that could have steered the model.

## Tooling

ruff (extended rules: E, F, I, B, UP, SIM), mypy (not strict, but bodies of unannotated functions are checked),
pytest (unit + integration on a throwaway `pgvector/pgvector` Postgres), GitHub CI identical locally
(`scripts/check.sh`).

## Models

`llm/` is the only package that talks to a model provider: no import of the anthropic SDK outside
`llm/provider.py` (test). Instructions are cached (a cache point on the last block), so the tool list, its order
and the instructions must stay byte-stable between calls.

## Scheduler

`scheduler.py` runs the `Job`s: one interval per job counted from the end of its last run, a pool of 4 threads, one
run at a time per job, clean stop on SIGTERM; tested with a simulated clock (`tests/test_scheduler.py`).
- `Job.hours` is a declaration. Jobs with hours (bank at `BANK_HOURS`, review at `REVIEW_HOUR`, facts after 06:00,
  flights, parcels) apply their own rule (slot due, catch-up after downtime, new attempt 30 min after a bank failure,
  review retry); the scheduler checks them every 5 min, which keeps these catch-ups working.
- Jobs run in parallel (4 at most): at startup they start in `Job.order`, but a job does not necessarily see another
  one's result in the same pass. No job depends on another for its correctness.
- The healthcheck heartbeat is written by the scheduler loop (every 5 s): a stuck job does not make the container
  unhealthy (nor block the others).
- Archive and the initial facts pass run in their own thread (multi-hour jobs, outside the pool).

## HTTP server

FastAPI + uvicorn (`web/app.py`): HTTP/1.1 with 5 s keep-alive, no `Server` header; a request whose body does not
arrive within 15 s is cut. `/healthz` for liveness. Tests use FastAPI's test client, plus a real server for the
receive timeout.

## Logs

One logger per module (`assistant.channels.telegram.router`...).
