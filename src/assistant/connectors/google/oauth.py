"""Google (Calendar and Drive): OAuth authorization from Telegram, access token and API calls.

Shared by the gcal and gdrive connectors (one token, scopes of both). Token: refresh token in
settings.GOOGLE_TOKEN_FILE (600, uid 10001, encrypted backup by restic). OAuth client (“desktop app” type):
GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET. Revocation: myaccount.google.com/permissions.
"""
import base64
import hashlib
import json
import os
import secrets
import threading
import time as _time
from datetime import datetime
from urllib.parse import parse_qs, quote, urlencode, urlparse

import httpx

from ... import db
from ...i18n import t
from ...settings import settings

REDIRECT = "http://127.0.0.1:8765/"  # loopback: the page does not load, the address is pasted into Telegram
SCOPE_DRIVE = "https://www.googleapis.com/auth/drive.readonly"
SCOPES = ("https://www.googleapis.com/auth/calendar.events https://www.googleapis.com/auth/calendar.calendarlist.readonly "
          + SCOPE_DRIVE)
CALENDAR_API = "https://www.googleapis.com/calendar/v3"

_http = httpx.Client(timeout=60)
_lock = threading.Lock()
_access: tuple[str, float] | None = None


class Revoked(RuntimeError):
    """Authorization withdrawn or expired: /google must be run again."""


def configured() -> bool:
    return bool(settings.GOOGLE_CLIENT_ID and settings.GOOGLE_CLIENT_SECRET)


def _token() -> dict | None:
    try:
        with open(settings.GOOGLE_TOKEN_FILE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def connected() -> bool:
    return configured() and _token() is not None


def has_scope(scope: str) -> bool:
    """Right granted by the current token (a token granted before Drive was enabled only covers the calendar)."""
    tok = _token() if configured() else None
    return bool(tok) and scope in tok.get("scope", "").split()


# --- authorization --------------------------------------------------------------------------
def auth_url() -> str:
    state, verifier = secrets.token_urlsafe(16), secrets.token_urlsafe(48)
    with db.conn() as c:
        db.sync_state.put(c, "google", key="oauth_pending", value=json.dumps({"state": state, "verifier": verifier, "at": _time.time()}))
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode({
        "client_id": settings.GOOGLE_CLIENT_ID, "redirect_uri": REDIRECT, "response_type": "code", "scope": SCOPES,
        "access_type": "offline", "prompt": "consent", "state": state,
        "code_challenge": challenge, "code_challenge_method": "S256",
    }, quote_via=quote)


def looks_like_redirect(text: str) -> bool:
    return "127.0.0.1:8765" in text and "state=" in text


def finish_auth(text: str) -> str:
    """Receives the return address pasted by the user; returns the result message."""
    global _access
    q = parse_qs(urlparse(text.strip().split()[0]).query)
    with db.tx() as c:
        pending = json.loads(db.sync_state.get(c, "google", key="oauth_pending", default="{}"))
        if not pending or q.get("state", [""])[0] != pending["state"] or _time.time() - pending["at"] > 1800:
            return t("Unknown or expired authorization link: run /google again.")
        db.sync_state.delete(c, "google", key="oauth_pending")
    if "error" in q:
        return t("Authorization refused by Google ({error}).", error=q["error"][0])
    r = _http.post("https://oauth2.googleapis.com/token", data={
        "code": q.get("code", [""])[0], "client_id": settings.GOOGLE_CLIENT_ID, "client_secret": settings.GOOGLE_CLIENT_SECRET,
        "redirect_uri": REDIRECT, "grant_type": "authorization_code", "code_verifier": pending["verifier"],
    })
    data = r.json()
    if r.status_code != 200 or "refresh_token" not in data:
        return t("Authorization failed: {error}", error=data.get("error_description") or data.get("error") or r.status_code)
    granted = set(data.get("scope", "").split())
    if not set(SCOPES.split()) <= granted:
        return t("Some permissions are missing: tick all the boxes (calendars, events and Google Drive), "
                 "then run /google again.")
    tmp = settings.GOOGLE_TOKEN_FILE + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"refresh_token": data["refresh_token"], "scope": data["scope"], "at": datetime.now().isoformat()}, f)
    os.replace(tmp, settings.GOOGLE_TOKEN_FILE)
    _access = (data["access_token"], _time.time() + data.get("expires_in", 3600) - 120)
    with db.conn() as c:
        db.sync_state.delete(c, "google", key="revoked")
        imported = db.sync_state.get(c, "gcal", key="imported_at") is not None
    if imported:  # reconnection: the sync resumes where it was, nothing is imported again
        return t("✅ Google reconnected (Calendar, and Drive read only). Your calendar is already imported: "
                 "nothing is done again.")
    return t("✅ Google connected (Calendar, and Drive read only). I'm importing your calendars (2 years of history, "
             "13 months ahead): I'll let you know when it's done.")


def access_token() -> str:
    global _access
    with _lock:
        if _access and _access[1] > _time.time():
            return _access[0]
        tok = _token()
        if not tok:
            raise Revoked("Google Calendar not connected")
        r = _http.post("https://oauth2.googleapis.com/token", data={
            "client_id": settings.GOOGLE_CLIENT_ID, "client_secret": settings.GOOGLE_CLIENT_SECRET,
            "refresh_token": tok["refresh_token"], "grant_type": "refresh_token"})
        data = r.json()
        if r.status_code in (400, 401) and data.get("error") in ("invalid_grant", "unauthorized_client", "invalid_client"):
            raise Revoked(data.get("error_description") or data["error"])
        r.raise_for_status()
        _access = (data["access_token"], _time.time() + data.get("expires_in", 3600) - 120)
        return _access[0]


def api(method: str, path: str, params=None, body=None, base: str = CALENDAR_API) -> dict:
    global _access
    for attempt in range(2):
        r = _http.request(method, base + path, params=params, json=body,
                          headers={"Authorization": f"Bearer {access_token()}"})
        if r.status_code == 401 and attempt == 0:
            _access = None
            continue
        if r.status_code == 204:
            return {}
        if r.status_code >= 400:
            raise GoogleError(r.status_code, r.text[:500])
        return r.json()
    raise GoogleError(401, "token refused")


class GoogleError(RuntimeError):
    def __init__(self, status: int, text: str):
        super().__init__(f"Google {status}: {text}")
        self.status = status
