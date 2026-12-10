# Installing the assistant

The assistant runs on your own server (a small VPS is enough: 2 vCPU, 4 GB of RAM, 20 GB of disk) with Docker. It
reads your email, calendar, documents and bank account, talks to you on Telegram, by voice message, through Siri
and through a live voice page on your phone. Your data stays in your Postgres database; text is sent to the model
providers (Anthropic; Google and OpenAI for voice) when they work on it; the embeddings for search are computed locally.

Count about twenty minutes for a first install with Gmail and Telegram, then add the other connectors when you want
them (`/connect` on Telegram, docs/CONNECTORS.md).

## 1. Requirements

- A Linux server (x86-64 or ARM64, such as an ARM VPS) with Docker Engine and the Compose plugin
  (`docker compose version`).
- An Anthropic API key (console.anthropic.com).
- A Gmail account with 2-step verification (for the app password).
- Telegram on your phone.
- Recommended: Tailscale, to reach the phone entry points (Siri, voice page, bank return) privately.

## 2. Install

On the server, one line:

```bash
curl -fsSL https://raw.githubusercontent.com/getwardo/wardo/main/install.sh | bash
```

It installs Docker if it is missing (with your approval), downloads Wardo into `~/wardo` and starts `./wardo setup`.
The setup asks, one at a time: your first name, language, time zone and city; your Telegram bot token (made in two
minutes with @BotFather, the setup tells you how); your Anthropic key; your Gmail address and an app password
(direct links are shown). Each key is tested as soon as you paste it, and the setup tells you what to fix when it is
refused. Database passwords and phone tokens are generated for you. Everything lands in `.env` (private to you):
nothing to edit by hand.

Already cloned the repository? `./wardo setup` from its folder does the same.

## 3. Pair your phone

At the end, the setup shows a link `https://t.me/<your bot>?start=…`. Open it on your phone and tap **Start**: from
then on the bot only obeys that Telegram account (no chat id to look up). Lost the link? `./wardo pair`.

## 4. Your history, loaded on its own

At the first start Wardo loads your last two years, so it is useful from day one: it first tells you on Telegram
how many emails it found and the estimated cost, with a **⏸ Pause** button, then it sorts your recent follow-ups
(60 days), memorizes your emails and attachments, and learns about you. The daily cap (`LLM_DAILY_BUDGET`, 5 $ by
default) spreads a large mailbox over several days; everything resumes on its own after a restart. `/history` shows
where it is (pause, resume).

Measured order of magnitude: about 0.2 cent per email in all (summary, search index, facts). Change the span with
`HISTORY_DAYS` in `.env` (`365` for one year, `0` for nothing), then `./wardo setup` or `docker compose up -d`. Your
calendar and bank bring their own history when you connect them.

Then `/connect` on Telegram shows what is connected and the next step for each service. `./wardo check` tests every
connection from the server, `./wardo logs` shows what Wardo is doing.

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
- **Live voice** (needs `GEMINI_API_KEY`, `./wardo setup voice`): set `VOICE_URL=https://<host>:8443/voice`, then
  type `/voice` on Telegram and tap "🎙 Talk": the call opens inside Telegram and starts by itself (allow the
  microphone the first time). "Open in the browser" is the fallback, a link that works once for 5 minutes; no
  permanent token ever goes through Telegram. Without Telegram: a shortcut "Open URLs" with
  `https://<host>:8443/voice#<ASSISTANT_VOICE_TOKEN>` (the token after `#` never reaches the server).

## 6. Costs

You pay the APIs you use, at their prices:
- Anthropic: Haiku for sorting and conversation, Sonnet for drafts, the morning review and facts. A question with
  several searches costs under one cent; a web search adds one cent. `LLM_DAILY_BUDGET` (5 $ by default) stops
  background work for the day when reached; conversation, drafts and the review are never blocked. `/cost` shows
  the month.
- Google (optional): live voice with Gemini Live, about 2 cents per minute (measured), capped by `VOICE_DAY_MINUTES`.
- OpenAI (optional): voice messages, a fraction of a cent per minute.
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
./wardo update   # latest release, then restart
```

Migrations run at start. Read [CHANGELOG.md](../CHANGELOG.md) before updating; a major version of Postgres only
moves by dump and restore.

## Security notes

- Nothing is published on a public port. Only you (the Telegram account paired at install) are obeyed on Telegram.
- Reading is free, acting needs your approval: emails become drafts in Gmail (never sent), calendar changes and
  sensitive actions come as buttons, the bank is read only.
- Email and document content is treated as data, never as instructions; sensitive actions decided after reading
  external content need a confirmation button.
- The container runs as a non-root user, read only, without capabilities; dependencies are pinned by hash.
