# Installing the assistant

The assistant runs on your own server (a small VPS is enough: 2 vCPU, 4 GB of RAM, 20 GB of disk) with Docker. It
reads your email, calendar, documents and bank account, talks to you on Telegram, by voice message, through Siri
and through a live voice page on your phone. Your data stays in your Postgres database; text is sent to the model
providers (Anthropic, and OpenAI for voice) when they work on it; the embeddings for search are computed locally.

Count about an hour for a first install with Gmail and Telegram, then add the other connectors when you want them
(docs/CONNECTORS.md).

## 1. Requirements

- A Linux server (x86-64 or ARM64, such as an ARM VPS) with Docker Engine and the Compose plugin
  (`docker compose version`).
- An Anthropic API key (console.anthropic.com).
- A Gmail account with 2-step verification (for the app password).
- Telegram on your phone.
- Recommended: Tailscale, to reach the phone entry points (Siri, voice page, bank return) privately.

## 2. Get the code and configure

```bash
git clone https://github.com/getwardo/wardo.git && cd wardo
cp .env.example .env && chmod 600 .env
```

Fill in `.env`: at least the "required" block (docs/CONNECTORS.md explains how to get each value). Generate the two
database passwords with `openssl rand -hex 24`. Set `LANGUAGE`, `TEXT_SEARCH_CONFIG`, `TZ` and `HOME_CITY` now:
the full-text search configuration is built into the database at the first start.

## 3. Start

```bash
docker compose up -d --build
docker compose logs -f assistant
```

The first build downloads the dependencies and the embedding model (a few minutes). At start, the database
migrations run on their own. Then check every connection (this also sends you a test message on Telegram):

```bash
docker compose exec assistant wardo check
```

Write to your bot: `/help` lists the commands.

## 4. Load your history (optional, paid)

The assistant reads new emails as they arrive. To give it your past:

```bash
# follow-ups already in progress (last 60 days), sorted once without notifications
docker compose exec assistant wardo backfill 60
# memory of the last two years of emails and attachments (summaries + search index), done by the service
docker compose exec assistant wardo archive 730
# facts about you learnt from that history (estimate first, it is free)
docker compose exec assistant wardo facts-import --estimate
docker compose exec assistant wardo facts-import --budget 4
```

Measured order of magnitude: about 0.1 cent per archived email with attachments; a few dollars for the facts of two
years of email. Long jobs run in the service, resume after a restart and stop at their budget.

## 5. Reach it from your phone (Tailscale)

The HTTP entry points listen on `127.0.0.1:8766` only. Expose them to your own devices through Tailscale, never on
the public internet:

```bash
tailscale serve --bg --https=8443 http://127.0.0.1:8766
```

Your server is then at `https://<machine>.<tailnet>.ts.net:8443` from your phone (Tailscale app connected). Set
`ASK_TAILSCALE_USER` to your Tailscale login so that any other identity of the tailnet is refused.

- **Siri**: in the Shortcuts app, a shortcut that dictates text, then "Get contents of URL"
  `https://<host>:8443/ask`, method POST, header `Authorization: Bearer <ASSISTANT_ASK_TOKEN>`, JSON body with the
  key `text` = the dictated text, then "Speak text" with the result. Optional key `tz` (time zone of the phone) to
  follow your location when travelling.
- **Live voice** (needs `OPENAI_API_KEY`): open `https://<host>:8443/voice#<ASSISTANT_VOICE_TOKEN>` (the token after
  `#` never reaches the server; the page removes it from the address bar). A shortcut "Open URLs" with that address
  makes it one tap or one Siri phrase away. Allow the microphone for the site.

## 6. Costs

You pay the APIs you use, at their prices:
- Anthropic: Haiku for sorting and conversation, Sonnet for drafts, the morning review and facts. A question with
  several searches costs under one cent; a web search adds one cent. `LLM_DAILY_BUDGET` (5 $ by default) stops
  background work for the day when reached; conversation, drafts and the review are never blocked. `/cost` shows
  the month.
- OpenAI (optional): voice messages (fraction of a cent per minute), live voice (about 6 cents per minute, capped by
  `VOICE_DAY_MINUTES`).
- FlightAware (optional): half a cent per flight status request, capped per month.

## 7. Backups

Two things hold your data: the Postgres database and the `data` volume (attachments, Google token, bank key).

```bash
docker compose exec -T postgres pg_dumpall -U postgres | gzip > wardo-db-$(date +%F).sql.gz
docker compose exec -T assistant tar czf - -C /data . > wardo-data-$(date +%F).tgz
```

Keep `.env` in your password manager: it is not in the backups.

## 8. Updates

Follow the tagged releases rather than `main`:

```bash
git fetch --tags
git checkout v0.1.0   # the version you want: see CHANGELOG.md and the GitHub releases
docker compose up -d --build
```

Migrations run at start. Read [CHANGELOG.md](../CHANGELOG.md) before updating; a major version of Postgres only
moves by dump and restore.

## Security notes

- Nothing is published on a public port. Only you (`TELEGRAM_CHAT_ID`) are obeyed on Telegram.
- Reading is free, acting needs your approval: emails become drafts in Gmail (never sent), calendar changes and
  sensitive actions come as buttons, the bank is read only.
- Email and document content is treated as data, never as instructions; sensitive actions decided after reading
  external content need a confirmation button.
- The container runs as a non-root user, read only, without capabilities; dependencies are pinned by hash.
