"""HTTP entry point of the brain for the channels other than Telegram (Siri Shortcut, live voice), and bank return.

FastAPI served by uvicorn, in a thread of the service. Listens in the container on
ASK_PORT; published on 127.0.0.1 only (compose) and exposed to the tailnet only by `tailscale serve --https=8443`.

POST /ask   JSON body {"text": "..."} (text field required; or plain text), header Authorization: Bearer <token>
            -> 200 text/plain: the answer to read out (JSON {"answer": ...} if Accept: application/json).
            Question and answer are copied into Telegram, with any buttons.
GET  /voice (+ /voice/app.js, /voice/app.css) -> the voice page (continuous voice conversation, channels/voice.py).
            Opened by /voice in Telegram (Mini App, or single-use link #c=<code>) or by an iOS Shortcut with the
            token in the fragment (#...), never sent to the server by the browser.
POST /voice/open  JSON {"code": ...} or {"init_data": <Telegram Mini App initData>} -> {"token": <pass of the page>}
            (features/voice_access.py: single use, signature of the bot, owner only; refusals counted).
POST /voice/session | /voice/ask | /voice/copy | /voice/log | /voice/end  (Authorization: Bearer <ASSISTANT_VOICE_TOKEN or pass>,
            JSON)
            -> OpenAI Realtime temporary key, question to the brain (voice channel), copy to Telegram, heartbeat (length, subtitles,
            counters), end of call (summary in Telegram).
GET  <page> (+ its files) -> extension pages (extensions.Page: token + Tailscale identity)
            (token in the fragment #..., kept by the browser).
POST <page>/api/<action>  (Authorization: Bearer <the page's token>, JSON) -> Page.api(action, data)
GET  /health, /healthz -> 200 ok (no token, reveals nothing)
GET  /bank/callback?code=...&state=... -> return from the bank after the consent (Enable Banking), or the path of
            BANK_REDIRECT if it uses another one. No token (it is the phone's browser that arrives): protected by the
            single-use state (30 min) and the Tailscale identity.
Everything else: 404 "not found" (no /docs nor /openapi.json).

Security: the real barrier is the token (/ask, /voice/*, compared in constant time) or the single-use state
(/bank/callback). The Tailscale-User-Login header is set by tailscale serve for requests from the tailnet, but a
process of the server that calls 127.0.0.1:8766 directly can write it itself: it is a secondary defence. Refusals
are counted per identity (10/h, then blocking) with a global cap (100/h): someone else on the tailnet (shared VPS)
cannot block the user's access. At most two questions to the brain in parallel. A connection has 15 s to send its
complete request (headers and body), otherwise it is closed (`_Protocol`).
"""
import asyncio
import collections
import hmac
import html
import json
import logging
import os
import threading
import time

import h11
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import Response
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from uvicorn.protocols.http.h11_impl import H11Protocol

from .. import extensions
from ..channels import voice
from ..channels.relay import ask
from ..channels.telegram import owner
from ..channels.telegram.outbox import send
from ..connectors.bank import client as bank
from ..extensions import Page
from ..features import banking, voice_access, where
from ..i18n import t
from ..settings import settings

log = logging.getLogger(__name__)
_STATIC_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "static")  # web/dist, copied at build time
_FILES = {"": ("voice.html", "text/html; charset=utf-8"), "/app.js": ("app.js", "text/javascript; charset=utf-8"),
          "/app.css": ("app.css", "text/css; charset=utf-8")}
STATIC = {f"/voice{suffix}": f for suffix, f in _FILES.items()}  # the voice page
VOICE_ACTIONS = ("session", "ask", "copy", "log", "end")  # voice API: POST /voice/<action>
PAGE_CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self'; "
                 "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
MAX_BODY = 8000
MAX_TEXT = 2000
READ_TIMEOUT = 15  # s to receive a complete request: a slow or silent connection holds nothing for long
# the page only talks to this server and to OpenAI (WebRTC exchange); no third-party script
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; "
       "connect-src 'self' https://api.openai.com wss://generativelanguage.googleapis.com; "
       "media-src 'self' blob: mediastream:; img-src 'self' data:; manifest-src 'self'; base-uri 'none'; "
       "form-action 'none'; frame-ancestors 'none'")

_lock = threading.Lock()
_calls: collections.deque = collections.deque()      # timestamps of accepted questions (one-hour window)
_failures: dict[str, collections.deque] = collections.defaultdict(collections.deque)  # refusals per identity
_all_failures: collections.deque = collections.deque()  # all refusals: global cap (identities forged in a loop)
MAX_FAILURES, MAX_ALL_FAILURES = 10, 100
_busy = threading.Semaphore(2)    # at most two questions in parallel


def _window(q: collections.deque, now: float) -> int:
    while q and now - q[0] > 3600:
        q.popleft()
    return len(q)


def _blocked(who: str, now: float) -> bool:
    with _lock:
        return _window(_failures[who], now) >= MAX_FAILURES or _window(_all_failures, now) >= MAX_ALL_FAILURES


def _refused(who: str, now: float):
    with _lock:
        _failures[who].append(now)
        _all_failures.append(now)


# --- responses --------------------------------------------------------------------------------------------
def _reply(code: int, text: str, as_json: bool = False) -> Response:
    body = (json.dumps({"answer": text}, ensure_ascii=False) if as_json else text).encode()
    ctype = ("application/json" if as_json else "text/plain") + "; charset=utf-8"
    return Response(body, code, headers={"Content-Type": ctype, "Cache-Control": "no-store"})


def _reply_json(code: int, obj: dict) -> Response:
    body = json.dumps(obj, ensure_ascii=False).encode()
    return Response(body, code, headers={"Content-Type": "application/json; charset=utf-8",
                                         "Cache-Control": "no-store"})


def _html(code: int, title: str, text: str) -> Response:
    body = (f"<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
            f"<title>{html.escape(title)}</title><body style='font:18px -apple-system,sans-serif;margin:2em;"
            f"max-width:32em'><h2>{html.escape(title)}</h2><p>{html.escape(text)}</p>").encode()
    return Response(body, code, headers={"Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store",
                                         "Referrer-Policy": "no-referrer"})


# --- checks ---------------------------------------------------------------------------------------------
def _who(request: Request) -> str:
    return (request.headers.get("Tailscale-User-Login") or "").lower() or "-"


def _authorized(request: Request, expected: str, now: float, page_pass: bool = False) -> bool:
    """Token (Authorization: Bearer, compared in constant time; or, with page_pass, a pass of the voice page given by
    /voice/open) AND Tailscale identity; a refusal is counted per identity."""
    user = _who(request)
    auth = request.headers.get("Authorization") or ""
    token = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
    good = bool(token and expected and hmac.compare_digest(token.encode(), expected.encode()))
    if page_pass and not good and expected:
        good = voice_access.valid_pass(token, now)
    if not good or (settings.ASK_TAILSCALE_USER and user != settings.ASK_TAILSCALE_USER):
        _refused(user, now)
        log.warning("%s: access denied (tailscale user %r)", request.url.path, user or "-")
        return False
    return True


async def _body(request: Request, limit: int) -> tuple[int, bytes | None]:
    """(announced size, body); body None if the size is missing, zero or too large (nothing is read)."""
    try:
        size = int(request.headers.get("Content-Length") or 0)
    except ValueError:
        size = 0
    if size <= 0 or size > limit:
        return size, None
    return size, (await asyncio.wait_for(request.body(), READ_TIMEOUT))[:size]


def _json_dict(raw: bytes | None) -> dict | None:
    if raw is None:
        return None
    try:
        data = json.loads(raw.decode("utf-8", "replace"))
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


# --- application -----------------------------------------------------------------------------------------
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


@app.exception_handler(HTTPException)
async def _not_found(request: Request, exc: HTTPException) -> Response:
    """Unknown route (or wrong method): "not found", in JSON for a POST that accepts JSON. The bank return on the
    path of BANK_REDIRECT (read at request time: the settings are not loaded when the routes are declared)."""
    if request.method == "GET" and request.url.path in bank.redirect_paths():
        return await bank_return(request)
    as_json = request.method == "POST" and "application/json" in (request.headers.get("Accept") or "")
    return _reply(404, t("not found"), as_json)


@app.get("/health")
@app.get("/healthz")
async def health() -> Response:
    return _reply(200, "ok")


async def static(request: Request) -> Response:
    """The voice page (no secret in it: the token is in the # fragment, which the browser does not send)."""
    if settings.ASK_TAILSCALE_USER and _who(request) != settings.ASK_TAILSCALE_USER:
        return _reply(401, t("Access denied."))
    name, ctype = STATIC[request.url.path]
    with open(os.path.join(_STATIC_DIR, name), "rb") as f:
        body = f.read()
    return Response(body, 200, headers={"Content-Type": ctype, "Cache-Control": "no-store",
                                        "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff",
                                        "Content-Security-Policy": CSP})


def _page_routes(page: Page) -> None:
    """Routes of an extension page: static files (no secret in them: the token is in the # fragment or the
    browser) and JSON API (the page's token and Tailscale identity, refusals counted like /ask)."""
    paths = {(page.path if name == "index.html" else f"{page.path}/{name}"): (name, ctype)
             for name, ctype in page.files.items()}

    async def static_files(request: Request) -> Response:
        if settings.ASK_TAILSCALE_USER and _who(request) != settings.ASK_TAILSCALE_USER:
            return _reply(401, t("Access denied."))
        name, ctype = paths[request.url.path]
        body = (page.directory / name).read_bytes()
        return Response(body, 200, headers={"Content-Type": ctype, "Cache-Control": "no-store",
                                            "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff",
                                            "Content-Security-Policy": PAGE_CSP})

    async def api(request: Request, action: str) -> Response:
        now = time.time()
        if _blocked(_who(request), now):
            return _reply_json(429, {"error": t("Too many refused attempts: try again in an hour.")})
        if not _authorized(request, page.token(), now):
            return _reply_json(401, {"error": t("Access denied.")})
        _, raw = await _body(request, 64000)
        data = _json_dict(raw if raw is not None else b"{}")
        if data is None:
            return _reply_json(400, {"error": t("Invalid request.")})
        try:
            out = await run_in_threadpool(page.api, action, data)
        except Exception:
            log.exception("%s: %s", page.path, action)
            return _reply_json(500, {"error": t("Server error (details in the logs).")})
        return _reply_json(400 if "error" in out else 200, out)

    for path in paths:
        app.add_api_route(path, static_files, methods=["GET"])
    app.add_api_route(f"{page.path}/api/{{action}}", api, methods=["POST"])


for _page in extensions.collect("pages"):
    _page_routes(_page)


async def bank_return(request: Request) -> Response:
    now = time.time()
    user = _who(request)
    if _blocked(user, now):
        return _html(429, t("Too many attempts"), t("Try again in an hour."))
    if settings.ASK_TAILSCALE_USER and user != settings.ASK_TAILSCALE_USER:
        _refused(user, now)
        log.warning("bank callback: access denied (tailscale user %r)", user or "-")
        return _html(401, t("Access denied"), t("Open this link from your iPhone connected to Tailscale, or paste "
                                                "this page's address back into Telegram."))
    query = request.scope.get("query_string", b"").decode("latin-1")
    target = request.scope.get("raw_path", request.url.path.encode()).decode("latin-1") + (f"?{query}" if query else "")
    try:
        msg = await run_in_threadpool(banking.finish_auth, target)
    except Exception as e:
        log.exception("bank callback")
        msg = t("Failed: {error}", error=type(e).__name__)  # the detail stays in the logs
    ok = msg.startswith("✅")
    if not ok:
        _refused(user, now)
    try:
        await run_in_threadpool(send, msg if ok else t("⚠️ Bank: {message}", message=msg))
    except Exception:
        log.exception("telegram copy of the bank return")
    return _html(200 if ok else 400, t("Bank connected") if ok else t("Bank not connected"),
                 msg.lstrip("✅ ") + (t(" You can close this page.") if ok else ""))


def _voice_call(action: str, data: dict) -> Response:
    """Voice API (session, ask, log, end), once the call is authorized (in a thread)."""
    try:
        if action == "session":
            return _reply_json(200, voice.start())
        sid = int(data.get("session_id") or 0)
        if action == "ask":
            if not _busy.acquire(timeout=30):
                return _reply_json(200, {"answer": t("I'm busy, ask again in a moment.")})
            try:
                return _reply_json(200, {"answer": voice.ask(sid, data.get("question"))})
            finally:
                _busy.release()
        if action == "copy":
            return _reply_json(200, {"answer": voice.copy(sid, data.get("text"))})
        if action in ("log", "end"):
            turns = data.get("turns") if isinstance(data.get("turns"), list) else []
            st = voice.heartbeat(sid, int(data.get("turns_from") or 0), turns, data.get("usage"))
            if action == "end":
                voice.end(sid)
                st["ended"] = True
            return _reply_json(200, st)
    except voice.VoiceError as e:
        return _reply_json(409, {"error": str(e)})
    except (TypeError, ValueError):
        return _reply_json(400, {"error": t("Invalid request.")})
    except Exception:
        log.exception("voice %s", action)
        return _reply_json(500, {"error": t("Server error.")})
    return _reply_json(404, {"error": t("not found")})


def _open_page(request: Request, data: dict, now: float) -> Response:
    """/voice/open: single-use code of /voice (`code`) or Telegram Mini App signature (`init_data`) -> pass of the
    page (Tailscale identity required too). Disabled with the voice (no ASSISTANT_VOICE_TOKEN)."""
    user = _who(request)
    code, init_data = str(data.get("code") or "")[:100], str(data.get("init_data") or "")[:4096]
    ok = settings.VOICE_TOKEN and not (settings.ASK_TAILSCALE_USER and user != settings.ASK_TAILSCALE_USER)
    token = voice_access.open_page(code, init_data, owner.chat_id(), now) if ok else None
    if not token:
        _refused(user, now)
        log.warning("/voice/open: access denied (tailscale user %r, %s)", user, "code" if code else "telegram")
        return _reply_json(401, {"error": t("Link expired or already used: type /voice again.")})
    return _reply_json(200, {"token": token})


async def voice_route(request: Request, name: str) -> Response:
    """JSON in, JSON out; ASSISTANT_VOICE_TOKEN token (distinct from Siri's) or pass of /voice/open, and Tailscale
    identity."""
    now = time.time()
    if _blocked(_who(request), now):
        return _reply_json(429, {"error": t("Too many refused attempts: try again in an hour.")})
    if name == "open":
        _, raw = await _body(request, 8000)
        data = _json_dict(raw)
        return _open_page(request, data, now) if data is not None else _reply_json(400, {"error": t("Invalid request.")})
    if not _authorized(request, settings.VOICE_TOKEN, now, page_pass=True):
        return _reply_json(401, {"error": t("Access denied.")})
    _, raw = await _body(request, 64000)
    data = _json_dict(raw)
    if data is None:
        return _reply_json(400, {"error": t("Invalid request.")})
    return await run_in_threadpool(_voice_call, name if name in VOICE_ACTIONS else "", data)


for _path in STATIC:
    app.add_api_route(_path, static, methods=["GET"])
app.add_api_route("/voice/{name:path}", voice_route, methods=["POST"])
app.add_api_route(bank.CALLBACK_PATH, bank_return, methods=["GET"])


def _ask(text: str) -> tuple[int, str]:
    if not _busy.acquire(timeout=30):
        return 503, t("I'm busy, try again in a moment.")
    try:
        return 200, ask(text, channel="siri")
    finally:
        _busy.release()


@app.post("/ask")
async def ask_route(request: Request) -> Response:
    as_json = "application/json" in (request.headers.get("Accept") or "")
    now = time.time()
    if _blocked(_who(request), now):
        return _reply(429, t("Too many refused attempts: try again in an hour."), as_json)
    if not _authorized(request, settings.ASK_TOKEN, now):
        return _reply(401, t("Access denied."), as_json)
    size, body = await _body(request, MAX_BODY)
    if body is None:
        return _reply(400, t("Empty or too long question."), as_json)
    raw = body.decode("utf-8", "replace")
    data: object
    try:
        data = json.loads(raw)
        text = (data.get("text") or "") if isinstance(data, dict) else (data if isinstance(data, str) else "")
    except ValueError:
        data, text = None, raw
    text = " ".join(str(text).split())[:MAX_TEXT]
    if isinstance(data, dict) and isinstance(data.get("tz"), str) and len(data["tz"]) < 64:
        try:  # the iPhone's time zone (Shortcut: current date in the "VV" format): location while travelling
            city = data.get("city")
            await run_in_threadpool(where.report, data["tz"].strip(), (city or None) if isinstance(city, str) else None)
        except Exception:
            log.exception("time zone sent by the Shortcut")
    if not text:
        # shape of the body only (keys, types, lengths), never its content
        shape = ({k: f"{type(v).__name__}:{len(v) if isinstance(v, str) else '-'}" for k, v in data.items()}
                 if isinstance(data, dict) else type(data).__name__)
        log.warning("/ask: empty question (body %s bytes, %s, %s)", size, request.headers.get("Content-Type"), shape)
        return _reply(400, t("I didn't receive a question."), as_json)
    with _lock:
        if _window(_calls, now) >= settings.ASK_PER_HOUR:
            return _reply(429, t("You asked me a lot of questions this hour: try again a bit later."), as_json)
        _calls.append(now)
    code, answer = await run_in_threadpool(_ask, text)
    return _reply(code, answer, as_json)


# --- server ------------------------------------------------------------------------------------------------
class _Protocol(H11Protocol):
    """HTTP/1.1 (h11) with a deadline to receive each request in full (headers and body): READ_TIMEOUT after
    the connection opens, then after each response. The processing itself (brain: often 10 s and more)
    is not bounded. uvicorn has no timeout for headers."""
    _deadline: asyncio.TimerHandle | None = None

    def connection_made(self, transport) -> None:
        super().connection_made(transport)
        self._arm()

    def on_response_complete(self) -> None:
        super().on_response_complete()
        self._arm()

    def connection_lost(self, exc: Exception | None) -> None:
        if self._deadline is not None:
            self._deadline.cancel()
        super().connection_lost(exc)

    def _arm(self) -> None:
        if self._deadline is not None:
            self._deadline.cancel()
        self._deadline = self.loop.call_later(READ_TIMEOUT, self._expire)

    def _expire(self) -> None:
        if self.conn.their_state is not h11.DONE and not self.transport.is_closing():
            self.transport.close()


def config(port: int | None = None) -> uvicorn.Config:
    return uvicorn.Config(app, host="0.0.0.0", port=settings.ASK_PORT if port is None else port, http=_Protocol,
                          lifespan="off", access_log=False, server_header=False, log_config=None,
                          timeout_keep_alive=5)


def serve():
    """Blocking (the service's "api" thread): signals left to the main thread (scheduler)."""
    log.info("/ask entry point on port %s", settings.ASK_PORT)
    uvicorn.Server(config()).run()
