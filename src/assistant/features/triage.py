"""Sorting of new mails: each mail becomes (or moves forward) a follow-up, agenda events, a proposed task;
notification only when useful. Periodic Gmail check (poll) and history recovery (backfill)."""
import json
import logging
import re
from collections.abc import Callable
from datetime import datetime

from .. import clock, db
from ..channels.base import Message, kb
from ..channels.base import notify as send  # `notify`: parameter (notify about this mail or not)
from ..connectors.flights import client as flights
from ..connectors.gcal import client as gcal
from ..connectors.gmail import client as gmail
from ..connectors.parcels import client as parcels
from ..i18n import t
from ..llm import costs, tasks
from ..memory import rag
from ..settings import settings
from .agenda import _when, fmt_event
from .followups import KIND_ICON, open_topics, topic_full

log = logging.getLogger(__name__)


# --- sorting a message -----------------------------------------------------------------
# Public webmail addresses: the domain says nothing about the sender, the exact address is compared.
PUBLIC_DOMAINS = re.compile(r"^(gmail|googlemail|outlook|hotmail|live|msn|yahoo|ymail|icloud|me|mac|aol|gmx|"
                            r"proton|protonmail|pm|orange|wanadoo|free|sfr|laposte|neuf|bbox|web|mail|yandex)\.", re.I)


def _domain(addr: str | None) -> str | None:
    return addr.rsplit("@", 1)[1].lower() if addr and "@" in addr else None


def related(msg: dict, topic_msgs: list[dict]) -> bool:
    """Can this mail move this follow-up forward without validation? Yes if it comes from the user (Sent label),
    if it is in a thread of the follow-up, or if it comes from the same counterpart (same address; same domain for a
    company). Otherwise (anyone else), closing or pushing back the due date goes through a button: any random mail
    must not be able to silence an expected refund."""
    if msg.get("is_mine"):
        return True
    addrs = {a for a in (msg.get("from_addr"), msg.get("reply_to")) if a}
    for m in topic_msgs:
        if msg.get("thread_id") and m.get("thread_id") == msg["thread_id"]:
            return True
        known = {a for a in (m.get("from_addr"), m.get("reply_to")) if a}
        if addrs & known:
            return True
        doms = {_domain(a) for a in known} - {None}
        if any(d and not PUBLIC_DOMAINS.match(d) and d in doms for d in map(_domain, addrs)):
            return True
    return False


def process(c, msg: dict, notify: bool) -> None:
    known = db.messages.id_for_gmail(c, msg["gm_msgid"])
    if known is not None:  # already sorted; its notice may still be waiting (Telegram was unreachable)
        _send_notice(c, known)
        return
    tri = tasks.triage(msg, open_topics(c), clock.today())
    op = tri.topic
    topic_id = None
    propose_close = None  # follow-up this mail seems to close, without the right to: button
    at = msg["sent_at"] or datetime.now(settings.TZ)
    valid_ids = {tp["id"] for tp in open_topics(c)}

    # all or nothing (follow-up, message, events, task, fact hints, notice to send): if a write fails, the mail is
    # sorted again without leaving a duplicate follow-up. `c` is in autocommit (db.conn()): this block is the mail's
    # transaction.
    with c.transaction():
        if op.op in ("update", "close") and op.topic_id in valid_ids:
            topic_id = op.topic_id
            prior = db.messages.senders_of_topic(c, topic_id)
            trusted = related(msg, prior)
            if op.op == "close" and not trusted:
                propose_close = topic_id
            db.topics.update_from_mail(c, topic_id, expected_by=clock.parse_date(op.expected_by) if trusted else None,
                                       close=op.op == "close" and trusted)
        elif op.op == "create" or (op.op in ("update", "close") and op.topic_id not in valid_ids and op.title):
            topic_id = db.topics.create(c, kind=op.kind or "other", title=op.title or msg["subject"][:120], counterpart=op.counterpart,
                                        expected_by=clock.parse_date(op.expected_by), created_at=at)
        hints = "\n".join(f.strip() for f in tri.facts if f.strip())[:2000] or None  # read by facts.tick
        message_id = db.messages.insert_gmail(
            c, msg, importance=tri.importance, summary=tri.summary,
            body=None if tri.importance == "ignore" else msg["body"], topic_id=topic_id, fact_hints=hints)
        if topic_id:
            db.topics.add_event(c, topic_id, message_id=message_id, at=at, note=(op.note or tri.summary)[:1000])
            if op.tracking_number and notify:  # parcel to track (not for the history: already delivered)
                parcels.add(c, op.tracking_number, topic_id, op.carrier)

        saved = save_events(c, tri.events, message_id)
        event_lines = [line for line, _, _ in saved]

        todo_id = None
        if tri.todo and notify and not msg["is_mine"]:  # no tasks taken from the history (often outdated)
            todo_id = db.todos.propose_from_mail(c, tri.todo, due=clock.parse_date(tri.todo_due), message_id=message_id)

        notice = None
        if notify and not msg["is_mine"]:
            notice = _notice(c, msg, tri, op, topic_id=topic_id, propose_close=propose_close, saved=saved,
                             event_lines=event_lines, todo_id=todo_id)
            if notice is not None:
                db.messages.set_notice(c, message_id, notice)

    # indexing after the transaction: it calls the model (attachments); a failure does not cancel the sorting, and
    # it can be resumed (archive.catch_up: messages.indexed_at still empty)
    if tri.importance != "ignore":
        try:
            rag.index_message(c, msg, tri.summary)
        except Exception:  # the document memory does not block sorting: catch_up() will retry
            log.exception("indexing %s", msg["gm_msgid"])

    # mail subject: private, DEBUG only (docker logs are readable by the docker group)
    log.info("triage %s | %s | topic=%s/%s", msg["gm_msgid"], tri.importance, op.op, topic_id)
    log.debug("triage %s | subject: %s", msg["gm_msgid"], msg["subject"][:60])
    if notice is not None:
        _send_notice(c, message_id)


def _send_notice(c, message_id: int) -> None:
    """Sends the notice saved with the sorting, then clears it (a failure leaves it for the next check)."""
    n = db.messages.pending_notice(c, message_id)
    if n is None:
        return
    buttons = [[tuple(b) for b in row] for row in n["buttons"]] if n.get("buttons") else None
    send(Message(n["text"], buttons, topic_id=n.get("topic_id"), todo_id=n.get("todo_id")))
    db.messages.set_notice(c, message_id, None)


def _notice(c, msg: dict, tri, op, *, topic_id: int | None, propose_close: int | None, saved: list,
            event_lines: list[str], todo_id: int | None) -> dict | None:
    """The Telegram notice of a sorted mail (None: nothing worth a message), as JSON to keep until it is sent."""
    created = op.op == "create" and topic_id
    if tri.importance != "action" and not created and not event_lines and not propose_close:
        return None

    sender = msg["from_name"] or msg["from_addr"]
    lines = [f"{'🔔' if tri.importance == 'action' else 'ℹ️'} {sender} — {msg['subject'][:150]}", "", tri.summary]
    if created:
        tp = topic_full(c, topic_id)
        lines += ["", f"{KIND_ICON.get(tp['kind'], '📌')} " + t("Follow-up opened: {title}", title=tp["title"])
                  + (t(" (expected on {day:%d/%m})", day=tp["expected_by"]) if tp["expected_by"] else "")]
    if propose_close:
        tp = topic_full(c, propose_close)
        lines += ["", t("🤔 This mail seems to close the follow-up “{title}”, but it does not come from the usual "
                        "counterpart: I only close it if you confirm.", title=tp["title"])]
    if event_lines:
        lines += [""] + event_lines
    if todo_id:
        lines += ["", t("☑️ Proposed task: {todo}", todo=tri.todo)]
    row1 = []
    if topic_id and (tri.reply_needed or tri.importance == "action"):
        row1.append((t("✍️ Reply draft"), f"d:{topic_id}"))
    if todo_id:
        row1.append((t("➕ Add the task"), f"ta:{todo_id}"))
    row2 = [(t("🙈 Do not follow"), f"i:{topic_id}")] if created else []
    if propose_close:
        row2.append((t("✅ Yes, close the follow-up"), f"c:{propose_close}"))
    cal_rows = [[b] for b in gcal_buttons(c, saved)]
    buttons = kb(row1, row2, *cal_rows) if row1 or row2 or cal_rows else None
    return {"text": "\n".join(lines), "buttons": buttons, "topic_id": topic_id, "todo_id": todo_id}


def save_events(c, events, message_id: int) -> list[tuple[str, dict, dict | None]]:
    """Saves or updates the events taken from a mail (messages.id); returns (line to report, event, old one if
    changed)."""
    out = []
    for ev in events:
        start, has_time = _when(ev.start)
        if start is None:
            continue
        end, _ = _when(ev.end)
        existing = None
        if ev.reference:
            existing = db.events.find_by_reference(c, ev.reference, kind=ev.kind, title=ev.title, start=start)
        else:
            existing = db.events.find_by_title_start(c, ev.title, start)
        number = flights.normalize(ev.number) if ev.kind == "flight" else None
        fields = (ev.kind, ev.title, start, end, has_time, ev.location, ev.reference, ev.details, ev.status, message_id,
                  number)
        if existing:
            changed = (existing["starts_at"] != start or existing["status"] != ev.status
                       or (ev.location and existing["location"] != ev.location))
            db.events.update_from_mail(c, existing["id"], fields)
            if changed:
                e = db.events.get(c, existing["id"])
                out.append((t("⚠️ Change: {event}", event=fmt_event(e))
                            + (t(" (before: {at:%d/%m %H:%M})", at=existing["starts_at"])
                               if existing["starts_at"] != start else ""),
                            e, existing))
        else:
            e = db.events.insert(c, fields)
            out.append((t("Added to the agenda: {event}", event=fmt_event(e)), e, None))
    return out


def _local(d: datetime | None, has_time: bool) -> str | None:
    return None if d is None else (d.strftime("%Y-%m-%dT%H:%M") if has_time else d.date().isoformat())


def gcal_buttons(c, saved) -> list[tuple[str, str]]:
    """Google Calendar buttons for the events taken from a mail: add a new one, or carry a change over to the one
    the assistant already put there. Nothing is written without a click."""
    if not gcal.connected():
        return []
    out = []
    for _, e, old in saved:
        try:
            if old is None:
                if e["status"] == "cancelled" or e["starts_at"].date() < clock.today():
                    continue
                if gcal.has_similar(c, e["starts_at"], not e["has_time"], e["title"]):
                    continue  # already in Google Calendar (e.g. flight added automatically by Gmail)
                desc = "\n".join(x for x in (e["details"],
                                             t("Ref. {reference}", reference=e["reference"]) if e["reference"] else None,
                                             t("(added by the assistant from a mail)")) if x)
                pid, _, _ = gcal.prepare("create", title=e["title"], start=_local(e["starts_at"], e["has_time"]),
                                         end=_local(e["ends_at"], e["has_time"]), location=e["location"],
                                         description=desc, source_event_id=e["id"])
                out.append((t("📅 Add: {title}", title=e["title"][:28]), f"gy:{pid}"))
            elif e["gcal_id"]:
                if e["status"] == "cancelled":
                    pid, _, _ = gcal.prepare("delete", gcal_id=e["gcal_id"])
                    out.append((t("🗑 Remove from the agenda: {title}", title=e["title"][:20]), f"gy:{pid}"))
                elif old["starts_at"] != e["starts_at"] or (e["location"] or "") != (old["location"] or ""):
                    pid, _, _ = gcal.prepare("update", gcal_id=e["gcal_id"], start=_local(e["starts_at"], e["has_time"]),
                                             end=_local(e["ends_at"], e["has_time"]), location=e["location"])
                    out.append((t("✏️ Update in the agenda: {title}", title=e["title"][:16]), f"gy:{pid}"))
        except Exception:
            log.exception("google calendar proposal for event %s", e["id"])
    return out


def poll(notify: bool = True) -> int:
    """Processes the emails received since the last pass. Returns the number processed."""
    n = 0
    with gmail.session() as g, db.conn() as c:
        uidvalidity, uidnext = g.select_all()
        if db.sync_state.get(c, "gmail", key="uidvalidity") != str(uidvalidity):
            # first run (or rebuilt folder): start from now, the history goes through backfill
            with c.transaction():
                db.sync_state.put(c, "gmail", key="uidvalidity", value=uidvalidity)
                db.sync_state.put(c, "gmail", key="last_uid", value=uidnext - 1)
            log.info("initialization: last_uid=%s", uidnext - 1)
            return 0
        last = int(db.sync_state.get(c, "gmail", key="last_uid", default="0"))
        for uid in g.search_new(last)[:100]:
            msg = g.fetch(uid)
            if msg:
                try:
                    process(c, msg, notify)
                except costs.LLMError as e:  # refusal or invalid answer: no endless retries
                    log.warning("uid %s skipped: %s", uid, e)
                    send(Message(t("⚠️ Email not analyzed ({sender} — {subject}): {error}",
                                   sender=msg["from_addr"], subject=msg["subject"][:100], error=e)))
                except Exception as e:
                    if costs.transient(e):
                        raise  # transient failure: this mail is picked up again at the next pass
                    # one failing mail at a time: the check stops on it until it passes or is skipped
                    failing = json.loads(db.sync_state.get(c, "gmail", key="failing", default="{}"))
                    fails = (failing.get("tries", 0) if failing.get("uid") == uid else 0) + 1
                    if fails < 3:
                        db.sync_state.put(c, "gmail", key="failing", value=json.dumps({"uid": uid, "tries": fails}))
                        raise
                    db.sync_state.delete(c, "gmail", key="failing")
                    log.exception("uid %s skipped after 3 failures", uid)
                    send(Message(t("⚠️ Email not analyzed after 3 tries ({sender} — {subject}): {error}",
                                   sender=msg["from_addr"], subject=msg["subject"][:100],
                                   error=f"{type(e).__name__}: {str(e)[:200]}")))
                n += 1
            db.sync_state.put(c, "gmail", key="last_uid", value=uid)
        # uids ignored by the filter (ads...): move forward anyway
        if uidnext - 1 > last and n == 0:
            db.sync_state.put(c, "gmail", key="last_uid", value=uidnext - 1)
    return n


def backfill(days: int, stop: Callable[[], None] | None = None) -> int:
    """Analyzes the history without notifying (to find the topics still open). Resumable: emails already sorted are
    skipped. `stop` is called between two emails and may raise to interrupt it (pause of the history)."""
    n = 0
    with gmail.session() as g, db.conn() as c:
        uidvalidity, uidnext = g.select_all()
        uids = g.search_recent(days)
        log.info("backfill: %d messages over %d days", len(uids), days)
        for i, uid in enumerate(uids, 1):
            if stop:
                stop()
            try:
                msg = g.fetch(uid)
                if msg:
                    process(c, msg, notify=False)
                    n += 1
            except costs.LLMError as e:
                log.warning("uid %s: %s", uid, e)
            if i % 25 == 0:
                log.info("backfill %d/%d", i, len(uids))
        with c.transaction():
            db.sync_state.put(c, "gmail", key="uidvalidity", value=uidvalidity)
            db.sync_state.put(c, "gmail", key="last_uid", value=max(int(db.sync_state.get(c, "gmail", key="last_uid",
                                                                                          default="0")), uidnext - 1))
    return n
