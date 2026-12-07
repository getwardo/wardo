"""Read tools given to the assistant in conversation. None writes anywhere but in the user's chat.

All tools are declared here, including those specific to a source (search_transactions, get_flight_status,
get_parcel_status): the list and its order are part of the cached instructions. The connectors and features
provide the reads (banking, travel, flight connectors, Gmail, calendar; document memory)."""
import email
import logging
from collections.abc import Callable
from datetime import date, datetime, time, timedelta
from email import policy
from typing import Any

from ... import clock, db
from ...channels.base import Message, notify
from ...connectors.flights import client as flights
from ...connectors.gcal import client as gcal
from ...connectors.gmail import client as gmail
from ...memory import rag
from .. import banking, travel

log = logging.getLogger(__name__)
MAX_BODY = 6000

_str = {"type": "string"}
_date = {"type": ["string", "null"], "description": "YYYY-MM-DD, or null"}

# READ tools, all non-strict: in strict mode, their schemas are added to the grammar of the answer
# (llm.schemas.Reply) and the conversation exceeds the API limit (400). Claude fills them in well on its own; run()
# completes the forgotten parameters (null) and sends the error back to the model, which fixes it on the next turn.
# The ACTIONS stay strict (llm.schemas.Action, in the answer).
TOOLS: list[dict[str, Any]] = [
    {
        "name": "search_memory",
        "description": (
            "Searches the assistant's memory: about two years of emails and the text of their attachments "
            "(deeds, contracts, invoices, tickets, scans...), including what was deleted from Gmail, and the documents "
            "of the user's Google Drive (personal folders: apartment, miscellaneous documents), plus \"reference "
            "only\" records (name, location, link; content not stored) for sensitive files such as backup codes or "
            "recovery keys, and videos/archives: used to say WHERE they are. Hybrid search (keywords + meaning): "
            "phrase a precise question or keywords. Returns the most relevant passages with their source (date, "
            "sender, subject, document and page). Try this first."
        ),
        "strict": False,
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {**_str, "description": "e.g. \"apartment sale price notarial deed\" or \"plumber quote leak\""},
                "since": _date,
                "until": _date,
            },
            "required": ["query", "since", "until"],
            "additionalProperties": False,
        },
    },
    {
        "name": "find_file",
        "description": (
            "Finds WHERE a file is in the user's Google Drive (by name, subject or folder), including files whose "
            "content is deliberately not stored: backup codes, recovery keys, passwords, videos, archives, unreadable "
            "formats. For \"where are my X backup codes?\", \"where is my management contract?\". Returns the 6 best "
            "candidates (not all of them necessarily match: keep only the right ones) with location, date and link."
        ),
        "strict": False,
        "input_schema": {
            "type": "object",
            "properties": {"query": {**_str, "description": "e.g. \"Stripe recovery codes\", \"management contract\""}},
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {
        "name": "read_document",
        "description": (
            "Reads the text of a stored document (attachment or Drive file, by its document_id), starting from a "
            "page (sheet for a spreadsheet). Useful to read what follows or the context of a passage found by "
            "search_memory (about 8 pages per call)."
        ),
        "strict": False,
        "input_schema": {
            "type": "object",
            "properties": {"document_id": {"type": "integer"}, "page": {"type": "integer", "description": "1 = start"}},
            "required": ["document_id", "page"],
            "additionalProperties": False,
        },
    },
    {
        "name": "search_gmail",
        "description": (
            "Searches the whole Gmail mailbox (all history, all categories) with the Gmail search bar syntax: "
            "from:, to:, subject:, has:attachment, filename:pdf, after:YYYY/MM/DD, before:YYYY/MM/DD, OR, quotes. "
            "Returns at most 10 emails, most recent first, with an excerpt."
        ),
        "strict": False,
        "input_schema": {
            "type": "object",
            "properties": {"query": {**_str, "description": "e.g. \"plumber after:2026/10/01 before:2026/11/01\""}},
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {
        "name": "search_calendar",
        "description": (
            "Searches Google Calendar (local copy: two years of history and 13 months ahead, all displayed "
            "calendars). By keywords (title, location, attendees, description; empty = everything) and/or period. "
            "Without keywords, a period is required (60 days at most). Returns at most 60 events with their gcal_id."
        ),
        "strict": False,
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {**_str, "description": "e.g. \"dentist\", \"Paul\", \"Lyon\", or \"\" for the whole period"},
                "since": _date,
                "until": {**_date, "description": "YYYY-MM-DD inclusive, or null"},
            },
            "required": ["query", "since", "until"],
            "additionalProperties": False,
        },
    },
    {
        "name": "search_transactions",
        "description": (
            "The user's bank transactions (personal account, read-only), with TOTALS computed by the database "
            "(to be quoted as they are) and breakdown by category. Combinable filters: words (merchant, person, "
            "label; \"\" = everything), category, period, direction. Returns at most 40 transactions, most recent "
            "first. E.g. \"how much on restaurants in October\": query \"\", category restaurants, since "
            "2026-10-01, until 2026-10-31, direction debit."
        ),
        "strict": False,
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {**_str, "description": "e.g. \"amazon\", \"uber\", \"Paul Martin\", or \"\""},
                "category": {"anyOf": [{"type": "string", "enum": [
                    "groceries", "restaurants", "transport", "travel", "housing", "utilities_telecom", "subscriptions",
                    "shopping", "health", "leisure", "taxes_admin", "insurance", "bank_fees", "cash",
                    "internal_transfers", "transfers", "income", "refunds", "personal_care", "pets", "car",
                    "real_estate", "other"]}, {"type": "null"}],
                              "description": "category, or null for all"},
                "since": _date,
                "until": {**_date, "description": "YYYY-MM-DD inclusive, or null"},
                "direction": {"anyOf": [{"type": "string", "enum": ["debit", "credit"]}, {"type": "null"}],
                         "description": "debit = spending, credit = income, null = both"},
            },
            "required": ["query", "category", "since", "until", "direction"],
            "additionalProperties": False,
        },
    },
    {
        "name": "bank_summary",
        "description": (
            "Banking overview of a period: spending and income by category (excluding transfers between the user's "
            "accounts), current balances, and detected recurring expenses (subscriptions, direct debits: \"what am I "
            "still paying for?\")."
        ),
        "strict": False,
        "input_schema": {
            "type": "object",
            "properties": {"since": {**_str, "description": "YYYY-MM-DD"}, "until": {**_str, "description": "YYYY-MM-DD inclusive"}},
            "required": ["since", "until"],
            "additionalProperties": False,
        },
    },
    {
        "name": "read_email",
        "description": "Reads the full text of an email (by its gm_msgid) and the list of its attachments.",
        "strict": False,
        "input_schema": {
            "type": "object",
            "properties": {"gm_msgid": {"type": "integer"}},
            "required": ["gm_msgid"],
            "additionalProperties": False,
        },
    },
    {
        "name": "send_attachment",
        "description": (
            "Sends the user a document in this Telegram chat: attachment of an email (gm_msgid + filename) or "
            "stored document, including Drive files (document_id; gm_msgid null). Ticket, invoice, contract... Use it "
            "when the user asks for the document or when it is clearly useful."
        ),
        "strict": False,
        "input_schema": {
            "type": "object",
            "properties": {"gm_msgid": {"type": ["integer", "null"]}, "filename": _str,
                           "document_id": {"type": ["integer", "null"], "description": "takes precedence if given"}},
            "required": ["gm_msgid", "filename", "document_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_flight_status",
        "description": (
            "Live status of a flight (FlightAware): on time or delayed, cancelled, terminal, gate, estimated arrival "
            "time, baggage belt. Available from 10 days before to 2 days after today. For the user's own flights, the "
            "number is in the calendar (event title)."
        ),
        "strict": False,
        "input_schema": {
            "type": "object",
            "properties": {"number": {**_str, "description": "flight number, e.g. AF1234, A3 613"},
                           "day": {**_date, "description": "departure date YYYY-MM-DD, or null (next departure)"}},
            "required": ["number", "day"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_parcel_status",
        "description": (
            "Where a tracked parcel is (17TRACK, all carriers): status and latest events. By keyword of the order "
            "follow-up (shop, product), by carrier or by tracking number; \"\" = all tracked parcels. An unknown "
            "tracking number given here is put under tracking."
        ),
        "strict": False,
        "input_schema": {
            "type": "object",
            "properties": {"query": {**_str, "description": "e.g. \"Amazon\", \"DHL\", \"1Z999AA10123456784\", or \"\""}},
            "required": ["query"],
            "additionalProperties": False,
        },
    },
]


def get_flight_status(number: str, day: str | None) -> str:
    return flights.ask(number, day)


def get_parcel_status(query: str) -> str:
    return travel.parcel_ask(query)


def _line(r: dict, extra: str = "") -> str:
    when = f"{r['sent_at']:%Y-%m-%d %H:%M}" if r.get("sent_at") else "?"
    who = f"{r.get('from_name') or ''} <{r.get('from_addr') or ''}>".strip()
    return f"- gm_msgid={r['gm_msgid']} | {when} | {who} | {r.get('subject') or ''}{extra}"


def search_memory(query: str, since: str | None, until: str | None) -> str:
    rows = rag.search(query, since, until)
    if not rows:
        return "Nothing relevant in memory. Try other words, another period, or search_gmail."
    out = []
    for i, r in enumerate(rows, 1):
        if r["source"] == "drive":
            when = f", modified on {r['modified_at']:%Y-%m-%d}" if r["modified_at"] else ""
            gone = f" (deleted from Drive on {r['gone_at']:%Y-%m-%d}, copy kept)" if r["gone_at"] else ""
            if r["method"] == "reference":  # record: we know where it is, not what it contains
                out.append(f"[{i}] - Drive: {r['source_path']}{when}{gone}\n    REFERENCE ONLY: content not stored, "
                           f"do not invent it; give the location and the link\n<passage>\n{r['text']}\n</passage>")
                continue
            page = f", page {r['page']}/{r['pages']}" if r["page"] else ""
            src = f"- Drive: {r['source_path']}{when}{gone}\n    document_id={r['document_id']} \"{r['filename']}\"{page}"
            if r["doc_summary"]:
                src += f"\n    document summary: {r['doc_summary'][:400]}"
            out.append(f"[{i}] {src}\n<passage>\n{r['text']}\n</passage>")
            continue
        src = _line(r)
        if r["document_id"]:
            page = f", page {r['page']}/{r['pages']}" if r["page"] else ""
            src += f"\n    attachment document_id={r['document_id']} \"{r['filename']}\"{page}"
            if r["doc_summary"]:
                src += f"\n    document summary: {r['doc_summary'][:400]}"
        out.append(f"[{i}] {src}\n<passage>\n{r['text']}\n</passage>")
    return "\n\n".join(out)


def find_file(query: str) -> str:
    rows = rag.find_drive_files(query)
    if not rows:
        return "No Drive file in memory."
    out = []
    for d in rows:
        when = f", modified on {d['modified_at']:%Y-%m-%d}" if d["modified_at"] else ""
        gone = " (DELETED from Drive)" if d["gone_at"] else ""
        kind = ("reference only: content not stored" if d["method"] == "reference"
                else f"content stored, document_id={d['id']}")
        line = f"- My Drive / {d['source_path']}{when}{gone} — {kind}\n    link: https://drive.google.com/file/d/{d['external_id']}/view"
        if d["method"] != "reference" and d["summary"]:
            line += f"\n    summary: {d['summary'][:250]}"
        out.append(line)
    return "Candidates (most to least likely):\n" + "\n".join(out)


LIRE_PAGES, LIRE_MAX = 8, 12000


def read_document(document_id: int, page: int) -> str:
    with db.conn() as c:
        d = db.documents.get(c, document_id)
    if not d:
        return "Unknown document."
    if not d["text"]:
        return f"\"{d['filename']}\": no usable text ({d['method']})."
    pages = d["text"].split("\f")
    start = max(1, min(page, len(pages)))
    body, end = "", start
    for i in range(start - 1, len(pages)):
        if body and (end - start >= LIRE_PAGES or len(body) + len(pages[i]) > LIRE_MAX):
            break
        body += (f"\n--- page {i + 1} ---\n" if len(pages) > 1 else "") + pages[i]
        end = i + 1
    if len(body) > LIRE_MAX:
        body = body[:LIRE_MAX] + "\n[... rest truncated ...]"
    more = f"; next: page={end + 1}" if end < len(pages) else ""
    origin = (f"Drive: {d['source_path']}" + (f", modified on {d['modified_at']:%Y-%m-%d}" if d["modified_at"] else "")
              + (" (deleted from Drive, copy kept)" if d["gone_at"] else "")
              if d["source"] == "drive" else f"attached to: {_line(d)}")
    return (f"Document {document_id} \"{d['filename']}\" ({len(pages)} page(s)), {origin}\n"
            f"Summary: {d['summary'] or '-'}\nPages {start} to {end}{more}\n\n<document>\n{body}\n</document>")


def search_calendar(query: str, since: str | None, until: str | None) -> str:
    if not gcal.connected():
        return "Google Calendar is not connected (the user must run /google)."
    day = lambda s: datetime.combine(date.fromisoformat(s), time(), tzinfo=clock.tz()) if s else None
    start, end = day(since), day(until)
    if end:
        end += timedelta(days=1)
    if not query.strip():
        if not start and not end:
            return "Give keywords or a period."
        start = start or end - timedelta(days=60)
        end = min(end or start + timedelta(days=60), start + timedelta(days=60))
    with db.conn() as c:
        rows = gcal.search(c, query, start, end)
    if not rows:
        return "No event found. Try other words (name, place, type of appointment) or another period."
    out = []
    for e in rows:
        line = gcal.fmt(e, ids=True)
        if e["description"]:
            line += "\n    description : " + " ".join(e["description"].split())[:300]
        out.append(line)
    order = "most recent first" if query.strip() else "chronological order"
    return f"{len(rows)} event(s), {order}:\n" + "\n".join(out)


def search_gmail(query: str) -> str:
    out = []
    with gmail.session() as g:
        g.select_all()
        for uid in g.search_raw(query, 10):
            m = g.fetch(uid)
            if m:
                excerpt = " ".join(m["body"].split())[:300]
                atts = f"\n    attachments: {', '.join(m['attachments'])}" if m["attachments"] else ""
                out.append(_line(m, f"\n    excerpt: {excerpt}{atts}"))
    return "\n".join(out) or "No result in Gmail for this query."


def read_email(gm_msgid: int) -> str:
    """gm_msgid: Gmail identifier (the one in the search results), stored or not."""
    with db.conn() as c:
        r = db.messages.by_gmail(c, gm_msgid)
        docs = db.documents.readable_of_message(c, r["id"]) if r else []
    if r and r["body"]:
        body, atts = r["body"], r["attachments"] or []
    else:
        with gmail.session() as g:
            g.select_all()
            raw = g.fetch_raw(gm_msgid)
        if raw is None:
            if r:  # deleted from Gmail: we have at least the summary
                return _line(r) + f"\n(full text not kept; summary: {r['summary']})"
            return "Email not found (neither in memory nor in Gmail)."
        m = gmail.parse_message(raw, 0, 0, gm_msgid)
        r, body, atts = m, m["body"], m["attachments"]
    if len(body) > MAX_BODY:
        body = body[:MAX_BODY] + "\n[... rest truncated ...]"
    if docs:
        body += "\n\n[Attachments readable with read_document]\n" + "\n".join(
            f"- document_id={d['id']} \"{d['filename']}\" ({d['pages'] or 1} p.): {(d['summary'] or '')[:300]}" for d in docs)
    return (_line(r) + f"\nTo: {r.get('to_addrs') or '?'}\nAttachments: {', '.join(atts) or 'none'}\n\n"
            f"<email>\n{body}\n</email>")


def _local_copy(gm_msgid: int, filename: str) -> tuple[str, bytes] | None:
    with db.conn() as c:
        mid = db.messages.id_for_gmail(c, gm_msgid)
        docs = db.documents.local_copies_of_message(c, mid) if mid else []
    for d in sorted(docs, key=lambda d: d["filename"] != filename):
        if filename.lower() in d["filename"].lower():
            try:
                with open(d["path"], "rb") as f:
                    return d["filename"], f.read()
            except OSError:
                pass
    return None


def send_attachment(gm_msgid: int | None, filename: str, document_id: int | None = None) -> str:
    att = None
    if document_id:
        with db.conn() as c:
            d = db.documents.get(c, document_id)
        if not d:
            return "Unknown document."
        if d["method"] == "reference":
            return f"Content deliberately not kept (reference only): give the location and the link. {d['summary']}"
        try:
            with open(d["path"], "rb") as f:
                att = d["filename"], f.read()
        except (OSError, TypeError):
            if not d["gm_msgid"]:
                return "Local copy of the document not found."
            gm_msgid, filename = d["gm_msgid"], d["filename"]
    if att is None and not gm_msgid:
        return "Give document_id (stored document) or gm_msgid + filename (attachment of an email)."
    att = att or _local_copy(gm_msgid, filename)
    if att is None:
        with gmail.session() as g:
            g.select_all()
            raw = g.fetch_raw(gm_msgid)
        if raw is None:
            return "Email not found in Gmail and no local copy: attachment unavailable."
        att = gmail.attachment(raw, filename)
        if att is None:
            names = [p.get_filename() for p in email.message_from_bytes(raw, policy=policy.default).iter_attachments()]
            return f"Attachment not found. Available: {', '.join(n for n in names if n) or 'none'}"
    name, content = att
    if len(content) > 45 * 1024 * 1024:
        return f"{name} is too big for Telegram ({len(content) // 1024 // 1024} MB)."
    notify(Message("", attachment=(name, content)))
    return f"{name} sent to the user ({len(content) // 1024} KB)."


def search_transactions(query: str, category: str | None, since: str | None, until: str | None,
                        direction: str | None) -> str:
    return banking.search(query, since, until, category, direction)


def bank_summary(since: str, until: str) -> str:
    return banking.summary(since, until)


_IMPL: dict[str, Callable[..., str]] = {
    "search_transactions": search_transactions,
    "bank_summary": bank_summary,
    "search_memory": search_memory,
    "find_file": find_file,
    "read_document": read_document,
    "search_gmail": search_gmail,
    "search_calendar": search_calendar,
    "read_email": read_email,
    "send_attachment": send_attachment,
    "get_flight_status": get_flight_status,
    "get_parcel_status": get_parcel_status,
}


_SCHEMAS = {t["name"]: t["input_schema"]["properties"] for t in TOOLS}


def read_only() -> list[dict]:
    """Tools of the reminders prepared by the model (memory, emails, documents)."""
    return [t for t in TOOLS if t["name"] in ("search_memory", "read_email", "read_document")]


def normalize(name: str, args) -> dict:
    """Non-strict tools: keeps only the known parameters, sets null for the missing ones, converts integers given as
    text ("12")."""
    props = _SCHEMAS[name]
    args = args if isinstance(args, dict) else {}
    out = {}
    for k, spec in props.items():
        v = args.get(k)
        types = spec.get("type")
        types = types if isinstance(types, list) else [types]
        if isinstance(v, str) and "integer" in types and v.strip().lstrip("-").isdigit():
            v = int(v)
        out[k] = v
    return out


def run(name: str, args: dict) -> tuple[str, bool]:
    """Runs a tool; returns (result, is_error)."""
    try:
        log.info("tool %s", name)  # arguments (queries: private) in DEBUG only
        log.debug("tool %s %s", name, args)
        if name not in _IMPL:
            return f"Unknown tool: {name}", True
        return _IMPL[name](**normalize(name, args)), False
    except Exception as e:
        log.exception("tool %s", name)
        return f"Error: {type(e).__name__}: {e}", True
