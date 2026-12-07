"""Flights (FlightAware) and parcels (17TRACK): logic without network or database."""
from datetime import UTC, datetime, timedelta

from assistant.connectors.flights import client as flights
from assistant.connectors.parcels import client as parcels
from assistant.features import travel

UTC = UTC


def test_flight_number():
    assert flights.normalize("AF 1234") == "AF1234"
    assert flights.normalize("a3 0613") == "A3613"
    assert flights.normalize("U2-1234") == "U21234"
    assert flights.normalize("PNR X7K2PQ") is None
    assert flights.normalize("Paris") is None
    assert flights.ident_of({"kind": "flight", "flight_no": None, "title": "Flight AF1234 Paris-Orly → Nice"}) == "AF1234"
    assert flights.ident_of({"kind": "flight", "flight_no": "W64321", "title": "Flight"}) == "W64321"
    assert flights.ident_of({"kind": "train", "flight_no": None, "title": "TGV 6201"}) is None


def _f(**kw):
    base = {"ident_iata": "A3613", "scheduled_out": "2026-11-20T10:00:00Z", "estimated_out": "2026-11-20T10:00:00Z",
            "scheduled_in": "2026-11-20T13:30:00Z", "cancelled": False, "diverted": False, "status": "Scheduled",
            "origin": {"code_iata": "LCA", "city": "Nicosia", "timezone": "Asia/Nicosia"},
            "destination": {"code_iata": "ATH", "city": "Athens", "timezone": "Europe/Athens"}}
    base.update(kw)
    return flights.simplify(base)


def test_choice_of_the_right_flight():
    a = {"scheduled_out": "2026-11-19T10:00:00Z"}
    b = {"scheduled_out": "2026-11-20T10:05:00Z"}
    assert flights.pick([a, b], datetime(2026, 11, 20, 10, 0, tzinfo=UTC)) is b


def test_flight_alerts():
    now = datetime(2026, 11, 20, 7, 0, tzinfo=UTC)
    booked = datetime(2026, 11, 20, 10, 0, tzinfo=UTC)
    lines, st = flights.changes(_f(), {}, booked, now)
    assert lines == [] and st["sched_checked"]
    lines, st = flights.changes(_f(estimated_out="2026-11-20T10:45:00Z"), st, booked, now)
    assert any("Delay of 45 min" in x for x in lines) and st["delay"] == 45
    lines, st = flights.changes(_f(estimated_out="2026-11-20T10:50:00Z"), st, booked, now)
    assert lines == []  # 5 more minutes: no new message
    lines, st = flights.changes(_f(estimated_out="2026-11-20T10:50:00Z", gate_origin="B12", terminal_origin="1"), st,
                                booked, now)
    assert any("Gate B12" in x for x in lines)
    lines, st = flights.changes(_f(gate_origin="B14", terminal_origin="1"), st, booked, now)
    assert any("before: B12" in x for x in lines) and any("Back on time" in x for x in lines)
    lines, st = flights.changes(_f(cancelled=True), st, booked, now)
    assert any("Flight cancelled" in x for x in lines)
    assert flights.changes(_f(cancelled=True), st, booked, now)[0] == []  # only once


def test_schedule_different_from_the_booking():
    lines, _ = flights.changes(_f(scheduled_out="2026-11-20T11:00:00Z", estimated_out="2026-11-20T11:00:00Z"), {},
                               datetime(2026, 11, 20, 10, 0, tzinfo=UTC), datetime(2026, 11, 20, 6, 0, tzinfo=UTC))
    assert any("differs from your booking" in x for x in lines)


def test_local_times_displayed():
    s = flights.fmt(_f(estimated_out="2026-11-20T10:30:00Z", gate_origin="B12"))
    assert "Nicosia → Athens" in s and "12:30 instead of 12:00" in s and "gate B12" in s and "15:30" in s


def test_polling_interval():
    dep = datetime(2026, 11, 20, 10, 0, tzinfo=UTC)
    assert flights._interval(dep, dep - timedelta(hours=20)) <= timedelta(hours=6)
    assert flights._interval(dep, dep - timedelta(hours=2)) == timedelta(minutes=30)
    assert flights._interval(dep, dep + timedelta(hours=4)) is None


def test_tracking_numbers():
    assert parcels.clean("1Z 999 AA1 0123 4567 84") == "1Z999AA10123456784"
    assert parcels.clean("order") is None
    assert parcels.clean("12345") is None
    txt = "Your parcel RR123456789FR is on its way. Tracking number: 00340434161234567890. Order no. 4061234."
    assert parcels.find_numbers(txt) == ["RR123456789FR", "00340434161234567890"]
    assert parcels.find_numbers("The carrier will deliver soon, tracking available tomorrow") == []


def _st(status, last="Arrived at the sorting centre", at=None):
    return {"status": status, "sub_status": None, "last_event": last, "events": [], "carrier_code": 1,
            "last_event_at": at or datetime(2026, 11, 20, 8, 0, tzinfo=UTC)}


def test_parcel_alerts():
    now = datetime(2026, 11, 20, 9, 0, tzinfo=UTC)
    p = {"alerted": None, "stuck_alerted": False}
    assert travel.decide(p, _st("InTransit"), now) == (None, False)
    assert travel.decide(p, _st("OutForDelivery"), now)[0].startswith("🚚")
    assert travel.decide({**p, "alerted": "OutForDelivery"}, _st("OutForDelivery"), now)[0] is None
    assert travel.decide({**p, "alerted": "OutForDelivery"}, _st("Delivered"), now)[0].startswith("✅")
    assert travel.decide(p, _st("InTransit", "Held by customs: duties to pay"), now)[0].startswith("🛃")
    old = now - timedelta(days=8)
    assert travel.decide(p, _st("InTransit", at=old), now) == (None, True)
    assert travel.decide({**p, "stuck_alerted": True}, _st("InTransit", at=old), now) == (None, False)


def test_reading_a_17track_response():
    item = {"number": "RR123456789FR", "carrier": 19241, "track_info": {
        "latest_status": {"status": "InTransit", "sub_status": "InTransit_Other"},
        "latest_event": {"time_utc": "2026-11-19T08:00:00Z", "description": "Departed facility", "location": "Paris"},
        "tracking": {"providers": [{"events": [{"time_iso": "2026-11-19T09:00:00+01:00",
                                                 "description": "Departed facility", "location": "Paris"}]}]}}}
    st = parcels.parse(item)
    assert st["status"] == "InTransit" and st["last_event"] == "Departed facility — Paris"
    assert st["last_event_at"] == datetime(2026, 11, 19, 8, 0, tzinfo=UTC) and len(st["events"]) == 1


def test_saving_mode():
    from datetime import date
    now = datetime(2026, 11, 20, 9, 0, tzinfo=UTC)
    today = date(2026, 11, 20)
    p = {"asked": False, "topic_id": 3, "created_at": now - timedelta(days=2)}
    assert not travel.needs_tracking(p, date(2026, 11, 25), now - timedelta(days=1), today, now)  # all is well
    assert travel.needs_tracking(p, date(2026, 11, 19), now - timedelta(days=1), today, now)  # late
    old = {**p, "created_at": now - timedelta(days=9)}
    assert travel.needs_tracking(old, None, now - timedelta(days=8), today, now)  # nothing new for 8 days
    assert not travel.needs_tracking(old, None, now - timedelta(days=2), today, now)  # recent news
    assert travel.needs_tracking({**p, "asked": True}, None, None, today, now)  # requested
    assert travel.needs_tracking({**p, "topic_id": None}, None, None, today, now)  # given without a follow-up


def test_events_of_several_carriers_sorted():
    item = {"number": "CJ409427313DE", "track_info": {"latest_status": {"status": "InTransit"}, "tracking": {"providers": [
        {"events": [{"time_iso": "2026-10-29T06:03:00+01:00", "description": "Insert item into bag"},
                    {"time_iso": "2026-10-28T17:51:00+01:00", "description": "Receive item"}]},
        {"events": [{"time_utc": "2026-10-31T11:31:00Z", "description": "Booked on aircraft"},
                    {"time_utc": "2026-10-29T01:15:00Z", "description": "In transit to DHL"}]}]}}}
    evs = parcels.parse(item)["events"]
    assert [e["text"] for e in evs] == ["Booked on aircraft", "Insert item into bag", "In transit to DHL", "Receive item"]
