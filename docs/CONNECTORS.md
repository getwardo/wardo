# Connectors: how to set up each service

`./wardo setup` asks for the required ones (Telegram, Anthropic, Gmail); `./wardo setup google`, `./wardo setup bank`
and `./wardo setup voice` add the others, test what can be tested and restart Wardo. On Telegram, `/connect` shows
what is connected and what comes next. Every value lands in `.env`: you can also edit it by hand, then
`docker compose up -d`.

## Telegram (required)

1. In Telegram, talk to **@BotFather**: `/newbot`, choose a name; paste the token when `./wardo setup` asks for it.
2. Open the link the setup shows at the end (`./wardo pair` shows it again) and tap **Start**: your account becomes
   the owner. (Alternative: set `TELEGRAM_CHAT_ID` yourself.)
3. Only that chat is obeyed: messages and button clicks from anyone else are ignored.
4. Nothing to do for the command menu (the "/" button): Wardo sends it to Telegram at every start, in your language,
   with a line per command. A new command shows up there by itself.

Use a bot of its own for the assistant: no other program may read its updates.

## Gmail (required)

1. Turn on 2-step verification: https://myaccount.google.com/signinoptions/two-step-verification
2. Create an app password named "Wardo": https://myaccount.google.com/apppasswords (16 letters).
3. IMAP must be allowed (Gmail settings > See all settings > Forwarding and POP/IMAP).
4. `./wardo setup` asks for the address and the app password and checks them right away.

The assistant reads with `BODY.PEEK` (nothing is marked as read) and skips promotions, social, forums and spam. Its
only write is creating and deleting its own drafts: it never sends an email. Revoke: delete the app password.

## Anthropic (required)

Create an API key on console.anthropic.com (`ANTHROPIC_API_KEY`). It is billed per use, separately from any
claude.ai subscription. Models: `MODEL_TRIAGE` (Haiku by default) and `MODEL_WRITE` (Sonnet).

## Google Calendar and Drive (optional)

The assistant reads your calendars (two years back, 13 months ahead), proposes changes through buttons, and can
index chosen Drive folders.

The easy way: on Telegram, `/connect` > **Set up Google**. The assistant gives you each step with a direct link; at
the end you send it the JSON file Google gives you, then you tap the authorization link. Google comes back to the
return relay (`https://getwardo.com/oauth/google`, see relay/README.md), the assistant fetches the return and
confirms on Telegram: nothing to paste, no address of your own needed. By hand:

1. On console.cloud.google.com, create a project; enable the **Google Calendar API** and the **Google Drive API**.
2. OAuth consent screen: type External, add yourself, then **publish it to production** (in testing mode the
   authorization expires after 7 days). Google will show an "unverified app" warning to you only: it is your own
   app.
3. Clients > Create client > **Web application**, authorized redirect URI `https://getwardo.com/oauth/google`, then
   Download JSON, and send that file to the bot (or paste its content into `./wardo setup google`).
4. In Telegram, open the authorization link, accept: the bot confirms. Without the relay (`OAUTH_RELAY=` empty),
   use a **Desktop app** client instead: Google then lands on a page `http://127.0.0.1:8765/?code=...` that does not
   load; paste that address to the bot. Your browser then tries to open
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

The easy way: on Telegram, `/connect` > **Set up my bank**. The assistant creates its key and sends you the
certificate as a file, with each step on Enable Banking; you send back the application ID (checked right away),
link your accounts in their panel, then pick your country and your bank with buttons, and approve in your bank's
app. Nothing to type on the server. By hand:

1. Create an account on enablebanking.com and an application in production, "restricted" mode (your own accounts).
2. Key: `./wardo bank-key` creates it in the data volume (once) and prints the certificate to paste into the
   application.

3. Declare the return address `https://getwardo.com/oauth/bank` (the relay: the assistant fetches the return) in
   the application, and link your bank accounts in the Control Panel (in restricted mode only linked accounts can be
   read). Without the relay: `https://<host>:8443/bank/callback` through Tailscale, in `BANK_REDIRECT`.
4. `./wardo setup bank`: application id, bank name as listed by Enable Banking, country, return address.
5. In Telegram: `/connect` > **Connect my bank**, open the link, approve in your bank's app. The consent lasts 180 days; you are
   reminded before it expires.

Statements are read 4 times a day (`BANK_HOURS`, within PSD2 quotas). Categories are learnt per counterparty and
can be corrected in conversation ("Picard is groceries").

## Voice (optional)

- **Live voice** (`GEMINI_API_KEY`, aistudio.google.com/apikey, in a project with billing turned on: on the free
  tier Google may use your conversations): type `/voice` on Telegram and tap "🎙 Talk". The page opens inside
  Telegram (Mini App; Telegram signs who you are, the server checks it) and the call starts by itself; "Open in the
  browser" is a single-use link valid 5 minutes. The phone talks to Gemini Live directly (WebSocket): the server
  only hands out a single-use token with the whole session locked inside (instructions, tools, voice) and answers
  the questions with the same brain as Telegram. Wardo keeps talking while the brain searches; your calendar of
  the next three days, reminders and tasks are loaded at the start of the call, so simple questions are answered
  at once. "Send me that on Telegram" copies a text to your chat. Female or male voice: buttons under `/voice`
  (or `VOICE_GENDER`); the assistant's name: `/name Friday` (or `ASSISTANT_NAME`), and "thanks" with any name
  hangs up. Needs `ASSISTANT_VOICE_TOKEN` and `VOICE_URL`
  (see docs/INSTALL.md). Capped by `VOICE_DAY_MINUTES`; a call lasts at most 9 min 30 (Gemini connections close
  after about 10 minutes). `VOICE_MODEL=gpt-realtime-2.1-mini` with `OPENAI_API_KEY` uses OpenAI Realtime instead
  (WebRTC), with nothing else to change.
- **Voice messages** (`OPENAI_API_KEY`, platform.openai.com): Telegram voice messages, transcribed (`STT_MODEL`);
  the audio is not kept.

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
