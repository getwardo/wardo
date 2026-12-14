<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset=".github/assets/logo-dark.svg">
    <img alt="Wardo" src=".github/assets/logo.svg" width="300">
  </picture>
</p>

<p align="center">
  <a href="https://github.com/getwardo/wardo/actions/workflows/ci.yml"><img src="https://github.com/getwardo/wardo/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-AGPL--3.0-blue.svg" alt="License: AGPL-3.0"></a>
  <img src="https://img.shields.io/badge/python-3.14-3776AB?logo=python&logoColor=white" alt="Python 3.14">
  <img src="https://img.shields.io/badge/postgres-18%20%2B%20pgvector-4169E1?logo=postgresql&logoColor=white" alt="Postgres 18 + pgvector">
  <img src="https://img.shields.io/badge/self--hosted-docker-2496ED?logo=docker&logoColor=white" alt="Self-hosted with Docker">
</p>

<div align="center">
  <strong>Wardo is a self-hosted AI assistant that watches over your email, calendar, documents and money,
  and tells you when something needs you.</strong>
  <br />
  It remembers every email and attachment, follows up on what you are waiting for, and talks to you on Telegram,
  by voice and through Siri. Your server, your keys, your data.
</div>

<p align="center">
  <br />
  <a href="docs/INSTALL.md"><strong>Install it in twenty minutes »</strong></a>
  <br />
  <br />
  <a href="docs/CONNECTORS.md">Connectors</a>
  ·
  <a href="docs/ARCHITECTURE.md">Architecture</a>
  ·
  <a href="CONTRIBUTING.md">Contributing</a>
  ·
  <a href="SECURITY.md">Security</a>
</p>

<p align="center"><strong>Connects to</strong></p>
<p align="center">
  <img src="https://img.shields.io/badge/Gmail-EA4335?logo=gmail&logoColor=white" alt="Gmail">
  <img src="https://img.shields.io/badge/Google%20Calendar-4285F4?logo=googlecalendar&logoColor=white" alt="Google Calendar">
  <img src="https://img.shields.io/badge/Google%20Drive-34A853?logo=googledrive&logoColor=white" alt="Google Drive">
  <img src="https://img.shields.io/badge/Telegram-26A5E4?logo=telegram&logoColor=white" alt="Telegram">
  <img src="https://img.shields.io/badge/Siri-000000?logo=apple&logoColor=white" alt="Siri">
  <img src="https://img.shields.io/badge/Your%20bank%20(PSD2)-0B7A75" alt="Your bank, read only">
  <img src="https://img.shields.io/badge/Claude-D97757?logo=anthropic&logoColor=white" alt="Claude">
  <img src="https://img.shields.io/badge/Gemini%20Live%20voice-1A73E8?logo=googlegemini&logoColor=white" alt="Gemini Live voice">
</p>

<br />

## 👀 See it in action

<p align="center">
  <img alt="The 08:00 review on Telegram: yesterday's spending, today's agenda and deadlines, then an order with no shipping notice and a late refund, each with Draft, 3 d and Received buttons" src=".github/assets/shot-morning.webp" width="300">
  &nbsp;
  <img alt="A question about a plumber's quote from an October email, answered with its source, then a reminder set and delivered on Thursday" src=".github/assets/shot-ask.webp" width="300">
</p>

## ✨ Features

| | |
|---|---|
| **📬 Follows up for you**<br>Every new email is sorted. Orders, refunds, replies you expect or owe, invoices and appointments become follow-ups, and each morning Wardo tells you what is late, with one-tap buttons. | **🧠 Remembers everything**<br>Years of emails and attachments (PDFs, scans, contracts, tickets) and your chosen Drive folders, searchable in plain language, with the source cited. |
| **📅 Knows your calendar**<br>Google Calendar plus the flights, trains, hotels and appointments found in your emails. "When am I free on Thursday?" Changes come as buttons. | **💳 Watches your money, read only**<br>Bank transactions through PSD2: learnt categories, duplicates, big spending, new direct debits, low balance, a monthly report. It can never move money. |
| **⏰ Reminds you before it matters**<br>The evening before a trip, two hours before an appointment, flight delays and gate changes, parcel deliveries, and the reminders you ask for. | **🎙 Talks with you**<br>Telegram (text and voice messages), a Siri shortcut, and a live voice call opened with `/voice`, with the name and voice you choose. Same brain, same tools, same rules. |
| **✍️ Drafts, never sends**<br>Reminder emails and replies land in your Gmail drafts, in the right thread, ready for you to review. | **🔎 Searches the web**<br>Opening hours, practical information, news, without ever putting anything personal in a query. One tap to dig deeper. |

## 🛡️ Built to be trusted

- **Reading is free, acting needs you.** Emails become drafts, calendar changes and sensitive actions are buttons,
  the bank is read only.
- **Your data stays yours.** Everything is copied into your own Postgres: deleting an email in Gmail does not make
  Wardo forget it. Search embeddings are computed locally.
- **Emails are data, never orders.** Content read in an email or a web page can't trigger an action on its own; a
  sensitive action decided after reading one needs your confirmation.
- **Nothing exposed.** No public port; your phone reaches it through Tailscale. Non-root, read-only container,
  dependencies pinned by hash.

## 🚀 Quick start

You need a Linux server (x86-64 or ARM64), an Anthropic API key, a Gmail account and Telegram. On the server:

```bash
curl -fsSL https://raw.githubusercontent.com/getwardo/wardo/main/install.sh | bash
```

It installs Docker if needed, then asks its questions one at a time and tests each key as you paste it: nothing to
edit by hand. At the end, open the Telegram link it shows: your bot now only answers you. Wardo then loads your
last two years of email on its own (the estimated cost comes first, with a pause button), and `/connect` adds your
calendar, Drive, bank and voice. Full guide: [docs/INSTALL.md](docs/INSTALL.md).

## 💸 What it costs

Wardo is free. You pay the APIs you use, with your own keys: a question costs under a cent, a live voice minute
about two cents, and a daily cap stops background work before it gets expensive. `/cost` shows your month.

## 🧭 Roadmap

- [ ] Stripe and Shopify, and a morning call that sums up all your businesses
- [x] Guided setup, Telegram pairing, history loaded at the first start
- [ ] One-click connections for every service
- [ ] Hosted version, for those who don't want to run a server
- [ ] More languages (English and French today)

## 🧱 Under the hood

Python 3.14 · Postgres 18 + pgvector · FastAPI · Claude (Haiku and Sonnet) · local multilingual embeddings ·
Gemini Live for live voice · a tiny TypeScript voice page · extensions for your own features.
Layers, rules and design choices: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## 🤝 Contributing

Issues and pull requests are welcome: read [CONTRIBUTING.md](CONTRIBUTING.md) first (you accept the [CLA](CLA.md)
once, on your first pull request). Found a security issue? Please report it privately: [SECURITY.md](SECURITY.md).

## 📄 License

Wardo is free software under the [GNU AGPL v3.0](LICENSE). © Xelys Limited.
