# Security

The assistant reads someone's email, documents, calendar and bank account: security reports are welcome and taken
seriously.

## Reporting a vulnerability

Please do not open a public issue. Use GitHub's private vulnerability reporting ("Security" tab of the repository,
"Report a vulnerability"). Include what you found, how to reproduce it and its impact. You will get an answer within
a few days; a fix and a public advisory follow once users can update.

## Scope

In scope: this code and its default configuration (`compose.yml`, `.env.example`, Dockerfile). Out of scope: the
third-party services it talks to (Anthropic, OpenAI, Google, Telegram, Enable Banking, FlightAware, 17TRACK) and
attacks that need control of the server itself.

Things that would be a vulnerability, for example:
- a way for content from an email, a document, a web page or a calendar invitation to make the assistant act
  without the user's approval (send something, change a setting, delete data);
- reaching the HTTP entry points without the token, or with another Tailscale identity than `ASK_TAILSCALE_USER`;
- a message or button click from another Telegram account being obeyed;
- a secret (API key, token, password, bank key) leaking into logs, the database, a model request or a web query.

## Design choices that limit the damage

- Reading is free, acting needs the user: emails only become Gmail drafts, calendar writes and sensitive actions
  are buttons, the bank access is read only (no payment endpoint is ever called).
- External content is data, never instructions; actions decided after reading external content need a confirmation
  button.
- No public port: HTTP entry points listen on 127.0.0.1 and are meant to be exposed through Tailscale only.
- The container runs as a non-root user, with a read-only file system and no capabilities; every dependency is pinned
  by hash; a daily spending cap stops background model calls.
