"""Live flight status: FlightAware AeroAPI ("Personal" plan, billed per request, ~0.5 ct).

- Flight number: taken from the email by triage (`events.flight_no`), else from the title ("Flight AF1234 …").
- Monitoring (5 min loop) of the flights taken from emails: every 6 h from 26 h before departure, every 30 min in the
  last 6 h, until take-off. Only the number and the date go out (nothing about the user).
- Changes reported (Alert, message decided by features/travel.py): cancellation, diversion, delay >=
  settings.FLIGHT_DELAY_MIN (then if it moves by 15 min, or is back on time), gate assigned or changed, terminal
  changed, schedule different from the booking; `soon` = within 3 h before departure.
- Monthly cap (settings.FLIGHT_MONTHLY_CALLS); daily circuit breaker for monitoring (not for a question).
- On demand: get_flight_status tool; status line added to departure reminders (eve, 3 h before).
"""
import logging
import re
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import httpx

from ... import db
from ...i18n import t
from ...llm import costs, tasks
from ...settings import settings
from ..base import Alert, Emit

log = logging.getLogger(__name__)

API = "https://aeroapi.flightaware.com/aeroapi"
# airline IATA code (2 characters: letters, or letter + digit: U2, W6, 3K) + 1 to 4 digits
IDENT = re.compile(r"\b([A-Z][A-Z0-9]|[0-9][A-Z])\s?0*(\d{1,4})[A-Z]?\b")
_http = httpx.Client(timeout=20)


class QuotaExceeded(RuntimeError):
    pass


def configured() -> bool:
    return bool(settings.FLIGHTAWARE_API_KEY)


def normalize(s: str | None) -> str | None:
    """"AF 1234", "af1234", "A3 0613" -> "AF1234", "A3613"; None if it is not a flight number."""
    if not s:
        return None
    m = IDENT.fullmatch(s.strip().upper().replace("-", " ")) or IDENT.fullmatch(s.strip().upper().replace(" ", ""))
    return f"{m.group(1)}{m.group(2)}" if m else None


def ident_of(e: dict) -> str | None:
    if e.get("kind") != "flight":
        return None
    if e.get("flight_no"):
        return e["flight_no"]
    m = IDENT.search((e.get("title") or "").upper())
    return f"{m.group(1)}{m.group(2)}" if m else None


def month_calls(c) -> int:
    return db.usage.month_calls(c, "api:flightaware")


def _api(path: str, params: dict, purpose: str) -> dict:
    with db.conn() as c:
        if month_calls(c) >= settings.FLIGHT_MONTHLY_CALLS:
            # shown to the user (quota message, get_flight_status)
            raise QuotaExceeded(t("cap of {cap} FlightAware requests this month (FLIGHT_MONTHLY_CALLS)",
                                  cap=settings.FLIGHT_MONTHLY_CALLS))
    r = _http.get(API + path, params=params, headers={"x-apikey": settings.FLIGHTAWARE_API_KEY})
    costs.log_count("api:flightaware", purpose)
    if r.status_code in (401, 403):
        raise RuntimeError("FlightAware: key refused (FLIGHTAWARE_API_KEY)")
    if r.status_code == 404:
        return {"flights": []}
    if r.status_code == 429:
        raise httpx.TransportError("FlightAware: too many requests (429)")
    if r.status_code >= 400:
        raise RuntimeError(f"FlightAware: HTTP {r.status_code} {r.text[:200]}")
    return r.json()


def _ts(s: str | None) -> datetime | None:
    return datetime.fromisoformat(s.replace("Z", "+00:00")) if s else None


def _tz(airport: dict | None) -> ZoneInfo:
    try:
        return ZoneInfo((airport or {}).get("timezone") or settings.TZ.key)
    except Exception:
        return settings.TZ


def simplify(f: dict) -> dict:
    """Useful fields of a FlightAware flight (times in ISO UTC)."""
    o, d = f.get("origin") or {}, f.get("destination") or {}
    keep = ("scheduled_out", "estimated_out", "actual_out", "scheduled_off", "estimated_off", "actual_off",
            "scheduled_in", "estimated_in", "actual_in", "scheduled_on", "estimated_on", "actual_on",
            "gate_origin", "terminal_origin", "gate_destination", "terminal_destination", "baggage_claim",
            "cancelled", "diverted", "status", "departure_delay", "arrival_delay", "ident_iata", "ident")
    out = {k: f.get(k) for k in keep}
    out["origin"] = {k: o.get(k) for k in ("code_iata", "code", "name", "city", "timezone")}
    out["destination"] = {k: d.get(k) for k in ("code_iata", "code", "name", "city", "timezone")}
    return out


def pick(flights: list[dict], dep: datetime | None) -> dict | None:
    """The flight of the wanted day: scheduled departure closest to the booking time."""
    flights = [f for f in flights if f.get("scheduled_out") or f.get("scheduled_off")]
    if not flights:
        return None
    if dep is None:
        now = datetime.now(UTC)
        future = [f for f in flights if _ts(f.get("scheduled_out") or f.get("scheduled_off")) > now - timedelta(hours=6)]
        flights = future or flights
        return min(flights, key=lambda f: abs(_ts(f.get("scheduled_out") or f.get("scheduled_off")) - now))
    return min(flights, key=lambda f: abs(_ts(f.get("scheduled_out") or f.get("scheduled_off")) - dep))


def fetch(ident: str, dep: datetime | None, day: date | None = None, purpose: str = "flights") -> dict | None:
    """Status of flight `ident` departing around `dep` (or on day `day`). AeroAPI: from -10 days to +2 days."""
    ref = dep or (datetime.combine(day, datetime.min.time(), tzinfo=settings.TZ) + timedelta(hours=12) if day else None)
    params = {}
    if ref:
        params = {"start": (ref - timedelta(hours=18)).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
                  "end": (ref + timedelta(hours=18)).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")}
    data = _api(f"/flights/{ident}", params, purpose)
    f = pick(data.get("flights") or [], dep)
    return simplify(f) if f else None


def _dep(d: dict) -> tuple[datetime | None, datetime | None]:
    """(scheduled departure, estimated/actual departure), absolute time (gate: out, else runway: off)."""
    sched = _ts(d.get("scheduled_out") or d.get("scheduled_off"))
    est = _ts(d.get("actual_out") or d.get("estimated_out") or d.get("actual_off") or d.get("estimated_off"))
    return sched, est or sched


def delay_min(d: dict) -> int:
    sched, est = _dep(d)
    if sched and est:
        return round((est - sched).total_seconds() / 60)
    return round((d.get("departure_delay") or 0) / 60)


def fmt(d: dict) -> str:
    """A readable line: route, state, local times, terminal and gate (shown to the user)."""
    o, a = d["origin"], d["destination"]
    zo, za = _tz(o), _tz(a)
    name = d.get("ident_iata") or d.get("ident") or "?"
    route = f"{o.get('city') or o.get('code_iata') or '?'} → {a.get('city') or a.get('code_iata') or '?'}"
    sched, est = _dep(d)
    parts = [f"✈️ {name} {route}"]
    if d.get("cancelled"):
        parts.append(t("❌ CANCELLED"))
    elif d.get("diverted"):
        parts.append(t("↪️ diverted"))
    lag = delay_min(d)
    if sched and not d.get("cancelled"):
        took_off = d.get("actual_off") or d.get("actual_out")
        if lag >= 5:
            parts.append(t("{what} {hour} instead of {planned} (delay {lag} min)",
                           what=t("left") if took_off else t("departure"), hour=f"{est.astimezone(zo):%H:%M}",
                           planned=f"{sched.astimezone(zo):%H:%M}", lag=lag))
        else:
            what = t("left at") if took_off else t("departure on time,")
            parts.append(f"{what} {(est or sched).astimezone(zo):%d/%m %H:%M}")
    where = ", ".join(x for x in (t("terminal {terminal}", terminal=d["terminal_origin"]) if d.get("terminal_origin")
                                  else "",
                                  t("gate {gate}", gate=d["gate_origin"]) if d.get("gate_origin") else "") if x)
    if where:
        parts.append(where)
    arr = _ts(d.get("actual_in") or d.get("estimated_in") or d.get("scheduled_in") or d.get("estimated_on")
             or d.get("scheduled_on"))
    if arr and not d.get("cancelled"):
        landed = t("landed") if d.get("actual_in") or d.get("actual_on") else t("expected arrival")
        parts.append(t("{what} {hour} (local time)", what=landed, hour=f"{arr.astimezone(za):%H:%M}")
                     + (t(", belt {belt}", belt=d["baggage_claim"]) if d.get("baggage_claim") else ""))
    if d.get("status"):
        parts.append(t("FlightAware: {status}", status=d["status"]))
    return " · ".join(parts)


def changes(d: dict, alerted: dict, booked: datetime | None, now: datetime) -> tuple[list[str], dict]:
    """What deserves a message since the last alert; returns (lines, new reported state). Lines shown to the user."""
    st, out = dict(alerted), []
    if d.get("cancelled"):
        if not st.get("cancelled"):
            out.append(t("❌ Flight cancelled (according to FlightAware). Check your emails / the airline's app for the "
                         "rebooking."))
            st["cancelled"] = True
        return out, st
    if d.get("diverted") and not st.get("diverted"):
        out.append(t("↪️ Flight diverted."))
        st["diverted"] = True
    sched, est = _dep(d)
    if booked and sched and not st.get("sched_checked"):
        st["sched_checked"] = True
        gap = round((sched - booked).total_seconds() / 60)
        if abs(gap) >= 30:
            out.append(t("⚠️ The flight's schedule ({scheduled}) differs from your booking ({booked}): schedule "
                         "changed?", scheduled=f"{sched.astimezone(_tz(d['origin'])):%d/%m %H:%M}",
                         booked=f"{booked.astimezone(_tz(d['origin'])):%d/%m %H:%M}"))
    took_off = d.get("actual_off") or d.get("actual_out")
    lag = delay_min(d)
    last = st.get("delay", 0)
    if not took_off:
        if lag >= settings.FLIGHT_DELAY_MIN and abs(lag - last) >= 15:
            out.append(t("⏱ Delay of {lag} min: estimated departure {hour}.", lag=lag,
                         hour=f"{est.astimezone(_tz(d['origin'])):%H:%M}"))
            st["delay"] = lag
        elif last >= settings.FLIGHT_DELAY_MIN and lag < 10:
            out.append(t("✅ Back on time."))
            st["delay"] = 0
    gate, term = d.get("gate_origin"), d.get("terminal_origin")
    if gate and gate != st.get("gate") and not took_off:
        out.append(t("🚪 Gate {gate}", gate=gate) + (t(" (terminal {terminal})", terminal=term) if term else "")
                   + (t(" — changed, before: {gate}", gate=st["gate"]) if st.get("gate") else ""))
        st["gate"] = gate
    if term and st.get("terminal") and term != st["terminal"] and not took_off:
        out.append(t("🏢 Terminal change: {terminal} (before: {before}).", terminal=term, before=st["terminal"]))
    if term:
        st["terminal"] = term
    return out, st


def _booked(e: dict) -> datetime | None:
    if not e.get("has_time"):
        return None
    return e["starts_at"].replace(tzinfo=ZoneInfo(e.get("tz") or settings.TZ.key))


def _interval(dep: datetime, now: datetime) -> timedelta | None:
    """Next check; None = stop following."""
    if now < dep - timedelta(hours=26):
        return dep - timedelta(hours=26) - now
    if now < dep - timedelta(hours=6):
        return min(timedelta(hours=6), dep - timedelta(hours=6) - now + timedelta(minutes=1))
    if now < dep + timedelta(hours=3):
        return timedelta(minutes=30)
    return None


def poll(emit: Emit, now: datetime | None = None) -> int:
    """Monitoring of the flights taken from emails: ('flights', 'change') per flight where something deserves a
    message, ('flights', 'quota') at the monthly cap. Returns the number of changes reported."""
    if not configured():
        return 0
    now = now or datetime.now(UTC)
    sent = 0
    with db.conn() as c:
        rows = db.flights.upcoming_with_status(c, start=(now - timedelta(days=1)).replace(tzinfo=None),
                                               end=(now + timedelta(days=2)).replace(tzinfo=None))
    for e in rows:
        ident = ident_of(e)
        booked = _booked(e)
        if not ident or not booked:
            continue
        dep = booked
        if e["s_data"] and e["s_ident"] == ident:
            dep = _dep(e["s_data"])[1] or booked
        step = _interval(dep, now)
        if step is None or (e["s_next"] and e["s_next"] > now and e["s_ident"] == ident):
            continue
        if now < dep - timedelta(hours=26):  # too early: FlightAware only knows the flight ~2 days before
            continue
        try:
            costs.check_budget("flights")
            d = fetch(ident, booked)
        except QuotaExceeded as ex:
            emit(Alert("flights", "quota", {"text": str(ex)}))
            return sent
        except costs.BudgetExceeded:
            raise
        except Exception as ex:  # outage or refusal: retry in 30 min, the other flights go on
            log.warning("flight %s: %s", ident, ex)
            with db.conn() as c:
                db.flights.save_error(c, e["id"], ident=ident, next_at=now + timedelta(minutes=30), error=str(ex)[:300])
            continue
        alerted = (e["s_alerted"] or {}) if e["s_ident"] == ident else {}
        lines, st = (changes(d, alerted, booked, now) if d else ([], alerted))
        if d is None and not alerted.get("not_found"):
            st = {**alerted, "not_found": True}
            log.info("flight %s not found at FlightAware", ident)
        new_dep = (_dep(d)[1] if d else None) or booked
        step = _interval(new_dep, now) or timedelta(hours=6)
        with db.conn() as c:
            db.flights.save(c, e["id"], ident=ident, data_json=tasks.dumps(d) if d else None, checked_at=now,
                            next_at=now + step, alerted_json=tasks.dumps(st))
        if lines and d:
            emit(Alert("flights", "change", {"title": e["title"], "lines": lines, "status": fmt(d),
                                             "soon": new_dep - now < timedelta(hours=3)}))
            sent += 1
    return sent


def status_line(e: dict, max_age: timedelta = timedelta(minutes=30)) -> str | None:
    """Up-to-date status for a departure reminder (cached status if recent). None if unavailable."""
    if not configured():
        return None
    ident, booked = ident_of(e), _booked(e)
    if not ident or not booked or booked - datetime.now(UTC) > timedelta(hours=46):
        return None
    with db.conn() as c:
        s = db.flights.get(c, e["id"])
    if s and s["ident"] == ident and s["data"] and s["checked_at"] and \
            datetime.now(UTC) - s["checked_at"] < max_age:
        return fmt(s["data"])
    try:
        d = fetch(ident, booked, purpose="reminder")
    except Exception as ex:
        log.warning("status of flight %s for the reminder: %s", ident, ex)
        return None
    if not d:
        return None
    with db.conn() as c:  # leaves the alerts already sent untouched
        db.flights.save_data(c, e["id"], ident=ident, data_json=tasks.dumps(d))
    return fmt(d)


def ask(numero: str, jour: str | None) -> str:
    """get_flight_status tool (answer read by the model)."""
    ident = normalize(numero)
    if not ident:
        return f"“{numero}” is not a flight number (airline IATA code + digits, e.g. AF1234)."
    if not configured():
        return "Flight status not configured (FLIGHTAWARE_API_KEY missing): I can't check it live."
    day = None
    if jour:
        try:
            day = date.fromisoformat(jour)
        except ValueError:
            return "Unreadable date: YYYY-MM-DD."
    booked = None
    with db.conn() as c:  # a flight from their bookings: exact departure time
        for e in db.events.recent_flights(c):
            if ident_of(e) == ident and (day is None or e["starts_at"].date() == day):
                booked = _booked(e)
                break
    today = datetime.now(settings.TZ).date()
    if day and not (today - timedelta(days=9) <= day <= today + timedelta(days=2)):
        return (f"Live status is only available from 10 days before to 2 days after today "
                f"(asked: {day:%d/%m}). I monitor your flights on my own from 26 h before departure.")
    try:
        d = fetch(ident, booked, day, purpose="chat")
    except QuotaExceeded as ex:
        return f"Not possible: {ex}."
    if not d:
        return f"FlightAware finds no flight {ident}" + (f" on {day:%d/%m}" if day else " in the next 2 days") + "."
    return fmt(d) + ("\n(flight from your bookings: monitored, I'll tell you about a delay or a gate)" if booked else "")
