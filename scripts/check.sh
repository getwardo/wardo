#!/usr/bin/env bash
# The assistant's checks, exactly as in CI (which calls this script): image build (dependencies and model checked by
# hash), ruff, mypy, tests (unit, and integration on a throwaway Postgres), known vulnerabilities of the
# dependencies (pip-audit). No paid call, no running container touched: the check image has its own name (never a
# `:local` image built by compose for production), and the test database is a throwaway Postgres on a docker network
# of its own, with no published port, removed at the end.
# Usage: scripts/check.sh   (IMAGE=... to change the name of the check image)
set -euo pipefail
cd "$(dirname "$0")/.."
image=${IMAGE:-assistant-ci}
if [[ "$image" == *:local ]]; then
  echo "IMAGE must not be a production image (*:local)" >&2
  exit 1
fi
# Postgres for the integration tests: pgvector image (as in production), pinned
# by version and digest; the tests create the extension as superuser
pg_image=pgvector/pgvector:pg18-trixie@sha256:ab49524d18df7200b74ac9a475e1db6297fc1eb57da4c214c63d10ecc4b754fa
net=assistant-check-$$
pg=assistant-check-pg-$$

cleanup() {
  docker rm -f "$pg" > /dev/null 2>&1 || true
  docker network rm "$net" > /dev/null 2>&1 || true
}
trap cleanup EXIT

docker build -t "$image" .

docker network create "$net" > /dev/null
docker run -d --name "$pg" --network "$net" -e POSTGRES_PASSWORD=test "$pg_image" > /dev/null
# ready when it listens on TCP (during initialisation, the temporary server only listens on the local socket)
for _ in $(seq 60); do
  docker exec "$pg" pg_isready -q -h 127.0.0.1 -U postgres && break
  sleep 1
done
docker exec "$pg" pg_isready -q -h 127.0.0.1 -U postgres

# tools (pinned versions: requirements-dev.txt) installed in a throwaway container, never in the image
docker run --rm -u root -v "$PWD:/w:ro" -w /w --network "$net" \
  -e TEST_DATABASE_URL="host=$pg user=postgres password=test dbname=postgres" --entrypoint sh "$image" -c '
  set -e
  pip install -q --root-user-action=ignore -r requirements-dev.txt
  echo "== ruff"; ruff check --no-cache src tests
  echo "== mypy"; mypy
  # tests on the code of the image (with the built front end), not on the mounted copy; integration (marker db) included
  echo "== tests"; python -m pytest -q tests -o pythonpath=/srv/src
  echo "== pip-audit"; pip-audit --strict --disable-pip --require-hashes -r requirements.txt'

# return relay of the authorizations (relay/worker.js, Cloudflare Worker): tested under Node with an in-memory store,
# same Node image as the front end (Dockerfile)
node_image=$(sed -n 's/^FROM --platform=\$BUILDPLATFORM \(node:[^ ]*\) AS web$/\1/p' Dockerfile)
echo "== relay"
docker run --rm -v "$PWD/relay:/r:ro" -w /r "$node_image" node worker.test.mjs
