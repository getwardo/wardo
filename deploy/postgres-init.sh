#!/bin/sh
# First start of the Postgres container only (docker-entrypoint-initdb.d): the assistant's role and database, and the
# pgvector extension. The role owns its database but is not a superuser; `vector` is not a "trusted" extension, so
# it is created here, once, by the superuser.
set -eu
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres \
  -v name="$ASSISTANT_DB_NAME" -v user="$ASSISTANT_DB_USER" -v pass="$ASSISTANT_DB_PASSWORD" <<'SQL'
CREATE ROLE :"user" LOGIN PASSWORD :'pass';
CREATE DATABASE :"name" OWNER :"user";
\connect :"name"
CREATE EXTENSION vector;
SQL
