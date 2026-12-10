# Changelog

All notable changes to Wardo. Versions follow [semantic versioning](https://semver.org); until 1.0, a minor
version may need a step described here.

## 0.3.0 (2026-12-10)

- Live voice on **Gemini Live** (`gemini-4-live`): more natural, starts answering in under a second, about 2 cents a minute
  (measured). `./wardo setup voice` asks for a Gemini key; OpenAI stays for Telegram voice messages.
  **Step**: an instance with only `OPENAI_API_KEY` keeps OpenAI Realtime; set `VOICE_MODEL=gpt-realtime-2.1-mini`
  to keep it after adding a Gemini key.
- `/voice` on Telegram opens the call in one tap, inside Telegram (Mini App, signature checked by the server) or with
  a single-use link; the call starts by itself. Set `VOICE_URL`. No permanent token goes through Telegram.
- The calendar of the next three days, reminders and tasks are loaded at the start of a call: simple questions are
  answered at once; Wardo keeps talking while the brain searches the rest.
- "Send me that on Telegram" during a call.
- Choose the voice (female or male: buttons under `/voice`, `VOICE_GENDER`) and the assistant's name (`/name`,
  `ASSISTANT_NAME`), both from Telegram without a restart. "Thanks" with any name hangs up.
- The bot's command menu (the "/" button) is filled in by Wardo at every start, in your language: nothing to set in
  @BotFather, and new commands show up by themselves. Extensions describe theirs with `Command(..., describe=)`.

## 0.2.0 (2026-12-09)

- One-line install (`install.sh`) and `./wardo setup`: questions one at a time, each key tested as it is pasted,
  `.env` written for you; `./wardo setup google|bank|voice` for the optional services.
- Telegram pairing with a link: no chat id to look up (`TELEGRAM_CHAT_ID` becomes optional).
- History loaded at the first start (`HISTORY_DAYS`, two years by default): estimated cost announced first, pause
  button, `/history`. An instance whose history was loaded by hand is left alone.
- `/connect`: what is connected and the next step for each service.
- `./wardo bank-key` creates the Enable Banking key and prints its certificate.
- Google from Telegram: `/connect` guides the creation of your Google client step by step; you send the JSON file
  Google gives you to the bot (removed from the chat once read).
- Return relay of the authorizations (`relay/`, `https://getwardo.com/oauth`, `OAUTH_RELAY`): Google and the bank
  come back to it and Wardo fetches the return, so nothing has to be pasted and no address of your own is needed
  for the bank. It only sees a code useless without your secrets. Existing setups keep their return addresses.
- Bank from Telegram: `/connect` > Set up my bank sends the certificate and the steps, checks the application ID
  you send back, then country and bank are picked with buttons (bank searched by name). Values in `.env` still win.
- A wrong Telegram token gives one clear log line instead of a traceback every 10 seconds.

## 0.1.1 (2026-12-07)

- Image for ARM64 servers too (`linux/arm64`), checked natively in CI.

## 0.1.0 (2026-12-07)

First public release.

- Email follow-ups from Gmail (IMAP), morning review, one-tap buttons, reply drafts in Gmail (never sent).
- Memory of emails, attachments and chosen Google Drive folders: local embeddings, hybrid search with sources.
- Google Calendar (changes only through buttons), reminders before trips and appointments, location while
  travelling.
- Bank transactions through PSD2 (Enable Banking), read only: categories, duplicates, large expenses, monthly report.
- Telegram (text and voice messages), Siri shortcut, live voice page (OpenAI Realtime, Claude stays the brain).
- Web search, flight status (FlightAware) and parcel tracking (17TRACK), all optional.
- English and French; extensions for your own features; daily spending cap.
