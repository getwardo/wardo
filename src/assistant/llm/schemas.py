"""Structured outputs of the models (pydantic): their JSON schema is sent to the model (imposed format, grammar
compiled by the API, whose size is limited). Class names, field order and descriptions are part of the
request: changing them changes the schema (and the prompt cache). Literal values and field names are contracts with
the database (CHECK constraints of db/schema.sql) and the code."""
from typing import Literal

from pydantic import BaseModel, Field

Kind = Literal[
    "order", "return_refund", "awaiting_reply", "reply_to_send",
    "invoice_payment", "appointment", "procedure", "other",
]



class TopicOp(BaseModel):
    op: Literal["none", "create", "update", "close"]
    topic_id: int | None = Field(description="id of an existing follow-up for update/close, otherwise null")
    kind: Kind | None
    title: str | None = Field(description="short title of the follow-up, e.g. \"Order #1234 at Shop X\"")
    counterpart: str | None = Field(description="shop, company or person concerned")
    expected_by: str | None = Field(description="YYYY-MM-DD or null")
    note: str | None = Field(description="what this email adds to the follow-up")
    tracking_number: str | None = Field(description="parcel tracking number (as is, without spaces), otherwise null")
    carrier: str | None = Field(description="parcel carrier (e.g. DHL, UPS, Cyprus Post), otherwise null")



class Event(BaseModel):
    kind: Literal["flight", "train", "bus", "hotel", "rental", "appointment", "show", "other"]
    title: str = Field(description="e.g. \"Flight AF1234 Paris-Orly → Nice\"")
    start: str = Field(description="YYYY-MM-DDTHH:MM local time of the place (or YYYY-MM-DD if no time)")
    end: str | None = Field(description="same format, or null")
    location: str | None = Field(description="airport/terminal, station, address")
    reference: str | None = Field(description="booking number, PNR, flight/train number")
    status: Literal["confirmed", "changed", "cancelled"]
    details: str | None = Field(description="seat, gate, luggage, check-in... in one sentence")
    number: str | None = Field(description="flight: flight number with the airline's IATA code (e.g. AF1234, "
                                           "A3613); train: train number; otherwise null")



class Triage(BaseModel):
    importance: Literal["ignore", "info", "action"]
    summary: str
    topic: TopicOp
    events: list[Event] = Field(description="dated events contained in the email, empty list otherwise")
    todo: str | None
    todo_due: str | None = Field(description="YYYY-MM-DD or null")
    reply_needed: bool
    facts: list[str] = Field(description="lasting facts about the user learnt from this email, empty list most "
                                         "of the time")



class TopicReview(BaseModel):
    topic_id: int
    attention: bool
    reason: str
    action: Literal["follow_up", "reply", "pay", "wait", "close", "other"]



class Review(BaseModel):
    items: list[TopicReview]



class Draft(BaseModel):
    reply_to_msgid: int = Field(description="gm_msgid of the message to reply to, chosen from the list")
    body: str
    remark: str | None = Field(description="possible remark for the user (missing information...), otherwise null")


FACT_CATEGORIES = {"identity": "identity", "housing": "housing", "relatives": "relatives", "work": "work",
                   "vehicle": "vehicle", "contracts": "contracts and subscriptions", "providers": "providers",
                   "admin": "administrative", "health": "health"}


FactCat = Literal["identity", "housing", "relatives", "work", "vehicle", "contracts", "providers",
                  "admin", "health"]



class FactOp(BaseModel):
    op: Literal["add", "refine", "end"]
    fact_id: int | None = Field(description="preciser / terminer: id of a known fact; ajouter: null")
    category: FactCat
    subject: str = Field(description="short key of the subject, lowercase (home, employer, home_insurance, "
                                     "relative:first_last, property:city_street, vehicle...)")
    text: str = Field(description="the fact, self-contained sentence (for terminer: what changed)")
    source: int = Field(description="number [n] of the item that establishes it")
    until: str | None = Field(description="terminer: end YYYY-MM-DD; otherwise null")



class FactOps(BaseModel):
    ops: list[FactOp]



class ArchiveNote(BaseModel):
    importance: Literal["ignore", "keep"]
    summary: str



class DocSummary(BaseModel):
    summary: str



class BankCat(BaseModel):
    key: str
    category: str
    confidence: Literal["high", "low"]
    explanation: str = Field(description="what this counterparty is, in a few words (e.g. \"barber in Lyon\")")



class BankCats(BaseModel):
    items: list[BankCat]



class BankComment(BaseModel):
    comment: str



class Action(BaseModel):
    type: Literal[
        "close_followup", "pause_followup", "reopen_followup", "note_followup", "followup_due", "draft",
        "add_todo", "todo_done", "remember", "forget",
        "calendar_add", "calendar_update", "calendar_delete", "bank_category", "bank_threshold",
        "reminder", "cancel_reminder", "place", "dig_deeper", "track_parcel",
    ]
    topic_id: int | None
    gcal_id: int | None = Field(description="Google Calendar event, for calendar_update / calendar_delete")
    title: str | None = Field(description="event title (calendar_add, or new title)")
    start: str | None = Field(description="start, local time (of the place where they will be): YYYY-MM-DDTHH:MM, "
                                          "or YYYY-MM-DD for the whole day")
    end: str | None = Field(description="end, same format, or null (1 h by default; length kept when moving)")
    location: str | None = Field(description="place, or null to leave it unchanged")
    todo_id: int | None
    fact_id: int | None
    days: int | None = Field(description="for pause_followup")
    date: str | None = Field(description="YYYY-MM-DD, for followup_due or add_todo")
    text: str | None = Field(description="note, draft instructions, task, fact to remember, event "
                                         "description, bank counterparty (bank_category), question "
                                         "(dig_deeper) or tracking number (track_parcel)")
    category: str | None = Field(description="bank_category: new category (list of bank categories); "
                                             "remember: category of the fact")
    amount: float | None = Field(description="bank_threshold: amount in euros")
    setting: Literal["big_expense", "low_balance"] | None = Field(description="bank_threshold: which threshold")
    reminder_id: int | None = Field(description="cancel_reminder: scheduled reminder to cancel")
    tz: str | None = Field(description="lieu: IANA time zone of the city (e.g. Europe/Paris)")



class Reply(BaseModel):
    answer: str
    actions: list[Action]



class Place(BaseModel):
    tz: str = Field(description="IANA time zone of the place where the given time applies (departure of a "
                                "flight/train), e.g. Asia/Nicosia, Europe/Paris, Asia/Bahrain")
    city: str | None = Field(description="for a trip: ARRIVAL city; otherwise city of the place; null if unknown")
    arrival_tz: str | None = Field(description="for a flight/train/bus: IANA time zone of the ARRIVAL city; otherwise null")



class PlaceGuess(BaseModel):
    sure: bool = Field(description="true only if the merchants clearly point to a country")
    country: str | None
    city: str | None = Field(description="city if it clearly appears, otherwise null")
    tz: str = Field(description="likely IANA time zone (city mentioned, otherwise the country's capital)")



class ReminderNote(BaseModel):
    text: str = Field(description="the reminder, ready to send on Telegram: a few short lines")
    document_ids: list[int] = Field(description="document_id of the tickets / boarding passes / notices to "
                                                "attach (2 at most), empty if none")



class Tracking(BaseModel):
    number: str | None = Field(description="parcel tracking number, copied exactly; null if none")
    carrier: str | None
