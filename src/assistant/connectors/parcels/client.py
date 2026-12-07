"""Parcel tracking: 17TRACK API (aggregator of ~2,000 carriers, free plan with a quota of numbers).

- Tracking numbers: taken from emails by triage (`TopicOp.tracking_number`) and attached to the order follow-up;
  caught up once for the orders already open (regex, then Haiku on the follow-up's notes); or given in conversation
  (track_parcel action). Only the number and the carrier go out.
- Thrifty mode (limited 17TRACK credit): a parcel is registered with 17TRACK (uses credit) only when needed: asked by
  the user (get_parcel_status tool, track_parcel action), the follow-up's expected delivery date passed, or nothing new in
  the follow-up for settings.PARCEL_QUIET_DAYS days. Otherwise the carrier's emails are enough (triage reads them and
  closes the follow-up on delivery). Monthly cap settings.PARCEL_MONTHLY_REGISTER, reserve QUOTA_RESERVE.
- Once registered: checked every settings.PARCEL_EVERY_HOURS (1 h when out for delivery), only while the follow-up is
  open, for at most settings.PARCEL_MAX_DAYS days. No webhook (no public address).
- This connector talks to 17TRACK and keeps the `parcels` table; thrifty mode, messages (out for delivery, delivered,
  stuck...), the get_parcel_status tool and the catch-up of numbers are in features/travel.py.
"""
import logging
import re
from datetime import UTC, datetime

import httpx

from ... import db
from ...llm import costs
from ...settings import settings

log = logging.getLogger(__name__)

API = "https://api.17track.net/track/v2.2"
_http = httpx.Client(timeout=30)

FINAL = {"Delivered", "Expired"}
NUMBER = re.compile(r"^[A-Z0-9]{8,40}$")
# recognised without an LLM: UPU (RR123456789FR), UPS (1Z...), and a number quoted after "suivi / tracking"
PATTERNS = [re.compile(r"\b([A-Z]{2}\d{9}[A-Z]{2})\b"), re.compile(r"\b(1Z[0-9A-Z]{16})\b"),
            re.compile(r"(?:suivi|tracking)\D{0,25}?([A-Z0-9]{10,30})\b", re.I)]


def configured() -> bool:
    return bool(settings.TRACK17_API_KEY)


def clean(number: str | None) -> str | None:
    n = re.sub(r"[\s\-./]", "", (number or "")).upper()
    return n if NUMBER.match(n) and re.search(r"\d", n) else None


def find_numbers(text: str) -> list[str]:
    out = []
    for p in PATTERNS:
        for m in p.finditer(text or ""):
            n = clean(m.group(1))
            if n and n not in out and not n.isalpha():
                out.append(n)
    return out


def add(c, number: str | None, topic_id: int | None = None, carrier: str | None = None,
        asked: bool = False) -> int | None:
    """Stores a tracking number (idempotent). asked = requested by the user: tracked right away.
    Returns the parcel id, None if the number is invalid."""
    n = clean(number)
    if not n:
        return None
    return db.parcels.add(c, n, topic_id=topic_id, carrier=carrier, asked=asked)


def _api(path: str, body, purpose: str = "parcel") -> dict:
    r = _http.post(API + path, json=body, headers={"17token": settings.TRACK17_API_KEY})
    costs.log_count("api:17track", purpose)
    if r.status_code in (401, 403):
        raise RuntimeError("17TRACK: key refused (TRACK17_API_KEY)")
    if r.status_code == 429:
        raise httpx.TransportError("17TRACK: too many requests (429)")
    if r.status_code >= 400:
        raise RuntimeError(f"17TRACK: HTTP {r.status_code} {r.text[:200]}")
    data = r.json()
    if data.get("code") not in (0, None):
        raise RuntimeError(f"17TRACK: code {data.get('code')} {str(data.get('data'))[:200]}")
    return data.get("data") or {}


QUOTA_RESERVE = 10  # numbers kept for direct requests (get_parcel_status, track_parcel)


def quota_left() -> int | None:
    """Numbers that can still be registered with 17TRACK (free read). None if unknown."""
    try:
        return int(_api("/getquota", {}, "quota").get("quota_remain"))
    except Exception as ex:
        log.warning("17TRACK quota: %s", ex)
        return None


def month_registered(c) -> int:
    return db.parcels.month_registered(c)


class QuotaFull(Exception):
    """No room left to register a number (monthly cap or 17TRACK credit). `left`: remaining credit
    (None if unknown). The message is decided by the feature (features/travel.py)."""
    def __init__(self, left: int | None):
        super().__init__(f"17TRACK quota ({left})")
        self.left = left


def register(c, rows: list[dict], purpose: str = "parcel") -> list[dict]:
    """Registers with 17TRACK (quota). Returns the accepted parcels (already registered = accepted). QuotaFull if there
    is no room left (nothing is registered)."""
    room = settings.PARCEL_MONTHLY_REGISTER - month_registered(c)
    left = quota_left()
    if left is not None:  # 17TRACK credit (200 numbers on trial, not renewed): keep a reserve
        room = min(room, left - (0 if purpose == "chat" else QUOTA_RESERVE))
    if room <= 0:
        raise QuotaFull(left)
    rows = rows[:min(room, 40)]
    data = _api("/register", [{"number": r["number"]} for r in rows], purpose)
    ok = {a["number"]: a.get("carrier") for a in data.get("accepted") or []}
    for rej in data.get("rejected") or []:
        err = rej.get("error") or {}
        if err.get("code") == -18019901 or "registered" in str(err.get("message", "")).lower():
            ok[rej["number"]] = None  # already registered: just read it
        else:
            db.parcels.register_failed(c, rej["number"], error=str(err.get("message") or err)[:300])
    for n, code in ok.items():
        db.parcels.registered(c, n, code)
    return [r for r in rows if r["number"] in ok]


def _events(info: dict) -> list[dict]:
    out = []
    for p in (info.get("tracking") or {}).get("providers") or []:
        for ev in p.get("events") or []:
            out.append({"at": ev.get("time_utc") or ev.get("time_iso"), "text": ev.get("description") or "",
                        "where": ev.get("location") or ""})
    # several carriers (e.g. German post then DHL): a single thread, most recent first
    return sorted(out, key=lambda e: _ts(e["at"]), reverse=True)


def _ts(s: str | None) -> datetime:
    try:
        d = datetime.fromisoformat((s or "").replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=UTC)
    except ValueError:
        return datetime.min.replace(tzinfo=UTC)


def parse(item: dict) -> dict:
    """A gettrackinfo answer -> status, sub-status, last event, events (most recent first)."""
    info = item.get("track_info") or {}
    latest = info.get("latest_status") or {}
    ev = info.get("latest_event") or {}
    evs = _events(info)
    at = ev.get("time_utc") or ev.get("time_iso") or (evs[0]["at"] if evs else None)
    try:
        at = datetime.fromisoformat(at.replace("Z", "+00:00")) if at else None
        if at and at.tzinfo is None:
            at = at.replace(tzinfo=UTC)
    except ValueError:
        at = None
    last = " — ".join(x for x in (ev.get("description"), ev.get("location")) if x) or (evs[0]["text"] if evs else None)
    return {"status": latest.get("status") or "NotFound", "sub_status": latest.get("sub_status"),
            "last_event": last, "last_event_at": at, "events": evs[:30], "carrier_code": item.get("carrier")}


def refresh(c, rows: list[dict], purpose: str = "parcel") -> dict[str, dict]:
    if not rows:
        return {}
    data = _api("/gettrackinfo", [{"number": r["number"]} for r in rows], purpose)
    out = {}
    for item in data.get("accepted") or []:
        out[item["number"]] = parse(item)
    return out
