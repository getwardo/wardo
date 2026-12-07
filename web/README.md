# Voice page (`/voice`) in TypeScript

Continuous voice conversation with the assistant (see `../docs/ARCHITECTURE.md`): the browser talks over WebRTC
directly to OpenAI Realtime with an ephemeral key requested from the server (`src/assistant/channels/voice.py`); the
Claude brain answers through the `ask_assistant` tool. No framework, no runtime dependency: TypeScript and Vite
are only used to build.

## Build

You do not need Node to run the assistant: the Docker image builds the page in its `web` stage (`../Dockerfile`)
and only `web/dist` reaches the final image.

To work on the page, build it locally from this directory:

```bash
npm ci && npm run build
```

or, without a local Node, in the same pinned container as the `web` stage of the Dockerfile:

```bash
docker run --rm -v "$PWD":/w -w /w \
  node:26.14.0-slim@sha256:0266f6c9d930c7e62881a56f737231ea23fc02b0e96703da0784a09032f71389 \
  sh -c 'npm ci && npm run build'
```

- `npm run typecheck`: type checking only (`tsc --noEmit`, strict mode).
- `npm run build`: type checking then `vite build` → `dist/`.

Output (fixed names, no hash, to keep the URLs and the server's `'self'` CSP):

| File | URL served by `src/assistant/web/app.py` |
|---|---|
| `dist/voice.html` | `/voice` |
| `dist/app.js` | `/voice/app.js` (ES module) |
| `dist/app.css` | `/voice/app.css` (not minified: same as the source) |

Nothing inline in the HTML (no script, no style): the server's CSP forbids it.

## Language

UI texts are written in English in the code and go through `t()` (`src/i18n.ts`). The `FR` dictionary is used when
the browser language starts with `fr`. Tool names, JSON keys and URLs (`/voice/...`) are a contract with the server and
are never translated.

## Structure

| File | Role |
|---|---|
| `voice.html` | Page (Vite entry point) |
| `src/voice.css` | Styles |
| `src/main.ts` | Startup: token, button, page left or hidden |
| `src/i18n.ts` | `t()` and the French dictionary |
| `src/token.ts` | Token read from the `#`, removed from the address bar, kept in `sessionStorage` |
| `src/server.ts` | Contract with the server (`/voice/session`, `/voice/ask`, `/voice/log`, `/voice/end`) and `api()` |
| `src/realtime.ts` | `oai-events` channel events (OpenAI Realtime) used by the page |
| `src/link.ts` | WebRTC connection and data channel |
| `src/call.ts` | Call flow: opening, events, heartbeats (15 s), limits, hang-up |
| `src/tools.ts` | Bridge to the `ask_assistant` and `hang_up` tools |
| `src/journal.ts` | Subtitles: display and batched upload to the server |
| `src/usage.ts` | Token and second counters sent with every heartbeat |
| `src/ui.ts` | Page elements, state, button, subtitles, clock |
| `src/wakelock.ts` | Keeps the screen on during the call |
