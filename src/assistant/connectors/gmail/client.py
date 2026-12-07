"""Gmail access over IMAP (app password). Read only, except the Drafts folder."""
import email
import imaplib
import re
import time
from contextlib import contextmanager, suppress
from email import policy
from email.message import EmailMessage
from email.utils import formatdate, getaddresses, make_msgid, parseaddr, parsedate_to_datetime

from ...memory.text import html_to_text
from ...settings import settings

# What is never analyzed (ads, social networks, forums, spam, trash, drafts: a draft being written is not a sent
# mail; it will be sorted once sent, under a new id).
FILTER = "-category:promotions -category:social -category:forums -in:spam -in:trash -in:chats -in:drafts"
BODY_LIMIT = 12000

_LIST_RE = re.compile(rb'^\((?P<flags>[^)]*)\) "(?P<delim>[^"]*)" (?P<name>.+)$')
_META_RE = {
    "uid": re.compile(rb"UID (\d+)"),
    "thrid": re.compile(rb"X-GM-THRID (\d+)"),
    "msgid": re.compile(rb"X-GM-MSGID (\d+)"),
}
_LABELS_RE = re.compile(rb"X-GM-LABELS \(([^)]*)\)")


def sent_by_me(meta: bytes) -> bool:
    """The message has the Sent system label: it was sent from the account. The From header, however, can be
    forged (a fake “From: me” must not pass for a message from the user)."""
    m = _LABELS_RE.search(meta)
    return bool(m and re.search(rb'(^|[\s"])\\\\?Sent("|\s|$)', m.group(1)))


def is_draft(meta: bytes) -> bool:
    """Draft (Gmail Drafts label or IMAP \\Draft flag): not sent yet, never analyzed."""
    m = _LABELS_RE.search(meta)
    if m and re.search(rb'(^|[\s"])\\\\?Draft("|\s|$)', m.group(1)):
        return True
    f = re.search(rb"FLAGS \(([^)]*)\)", meta)
    return bool(f and rb"\Draft" in f.group(1))


class Gmail:
    def __init__(self, imap: imaplib.IMAP4_SSL):
        self.imap = imap
        self.folders = {}
        typ, data = imap.list()
        for line in data:
            m = _LIST_RE.match(line or b"")  # type: ignore[arg-type]
            if not m:
                continue
            name = m.group("name").decode().strip('"')
            for flag in (b"\\All", b"\\Drafts", b"\\Sent"):
                if flag in m.group("flags"):
                    self.folders[flag.decode()[1:]] = name
        if "All" not in self.folders or "Drafts" not in self.folders:
            raise RuntimeError(f"Gmail folders not found: {self.folders}")

    # --- reading ---------------------------------------------------------
    def select_all(self) -> tuple[int, int]:
        """Selects “All Mail” read only; returns (UIDVALIDITY, UIDNEXT)."""
        typ, _ = self.imap.select(f'"{self.folders["All"]}"', readonly=True)
        if typ != "OK":
            raise RuntimeError("SELECT All Mail failed")
        uidvalidity = int(self.imap.response("UIDVALIDITY")[1][0])
        uidnext = int(self.imap.response("UIDNEXT")[1][0])
        return uidvalidity, uidnext

    def _search(self, *criteria) -> list[int]:
        typ, data = self.imap.uid("SEARCH", *criteria)
        if typ != "OK":
            raise RuntimeError(f"SEARCH failed: {criteria}")
        return sorted(int(x) for x in data[0].split())

    def search_new(self, after_uid: int) -> list[int]:
        uids = self._search(f"UID {after_uid + 1}:*", "X-GM-RAW", f'"{FILTER}"')
        return [u for u in uids if u > after_uid]

    def search_recent(self, days: int) -> list[int]:
        return self._search("X-GM-RAW", f'"newer_than:{days}d {FILTER}"')

    def search_raw(self, query: str, limit: int = 10) -> list[int]:
        """Free Gmail search (search bar syntax), most recent first."""
        # sent as a UTF-8 literal: accents and quotes (phrase search) go through as they are
        self.imap.literal = f"{query.strip()} -in:spam -in:trash".encode()  # type: ignore[assignment]
        uids = self._search("CHARSET", "UTF-8", "X-GM-RAW")
        return uids[::-1][:limit]

    def fetch_raw(self, gm_msgid: int) -> bytes | None:
        uid = self.uid_for_msgid(gm_msgid)
        if not uid:
            return None
        typ, data = self.imap.uid("FETCH", str(uid), "(BODY.PEEK[])")
        return data[0][1] if typ == "OK" and data and isinstance(data[0], tuple) else None

    def uid_for_msgid(self, gm_msgid: int) -> int | None:
        uids = self._search("X-GM-MSGID", str(gm_msgid))
        return uids[0] if uids else None

    def fetch(self, uid: int) -> dict | None:
        typ, data = self.imap.uid("FETCH", str(uid), "(X-GM-THRID X-GM-MSGID X-GM-LABELS FLAGS BODY.PEEK[])")
        if typ != "OK" or not data or not isinstance(data[0], tuple):
            return None
        meta = data[0][0] + b"".join(x for x in data[1:] if isinstance(x, bytes))
        if is_draft(meta):  # second barrier if the search filter lets it through (free search...)
            return None
        raw = data[0][1]
        vals = {k: int(r.search(meta).group(1)) for k, r in _META_RE.items() if r.search(meta)}
        return parse_message(raw, vals.get("uid", uid), vals["thrid"], vals["msgid"], is_mine=sent_by_me(meta))

    # --- drafts ------------------------------------------------------------
    def append_draft(self, to: str, subject: str, body: str, in_reply_to: str | None, references: str | None) -> str:
        m = EmailMessage()
        m["From"] = settings.GMAIL_USER
        m["To"] = to
        m["Subject"] = subject
        m["Date"] = formatdate(localtime=True)
        mid = make_msgid(domain="assistant.local")
        m["Message-ID"] = mid
        if in_reply_to:
            m["In-Reply-To"] = in_reply_to
            m["References"] = f"{references or ''} {in_reply_to}".strip()
        m.set_content(body)
        typ, _ = self.imap.append(
            f'"{self.folders["Drafts"]}"', "(\\Draft)", imaplib.Time2Internaldate(time.time()), m.as_bytes()
        )
        if typ != "OK":
            raise RuntimeError("Draft refused by Gmail")
        return mid

    def delete_draft(self, message_id: str) -> bool:
        self.imap.select(f'"{self.folders["Drafts"]}"')
        uids = self._search("HEADER", "Message-ID", message_id)
        for u in uids:
            self.imap.uid("STORE", str(u), "+FLAGS", "(\\Deleted)")
        if uids:
            self.imap.expunge()
        return bool(uids)


@contextmanager
def session():
    imap = imaplib.IMAP4_SSL("imap.gmail.com", timeout=60)
    try:
        imap.login(settings.GMAIL_USER, settings.GMAIL_APP_PASSWORD)
        yield Gmail(imap)
    finally:
        with suppress(Exception):
            imap.logout()


# --- parsing -----------------------------------------------------------------
def _clean(text: str) -> str:
    out = []
    for line in text.replace("\r", "").split("\n"):
        if line.lstrip().startswith(">"):
            continue
        # start of quoted history: stop
        if re.match(r"^\s*(Le .{5,120} a écrit\s*:|On .{5,120} wrote:|-{3,}\s*(Original|Message d'origine))", line):
            break
        out.append(line.rstrip())
    text = re.sub(r"[ \t ]+", " ", "\n".join(out))
    text = re.sub(r"\n\s*\n+", "\n\n", text).strip()
    if len(text) > BODY_LIMIT:
        text = text[:BODY_LIMIT] + "\n[... message truncated ...]"
    return text


def _content(part) -> str:
    try:
        txt = part.get_content()
    except Exception:
        txt = (part.get_payload(decode=True) or b"").decode("utf-8", "replace")
    return html_to_text(txt) if part.get_content_type() == "text/html" else txt


def _body(msg) -> str:
    plain, rich = msg.get_body(preferencelist=("plain",)), msg.get_body(preferencelist=("html",))
    txt = _content(plain) if plain else ""
    # many commercial mails have an empty text part, or one that only says “see the web version”
    if rich and len(txt.strip()) < 200:
        alt = _content(rich)
        if len(alt.strip()) > len(txt.strip()):
            txt = alt
    return _clean(txt)


def parse_message(raw: bytes, uid: int, thrid: int, msgid: int, is_mine: bool | None = None) -> dict:
    """is_mine: from the Sent label when we have it (fetch); otherwise (display, reindexing) from From."""
    msg = email.message_from_bytes(raw, policy=policy.default)
    from_name, from_addr = parseaddr(str(msg.get("From", "")))
    _, reply_to = parseaddr(str(msg.get("Reply-To", "")))
    to_addrs = ", ".join(a for _, a in getaddresses([str(msg.get("To", "")), str(msg.get("Cc", ""))]) if a)
    try:
        sent_at = parsedate_to_datetime(str(msg.get("Date")))
        if sent_at.tzinfo is None:
            sent_at = sent_at.replace(tzinfo=settings.TZ)
    except Exception:
        sent_at = None
    parts = []
    for p in msg.iter_attachments():
        if p.get_filename():
            try:
                data = p.get_payload(decode=True) or b""
            except Exception:
                data = b""
            parts.append({"filename": p.get_filename(), "ctype": p.get_content_type(), "data": data,
                          "inline": (p.get_content_disposition() or "") == "inline"})
    attachments = [x["filename"] for x in parts]
    return {
        "uid": uid,
        "thread_id": thrid,
        "gm_msgid": msgid,
        "from_name": from_name,
        "from_addr": from_addr.lower(),
        "reply_to": reply_to.lower() or None,
        "to_addrs": to_addrs.lower(),
        "subject": str(msg.get("Subject", "")).strip(),
        "sent_at": sent_at,
        "message_id_hdr": str(msg.get("Message-ID", "")).strip() or None,
        "references_hdr": str(msg.get("References", "")).strip() or None,
        "is_mine": (from_addr.lower() == settings.GMAIL_USER) if is_mine is None else is_mine,
        "body": _body(msg),
        "attachments": attachments,
        "parts": parts,  # attachments' content (not stored as is in the database)
    }


def attachment(raw: bytes, filename: str) -> tuple[str, bytes] | None:
    msg = email.message_from_bytes(raw, policy=policy.default)
    parts = [p for p in msg.iter_attachments() if p.get_filename()]
    for p in parts:
        if p.get_filename() == filename:
            return p.get_filename(), p.get_payload(decode=True) or b""  # type: ignore[return-value]
    for p in parts:  # tolerant of case / a partial name
        if filename.lower() in p.get_filename().lower():
            return p.get_filename(), p.get_payload(decode=True) or b""  # type: ignore[return-value]
    return None
