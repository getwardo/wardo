"""Urgency of the notifications: whether each message rings.

- NORMAL (most of them): rings, except during the quiet hours (QUIET_START -> QUIET_END, local time where the user is);
- URGENT: reminder requested in conversation, reminder 3 h before a flight, flight change within 3 h of departure;
- SILENT: summary at the end of a voice call.
The Telegram channel turns the urgency into disable_notification (attachments included).
"""
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta

import pytest

from assistant import clock, db
from assistant.channels import base, voice
from assistant.channels.base import Message, Urgency
from assistant.channels.telegram import client, outbox
from assistant.channels.telegram.notifier import NOTIFIER
from assistant.connectors.base import Alert
from assistant.features import reminders, travel
from assistant.settings import settings


class Recorder:
    def __init__(self):
        self.sent: list[tuple[Message, Urgency]] = []

    def notify(self, message, urgency=Urgency.NORMAL):
        self.sent.append((message, urgency))
        return len(self.sent)


@pytest.fixture
def sent(monkeypatch):
    r = Recorder()
    monkeypatch.setattr(base, "_notifier", r)
    return r.sent


@pytest.fixture(autouse=True)
def home(monkeypatch):
    """No location in the database: at home (time zone of the settings)."""
    monkeypatch.setattr(clock, "rows", lambda: [])


# --- quiet hours ----------------------------------------------------------------------------------------------
@pytest.mark.parametrize("hm,quiet", [("22:29", False), ("22:30", True), ("03:00", True), ("07:29", True),
                                      ("07:30", False), ("12:00", False)])
def test_quiet_hours(cfg, hm, quiet):
    h, m = map(int, hm.split(":"))
    assert base.is_quiet(datetime(2026, 11, 20, h, m, tzinfo=cfg.TZ)) is quiet


def test_urgency_and_quiet_hours(monkeypatch):
    monkeypatch.setattr(base, "is_quiet", lambda dt=None: True)
    assert not base.rings(Urgency.NORMAL) and base.rings(Urgency.URGENT) and not base.rings(Urgency.SILENT)
    monkeypatch.setattr(base, "is_quiet", lambda dt=None: False)
    assert base.rings(Urgency.NORMAL) and base.rings(Urgency.URGENT) and not base.rings(Urgency.SILENT)


# --- Telegram channel: urgency -> disable_notification ----------------------------------------------------------
@pytest.mark.parametrize("quiet,urgency,silent", [
    (False, Urgency.NORMAL, False), (True, Urgency.NORMAL, True), (True, Urgency.URGENT, False),
    (False, Urgency.URGENT, False), (False, Urgency.SILENT, True), (True, Urgency.SILENT, True)])
def test_telegram_disable_notification(monkeypatch, quiet, urgency, silent):
    calls = []
    monkeypatch.setattr(base, "is_quiet", lambda dt=None: quiet)
    monkeypatch.setattr(client, "api", lambda method, **p: calls.append((method, p)) or {"message_id": 5})
    assert NOTIFIER.notify(Message("x"), urgency) == 5
    assert calls[0][0] == "sendMessage" and calls[0][1]["disable_notification"] is silent
    assert "reply_markup" not in calls[0][1]


def test_telegram_attachment_and_buttons(monkeypatch):
    monkeypatch.setattr(base, "is_quiet", lambda dt=None: True)
    docs, msgs = [], []
    monkeypatch.setattr(client, "send_document", lambda name, content, caption="", silent=False:
                        docs.append((name, caption, silent)) or 3)
    monkeypatch.setattr(client, "api", lambda method, **p: msgs.append(p) or {"message_id": 4})
    NOTIFIER.notify(Message("", attachment=("ticket.pdf", b"%PDF")))
    assert docs == [("ticket.pdf", "", True)]  # at night, like any NORMAL message
    NOTIFIER.notify(Message("ok?", base.kb([("✅ Yes", "ly:1")], [])))
    assert msgs[0]["reply_markup"] == {"inline_keyboard": [[{"text": "✅ Yes", "callback_data": "ly:1"}]]}
    NOTIFIER.notify(Message("empty", base.kb()))  # empty keyboard: sent as is
    assert msgs[1]["reply_markup"] == {"inline_keyboard": []}


def test_direct_reply_is_normal(monkeypatch):
    calls = []
    monkeypatch.setattr(base, "is_quiet", lambda dt=None: True)
    monkeypatch.setattr(client, "api", lambda method, **p: calls.append(p) or {"message_id": 9})
    outbox.send("No open follow-ups.", reply_to=3)
    assert calls[0]["disable_notification"] is True and calls[0]["reply_parameters"]["message_id"] == 3


# --- reminders ---------------------------------------------------------------------------------------------------
def _due(monkeypatch, rows):
    marks = []
    monkeypatch.setattr(db.reminders, "auto_sent_since", lambda c, day0: 0)
    monkeypatch.setattr(db.reminders, "due", lambda c, now: rows)
    monkeypatch.setattr(reminders, "_mark", lambda c, r, status, note=None, mid=None: marks.append((r["id"], status)))
    monkeypatch.setattr(reminders, "_source", lambda c, r: {"kind": "flight"})
    monkeypatch.setattr(reminders, "_compose", lambda c, r, e, now: (f"text {r['kind']}", []))
    monkeypatch.setattr(reminders, "_send_docs", lambda ids: None)
    return marks


def test_requested_reminder_always_rings(monkeypatch, sent, cfg):
    night = datetime(2026, 11, 20, 2, 0, tzinfo=cfg.TZ)
    marks = _due(monkeypatch, [{"id": 1, "kind": "request", "text": "call the notary", "due_at": night}])
    assert reminders.send_due(None, night) == 1
    (m, urgency), = sent
    assert urgency is Urgency.URGENT and m.text == "⏰ Reminder: call the notary"
    assert m.buttons == [[("💤 1 h", "rs:1"), ("✅ OK", "rk:1")]] and marks == [(1, "sent")]


def test_automatic_reminders(monkeypatch, sent, cfg):
    day = datetime(2026, 11, 20, 10, 0, tzinfo=cfg.TZ)
    start = day + timedelta(hours=3)
    _due(monkeypatch, [{"id": k, "kind": kind, "expires_at": start, "starts_at": start, "src": "events", "src_id": 1}
                       for k, kind in enumerate(("departure_3h", "appointment", "checkin", "departure_eve"), 1)])
    assert reminders.send_due(None, day) == 4
    assert [(m.text, u) for m, u in sent] == [("text departure_3h", Urgency.URGENT), ("text appointment", Urgency.NORMAL),
                                             ("text checkin", Urgency.NORMAL), ("text departure_eve", Urgency.NORMAL)]


def test_automatic_reminder_waits_for_the_end_of_quiet_hours(monkeypatch, sent, cfg):
    night = datetime(2026, 11, 20, 2, 0, tzinfo=cfg.TZ)
    later = night + timedelta(days=1)
    _due(monkeypatch, [{"id": 1, "kind": "appointment", "expires_at": later, "starts_at": later, "src": "events", "src_id": 1}])
    assert reminders.send_due(None, night) == 0 and sent == []
    # too late if it waited until 07:30: sent at night, as NORMAL (so without ringing)
    soon = night + timedelta(hours=2)
    _due(monkeypatch, [{"id": 2, "kind": "appointment", "expires_at": soon, "starts_at": soon, "src": "events", "src_id": 1}])
    assert reminders.send_due(None, night) == 1 and sent[0][1] is Urgency.NORMAL


# --- flights -----------------------------------------------------------------------------------------------------
def test_flight_change(sent):
    data = {"title": "Flight AF1234", "lines": ["⏱ Delay of 40 min: estimated departure 11:15."], "status": "✈️ AF1234"}
    travel.on_flight_alert(Alert("flights", "change", {**data, "soon": True}))
    travel.on_flight_alert(Alert("flights", "change", {**data, "soon": False}))
    assert [u for _, u in sent] == [Urgency.URGENT, Urgency.NORMAL]
    assert sent[0][0].text == "✈️ Flight AF1234\n⏱ Delay of 40 min: estimated departure 11:15.\n\n✈️ AF1234"


# --- Voice: end-of-call summary without ringing ----------------------------------------------------------------
def test_end_of_call_without_ringing(monkeypatch, sent):
    t0 = datetime(2026, 11, 20, 10, 0, tzinfo=UTC)
    monkeypatch.setattr(db, "conn", lambda: nullcontext(None))
    monkeypatch.setattr(db.voice, "end", lambda c, sid: {"started_at": t0, "last_seen": t0 + timedelta(seconds=75),
                                                         "max_seconds": 900, "cost": 0.03})
    monkeypatch.setattr(db.voice, "has_turns", lambda c, sid: True)
    monkeypatch.setattr(voice, "used_today", lambda c: 300)
    assert voice.end(1).startswith(f"🎙 {settings.ASSISTANT_NAME}: 1 min 15 s")
    assert sent[0][1] is Urgency.SILENT


def test_no_channel_installed_is_reported(monkeypatch):
    monkeypatch.setattr(base, "_notifier", None)
    with pytest.raises(RuntimeError, match="no notification channel"):
        base.notify(Message("x"))
