"""Trips and parcels, user side: flight change messages (flights connector) and parcel tracking (thrifty mode,
messages, get_parcel_status tool, track_parcel action, catching up on numbers). The connectors talk to FlightAware and
17TRACK; here we decide what to say and when it rings."""
import logging
import re
from datetime import UTC, datetime, timedelta

from .. import db
from ..channels.base import Message, Urgency, kb, notify
from ..connectors.base import Alert
from ..connectors.parcels import client as parcels
from ..i18n import t
from ..llm import costs, tasks
from ..settings import settings

log = logging.getLogger(__name__)


# --- flights ---------------------------------------------------------------------------------------------
def on_flight_alert(a: Alert) -> None:
    if a.kind == "change":
        # within 3 h before departure: always with sound; otherwise no sound at night
        notify(Message(f"✈️ {a.data['title']}\n" + "\n".join(a.data["lines"]) + f"\n\n{a.data['status']}"),
               Urgency.URGENT if a.data["soon"] else Urgency.NORMAL)
    elif a.kind == "quota":
        with db.conn() as c:
            month = datetime.now(settings.TZ).strftime("%Y-%m")
            if db.sync_state.get(c, "flights", key="quota_alert") == month:
                return
            db.sync_state.put(c, "flights", key="quota_alert", value=month)
        notify(Message(t("✈️ Flight tracking paused: {reason}. It resumes next month.", reason=a.data["text"])))


# --- parcels -----------------------------------------------------------------------------------------------
# status shown in the get_parcel_status tool's answer (for the model)
LABELS = {
    "NotFound": "no news from the carrier yet", "InfoReceived": "label created, not yet picked up",
    "InTransit": "in transit", "Expired": "tracking expired", "AvailableForPickup": "available at a pickup point",
    "OutForDelivery": "out for delivery", "DeliveryFailure": "delivery failed", "Delivered": "delivered",
    "Exception": "incident",
}


def _alert(status: str) -> str | None:
    """Message for a status worth a message (None otherwise)."""
    return {"OutForDelivery": t("🚚 Out for delivery"), "AvailableForPickup": t("📮 Available at a pickup point"),
            "Delivered": t("✅ Delivered"), "DeliveryFailure": t("⚠️ Delivery failed"),
            "Exception": t("⚠️ Incident")}.get(status)


CUSTOMS = re.compile(r"douane|customs|duty|duties|droits? (de|à) payer|frais|fees?\b|tax(e|es)?\b|import", re.I)
STUCK = timedelta(days=7)


def _title(c, p: dict) -> str:
    title = db.topics.title(c, p["topic_id"]) if p["topic_id"] else None
    return title if title is not None else t("parcel {number}", number=p["number"])


def decide(p: dict, st: dict, now: datetime) -> tuple[str | None, bool]:
    """(message to send or None, report "stuck")."""
    status = st["status"]
    customs = bool(st["last_event"] and CUSTOMS.search(st["last_event"]))
    key = f"{status}:douane" if customs and status not in parcels.FINAL else status
    msg = None
    if key != p["alerted"]:
        msg = t("🛃 Customs / fees to pay?") if customs and status not in parcels.FINAL else _alert(status)
    stuck = (not p["stuck_alerted"] and status not in parcels.FINAL and status != "NotFound" and st["last_event_at"]
             and now - st["last_event_at"] > STUCK)
    return msg, bool(stuck)



def needs_tracking(p: dict, expected_by, last_news: datetime | None, today, now: datetime) -> bool:
    """Thrifty mode: should a 17TRACK credit be spent on this parcel now?"""
    if p["asked"] or not p["topic_id"]:
        return True  # asked for by the user
    if expected_by and expected_by < today:
        return True  # late
    quiet = timedelta(days=settings.PARCEL_QUIET_DAYS)
    return now - p["created_at"] > quiet and (last_news is None or now - last_news > quiet)


def _needed(c, p: dict, now: datetime) -> bool:
    topic = db.topics.expected_and_last_news(c, p["topic_id"]) if p["topic_id"] else None
    return needs_tracking(p, topic["expected_by"] if topic else None, topic["last_news"] if topic else None,
                          now.astimezone(settings.TZ).date(), now)


def parcels_tick(now: datetime | None = None) -> int:
    """Parcel check (thrifty mode) and messages. Returns the number of messages sent."""
    if not parcels.configured():
        return 0
    now = now or datetime.now(UTC)
    parcels_backfill()
    sent = 0
    with db.conn() as c:
        # follow-up closed, parcel too old, or never seen by the carrier 10 days after registration: wrong number
        # (e.g. an order number) or shipment abandoned
        db.parcels.close_finished(c, settings.PARCEL_MAX_DAYS)
        due = db.parcels.due(c, now, 40)
        if not due:
            return 0
        costs.check_budget("parcel")
        new = [p for p in due if not p["registered_at"]]
        ok = {p["number"] for p in due if p["registered_at"]}
        wait = [p for p in new if not _needed(c, p, now)]
        for p in wait:  # thrifty mode: the carrier's emails are enough for now; check again in 6 h
            db.parcels.set_next(c, p["id"], now + timedelta(hours=6))
        new = [p for p in new if p not in wait]
        if new:
            ok |= {p["number"] for p in _register(c, new)}
        rows = [p for p in due if p["number"] in ok]
        res = parcels.refresh(c, rows)
        for p in rows:
            st = res.get(p["number"])
            if st is None:  # not yet tracked by 17TRACK (just registered): next run
                db.parcels.set_next(c, p["id"], now + timedelta(minutes=30))
                continue
            msg, stuck = decide(p, st, now)
            final = st["status"] in parcels.FINAL
            step = timedelta(hours=1) if st["status"] == "OutForDelivery" else timedelta(hours=settings.PARCEL_EVERY_HOURS)
            customs = msg and msg.startswith("🛃")
            db.parcels.save_status(c, p["id"], st=st, events_json=tasks.dumps(st["events"]), checked_at=now, next_at=now + step,
                                   alerted=(f"{st['status']}:douane" if customs else st["status"]) if msg else None,
                                   stuck=stuck, final=final)
            if not (msg or stuck):
                continue
            title = _title(c, p)
            text = f"📦 {title}\n{msg or t('⏳ No news from the carrier for 7 days')}"
            if st["last_event"]:
                text += "\n" + t("Last event: {event}", event=st["last_event"])
                if st["last_event_at"]:
                    text += f" ({st['last_event_at'].astimezone(settings.TZ):%d/%m %H:%M})"
            buttons = None
            if st["status"] == "Delivered" and p["topic_id"]:
                buttons = kb([(t("✅ Close the follow-up"), f"c:{p['topic_id']}")])
            elif stuck and p["topic_id"]:
                buttons = kb([(t("✍️ Reminder draft"), f"d:{p['topic_id']}")])
            notify(Message(text, buttons, topic_id=p["topic_id"]))
            sent += 1
    return sent


def _register(c, rows: list[dict], purpose: str = "parcel") -> list[dict]:
    """Registration with 17TRACK; no room left: a message (once a month) and nothing registered."""
    try:
        return parcels.register(c, rows, purpose)
    except parcels.QuotaFull as e:
        _quota_alert(e.left)
        return []


def _quota_alert(left: int | None = None):
    with db.conn() as c:
        month = datetime.now(settings.TZ).strftime("%Y-%m")
        if db.sync_state.get(c, "parcels", key="quota_alert") == month:
            return
        db.sync_state.put(c, "parcels", key="quota_alert", value=month)
    if left is not None and left <= parcels.QUOTA_RESERVE:
        notify(Message(t("📦 17TRACK credit almost used up ({left} numbers left, kept for your requests): new parcels "
                         "are no longer tracked on their own. Top up the 17TRACK account or change service.",
                         left=left)))
    else:
        notify(Message(t("📦 Cap of {cap} new parcels tracked this month reached (PARCEL_MONTHLY_REGISTER): new ones "
                         "will wait until next month.", cap=settings.PARCEL_MONTHLY_REGISTER)))



# one-off task (it calls the model: it cannot be a migration); `done_v1`: done on
BACKFILL = ("parcels_backfill", "done_v1")


def parcels_backfill() -> int:
    """Once: tracking numbers of the orders already open (regex, then Haiku if the notes mention tracking)."""
    with db.conn() as c:
        if db.job_state.get(c, BACKFILL[0], key=BACKFILL[1]):
            return 0
        topics = db.topics.open_orders_without_parcel(c)
        n = 0
        for topic in topics:
            notes = "\n".join(db.topics.notes(c, topic["id"]))
            nums = parcels.find_numbers(notes)
            carrier = None
            if not nums and re.search(r"suivi|tracking|exp[ée]di|shipped|transporteur", notes, re.I):
                try:
                    r = tasks.extract_tracking(topic["title"], notes[-4000:])
                    nums, carrier = ([r.number] if r.number else []), r.carrier
                except Exception as ex:
                    if costs.transient(ex):
                        raise  # credit used up, outage: retried on the next run
                    log.warning("tracking number of follow-up %s: %s", topic["id"], ex)
            for num in nums[:3]:
                if parcels.add(c, num, topic["id"], carrier):
                    n += 1
        db.job_state.put(c, BACKFILL[0], key=BACKFILL[1], value=datetime.now(UTC).isoformat())
    log.info("parcels: %d tracking number(s) found in the open orders", n)
    return n


def _when(s: str | None) -> str:
    try:
        d = datetime.fromisoformat((s or "").replace("Z", "+00:00"))
        return f"{d.astimezone(settings.TZ):%d/%m %H:%M}" if d.tzinfo else f"{d:%d/%m %H:%M}"
    except ValueError:
        return (s or "")[:16]


def fmt(c, p: dict, events: int = 5) -> str:
    """A parcel, for the get_parcel_status tool (read by the model)."""
    title = _title(c, p)
    head = f"📦 {title} — no. {p['number']}" + (f" ({p['carrier']})" if p["carrier"] else "")
    if not p["status"]:
        if not parcels.configured():
            return head + "\nlive tracking not configured (TRACK17_API_KEY)"
        if p["registered_at"]:
            return head + "\nregistered with the carrier: first data within 30 min, ask me again."
        return head + "\nnot tracked live for now (the carrier's emails are enough; I track it on my own " \
                      "if it gets late)."
    lines = [head, f"Status: {LABELS.get(p['status'], p['status'])}"
             + (f" ({p['sub_status']})" if p["sub_status"] and p["sub_status"] != p["status"] else "")]
    for ev in sorted(p["events"] or [], key=lambda e: parcels._ts(e.get("at")), reverse=True)[:events]:
        lines.append(f"• {_when(ev.get('at'))} {ev.get('text', '')}" + (f" — {ev['where']}" if ev.get("where") else ""))
    if p["checked_at"]:
        lines.append(f"(checked on {p['checked_at'].astimezone(settings.TZ):%d/%m %H:%M})")
    return "\n".join(lines)


def parcel_ask(query: str) -> str:
    """get_parcel_status tool: by number, follow-up word or shop; fresh check (if > 30 min). Answer read by the model."""
    q = (query or "").strip()
    with db.conn() as c:
        num = parcels.clean(q)
        rows = db.parcels.search(c, number=num or "", q=q, limit=5)
        if not rows and num and parcels.configured():  # unknown number given in conversation: we track it
            parcels.add(c, num, asked=True)
            rows = db.parcels.by_number(c, num)
        if not rows:
            return ("No tracked parcel matches. Tracking numbers come from shipping notices; "
                    "give me the number so I can track it.")
        if parcels.configured():
            stale = [p for p in rows if not p["checked_at"] or datetime.now(UTC) - p["checked_at"] > timedelta(minutes=30)]
            todo = [p for p in stale if p["registered_at"]]
            new = [p for p in stale if not p["registered_at"]]
            if new:
                todo += _register(c, new, "chat")
            try:
                res = parcels.refresh(c, todo, "chat")
            except Exception as ex:
                log.warning("get_parcel_status: %s", ex)
                res = {}
            for p in todo:
                st = res.get(p["number"])
                if st:
                    db.parcels.refresh_status(c, p["id"], st=st, events_json=tasks.dumps(st["events"]))
            rows = db.parcels.by_ids(c, [p["id"] for p in rows])
        return "\n\n".join(fmt(c, p) for p in rows)


def parcel_follow(number: str, topic_id: int | None, carrier: str | None) -> str:
    """track_parcel action (asked for in conversation)."""
    with db.conn() as c:
        if topic_id and not db.topics.exists(c, topic_id):
            topic_id = None
        pid = parcels.add(c, number, topic_id, carrier, asked=True)
    if not pid:
        return t("“{number}” doesn't look like a tracking number.", number=number)
    return (t("📦 I'm watching parcel {number}: I'll tell you when it's out for delivery, delivered or stuck.",
              number=parcels.clean(number))
            + ("" if parcels.configured() else t(" (live tracking not configured yet: TRACK17_API_KEY)")))
