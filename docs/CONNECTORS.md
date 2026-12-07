# Connectors: how to set up each service

Every value goes in `.env`, then `docker compose up -d` (the service restarts with it) and
`docker compose exec assistant wardo check`. Only Gmail, Telegram and Anthropic are required.

## Telegram (required)

1. In Telegram, talk to **@BotFather**: `/newbot`, choose a name; copy the token into `TELEGRAM_BOT_TOKEN`.
2. Your chat id: send any message to your new bot, then open
   `https://api.telegram.org/bot<TOKEN>/getUpdates` in a browser and copy `message.chat.id` into
   `TELEGRAM_CHAT_ID` (do this before starting the assistant, which reads the updates itself afterwards).
3. Only that chat is obeyed: messages and button clicks from anyone else are ignored.

Use a bot of its own for the assistant: no other program may read its updates.

## Gmail (required)

1. Turn on 2-step verification on the Google account.
2. Google account > Security > App passwords: create one ("Mail"); copy it into `GMAIL_APP_PASSWORD`, and the
   address into `GMAIL_USER`.
3. IMAP must be allowed (Gmail settings > Forwarding and POP/IMAP).

The assistant reads with `BODY.PEEK` (nothing is marked as read) and skips promotions, social, forums and spam. Its
only write is creating and deleting its own drafts: it never sends an email. Revoke: delete the app password.

## Anthropic (required)

Create an API key on console.anthropic.com (`ANTHROPIC_API_KEY`). It is billed per use, separately from any
claude.ai subscription. Models: `MODEL_TRIAGE` (Haiku by default) and `MODEL_WRITE` (Sonnet).

## Google Calendar and Drive (optional)

The assistant reads your calendars (two years back, 13 months ahead), proposes changes through buttons, and can
index chosen Drive folders.

1. On console.cloud.google.com, create a project; enable the **Google Calendar API** and the **Google Drive API**.
2. OAuth consent screen: type External, add yourself, then **publish it to production** (in testing mode the
   authorization expires after 7 days). Google will show an "unverified app" warning to you only: it is your own
   app.
3. Credentials > Create OAuth client ID > **Desktop app**; copy the id and secret into `GOOGLE_CLIENT_ID` and
   `GOOGLE_CLIENT_SECRET`, restart.
4. In Telegram, send `/google`, open the link, accept. Your browser then tries to open
   `http://127.0.0.1:8765/?code=...` and fails: that is expected. Copy that whole address and paste it to the bot
   (it is intercepted and never sent to the model). The refresh token is kept in `/data/google_token.json`.
5. Drive scope (nothing is imported before): see what is there, then choose folders.

   ```bash
   docker compose exec assistant wardo drive-inventory
   docker compose exec assistant wardo drive-import root "Home" "Papers/Taxes" --never "Work" --budget 5
   ```

   `root` = files at the root of My Drive. Secrets (backup codes, keys) are only recorded as references: name,
   place and link, never their content. New files elsewhere are proposed to you on Telegram.

Revoke: myaccount.google.com/permissions.

## Bank, read only (optional, Europe)

Through **Enable Banking** (PSD2 aggregator; free for your own accounts). The assistant only reads balances and
transactions: no payment endpoint is ever called.

1. Create an account on enablebanking.com and an application in production, "restricted" mode (your own accounts).
2. Key: generate a key pair on the server and upload the certificate to the application:

   ```bash
   openssl req -x509 -newkey rsa:4096 -nodes -days 3650 -subj "/CN=assistant" \
     -keyout enablebanking.pem -out enablebanking.crt
   docker compose run --rm -T --entrypoint sh assistant \
     -c 'umask 077 && cat > /data/enablebanking.pem' < enablebanking.pem && shred -u enablebanking.pem
   ```

3. Declare the return address `https://<host>:8443/bank/callback` (see docs/INSTALL.md, Tailscale) in the
   application, and link your bank accounts in the Control Panel (in restricted mode only linked accounts can be
   read).
4. `.env`: `ENABLEBANKING_APP_ID`, `BANK_ASPSP` (bank name as listed by Enable Banking), `BANK_COUNTRY` (e.g. FR),
   `BANK_REDIRECT` (the return address above). Restart.
5. In Telegram: `/bank connect`, open the link, approve in your bank's app. The consent lasts 180 days; you are
   reminded before it expires.

Statements are read 4 times a day (`BANK_HOURS`, within PSD2 quotas). Categories are learnt per counterparty and
can be corrected in conversation ("Picard is groceries").

## Voice (optional)

`OPENAI_API_KEY` (platform.openai.com) enables:
- Telegram voice messages, transcribed (`STT_MODEL`); the audio is not kept.
- The live voice page (`ASSISTANT_VOICE_TOKEN`, see docs/INSTALL.md): the phone talks to OpenAI Realtime directly
  (WebRTC); the server only hands out a short-lived key and answers the questions with the same brain as Telegram.
  Capped by `VOICE_DAY_MINUTES` and `VOICE_SESSION_MINUTES`.

## Siri (optional)

`ASSISTANT_ASK_TOKEN`, then the shortcut described in docs/INSTALL.md. Answers are short and spoken; proposals that
need approval arrive in Telegram.

## Flights and parcels (optional)

- **FlightAware AeroAPI** (`FLIGHTAWARE_API_KEY`, flightaware.com/aeroapi): status of the flights found in your
  emails (delay, gate, cancellation), live in reminders. About 0.5 cent per request, capped by
  `FLIGHT_MONTHLY_CALLS`. Only the flight number and date leave the server.
- **17TRACK** (`TRACK17_API_KEY`, api.17track.net): parcel tracking. The free plan has a limited number of tracking
  numbers in total, so the assistant registers one only when needed (you ask, or the delivery is late).

## Web search

Built in (Anthropic server tools, about one cent per search): opening hours, practical information, news. Personal
information never goes into a web query. The "🔎" button under an answer runs a longer search with Sonnet, capped by
`DEEP_MAX_COST`.

## Extensions

`ASSISTANT_EXTENSIONS=package1,package2` loads Python packages that add commands, jobs, connectors, pages or
migrations (see `src/assistant/extensions.py`). Put them next to `src/assistant` in the image.
