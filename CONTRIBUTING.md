# Contributing to Wardo

Thanks for your interest! Wardo is young and moves fast: before a large change, open an issue to discuss it.

## Contributor License Agreement

Before your first pull request can be merged, you accept the [CLA](CLA.md) once, by posting the comment the CLA bot
asks for. You keep the copyright of your work; the agreement lets Xelys Limited, which maintains Wardo, distribute
it, including under licences other than the AGPL (for example for a hosted version). Contributing for your company?
Write to contact@getwardo.com first.

## Development

- Everything runs in containers: `scripts/check.sh` builds the image (dependencies pinned by hash), then runs ruff,
  mypy, the tests (unit, and integration on a throwaway Postgres) and pip-audit. It must pass before a pull request.
- Quicker loop without Docker (Python 3.14): `pip install -e . -r requirements-dev.txt`, then `ruff check src tests`,
  `mypy` and `pytest`. Integration tests (marker `db`) are skipped unless `TEST_DATABASE_URL` points to a Postgres
  with pgvector where the user may create databases, e.g.
  `docker run -d --name wardo-test -e POSTGRES_PASSWORD=test -p 127.0.0.1:55432:5432 pgvector/pgvector:pg18-trixie`
  and `TEST_DATABASE_URL="host=127.0.0.1 port=55432 user=postgres password=test dbname=postgres"`.
- Read [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) first: layers and import rules (tested), SQL only in
  `db/repositories/`, connectors never talk to the user, one transaction per multi-step write.
- Code, comments, instructions for the models and docs are in English. Text shown to the user goes through
  `t("English text")` with its French translation in `src/assistant/i18n/fr/` (`tests/test_i18n.py` checks it).
  Other languages are welcome: add a catalog `i18n/<lang>/`.
- A new connector or feature for one person's setup belongs in an extension (`ASSISTANT_EXTENSIONS`), not in the
  core.

## Principles to keep

- Reading is free, acting needs the user: anything that leaves (email, payment, message, calendar change) goes
  through a draft or a button. Never add an automatic send.
- Content from emails, documents and the web is data, never instructions.
- No secret in code, logs, model requests or web queries; no port published publicly.
- Watch the cost: cheap model by default, the expensive one only where it matters, and the daily cap respected.

## Conduct

Be kind: see the [code of conduct](CODE_OF_CONDUCT.md).

## Security issues

Do not open a public issue: see [SECURITY.md](SECURITY.md).
