"""Integration tests (marker `db`) of the repositories: each function of db/repositories/ is run here at least once on
a migrated database (SQL typos, columns, types), and the rules carrying logic are checked (bank: totals, recurrences,
duplicates, pending entries; follow-ups; reminders; location).

tests/test_sql_in_db_layer.py checks that each public function of these repositories is named here.
Throwaway database: see pg.py (TEST_DATABASE_URL, Postgres started by scripts/check.sh).
"""
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from assistant import db

pytestmark = pytest.mark.db

NOW = datetime.now(UTC)
TODAY = date.today()


@pytest.fixture
def c(fresh):
    db.migrate()
    with db.conn() as conn:
        yield conn


def _mail(c, gm: int, **kw) -> int:
    msg = {"gm_msgid": gm, "thread_id": gm, "sent_at": NOW, "from_addr": "shop@example.com",
           "from_name": "Shop", "reply_to": None, "to_addrs": "me@example.com", "subject": "Order 42",
           "message_id_hdr": f"<{gm}@x>", "references_hdr": None, "is_mine": False, "attachments": [], **kw}
    return db.messages.insert_gmail(c, msg, importance="info", summary=kw.get("summary", "Order placed"),
                                    body=kw.get("body", "Your Zalando order"))


def _event(c, title="Flight AF1", kind="flight", start=None, **kw) -> dict:
    start = start or datetime(2030, 1, 10, 9, 0)
    f = (kind, title, start, kw.get("end"), kw.get("has_time", True), kw.get("location"), kw.get("reference"),
         kw.get("details"), kw.get("status", "confirmed"), kw.get("message_id"), kw.get("flight_no"))
    return db.events.insert(c, f)


# --- topics and topic_events --------------------------------------------------------------------------
def test_topics(c):
    t1 = db.topics.create(c, kind="order", title="Parcel A", counterpart="Shop", expected_by=date(2030, 1, 5), created_at=NOW)
    t2 = db.topics.create(c, kind="return_refund", title="Refund B", counterpart=None, expected_by=None,
                          created_at=NOW - timedelta(days=1))
    t3 = db.topics.create(c, kind="invoice_payment", title="Invoice C", counterpart=None, expected_by=date(2030, 1, 6), created_at=NOW)
    assert db.topics.exists(c, t1) and not db.topics.exists(c, 999)
    assert (db.topics.title(c, t1), db.topics.title(c, 999)) == ("Parcel A", None)
    assert db.topics.get(c, t1)["counterpart"] == "Shop"

    db.topics.update_from_mail(c, t1, expected_by=None, close=False)  # no due date given: the old one stays
    assert db.topics.get(c, t1)["expected_by"] == date(2030, 1, 5)
    db.topics.update_from_mail(c, t3, expected_by=date(2030, 2, 1), close=True)
    assert (db.topics.get(c, t3)["status"], db.topics.get(c, t3)["expected_by"]) == ("done", date(2030, 2, 1))

    assert [t["id"] for t in db.topics.open_by_expected(c)] == [t1, t2]  # without a due date at the end
    assert {t["id"] for t in db.topics.open_recent(c)} == {t1, t2}
    assert {t["id"] for t in db.topics.open_or_recent(c)} == {t1, t2, t3}  # t3 closed but just changed

    db.topics.snooze(c, t2, date(2030, 1, 10))
    assert db.topics.awake_ids(c, date(2030, 1, 1)) == [t1]
    assert db.topics.awake_ids(c, date(2030, 1, 10)) == [t2, t1]  # from the oldest to the most recent
    db.topics.set_expected_by(c, t2, date(2030, 1, 4))  # lifts the snooze
    assert db.topics.get(c, t2)["snooze_until"] is None
    assert [t["title"] for t in db.topics.awake_expected_between(c, day=date(2030, 1, 4), start=date(2030, 1, 4),
                                                                   end=date(2030, 1, 5))] == ["Refund B", "Parcel A"]
    assert [t["id"] for t in db.topics.open_of_kinds_created_before(c, ["return_refund"], TODAY)] == [t2]
    assert db.topics.open_of_kinds_created_before(c, ["return_refund"], TODAY - timedelta(days=5)) == []

    db.topics.set_status(c, t1, "ignored")
    db.topics.reopen(c, t1)
    db.topics.touch(c, t1)
    db.topics.set_review_reason(c, t1, "to chase")
    t = db.topics.get(c, t1)
    assert (t["status"], t["snooze_until"], t["review_reason"]) == ("open", None, "to chase")

    mid = _mail(c, 1)
    db.topics.add_event(c, t1, message_id=mid, at=NOW - timedelta(days=2), note="order placed")
    db.topics.add_event(c, t1, message_id=None, at=NOW - timedelta(days=1), note="shipped")
    db.topics.add_note(c, t1, "(user) reminder sent")
    assert [e["note"] for e in db.topics.events(c, t1)] == ["order placed", "shipped", "(user) reminder sent"]
    assert [e["note"] for e in db.topics.last_events(c, t1, limit=2)] == ["shipped", "(user) reminder sent"]
    assert db.topics.notes(c, t1) == ["order placed", "shipped", "(user) reminder sent"]
    assert sorted(db.topics.notes_any_order(c, t1)) == sorted(db.topics.notes(c, t1))
    news = db.topics.expected_and_last_news(c, t1)
    assert news["expected_by"] == date(2030, 1, 5) and news["last_news"] > NOW - timedelta(minutes=1)

    assert {t["id"] for t in db.topics.open_orders_without_parcel(c)} == {t1, t2}
    db.parcels.add(c, "1Z999", topic_id=t1, carrier=None, asked=False)
    assert [t["id"] for t in db.topics.open_orders_without_parcel(c)] == [t2]


# --- todos, drafts, tg_messages, chat_log, deep_requests, pending_actions ------------------------------
def test_todos(c):
    mid = _mail(c, 1)
    a = db.todos.propose_from_mail(c, "Pay", due=date(2030, 1, 2), message_id=mid)
    assert db.todos.get(c, a)["status"] == "proposed"
    db.todos.add(c, "Call", None)
    db.todos.add(c, "Sign", date(2030, 1, 1))
    db.todos.set_status(c, a, "open")
    assert [t["text"] for t in db.todos.open_by_due(c)] == ["Sign", "Pay", "Call"]
    assert [t["text"] for t in db.todos.open_by_id(c)] == ["Pay", "Call", "Sign"]
    assert [t["text"] for t in db.todos.open_due_between(c, start=date(2030, 1, 1), end=date(2030, 1, 2))] == ["Sign", "Pay"]
    db.todos.set_status(c, a, "done")
    assert [t["text"] for t in db.todos.open_due_between(c, start=date(2030, 1, 1), end=date(2030, 1, 2))] == ["Sign"]


def test_drafts_tg_messages(c):
    t = db.topics.create(c, kind="reply_to_send", title="Reply", counterpart=None, expected_by=None, created_at=NOW)
    d = db.drafts.insert(c, t, to_addr="a@b.c", subject="Re: x", body="Hello", message_id_hdr="<d@x>",
                         in_reply_to="<m@x>", references_hdr=None)
    assert db.drafts.get(c, d)["body"] == "Hello"
    assert db.drafts.get_active(c, d)["id"] == d
    assert db.drafts.get_active_for_topic(c, d, topic_id=t)["id"] == d
    assert db.drafts.get_active_for_topic(c, d, topic_id=t + 1) is None
    db.drafts.set_status(c, d, "replaced")
    assert db.drafts.get_active(c, d) is None and db.drafts.get(c, d)["status"] == "replaced"

    db.tg_messages.track(c, 500, topic_id=t, draft_id=d, todo_id=None)
    db.tg_messages.track(c, 500, topic_id=None, draft_id=None, todo_id=None)  # already tracked: nothing changes
    r = db.tg_messages.get(c, 500)
    assert (r["topic_id"], r["draft_id"], r["todo_id"]) == (t, d, None)
    assert db.tg_messages.get(c, 501) is None
    db.tg_messages.track(c, 502, ref=("draft", 9))  # object of an extension
    assert (db.tg_messages.get(c, 502)["ref_kind"], db.tg_messages.get(c, 502)["ref_id"]) == ("draft", 9)


def test_chat_deep_pending(c):
    for i in range(12):
        db.chat_log.add(c, "user" if i % 2 == 0 else "assistant", text=f"m{i}", channel="telegram")
    last = db.chat_log.last(c, 10)
    assert [r["text"] for r in last] == [f"m{i}" for i in range(2, 12)]  # from the oldest to the most recent

    a = db.deep_requests.create(c, "question?")
    b = db.deep_requests.create_answered(c, "other?", first_answer="first answer", channel="voice")
    assert db.deep_requests.start(c, b)["first_answer"] == "first answer"
    assert db.deep_requests.start(c, b) is None  # already running: only once
    db.deep_requests.finish(c, b, status="done", cost=0.12)
    db.deep_requests.finish(c, a, status="failed", cost=None)
    assert db.deep_requests.start(c, a) is None

    p = db.pending_actions.create(c, '{"type": "close_followup", "topic_id": 1}')
    assert db.pending_actions.resolve(c, p, "done")["action"] == {"type": "close_followup", "topic_id": 1}
    assert db.pending_actions.resolve(c, p, "rejected") is None  # single use


# --- events ---------------------------------------------------------------------------------------
def test_events(c):
    mid = _mail(c, 1)
    e = _event(c, "Flight AF1", start=datetime(2030, 1, 10, 9), reference="ABC123", message_id=mid, flight_no="AF1")
    h = _event(c, "Paris hotel", kind="hotel", start=datetime(2030, 1, 10), has_time=False, location="Paris")
    x = _event(c, "Cancelled train", kind="train", start=datetime(2030, 1, 11, 8), status="cancelled")
    assert db.events.get(c, e["id"])["flight_no"] == "AF1"
    assert db.events.find_by_reference(c, "ABC123", kind="flight", title="other title", start=datetime(2030, 1, 10, 22))["id"] == e["id"]
    assert db.events.find_by_reference(c, "ABC123", kind="flight", title="other title", start=datetime(2030, 1, 12)) is None
    assert db.events.find_by_title_start(c, "Paris hotel", datetime(2030, 1, 10))["id"] == h["id"]

    f = ("flight", "Flight AF1", datetime(2030, 1, 10, 11), None, True, None, "ABC123", None, "changed", mid, None)
    db.events.update_from_mail(c, e["id"], f)
    e2 = db.events.get(c, e["id"])
    assert (e2["starts_at"], e2["status"], e2["flight_no"]) == (datetime(2030, 1, 10, 11), "changed", "AF1")  # kept

    db.events.set_place(c, e["id"], tz="Europe/Paris", city="Paris", arrival_tz="Asia/Nicosia", place_of="", place_v=2)
    assert db.events.get(c, e["id"])["arrival_tz"] == "Asia/Nicosia"
    db.events.set_gcal_id(c, h["id"], gcal_id=42)

    day = datetime(2030, 1, 10)
    assert [r["id"] for r in db.events.active_between(c, start=day, end=day + timedelta(days=2))] == [h["id"], e["id"]]
    assert [r["id"] for r in db.events.active_not_in_gcal_between(c, start=day, end=day + timedelta(days=2))] == [e["id"]]
    assert {r["id"] for r in db.events.active_of_kinds_between(c, ["flight", "train"], start=day, end=day + timedelta(days=2))} \
        == {e["id"]}
    assert [r["id"] for r in db.events.active_near(c, exclude_id=e["id"], start=day, end=day + timedelta(days=7))] == [h["id"]]
    assert [r["id"] for r in db.events.of_kinds_latest_first(c, ["flight", "train", "hotel"])] == [x["id"], e["id"],
                                                                                              h["id"]]
    assert db.events.around_now(c) == []  # 2030: beyond 6 months
    soon = _event(c, "Flight tomorrow", start=(NOW + timedelta(days=1)).replace(tzinfo=None))
    assert [r["id"] for r in db.events.recent_flights(c)] == [soon["id"], e["id"]]
    assert [r["id"] for r in db.events.around_now(c)] == [soon["id"]]

    db.gcal.upsert_calendar(c, "me", summary="Me", is_primary=True, access_role="owner", selected=True)
    _gcal_event(c, "appt", "Dentist", datetime(2030, 1, 10, 15, tzinfo=UTC), location="Nicosia")
    hints = db.events.agenda_hints_around(c, date(2030, 1, 10))
    assert {(r["t"], r["l"]) for r in hints} == {("Flight AF1", None), ("Paris hotel", "Paris"), ("Dentist", "Nicosia")}


# --- facts and fact_changes -----------------------------------------------------------------------------
def test_facts(c):
    db.facts.add_said(c, "Lives in Nicosia", source="user", category="housing")
    said = db.facts.active(c)[0]["id"]
    mid = _mail(c, 1)
    f1 = db.facts.add_from_source(c, "Works at X", category="work", subject="employeur", message_id=mid,
                                  document_id=None, seen_at=NOW)
    f2 = db.facts.add_from_source(c, "Likes tea", category=None, subject=None, message_id=None, document_id=None, seen_at=NOW)
    assert db.facts.get(c, f1)["source"] == "email" and db.facts.text(c, f1) == "Works at X"
    assert db.facts.text(c, 999) is None
    assert [f["id"] for f in db.facts.active(c)] == [said, f1, f2]  # by category, miscellaneous at the end
    assert [f["id"] for f in db.facts.active_summary(c, trusted_only=True)] == [said]
    assert len(db.facts.active_summary(c)) == 3
    assert db.facts.trusted_current_texts(c) == ["Lives in Nicosia"]
    assert len(db.facts.active_provenance(c)) == 3
    known = ["housing", "work"]
    assert [f["id"] for f in db.facts.active_in_category(c, "work", known)] == [f1]
    assert [f["id"] for f in db.facts.active_in_category(c, None, known)] == [f2]  # miscellaneous
    assert db.facts.count_by_category(c) == {"housing": 1, "work": 1, "misc": 1}
    assert db.facts.confirm_category(c, "work", known) == 1
    assert db.facts.confirm_category(c, "work", known) == 0  # already approved
    assert db.facts.trusted_current_texts(c) == ["Lives in Nicosia", "Works at X"]

    prev = db.facts.get(c, f1)
    db.facts.add_change(c, f1, kind="refine", prev=prev)
    db.facts.refine(c, f1, text="Works at Y", category=None, subject=None, message_id=mid, document_id=None, seen_at=NOW)
    f = db.facts.get(c, f1)
    assert (f["text"], f["category"], f["confirmed"]) == ("Works at Y", "work", False)
    ch = db.facts.unannounced_changes(c)
    assert [(r["kind"], r["prev_text"], r["text"]) for r in ch] == [("refine", "Works at X", "Works at Y")]
    db.facts.mark_announced(c, [r["id"] for r in ch])
    assert db.facts.unannounced_changes(c) == []
    undone = db.facts.undo_change(c, ch[0]["id"])
    assert undone["prev_text"] == "Works at X" and db.facts.undo_change(c, ch[0]["id"]) is None
    db.facts.restore(c, f1, text=undone["prev_text"], seen_at=undone["prev_seen_at"], message_id=undone["prev_message_id"],
                     document_id=undone["prev_document_id"], confirmed=undone["prev_confirmed"])
    assert (db.facts.get(c, f1)["text"], db.facts.get(c, f1)["confirmed"]) == ("Works at X", True)

    db.facts.end(c, f2, date(2030, 1, 1))
    assert db.facts.get(c, f2)["valid_until"] == date(2030, 1, 1)
    db.facts.end(c, f2, None)
    db.facts.retire(c, f2)
    assert not db.facts.get(c, f2)["active"]

    # proposal to replace a fact said by the user
    p = db.facts.add_proposal(c, "Lives in Paris", category=None, subject=None, message_id=mid, document_id=None,
                              seen_at=NOW, proposed_for=said)
    assert db.facts.proposal_exists(c, said, "Lives in Paris") and not db.facts.proposal_exists(c, said, "other")
    db.facts.add_change(c, p, kind="proposal", prev=None)
    pch = db.facts.unannounced_changes(c)[0]
    assert pch["old_text"] == "Lives in Nicosia"
    assert db.facts.undo_change(c, pch["id"]) is None  # a proposal cannot be undone with ↩️
    assert db.facts.close_proposal(c, pch["id"]) == p
    assert db.facts.close_proposal(c, pch["id"]) is None
    db.facts.accept_proposal(c, p)
    f = db.facts.get(c, p)
    assert (f["active"], f["proposed_for"], f["confirmed"]) == (True, None, True)

    assert db.facts.forget(c, said) == "Lives in Nicosia"
    assert db.facts.forget(c, said) is None
    db.facts.deactivate(c, f1)
    assert not db.facts.get(c, f1)["active"]
    db.facts.delete(c, f2)
    assert db.facts.get(c, f2) is None


# --- llm_usage ------------------------------------------------------------------------------------------
def test_usage(c):
    d = date.today()
    db.usage.add_call(c, day=d, model="claude-x", purpose="tri", i=100, o=10, cw=5, cr=50)
    db.usage.add_call(c, day=d, model="claude-x", purpose="tri", i=100, o=10, cw=0, cr=0)
    db.usage.add_tokens(c, day=d, model="rt:m:audio", purpose="voice", calls=0, i=7, o=8, cr=9)
    db.usage.add_count(c, day=d, model="api:flightaware", purpose="flights", n=3)
    db.usage.add_count(c, day=d - timedelta(days=40), model="api:flightaware", purpose="flights", n=5)  # previous month
    db.usage.add_audio_seconds(c, day=d, model="stt:w", seconds=12)
    db.usage.add_audio_seconds(c, day=d, model="stt:w", seconds=3)
    db.usage.add_call(c, day=d, model="claude-x", purpose="facts", i=1, o=1, cw=0, cr=0)
    db.usage.add_call(c, day=d, model="claude-x", purpose="document", i=4, o=2, cw=0, cr=0)

    day = {r["model"]: r for r in db.usage.day_by_model(c, d)}
    assert (day["claude-x"]["calls"], day["claude-x"]["i"], day["claude-x"]["cw"], day["claude-x"]["cr"]) == (4, 205, 5, 50)
    assert (day["stt:w"]["calls"], day["stt:w"]["i"]) == (2, 15)
    assert (day["rt:m:audio"]["calls"], day["rt:m:audio"]["o"], day["rt:m:audio"]["cr"]) == (0, 8, 9)
    month = {r["model"]: r for r in db.usage.month_by_model(c)}
    assert set(month) == {"claude-x", "rt:m:audio", "api:flightaware", "stt:w"}
    assert month["api:flightaware"]["calls"] == 3  # the row from 40 days ago is in another month
    assert db.usage.month_calls(c, "api:flightaware") == 3
    tot = {r["model"]: r for r in db.usage.totals_by_model(c)}
    assert tot["api:flightaware"]["i"] == 8
    assert [(r["model"], r["i"]) for r in db.usage.totals_by_model_for(c, "facts")] == [("claude-x", 1)]
    costs = db.usage.document_costs(c, "claude-x")
    assert set(costs) == {"document"} and costs["document"]["calls"] == 1


# --- bank -----------------------------------------------------------------------------------------------
def _tx(day, amount, cp="Netflix", status="BOOK", ext=None, key=None, raw=None, currency="EUR", label=None):
    return {"status": status, "amount": Decimal(amount), "currency": currency, "orig_amount": None,
            "orig_currency": None, "booked": day, "value_date": day, "tx_date": day, "day": day, "counterparty": cp,
            "label": label, "mcc": None, "bank_code": None, "key": key or cp.lower(), "raw": raw or {},
            "ext_id": ext or f"h:{cp}:{day}:{amount}"}


def _account(c) -> int:
    db.bank.upsert_session(c, "s1", aspsp="Revolut", country="CY", valid_until=(NOW + timedelta(days=90)).isoformat())
    db.bank.upsert_account(c, "h1", uid="u1", session_id="s1", aspsp="Revolut", name="Account", iban="CY00",
                           currency="EUR", product="Standard")
    return db.bank.session_accounts(c, "s1")[0]["id"]


def test_bank_sessions_accounts(c):
    acc = _account(c)
    assert db.bank.active_session(c)["session_id"] == "s1"
    assert [a["id"] for a in db.bank.active_accounts(c)] == [acc]
    db.bank.set_balance(c, acc, balance=Decimal("150.00"), balance_type="ITAV", history_from=date(2026, 1, 1))
    assert db.bank.history_start(c) == date(2026, 1, 1)
    assert [a["id"] for a in db.bank.active_accounts_with_balance(c)] == [acc]
    db.bank.set_low_alerted(c, acc, True)
    assert db.bank.active_accounts(c)[0]["low_alerted"]
    db.bank.replace_active_sessions(c)
    db.bank.deactivate_accounts(c)
    assert db.bank.active_session(c) is None and db.bank.active_accounts(c) == []
    db.bank.upsert_session(c, "s2", aspsp="Revolut", country="CY", valid_until=None)
    db.bank.upsert_account(c, "h1", uid="u2", session_id="s2", aspsp="Revolut", name="Account", iban="CY00",
                           currency="EUR", product="Standard")  # same account
    assert [a["id"] for a in db.bank.session_accounts(c, "s2")] == [acc]
    db.bank.expire_active_sessions(c)
    assert db.bank.active_session(c) is None


def test_bank_statement_pending_entries(c):
    acc = _account(c)
    d = date(2030, 1, 10)
    pend = _tx(d, "-12.50", "Coffee", status="PDNG", ext="h:p1")
    pid = db.bank.insert_transaction(c, acc, pend)
    assert db.bank.update_by_ext_id(c, acc, {**pend, "label": "updated"}) == pid
    assert db.bank.update_by_ext_id(c, acc, _tx(d, "-1", ext="h:unknown")) is None
    booked = _tx(d + timedelta(days=2), "-12.50", "Coffee", ext="r:42")
    assert db.bank.pending_counterpart(c, acc, booked) == pid
    assert db.bank.pending_counterpart(c, acc, {**booked, "amount": Decimal("-13")}) is None
    db.bank.replace_pending(c, pid, booked)
    t = db.bank.get_transaction(c, pid)
    assert (t["ext_id"], t["status"], t["day"]) == ("r:42", "BOOK", d + timedelta(days=2))
    other = db.bank.insert_transaction(c, acc, _tx(d, "-3", "Bus", status="PDNG", ext="h:p2"))
    db.bank.mark_vanished_pending(c, acc, since=d, seen_ext_ids=["r:42"])
    assert db.bank.get_transaction(c, other)["status"] == "gone"
    assert db.bank.last_booked_day(c, acc) == d + timedelta(days=2)
    assert db.bank.first_day(c, acc) == d
    assert [r["id"] for r in db.bank.alive_by_ids(c, [pid, other])] == [pid]


def test_bank_categories(c):
    acc = _account(c)
    d = date(2030, 1, 10)
    a = db.bank.insert_transaction(c, acc, _tx(d, "-9.99", "Netflix"))
    b = db.bank.insert_transaction(c, acc, _tx(d, "-20", "Unknown Ltd", key="unknown ltd"))
    cc = db.bank.insert_transaction(c, acc, _tx(d, "-5", "Unknown Ltd London", key="unknown ltd london"))
    assert {r["id"] for r in db.bank.uncategorized(c)} == {a, b, cc}
    db.bank.save_category(c, "-netflix", category="subscriptions", source="haiku", note="streaming")
    db.bank.save_user_category(c, "-unknown ltd", category="leisure")
    db.bank.save_category(c, "-unknown ltd", category="other", source="sonnet_web", note=None)  # keeps the user's
    assert db.bank.known_categories(c) == {"-netflix": "subscriptions", "-unknown ltd": "leisure"}
    assert db.bank.known_categories_with_source(c)["-unknown ltd"] == ("leisure", "user")
    db.bank.set_category(c, a, category="subscriptions", source="table")
    db.bank.set_category_many(c, [b, cc], category="other", source="default")
    assert {r["id"] for r in db.bank.doubtful_others(c)} == {b, cc}
    assert db.bank.others_total(c) == {"n": 2, "s": Decimal("-25.00")}
    assert sorted(r["counterparty_key"] for r in db.bank.keys_like(c, "unknown ltd")) == ["unknown ltd",
                                                                                          "unknown ltd london"]
    assert {r["credit"] for r in db.bank.keys_like(c, "unknown")} == {False}
    assert db.bank.set_user_category_like(c, "unknown ltd", category="shopping") == 2
    assert db.bank.doubtful_others(c) == []
    assert {r["category_src"]: r["n"] for r in db.bank.count_by_category_source(c)} == {"table": 1, "user": 2}
    db.bank.reset_auto_categories(c)
    assert db.bank.known_categories(c) == {"-unknown ltd": "leisure"}
    assert [r["id"] for r in db.bank.uncategorized(c)] == [a]  # the user's corrections remain
    assert {r["id"] for r in db.bank.all_counterparties(c)} == {a, b, cc}
    db.bank.set_counterparty_key(c, a, "netflix com")
    assert db.bank.get_transaction(c, a)["counterparty_key"] == "netflix com"


def test_bank_alerts_and_matches(c):
    acc = _account(c)
    d = date(2030, 3, 15)
    prev = [db.bank.insert_transaction(c, acc, _tx(d - timedelta(days=30 * i), "-9.99", "Netflix")) for i in (1, 2, 3)]
    db.bank.insert_transaction(c, acc, _tx(d - timedelta(days=10), "5", "Netflix", ext="credit"))  # other direction
    cur = db.bank.insert_transaction(c, acc, _tx(d, "-9.99", "Netflix"))
    dup = db.bank.insert_transaction(c, acc, _tx(d + timedelta(days=2), "-9.99", "Netflix", ext="dup"))
    rec = db.bank.recurring(c, "netflix", before=d)
    assert [r["day"] for r in rec] == [d - timedelta(days=30 * i) for i in (1, 2, 3)]  # most recent first, debits
    assert [r["amount"] for r in db.bank.recurring(c, "netflix", before=d, amount_sign=1)] == [Decimal("5.00")]
    assert db.bank.duplicate_of(c, db.bank.get_transaction(c, dup))["id"] == cur
    assert db.bank.duplicate_of(c, db.bank.get_transaction(c, cur)) is None  # only an earlier transaction
    assert db.bank.duplicate_of(c, db.bank.get_transaction(c, prev[0])) is None  # 30 days apart

    db.bank.mark_notified(c, cur)
    assert db.bank.get_transaction(c, cur)["notified"]
    t = db.topics.create(c, kind="invoice_payment", title="Netflix", counterpart=None, expected_by=None, created_at=NOW)
    m = db.bank.propose_match(c, cur, topic_id=t)
    assert m is not None and db.bank.propose_match(c, cur, topic_id=t) is None
    assert db.bank.proposed_match(c, m)["tx_id"] == cur
    db.bank.set_match_status(c, m, "done")
    assert db.bank.proposed_match(c, m) is None
    db.bank.link_topic(c, cur, topic_id=t)
    assert db.bank.get_transaction(c, cur)["topic_id"] == t
    assert [(r["title"], r["amount"]) for r in db.bank.settled_topics(c, start=d, end=d + timedelta(days=1))] == \
        [("Netflix", Decimal("-9.99"))]


def test_bank_summaries(c):
    acc = _account(c)
    d = date(2030, 3, 1)
    rows = [("-100", "Carrefour", "groceries"), ("-50.50", "Carrefour", "groceries"), ("-30", "Uber", "transport"),
            ("2000", "Employer", "income"), ("-500", "Vault", "internal_transfers"), ("-80", "Notary", "real_estate")]
    for i, (amt, cp, cat) in enumerate(rows):
        tid = db.bank.insert_transaction(c, acc, _tx(d + timedelta(days=i), amt, cp, ext=f"s{i}"))
        db.bank.set_category(c, tid, category=cat, source="rule")
    usd = db.bank.insert_transaction(c, acc, _tx(d, "-7", "Shop US", currency="USD", ext="usd"))
    db.bank.set_category(c, usd, category="shopping", source="rule")
    gone = db.bank.insert_transaction(c, acc, _tx(d, "-999", "Cancelled", status="gone", ext="gone"))
    db.bank.set_category(c, gone, category="shopping", source="rule")
    end = date(2030, 4, 1)

    cats = db.bank.by_category(c, start=d, end=end, excluded=["internal_transfers"])  # EUR only, vanished excluded
    assert [(r["category"], r["total"], r["n"]) for r in cats] == [
        ("groceries", Decimal("-150.50"), 2), ("real_estate", Decimal("-80.00"), 1),
        ("transport", Decimal("-30.00"), 1), ("income", Decimal("2000.00"), 1)]
    top = db.bank.top_spending(c, start=d, end=end, excluded=["internal_transfers", "real_estate"], limit=8)
    assert [(r["name"], r["total"], r["n"]) for r in top] == [("Carrefour", Decimal("-150.50"), 2),
                                                              ("Uber", Decimal("-30.00"), 1),
                                                              ("Shop US", Decimal("-7.00"), 1)]
    assert [r["counterparty"] for r in db.bank.of_day(c, d, ["internal_transfers"])] == ["Carrefour", "Shop US"]
    assert db.bank.any_between(c, start=d, end=end) and not db.bank.any_between(c, start=end, end=end + timedelta(days=30))

    # subscriptions: at least 3 different months
    for i, m in enumerate((1, 2, 3)):
        db.bank.insert_transaction(c, acc, _tx(date(2030, m, 5), "-9.99", "Spotify", ext=f"sp{i}"))
    subs = db.bank.spending_by_counterparty(c, start=date(2029, 9, 1), end=date(2030, 3, 31), excluded=["internal_transfers"])
    sp = [r for r in subs if r["counterparty_key"] == "spotify"]
    assert len(sp) == 1 and sp[0]["months"] == 3 and sp[0]["days"][0] == date(2030, 3, 5)
    assert all(r["counterparty_key"] != "carrefour" for r in subs)  # a single month

    tot, found, by_cat = db.bank.search(c, since=d, until=date(2030, 3, 31), direction="debit", words=["carrefour"])
    assert (tot["n"], tot["d"], tot["cr"], tot["cur"]) == (2, Decimal("-150.50"), 0, 1)
    assert [r["amount"] for r in found] == [Decimal("-50.50"), Decimal("-100.00")] and by_cat == []
    tot, found, by_cat = db.bank.search(c, category="groceries", limit=1)
    assert tot["n"] == 2 and len(found) == 1
    tot, found, by_cat = db.bank.search(c, direction="credit")
    assert tot["n"] == 1 and tot["cr"] == Decimal("2000.00")
    tot, found, by_cat = db.bank.search(c)
    assert tot["n"] == 10 and tot["cur"] == 2 and len(by_cat) > 1  # more than 3 transactions: breakdown by category


def test_bank_foreign_currencies(c):
    acc = _account(c)
    rate = {"exchange_rate": {"exchange_rate": "1.08"}}
    d = TODAY - timedelta(days=1)
    db.bank.insert_transaction(c, acc, _tx(d, "-10", "Cafe Lisboa", raw=rate, ext="f1"))
    db.bank.insert_transaction(c, acc, _tx(d, "-4", "Taxi Lisboa", raw=rate, ext="f2"))
    db.bank.insert_transaction(c, acc, _tx(d, "-4", "Bakery", raw={"exchange_rate": {"exchange_rate": "1"}},
                                           ext="f3"))
    days = db.bank.foreign_spending_days(c, TODAY - timedelta(days=3))
    assert [(r["day"], sorted(r["names"])) for r in days] == [(d, ["Cafe Lisboa", "Taxi Lisboa"])]
    assert db.bank.any_foreign_since(c, TODAY - timedelta(days=3))
    assert not db.bank.any_foreign_since(c, TODAY)


# --- Google Calendar --------------------------------------------------------------------------------------
def _gcal_event(c, event_id, summary, start, cal="me", **kw) -> dict:
    return db.gcal.upsert_event(
        c, cal, event_id=event_id, recurring_id=kw.get("recurring_id"), ical_uid=None, summary=summary,
        description=kw.get("description"), location=kw.get("location"), starts_at=start,
        ends_at=kw.get("end", start + timedelta(hours=1)), all_day=kw.get("all_day", False), tz=kw.get("tz"),
        status="confirmed", organizer=None, organizer_self=kw.get("organizer_self", False),
        attendees=kw.get("attendees"), my_response=kw.get("my_response"), html_link=None, updated=None,
        raw=kw.get("raw", {"id": event_id}))


def test_gcal(c):
    db.gcal.upsert_calendar(c, "me", summary="Me", is_primary=True, access_role="owner", selected=True)
    db.gcal.upsert_calendar(c, "holidays", summary="Public holidays", is_primary=False, access_role="reader", selected=True)
    db.gcal.upsert_calendar(c, "old", summary="Old", is_primary=False, access_role="owner", selected=True)
    db.gcal.unselect_others(c, ["me", "holidays"])
    assert [k["id"] for k in db.gcal.selected_calendars(c)] == ["me", "holidays"]
    assert db.gcal.count_selected_calendars(c) == 2 and db.gcal.primary_id(c) == "me"
    db.gcal.set_cursor(c, "me", NOW)
    assert db.gcal.selected_calendars(c)[0]["sync_cursor"] is not None

    t0 = datetime(2030, 1, 10, 9, tzinfo=UTC)
    a = _gcal_event(c, "a", "Dentist", t0, location="Nicosia", tz="Asia/Nicosia", organizer_self=True)
    assert a["inserted"] and not _gcal_event(c, "a", "Dentist", t0, location="Nicosia", tz="Asia/Nicosia",
                                             organizer_self=True)["inserted"]
    _gcal_event(c, "b", "Zoom meeting", t0 + timedelta(hours=3), location="https://zoom.us/j/1", my_response="declined")
    f = _gcal_event(c, "c", "Christmas", t0, cal="holidays", location="Everywhere")
    _gcal_event(c, "d", "Old appointment", t0, cal="old")
    r1 = _gcal_event(c, "r_1", "Yoga", t0 + timedelta(days=1), recurring_id="r", location="Studio")
    _gcal_event(c, "bday", "Marie's birthday", datetime(2030, 1, 12, tzinfo=UTC) - timedelta(hours=2),
                all_day=True, raw={"eventType": "birthday", "birthdayProperties": {"type": "birthday"}})
    _gcal_event(c, "self", "My birthday", datetime(2030, 1, 12, tzinfo=UTC) - timedelta(hours=2), all_day=True,
                raw={"eventType": "birthday", "birthdayProperties": {"type": "self"}})

    assert db.gcal.get_active(c, a["id"])["summary"] == "Dentist"
    assert db.gcal.selected_event(c, a["id"])["cal_name"] == "Me"
    assert {e["event_id"] for e in db.gcal.between(c, start=t0, end=t0 + timedelta(hours=6))} == {"a", "c"}  # without the declined one
    assert [e["event_id"] for e in db.gcal.between(c, start=t0, end=t0 + timedelta(hours=6), limit=1)] in (["a"], ["c"])
    assert [e["event_id"] for e in db.gcal.search(c, "dentist", start=None, end=None)] == ["a"]
    assert [e["event_id"] for e in db.gcal.search(c, "", start=t0 + timedelta(hours=2), end=t0 + timedelta(hours=36))] == \
        ["b", "r_1"]  # without words: chronological; declined ones stay visible
    # holidays: read-only; Yoga: recurring; Zoom: declined; birthdays: all day
    assert [e["event_id"] for e in db.gcal.writable_located_between(c, start=t0 - timedelta(hours=1),
                                                                     end=t0 + timedelta(days=2))] == ["a"]
    assert [e["event_id"] for e in db.gcal.own_located_with_tz_between(c, start=t0 - timedelta(hours=1),
                                                                        end=t0 + timedelta(days=2))] == ["a"]
    assert [e["summary"] for e in db.gcal.birthdays_on(c, "Asia/Nicosia", date(2030, 1, 12))] == ["Marie's birthday"]
    assert db.gcal.birthdays_on(c, "Asia/Nicosia", date(2030, 1, 11)) == []
    assert db.gcal.count_active_events(c) == 7

    db.gcal.cancel_event(c, "me", event_id="r")  # recurring event deleted: its occurrences too
    assert db.gcal.get_active(c, r1["id"]) is None
    db.gcal.cancel_missing(c, "holidays", start=t0 - timedelta(days=1), end=t0 + timedelta(days=30), seen_ids=["other"])
    assert db.gcal.get_active(c, f["id"]) is None
    assert db.gcal.count_active_events(c) == 5

    p = db.gcal.add_proposal(c, "update", calendar_id="me", event_id="a", body={"location": "Limassol"},
                             source_event_id=None, text="Move")
    assert db.gcal.get_proposal(c, p)["body"] == {"location": "Limassol"}
    db.gcal.proposal_done(c, p, "a")
    db.gcal.reject_proposal(c, p)  # already done: nothing
    assert db.gcal.get_proposal(c, p)["status"] == "done"
    q = db.gcal.add_proposal(c, "create", calendar_id="primary", event_id=None, body={}, source_event_id=None, text="Add")
    db.gcal.reject_proposal(c, q)
    assert db.gcal.get_proposal(c, q)["status"] == "rejected"


# --- Drive ---------------------------------------------------------------------------------------------
def test_drive_files(c):
    base = lambda name, path: (name, path, "application/pdf", 10, NOW)
    db.drive_files.upsert_pending(c, "f1", base("a.pdf", "Docs/a.pdf"))
    db.drive_files.upsert_referenced(c, "f2", base=base("b.mp4", "Docs/b.mp4"), note="video")
    db.drive_files.insert(c, "f3", base=base("c.pdf", "Elsewhere/c.pdf"), status="proposed", note="a_demander")
    db.drive_files.insert(c, "f4", base=base("d.pdf", "Elsewhere/d.pdf"), status="proposed", note="a_demander")
    db.drive_files.insert(c, "f5", base=base("e.pdf", "Outside/e.pdf"), status="skipped", note="hors perimetre")
    assert db.drive_files.get(c, "f1")["approved"] and db.drive_files.get(c, "f2")["status"] == "referenced"
    assert [r["file_id"] for r in db.drive_files.to_ask(c)] == ["f3", "f4"]
    n3, n4 = db.drive_files.get(c, "f3")["n"], db.drive_files.get(c, "f4")["n"]
    db.drive_files.set_note(c, [n3, n4], f"lot:{n3}")
    assert db.drive_files.to_ask(c) == []
    assert db.drive_files.answer(c, n3, True) == 2  # the whole batch
    assert db.drive_files.answer(c, n3, False) == 0  # already handled
    db.drive_files.set_note(c, [n4], None)
    assert db.drive_files.get(c, "f4")["note"] is None

    assert db.drive_files.count_pending(c) == 3 and db.drive_files.any_pending(c)
    assert db.drive_files.next_pending(c)["file_id"] in ("f1", "f3", "f4")
    db.drive_files.failed(c, "f3", tries=3, status="error", note="RuntimeError: x")
    db.drive_files.indexed(c, "f1")
    r = db.drive_files.get(c, "f1")
    assert (r["status"], r["indexed_modified"]) == ("indexed", r["modified_at"])
    db.drive_files.update_approved(c, "f1", base=base("a2.pdf", "Docs/a2.pdf"), status="pending")
    assert (db.drive_files.get(c, "f1")["name"], db.drive_files.get(c, "f1")["tries"]) == ("a2.pdf", 0)
    db.drive_files.update_seen(c, "f5", base=base("e.pdf", "Outside/e2.pdf"), status="skipped", note="hors perimetre")
    assert db.drive_files.get(c, "f5")["path"] == "Outside/e2.pdf"
    db.drive_files.mark_gone(c, "f5")
    assert "f5" not in db.drive_files.present_ids(c)
    assert db.drive_files.import_counts(c) == {"ok": 0, "err": 1}


# --- reminders ---------------------------------------------------------------------------------------------
def test_reminders(c):
    start = NOW + timedelta(hours=10)
    key = "appointment:events:1:x"
    db.reminders.add_auto(c, key, kind="appointment", src="events", src_id=1, starts_at=start,
                          due_at=NOW - timedelta(minutes=1), expires_at=start - timedelta(minutes=30))
    db.reminders.add_auto(c, key, kind="appointment", src="events", src_id=1, starts_at=start, due_at=NOW,
                          expires_at=start)  # same key: only once
    db.reminders.add_auto(c, "checkin:events:2:x", kind="checkin", src="events", src_id=2, starts_at=start,
                          due_at=NOW + timedelta(hours=1), expires_at=start)
    mine = db.reminders.add_request(c, "Call mom", NOW - timedelta(minutes=5))
    later = db.reminders.add_request(c, "Go out", NOW + timedelta(hours=2))
    assert db.reminders.get(c, mine)["kind"] == "request"
    assert [r["text"] for r in db.reminders.pending_requests(c)] == ["Call mom", "Go out"]
    assert [r["kind"] for r in db.reminders.pending_auto(c)] == ["appointment", "checkin"]
    due = db.reminders.due(c, NOW)
    assert [r["id"] for r in due] == [mine, due[1]["id"]] and due[1]["kind"] == "appointment"

    day0 = NOW - timedelta(hours=1)
    db.reminders.mark(c, mine, status="sent", tg_message_id=9)
    db.reminders.mark(c, due[1]["id"], status="sent", note=None, tg_message_id=10)
    assert db.reminders.get(c, mine)["sent_at"] is not None
    assert db.reminders.auto_sent_since(c, day0) == 1  # requests do not count
    db.reminders.mark(c, due[1]["id"], status="skipped", note="too late")
    assert db.reminders.get(c, due[1]["id"])["sent_at"] is None
    assert db.reminders.cancel_request(c, later)["note"] == "cancelled by the user"
    assert db.reminders.cancel_request(c, later) is None
    assert db.reminders.cancel_request(c, due[1]["id"]) is None  # not a request


# --- location --------------------------------------------------------------------------------------------------
def test_locations(c):
    t = NOW - timedelta(days=20)
    db.locations.upsert(c, "utilisateur:1", starts_at=t, tz="Europe/Lisbon", city="Lisbon", country="PT", source="user")
    db.locations.upsert(c, "events:1", starts_at=t + timedelta(days=1), tz="Europe/Paris", city="Paris", country=None,
                        source="trip", status="active",
                        ends_at=t + timedelta(days=3), note="flight")
    db.locations.reject_ref(c, "events:1", note="event cancelled")
    db.locations.upsert(c, "events:1", starts_at=t + timedelta(days=2), tz="Europe/Paris", city="Paris", country=None,
                        source="trip")  # stays rejected
    r = [x for x in db.locations.active(c)]
    assert [x["ref"] for x in r] == ["utilisateur:1"]
    lid = r[0]["id"]
    assert db.locations.get(c, lid)["city"] == "Lisbon"
    assert db.locations.exists_ref(c, "events:1") and not db.locations.exists_ref(c, "x")

    p = db.locations.propose_from_agenda(c, "gcal:me:a", starts_at=NOW + timedelta(days=5), tz="Asia/Tokyo", city="Tokyo", note="Conf")
    assert p["status"] == "proposed" and p["source"] == "calendar"
    assert db.locations.agenda_hint_on(c, "Asia/Tokyo", NOW + timedelta(days=5))
    assert not db.locations.agenda_hint_on(c, "Asia/Tokyo", NOW + timedelta(days=6))
    b = db.locations.propose_from_bank(c, "bank:2030-01-01", starts_at=NOW, tz="Europe/Rome", city=None, country="IT", note="Bar")
    assert b["source"] == "bank" and db.locations.propose_from_bank(c, "bank:2030-01-01", starts_at=NOW, tz="Europe/Rome",
                                                                      city=None, country="IT", note="Bar") is None
    assert db.locations.answer(c, p["id"], True)["status"] == "active"
    assert db.locations.answer(c, p["id"], False) is None  # already handled
    assert db.locations.answer(c, b["id"], False)["status"] == "rejected"

    assert db.locations.last_start_before(c, NOW) == t
    assert db.locations.any_active_between(c, start=NOW, end=NOW + timedelta(days=30))
    assert not db.locations.any_active_between(c, start=NOW + timedelta(days=6), end=NOW + timedelta(days=30))
    assert [x["ref"] for x in db.locations.active_between(c, start=t - timedelta(days=1), end=NOW + timedelta(days=10))] == \
        ["utilisateur:1", "gcal:me:a"]
    assert db.locations.mark_stale_asked(c, lid) and not db.locations.mark_stale_asked(c, lid)


# --- parcels, flights, voice ------------------------------------------------------------------------------------
def test_parcels(c):
    t = db.topics.create(c, kind="order", title="Zalando shoes", counterpart="Zalando", expected_by=None, created_at=NOW)
    a = db.parcels.add(c, "1Z1", topic_id=None, carrier=None, asked=False)
    assert db.parcels.add(c, "1Z1", topic_id=t, carrier="UPS", asked=True) == a  # completes the follow-up and the carrier
    p = db.parcels.by_number(c, "1Z1")[0]
    assert (p["topic_id"], p["carrier"], p["asked"], p["next_at"]) == (t, "UPS", True, None)
    b = db.parcels.add(c, "LP2", topic_id=None, carrier="La Poste", asked=False)

    db.parcels.registered(c, "1Z1", 100002)
    db.parcels.register_failed(c, "LP2", error="invalid number")
    assert db.parcels.month_registered(c) == 1
    assert db.parcels.by_number(c, "LP2")[0]["error"] == "invalid number"
    assert [p["id"] for p in db.parcels.due(c, NOW)] == [a]  # LP2: new attempt tomorrow

    st = {"status": "InTransit", "sub_status": "x", "last_event": "Departed", "last_event_at": NOW, "carrier_code": None}
    db.parcels.save_status(c, a, st=st, events_json='[{"e": 1}]', checked_at=NOW, next_at=NOW + timedelta(hours=6),
                           alerted=None, stuck=False, final=False)
    p = db.parcels.by_number(c, "1Z1")[0]
    assert (p["status"], p["alerted"], p["carrier_code"], p["events"]) == ("InTransit", None, 100002, [{"e": 1}])
    db.parcels.save_status(c, a, st={**st, "status": "Delivered"}, events_json="[]", checked_at=NOW, next_at=NOW,
                           alerted="Delivered", stuck=True, final=True)
    p = db.parcels.by_number(c, "1Z1")[0]
    assert (p["alerted"], p["stuck_alerted"], p["done_at"] is not None) == ("Delivered", True, True)
    db.parcels.refresh_status(c, b, st={**st, "status": "NotFound"}, events_json="[]")
    db.parcels.set_next(c, b, NOW - timedelta(minutes=1))
    assert [p["id"] for p in db.parcels.due(c, NOW)] == [b]

    assert [p["number"] for p in db.parcels.search(c, number="", q="zalando")] == ["1Z1"]
    assert [p["number"] for p in db.parcels.search(c, number="LP2", q="LP2")] == ["LP2"]
    assert [p["number"] for p in db.parcels.search(c, number="", q="")] == ["LP2", "1Z1"]  # ongoing first
    assert [p["number"] for p in db.parcels.by_ids(c, [a, b])] == ["LP2", "1Z1"]

    db.topics.set_status(c, t, "done")
    c2 = db.parcels.add(c, "1Z3", topic_id=t, carrier=None, asked=False)
    db.parcels.close_finished(c, 60)
    assert db.parcels.by_ids(c, [c2])[0]["done_at"] is not None  # follow-up closed
    assert db.parcels.by_number(c, "LP2")[0]["done_at"] is None


def test_flights(c):
    soon = (NOW + timedelta(hours=20)).replace(tzinfo=None)
    e = _event(c, "Flight AF1", start=soon, flight_no="AF1")
    _event(c, "Cancelled flight", start=soon, status="cancelled")
    rows = db.flights.upcoming_with_status(c, start=soon - timedelta(days=1), end=soon + timedelta(days=1))
    assert [(r["id"], r["s_ident"]) for r in rows] == [(e["id"], None)]
    db.flights.save_error(c, e["id"], ident="AF1", next_at=NOW + timedelta(minutes=30), error="outage")
    assert db.flights.get(c, e["id"])["error"] == "outage"
    db.flights.save(c, e["id"], ident="AF1", data_json='{"status": "Scheduled"}', checked_at=NOW,
                    next_at=NOW + timedelta(hours=1), alerted_json='{"gate": "A1"}')
    s = db.flights.get(c, e["id"])
    assert (s["data"], s["alerted"], s["error"]) == ({"status": "Scheduled"}, {"gate": "A1"}, None)
    db.flights.save_data(c, e["id"], ident="AF1", data_json='{"status": "Delayed"}')
    s = db.flights.get(c, e["id"])
    assert (s["data"], s["alerted"]) == ({"status": "Delayed"}, {"gate": "A1"})  # alerts kept
    r = db.flights.upcoming_with_status(c, start=soon - timedelta(days=1), end=soon + timedelta(days=1))[0]
    assert (r["s_ident"], r["s_alerted"]) == ("AF1", {"gate": "A1"})


def test_voice(c):
    sid = db.voice.create(c, "gpt-realtime", 600)
    other = db.voice.create(c, "gpt-realtime", 600)
    assert db.voice.count_last_hour(c) == 2
    assert len(db.voice.started_since(c, NOW - timedelta(hours=1))) == 2
    db.voice.cancel(c, other)
    with c.transaction():
        r = db.voice.lock(c, sid)
        assert r["ended_at"] is None
        r = db.voice.seen(c, sid)
        db.voice.add_turn(c, sid, idx=0, role="user", text="Hello")
        db.voice.add_turn(c, sid, idx=0, role="user", text="duplicate ignored")
        db.voice.set_usage(c, sid, usage={"in": 10}, cost=0.05)
    assert db.voice.has_turns(c, sid) and not db.voice.has_turns(c, other)
    assert db.voice.count_ask(c, sid, grace=30, max_asks=2) and db.voice.count_ask(c, sid, grace=30, max_asks=2)
    assert not db.voice.count_ask(c, sid, grace=30, max_asks=2)  # cap on questions
    assert db.voice.stale_ids(c, 3600) == [] and db.voice.stale_ids(c, -1) == [sid]
    ended = db.voice.end(c, sid)
    assert ended["usage"] == {"in": 10} and float(ended["cost"]) == 0.05
    assert db.voice.end(c, sid) is None
    assert not db.voice.count_ask(c, sid, grace=30, max_asks=5)  # call ended
    assert sorted(float(r["cost"]) for r in db.voice.this_month(c)) == [0.0, 0.05]


# --- emails and documents -----------------------------------------------------------------------------------
def test_messages_documents_phase3(c):
    m1 = _mail(c, 1, sent_at=NOW - timedelta(days=10), summary="Zalando invoice", body="Thank you for your Zalando purchase")
    _mail(c, 2, sent_at=NOW - timedelta(days=1), subject="Zalando shipped", summary="Zalando parcel", body="x")
    _mail(c, 3, subject="Other", summary="Nothing", body="nothing")
    near = db.messages.mentioning(c, "zalando", near=(NOW - timedelta(days=1)).date(), limit=2)
    assert [m["subject"] for m in near] == ["Zalando shipped", "Order 42"]
    back = db.messages.facts_backlog(c)
    assert back["n"] == 3 and back["ch"] > 0
    assert db.messages.pending_notice(c, m1) is None
    db.messages.set_notice(c, m1, {"text": "🔔 Shop", "buttons": [[["Draft", "d:1"]]], "topic_id": 1, "todo_id": None})
    assert db.messages.pending_notice(c, m1)["buttons"] == [[["Draft", "d:1"]]]
    db.messages.set_notice(c, m1, None)
    assert db.messages.pending_notice(c, m1) is None

    db.documents.insert_attachment(c, m1, filename="invoice.pdf", mime="application/pdf", size=10, sha256="s1",
                                   path="/p", pages=2, method="transcription",
                                   text="text", summary="Invoice")
    db.documents.insert_attachment(c, m1, filename="notes.txt", mime="text/plain", size=10, sha256="s2", path="/p2",
                                   pages=1, method="text", text="t", summary="Notes")
    assert db.documents.facts_backlog(c)["n"] == 2
    pdf = db.documents.pdf_stats(c)
    assert (pdf["n"], pdf["scans"], float(pdf["pages"])) == (1, 1, 2.0)
