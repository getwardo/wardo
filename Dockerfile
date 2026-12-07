# Front end (voice page, TypeScript): built in a separate stage, on the build machine's architecture (static files,
# the same for every image architecture); only web/dist reaches the final image.
FROM --platform=$BUILDPLATFORM node:26.14.0-slim@sha256:0266f6c9d930c7e62881a56f737231ea23fc02b0e96703da0784a09032f71389 AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --ignore-scripts
COPY web/ ./
RUN npm run build

# Base image pinned by version AND digest (Renovate updates both).
FROM python:3.14.9-slim-trixie@sha256:35caba83af2fe6da9a5d922f9b0156f21d1246a48278c58a08bd253303ba42e8
# Package `assistant` (src/assistant): not installed, found through PYTHONPATH.
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_DISABLE_PIP_VERSION_CHECK=1 PYTHONPATH=/srv/src
WORKDIR /srv
# Every dependency (direct and indirect) with its hash: a package modified on PyPI is refused.
COPY requirements.txt .
RUN pip install --no-cache-dir --require-hashes --only-binary=:all: -r requirements.txt
# Embedding model downloaded at build time (revision and hashes checked): no access to Hugging Face at run time.
COPY src/assistant/__init__.py ./src/assistant/
COPY src/assistant/memory/__init__.py src/assistant/memory/embedmodel.py ./src/assistant/memory/
RUN python -m assistant.memory.embedmodel && chmod -R a+rX /srv/models
ENV HF_HUB_OFFLINE=1
COPY src ./src
COPY --from=web /web/dist/ ./src/assistant/static/
# `wardo` command: shortcut for python -m assistant (e.g. docker compose exec assistant wardo check)
RUN printf '#!/bin/sh\nexec python -m assistant "$@"\n' > /usr/local/bin/wardo && chmod 755 /usr/local/bin/wardo
# /data: files of the instance (attachments, Google token, bank key); a new named volume takes this ownership
RUN useradd -r -u 10001 agent && mkdir -p /data && chown agent /data && chmod 700 /data
USER agent
HEALTHCHECK --interval=60s --start-period=60s CMD ["python", "-m", "assistant", "health"]
CMD ["python", "-m", "assistant", "run"]
