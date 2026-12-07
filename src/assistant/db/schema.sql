-- Schema of the assistant, applied by migration 0001_schema, which puts the full-text search configuration of the
-- instance (settings.TEXT_SEARCH_CONFIG: english, french, simple...) in place of the search_config placeholders.
-- Requires the pgvector extension (`vector`, 0.8 or later), created beforehand by a superuser (docs/INSTALL.md).

-- --- settings and state ------------------------------------------------------------------------------------------
CREATE TABLE settings (                         -- editable settings (bank_big, bank_low, llm_budget_day, drive_scope)
  key text PRIMARY KEY,
  value text NOT NULL,
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE sync_state (
  connector text NOT NULL,                      -- gmail | google | gcal | gdrive | bank | flights | parcels | telegram | llm
  key text NOT NULL,
  value text NOT NULL,
  updated_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (connector, key)
);

CREATE TABLE job_state (
  job text NOT NULL,                            -- archive | facts_import | facts_daily | drive_import | review | where | ...
  key text NOT NULL,
  value text NOT NULL,
  updated_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (job, key)
);

-- Prompt caching: tokens written to the cache (x1.25) and read back (x0.1), counted apart from input tokens.
CREATE TABLE llm_usage (
  day date NOT NULL, model text NOT NULL, purpose text NOT NULL,
  calls int NOT NULL DEFAULT 0, input_tokens bigint NOT NULL DEFAULT 0, output_tokens bigint NOT NULL DEFAULT 0,
  cache_write_tokens bigint NOT NULL DEFAULT 0,
  cache_read_tokens bigint NOT NULL DEFAULT 0,
  PRIMARY KEY (day, model, purpose)
);

-- --- email follow-ups -------------------------------------------------------------------------------------------
CREATE TABLE topics (
  id serial PRIMARY KEY,
  kind text NOT NULL CHECK (kind IN ('order', 'return_refund', 'awaiting_reply', 'reply_to_send', 'invoice_payment',
                                     'appointment', 'procedure', 'other')),
  title text NOT NULL,
  counterpart text,
  status text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'done', 'ignored')),
  expected_by date,
  snooze_until date,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  review_reason text                            -- why the morning review flags it
);

-- Emails: internal id, (source, external_id) = connector and its identifier (Gmail: gm_msgid as text).
CREATE TABLE messages (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  source text NOT NULL CHECK (source IN ('gmail')),
  external_id text NOT NULL,
  thread_external_id text,
  sent_at timestamptz,
  from_addr text, from_name text, reply_to text, to_addrs text,
  subject text,
  message_id_hdr text, references_hdr text,
  is_mine boolean NOT NULL DEFAULT false,
  importance text CHECK (importance IN ('ignore', 'info', 'action')),
  summary text,
  body text,                                    -- cleaned text: the memory survives deletion in Gmail
  attachments text[],
  topic_id int REFERENCES topics(id) ON DELETE SET NULL,
  processed_at timestamptz NOT NULL DEFAULT now(),
  archived boolean NOT NULL DEFAULT false,      -- imported from the history
  indexed_at timestamptz,                       -- passages computed
  index_failures int NOT NULL DEFAULT 0,
  facts_at timestamptz,                         -- read for facts
  fact_hints text,                              -- fact hints spotted by triage
  -- Telegram notice of the sorting, written in the same transaction and cleared once sent: if Telegram is
  -- unreachable, the next check sends it instead of losing it (features/triage.process)
  notice jsonb,
  UNIQUE (source, external_id)
);
CREATE INDEX messages_topic ON messages(topic_id);
CREATE INDEX messages_fts ON messages USING gin (to_tsvector('{search_config}',
  coalesce(subject, '') || ' ' || coalesce(from_name, '') || ' ' || coalesce(from_addr, '') || ' ' ||
  coalesce(summary, '') || ' ' || coalesce(body, '')));

CREATE TABLE topic_events (
  id serial PRIMARY KEY,
  topic_id int NOT NULL REFERENCES topics(id) ON DELETE CASCADE,
  message_id bigint REFERENCES messages(id) ON DELETE SET NULL,
  at timestamptz NOT NULL DEFAULT now(),
  note text NOT NULL
);

CREATE TABLE todos (
  id serial PRIMARY KEY,
  text text NOT NULL,
  due date,
  message_id bigint REFERENCES messages(id) ON DELETE SET NULL,
  status text NOT NULL DEFAULT 'proposed' CHECK (status IN ('proposed', 'open', 'done', 'rejected')),
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE drafts (
  id serial PRIMARY KEY,
  topic_id int REFERENCES topics(id) ON DELETE SET NULL,
  to_addr text NOT NULL, subject text NOT NULL, body text NOT NULL,
  message_id_hdr text NOT NULL,
  in_reply_to text, references_hdr text,
  status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'replaced', 'deleted')),
  created_at timestamptz NOT NULL DEFAULT now()
);

-- Dated events drawn from emails (trips, bookings, appointments).
CREATE TABLE events (
  id serial PRIMARY KEY,
  kind text NOT NULL CHECK (kind IN ('flight', 'train', 'bus', 'hotel', 'rental', 'appointment', 'show', 'other')),
  title text NOT NULL,
  starts_at timestamp NOT NULL,                 -- local time of the event's place
  ends_at timestamp, has_time boolean NOT NULL DEFAULT true,
  location text, reference text, details text,
  status text NOT NULL DEFAULT 'confirmed' CHECK (status IN ('confirmed', 'changed', 'cancelled')),
  message_id bigint REFERENCES messages(id) ON DELETE SET NULL,
  updated_at timestamptz NOT NULL DEFAULT now(),
  gcal_id int,                                  -- event added to Google Calendar by the assistant
  tz text,                                      -- time zone of the place (the time is local)
  city text,                                    -- city (destination of a trip)
  place_of text,                                -- place for which tz/city were computed
  arrival_tz text,                              -- flight/train/bus: time zone of the arrival city
  place_v int NOT NULL DEFAULT 0,
  flight_no text                                -- flight number (e.g. AF1234) taken from the email
);
CREATE INDEX events_start ON events(starts_at);

-- Telegram messages sent by the assistant -> what they are about (to understand a reply to a message). ref_kind,
-- ref_id: object of an extension (channels.base.Reply); no foreign key, the table belongs to the extension.
CREATE TABLE tg_messages (
  message_id bigint PRIMARY KEY,
  topic_id int REFERENCES topics(id) ON DELETE CASCADE,
  draft_id int REFERENCES drafts(id) ON DELETE CASCADE,
  todo_id int REFERENCES todos(id) ON DELETE CASCADE,
  ref_kind text, ref_id bigint,
  created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT tg_messages_ref CHECK ((ref_kind IS NULL) = (ref_id IS NULL))
);

-- --- memory ----------------------------------------------------------------------------------------------------
-- Documents (RAG): email attachments (message_id) and files of other sources (Drive: external_id, source_path).
CREATE TABLE documents (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  source text NOT NULL CHECK (source IN ('gmail', 'drive')),
  message_id bigint REFERENCES messages(id) ON DELETE CASCADE,
  external_id text,
  source_path text,                             -- location in the source (folders/name)
  filename text NOT NULL,
  mime text, size int, sha256 text,
  path text,                                    -- local copy (survives deletion in the source)
  pages int,
  method text NOT NULL CHECK (method IN ('text', 'transcription', 'unsupported', 'empty', 'error', 'reference')),
  text text,                                    -- pages separated by \f
  summary text,
  created_at timestamptz NOT NULL DEFAULT now(),
  modified_at timestamptz,                      -- date of the file in its source
  gone_at timestamptz,                          -- deleted from the source (memory kept)
  facts_at timestamptz,                         -- read for facts
  UNIQUE (message_id, filename),
  UNIQUE (source, external_id)
);

-- Passages (hybrid search): normalised vector (model: memory/embedmodel.py) and full-text vector.
CREATE TABLE chunks (
  id bigserial PRIMARY KEY,
  message_id bigint REFERENCES messages(id) ON DELETE CASCADE,
  document_id bigint REFERENCES documents(id) ON DELETE CASCADE,  -- null: body of the email
  seq int NOT NULL,
  page int,
  ctx text NOT NULL,                            -- context (date, sender, subject, summary) prefixed to the passage
  text text NOT NULL,
  embedding halfvec(768) NOT NULL,
  tsv tsvector GENERATED ALWAYS AS (to_tsvector('{search_config}', ctx || ' ' || text)) STORED
);
CREATE INDEX chunks_tsv ON chunks USING gin (tsv);
CREATE INDEX chunks_msg ON chunks(message_id);
CREATE INDEX chunks_doc ON chunks(document_id);
-- inner product: the vectors are normalised, so it equals the cosine, with less computation
CREATE INDEX chunks_embedding ON chunks USING hnsw (embedding halfvec_ip_ops);

-- Long-term memory about the user. source: user (said by the user) | read (remembered after reading external
-- content) | email (drawn from emails and documents). Trusted (drafts, bank) = user, or confirmed by the user.
CREATE TABLE facts (
  id serial PRIMARY KEY,
  text text NOT NULL,
  source text NOT NULL DEFAULT 'user' CHECK (source IN ('user', 'read', 'email')),
  active boolean NOT NULL DEFAULT true,
  created_at timestamptz NOT NULL DEFAULT now(),
  category text,                                -- identity | housing | relatives | work | ... (llm/schemas.py)
  subject text,                                 -- short key of the subject (home, employer...)
  message_id bigint REFERENCES messages(id) ON DELETE SET NULL,  -- source: email
  document_id bigint,                           -- source: attachment or Drive file
  seen_at timestamptz,                          -- date of the source: the most recent wins
  valid_until date,                             -- ended fact ("until ..."), kept for the history
  confirmed boolean NOT NULL DEFAULT false,     -- validated by the user
  proposed_for int,                             -- (inactive) proposal to replace a fact the user stated
  updated_at timestamptz
);

-- Fact changes made along the way (reported in the morning review, ↩️ button to undo).
CREATE TABLE fact_changes (
  id serial PRIMARY KEY,
  fact_id int NOT NULL REFERENCES facts(id) ON DELETE CASCADE,
  kind text NOT NULL CHECK (kind IN ('add', 'refine', 'end', 'proposal')),
  prev_text text, prev_seen_at timestamptz,
  prev_message_id bigint REFERENCES messages(id) ON DELETE SET NULL,
  prev_document_id bigint, prev_confirmed boolean,
  announced boolean NOT NULL DEFAULT false,
  undone boolean NOT NULL DEFAULT false,
  at timestamptz NOT NULL DEFAULT now()
);

-- --- conversation ----------------------------------------------------------------------------------------------
-- channel: telegram (text), voice_message (transcribed Telegram voice note), siri (iPhone Shortcut), voice (live)
CREATE TABLE chat_log (
  id serial PRIMARY KEY,
  role text NOT NULL CHECK (role IN ('user', 'assistant')),
  text text NOT NULL,
  at timestamptz NOT NULL DEFAULT now(),
  channel text NOT NULL DEFAULT 'telegram' CHECK (channel IN ('telegram', 'voice_message', 'siri', 'voice'))
);

-- Actions requested in conversation that need confirmation: confirmed by button (ay:/an:, single use, 2 days).
CREATE TABLE pending_actions (
  id serial PRIMARY KEY,
  action jsonb NOT NULL,                        -- llm.schemas.Action
  status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'done', 'rejected')),
  created_at timestamptz NOT NULL DEFAULT now()
);

-- Deep searches ("🔎 Dig deeper" button): question taken up again by a stronger model with more searches.
CREATE TABLE deep_requests (
  id serial PRIMARY KEY,
  question text NOT NULL,
  first_answer text,
  channel text CHECK (channel IN ('telegram', 'voice_message', 'siri', 'voice')),
  status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'running', 'done', 'failed')),
  cost numeric,
  created_at timestamptz NOT NULL DEFAULT now()
);

-- Voice calls (channels/voice.py): one row per call. Duration = server clock (last_seen - started_at), never the
-- page's. usage = cumulative counters sent by the page (deltas counted in llm_usage). voice_turns: what was said
-- (captions), copied to Telegram at the end.
CREATE TABLE voice_sessions (
  id serial PRIMARY KEY,
  model text NOT NULL,
  started_at timestamptz NOT NULL DEFAULT now(),
  last_seen timestamptz NOT NULL DEFAULT now(),
  ended_at timestamptz,
  max_seconds int NOT NULL,
  asks int NOT NULL DEFAULT 0,
  usage jsonb NOT NULL DEFAULT '{}',
  cost numeric NOT NULL DEFAULT 0
);

CREATE TABLE voice_turns (
  session_id int NOT NULL REFERENCES voice_sessions(id) ON DELETE CASCADE,
  idx int NOT NULL,
  role text NOT NULL CHECK (role IN ('user', 'assistant')),
  text text NOT NULL,
  at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (session_id, idx)
);

-- --- Google Calendar and Drive ---------------------------------------------------------------------------------
-- Local copy of all displayed calendars (-2 years / +13 months); writes only after confirmation.
CREATE TABLE gcal_calendars (
  id text PRIMARY KEY,
  summary text, is_primary boolean NOT NULL DEFAULT false, access_role text,
  selected boolean NOT NULL DEFAULT true,       -- displayed in Google Calendar (ignored otherwise)
  sync_cursor timestamptz
);

CREATE TABLE gcal_events (
  id serial UNIQUE,                             -- short reference (gcal_id) for the conversation
  calendar_id text NOT NULL,
  event_id text NOT NULL,                       -- occurrence (singleEvents): id_YYYYMMDDTHHMMSSZ for a recurrence
  recurring_id text, ical_uid text,
  summary text NOT NULL, description text, location text,
  starts_at timestamptz NOT NULL, ends_at timestamptz,
  all_day boolean NOT NULL DEFAULT false,       -- all day: midnight local time (settings.TZ), exclusive end
  tz text,
  status text NOT NULL,                         -- confirmed | tentative | cancelled (Google)
  organizer text, organizer_self boolean NOT NULL DEFAULT false,
  attendees text, my_response text,             -- needsAction | accepted | tentative | declined (Google)
  html_link text, updated timestamptz,
  raw jsonb,
  synced_at timestamptz NOT NULL DEFAULT now(),
  tsv tsvector GENERATED ALWAYS AS (to_tsvector('{search_config}', summary || ' ' || coalesce(location, '') || ' ' ||
    coalesce(attendees, '') || ' ' || coalesce(organizer, '') || ' ' || coalesce(left(description, 4000), ''))) STORED,
  PRIMARY KEY (calendar_id, event_id)
);
CREATE INDEX gcal_events_start ON gcal_events(starts_at);
CREATE INDEX gcal_events_tsv ON gcal_events USING gin (tsv);

CREATE TABLE gcal_proposals (
  id serial PRIMARY KEY,
  op text NOT NULL CHECK (op IN ('create', 'update', 'delete')),
  calendar_id text NOT NULL, event_id text,
  body jsonb NOT NULL, text text NOT NULL,
  source_event_id int,                          -- event drawn from an email (events.id) behind the proposal
  status text NOT NULL DEFAULT 'proposed' CHECK (status IN ('proposed', 'done', 'rejected')),
  created_at timestamptz NOT NULL DEFAULT now(), done_at timestamptz
);

-- State of each Drive file seen by the assistant (including those it does not index, so as not to ask again).
CREATE TABLE drive_files (
  n serial UNIQUE,                              -- short reference (Telegram buttons)
  file_id text PRIMARY KEY,
  name text NOT NULL, path text, mime text, size bigint,
  modified_at timestamptz,
  approved boolean NOT NULL DEFAULT false,      -- in scope, or validated by button: indexed and tracked
  status text NOT NULL CHECK (status IN ('pending', 'indexed', 'skipped', 'proposed', 'refused', 'unsupported',
                                         'error', 'gone', 'referenced')),
  indexed_modified timestamptz,                 -- indexed version (reindexed if the file changes)
  tries int NOT NULL DEFAULT 0,
  note text,
  updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX drive_files_status ON drive_files(status);

-- --- bank (read only, PSD2) ------------------------------------------------------------------------------------
CREATE TABLE bank_sessions (
  session_id text PRIMARY KEY,
  aspsp text, country text,
  valid_until timestamptz,                      -- end of the consent (~180 days)
  status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'replaced', 'expired')),
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE bank_accounts (
  id serial PRIMARY KEY,
  ident_hash text UNIQUE NOT NULL,              -- identification_hash: stable from one consent to the next
  uid text NOT NULL, session_id text,           -- API identifier, specific to the session
  aspsp text, name text, iban text, currency text, product text,
  balance numeric(14,2), balance_type text, balance_at timestamptz,
  last_sync timestamptz, history_from date,
  active boolean NOT NULL DEFAULT true,
  low_alerted boolean NOT NULL DEFAULT false,   -- low balance already reported
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE bank_transactions (
  id bigserial PRIMARY KEY,
  account_id int NOT NULL REFERENCES bank_accounts(id) ON DELETE CASCADE,
  ext_id text NOT NULL,                         -- r:<entry_reference> or h:<hash>:<rank>
  status text NOT NULL,                         -- BOOK | PDNG (pending) | gone (pending entry vanished, excluded from totals)
  amount numeric(14,2) NOT NULL,                -- negative = debit
  currency text NOT NULL,
  orig_amount numeric(14,2), orig_currency text,  -- original amount (foreign-currency payment)
  booked date, value_date date, tx_date date,
  day date NOT NULL,                            -- date of the transaction (transaction date, else booking date)
  counterparty text, label text, mcc text, bank_code text,
  counterparty_key text NOT NULL,               -- normalised counterparty (categories, duplicates, subscriptions)
  category text,                                -- connectors/bank/common.py
  category_src text CHECK (category_src IN ('rule', 'table', 'haiku', 'sonnet_web', 'user', 'default')),
  topic_id int REFERENCES topics(id) ON DELETE SET NULL,  -- follow-up settled by this transaction
  notified boolean NOT NULL DEFAULT false,
  raw jsonb NOT NULL,
  first_seen timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (account_id, ext_id)
);
CREATE INDEX bank_tx_day ON bank_transactions(day);
CREATE INDEX bank_tx_key ON bank_transactions(counterparty_key);

-- Category per counterparty (+key for credits, -key for debits): by a model once, correctable.
CREATE TABLE bank_categories (
  key text PRIMARY KEY, category text NOT NULL,
  source text NOT NULL CHECK (source IN ('haiku', 'sonnet_web', 'user')),
  updated_at timestamptz NOT NULL DEFAULT now(),
  note text                                     -- what the counterparty is (cross-check, web)
);

-- Transaction <-> follow-up matching (refund received, invoice paid), proposed by button.
CREATE TABLE bank_matches (
  id serial PRIMARY KEY,
  tx_id bigint NOT NULL REFERENCES bank_transactions(id) ON DELETE CASCADE,
  topic_id int NOT NULL REFERENCES topics(id) ON DELETE CASCADE,
  status text NOT NULL DEFAULT 'proposed' CHECK (status IN ('proposed', 'done', 'rejected')),
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tx_id, topic_id)
);

-- --- reminders, location, trips --------------------------------------------------------------------------------
-- Proactive reminders (eve of a departure, 3 h before a flight, check-in, before an appointment) and requested
-- reminders. key: idempotency, "<kind>:<src>:<src_id>:<start>" (one reminder per event, kind and start time: if the
-- time changes, a new reminder); null for a requested reminder.
CREATE TABLE reminders (
  id serial PRIMARY KEY,
  key text UNIQUE,
  kind text NOT NULL CHECK (kind IN ('departure_eve', 'departure_3h', 'checkin', 'appointment', 'request')),
  src text CHECK (src IN ('events', 'gcal')), src_id int,   -- events.id | gcal_events.id | null
  starts_at timestamptz,                        -- start of the event (checked when sending)
  due_at timestamptz NOT NULL,
  expires_at timestamptz,                       -- too late after this (server down...): not sent
  text text,                                    -- requested reminder: what
  status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'sent', 'skipped', 'cancelled')),
  note text, sent_at timestamptz, tg_message_id bigint,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX reminders_due ON reminders(due_at) WHERE status = 'pending';

-- Where the user is (features/where.py): "from starts_at on, they are in this time zone". Passive: flights and
-- hotels from emails, Siri, what they say; hints (calendar, foreign-currency payments) validated by button. No GPS.
CREATE TABLE locations (
  id serial PRIMARY KEY,
  ref text UNIQUE,                              -- events:<id> | gcal:... | bank:<day> | siri:... | user:... | return:...
  starts_at timestamptz NOT NULL,
  ends_at timestamptz,                          -- only an "until" statement: priority window
  tz text NOT NULL, city text, country text,
  source text NOT NULL CHECK (source IN ('trip', 'hotel', 'siri', 'user', 'return', 'calendar', 'bank')),
  status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'proposed', 'rejected')),
  note text,
  stale_asked boolean NOT NULL DEFAULT false,   -- the user was asked whether it still holds
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX locations_start ON locations(starts_at);

-- Flights: live status (FlightAware), alerts already sent.
CREATE TABLE flight_status (
  event_id int PRIMARY KEY REFERENCES events(id) ON DELETE CASCADE,
  ident text NOT NULL,
  data jsonb,                                   -- latest status (FlightAware, selected flight)
  checked_at timestamptz, next_at timestamptz,
  alerted jsonb NOT NULL DEFAULT '{}',          -- what was already reported (delay, gate, cancellation...)
  error text
);

-- Parcels: tracking number drawn from emails (or given in conversation), 17TRACK status.
CREATE TABLE parcels (
  id serial PRIMARY KEY,
  number text NOT NULL UNIQUE,
  topic_id int REFERENCES topics(id) ON DELETE SET NULL,
  carrier text,                                 -- carrier named in the email
  carrier_code int,                             -- 17TRACK code (detected)
  status text, sub_status text,                 -- InTransit, OutForDelivery, Delivered, Exception... (17TRACK)
  last_event text, last_event_at timestamptz, events jsonb,
  registered_at timestamptz, checked_at timestamptz, next_at timestamptz,
  alerted text,                                 -- last status reported
  stuck_alerted boolean NOT NULL DEFAULT false,
  done_at timestamptz,                          -- delivered, abandoned or too old: no more polling
  error text,
  created_at timestamptz NOT NULL DEFAULT now(),
  asked boolean NOT NULL DEFAULT false          -- requested by the user
);

-- --- entities --------------------------------------------------------------------------------------------------
-- The user's activities (businesses), the people and organisations they deal with (parties), and the links from an
-- entity to what concerns it (party_links). Nothing is filled automatically.
CREATE TABLE businesses (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  name text NOT NULL CHECK (btrim(name) <> ''),
  description text,
  status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'paused', 'closed')),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX businesses_name ON businesses (lower(name));

CREATE TABLE parties (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  kind text NOT NULL CHECK (kind IN ('person', 'organization')),
  name text NOT NULL CHECK (btrim(name) <> ''),
  notes text,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX parties_name ON parties (lower(name));

-- Email addresses and domains of an entity, in lower case; an address or a domain belongs to one entity only.
CREATE TABLE party_addresses (
  party_id bigint NOT NULL REFERENCES parties(id) ON DELETE CASCADE,
  kind text NOT NULL CHECK (kind IN ('email', 'domain')),
  value text NOT NULL CHECK (value = lower(value) AND value = btrim(value) AND value <> ''),
  PRIMARY KEY (kind, value),
  CHECK ((kind = 'email') = (value LIKE '%_@_%'))
);
CREATE INDEX party_addresses_party ON party_addresses (party_id);

-- Link from an entity to exactly one object: email, follow-up, bank transaction, document or business. role:
-- optional, free text (client, supplier, sender, partner...). A given link (object and role) exists only once.
CREATE TABLE party_links (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  party_id bigint NOT NULL REFERENCES parties(id) ON DELETE CASCADE,
  message_id bigint REFERENCES messages(id) ON DELETE CASCADE,
  topic_id int REFERENCES topics(id) ON DELETE CASCADE,
  transaction_id bigint REFERENCES bank_transactions(id) ON DELETE CASCADE,
  document_id bigint REFERENCES documents(id) ON DELETE CASCADE,
  business_id bigint REFERENCES businesses(id) ON DELETE CASCADE,
  role text CHECK (role IS NULL OR btrim(role) <> ''),
  created_at timestamptz NOT NULL DEFAULT now(),
  CHECK (num_nonnulls(message_id, topic_id, transaction_id, document_id, business_id) = 1),
  UNIQUE NULLS NOT DISTINCT (party_id, message_id, topic_id, transaction_id, document_id, business_id, role)
);
CREATE INDEX party_links_message ON party_links (message_id) WHERE message_id IS NOT NULL;
CREATE INDEX party_links_topic ON party_links (topic_id) WHERE topic_id IS NOT NULL;
CREATE INDEX party_links_transaction ON party_links (transaction_id) WHERE transaction_id IS NOT NULL;
CREATE INDEX party_links_document ON party_links (document_id) WHERE document_id IS NOT NULL;
CREATE INDEX party_links_business ON party_links (business_id) WHERE business_id IS NOT NULL;
