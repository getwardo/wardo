"""Document memory (RAG): extraction of attachments, splitting into passages, hybrid search.

Each passage (email body or piece of an attachment) is stored in `chunks` with its context
(date, sender, subject, document summary): indexed in full text (Postgres, settings.TEXT_SEARCH_CONFIG) and as a
vector (local e5 model, pgvector). The search merges both rankings (Reciprocal Rank Fusion), in a single SQL
query (db/repositories/chunks.py).
"""
import hashlib
import io
import logging
import os
import re
import threading

import numpy as np

from .. import db
from ..i18n import t
from ..llm import costs, tasks
from ..settings import settings
from . import embedmodel
from .text import html_to_text

log = logging.getLogger(__name__)

CHUNK_SIZE, OVERLAP = 1200, 150
MAX_DOC_CHARS = 2_000_000
MAX_OCR_PAGES = 150                     # beyond, only the first scanned pages are transcribed
MIN_IMAGE = 60 * 1024                   # smaller images: logos, signatures
SKIP_NAMES = re.compile(r"^(image\d{3}\.|smime\.p7s$|signature\.asc$|winmail\.dat$|outlook-)", re.I)
TEXT_EXT = {".txt", ".csv", ".md", ".ics", ".vcf", ".json", ".xml", ".html", ".htm", ".eml"}
IMAGE_EXT = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp",
             ".gif": "image/gif", ".heic": None, ".heif": None}

# --- embeddings -------------------------------------------------------------------------
_model = None
_lock = threading.Lock()


def _embedder():
    global _model
    with _lock:
        if _model is None:
            _model = embedmodel.load(threads=settings.EMBED_THREADS)
        return _model


def embed(texts: list[str], kind: str) -> np.ndarray:
    """kind = 'passage' (to index) or 'query' (question): prefixes expected by e5."""
    if not texts:
        return np.zeros((0, embedmodel.DIM), dtype=np.float32)
    m = _embedder()
    with _lock:  # one inference at a time (the model already uses several threads)
        vecs = list(m.embed([f"{kind}: {x}" for x in texts], batch_size=8))
    return np.asarray(vecs, dtype=np.float32)


# --- extraction --------------------------------------------------------------------------
def _ext(name: str) -> str:
    return os.path.splitext(name.lower())[1]


def _pdf(data: bytes) -> tuple[str, int, str]:
    from pypdf import PdfReader, PdfWriter
    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted:
        reader.decrypt("")
    n = len(reader.pages)
    pages = []
    for p in reader.pages:
        try:
            pages.append(p.extract_text() or "")
        except Exception:
            pages.append("")
    if n and sum(len(x.strip()) for x in pages) / n >= 200:
        return "\f".join(pages), n, "text"
    # scanned PDF (or almost without text): transcription by Claude, 10 pages per request
    out = []
    for start in range(0, min(n, MAX_OCR_PAGES), 10):
        w = PdfWriter()
        for p in reader.pages[start:start + 10]:
            w.add_page(p)
        buf = io.BytesIO()
        w.write(buf)
        part = tasks.transcribe(buf.getvalue(), "application/pdf", min(10, n - start))
        out += part.split("\f")
    if n > MAX_OCR_PAGES:
        out.append(f"[... pages {MAX_OCR_PAGES + 1} to {n} not transcribed ...]")
    return "\f".join(out), n, "transcription"


def _image(data: bytes, ext: str) -> tuple[str, int, str]:
    from PIL import Image
    img = Image.open(io.BytesIO(data))
    img.thumbnail((2000, 2000))
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=85)
    return tasks.transcribe(buf.getvalue(), "image/jpeg", 1), 1, "transcription"


def _docx(data: bytes) -> tuple[str, int, str]:
    import docx
    d = docx.Document(io.BytesIO(data))
    parts = [p.text for p in d.paragraphs]
    for table in d.tables:
        for row in table.rows:
            parts.append(" | ".join(c.text.strip() for c in row.cells))
    return "\n".join(parts), 1, "text"


MAX_SHEET_CHARS = 200_000


def _xlsx(data: bytes) -> tuple[str, int, str]:
    """Spreadsheet: one sheet per page, one line per row (cells separated by "|"), computed values."""
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    pages, total = [], 0
    for ws in wb.worksheets:
        lines = [f"Sheet: {ws.title}"]
        for row in ws.iter_rows(values_only=True):
            cells = ["" if v is None else str(v).strip() for v in row]
            while cells and not cells[-1]:
                cells.pop()
            if any(cells):
                line = " | ".join(cells)
                lines.append(line)
                total += len(line)
            if total > MAX_SHEET_CHARS:
                lines.append("[... rest of the spreadsheet not indexed ...]")
                break
        pages.append("\n".join(lines))
        if total > MAX_SHEET_CHARS:
            break
    wb.close()
    return "\f".join(pages), len(pages), "text"


def extract(filename: str, ctype: str, data: bytes) -> tuple[str | None, int | None, str]:
    """Returns (text, pages, method). Pages are separated by \\f."""
    ext = _ext(filename)
    if ext == ".pdf" or ctype == "application/pdf":
        return _pdf(data)
    if ext == ".docx":
        return _docx(data)
    if ext in (".xlsx", ".xlsm"):
        return _xlsx(data)
    if ext in TEXT_EXT or ctype.startswith("text/"):
        txt = data.decode("utf-8", "replace")
        if ext in (".html", ".htm") or ctype == "text/html":
            txt = html_to_text(txt)
        return txt, 1, "text"
    if ext in IMAGE_EXT or ctype.startswith("image/"):
        if len(data) < MIN_IMAGE:
            return None, None, "unsupported"
        return _image(data, ext)
    return None, None, "unsupported"


# --- splitting --------------------------------------------------------------------------
def _norm(text: str) -> str:
    text = re.sub(r"[ \t ]+", " ", text.replace("\r", ""))
    return re.sub(r"\n\s*\n+", "\n\n", text).strip()


def split(text: str) -> list[tuple[int, str]]:
    """Splits into passages of about CHUNK_SIZE characters, with overlap. Returns [(page, text)]."""
    out, buf, buf_page = [], "", 1
    for pno, page in enumerate(text.split("\f"), 1):
        for para in re.split(r"\n\s*\n", _norm(page)):
            para = para.strip()
            while para:
                if not buf:
                    buf_page = pno
                room = CHUNK_SIZE - len(buf)
                if len(para) <= room:
                    buf = f"{buf}\n\n{para}" if buf else para
                    para = ""
                    continue
                if buf and room < CHUNK_SIZE // 3:  # close the passage and start again with an overlap
                    out.append((buf_page, buf))
                    tail = buf[-OVERLAP:]
                    buf, buf_page = tail[tail.find(" ") + 1:] if " " in tail else "", pno
                    continue
                cut = para.rfind(". ", 0, room)
                cut = cut + 1 if cut > room // 2 else (para.rfind(" ", 0, room) if " " in para[:room] else room)
                cut = cut if cut > 0 else room
                buf = f"{buf}\n\n{para[:cut]}" if buf else para[:cut]
                para = para[cut:].strip()
    if buf.strip():
        out.append((buf_page, buf))
    return out


# --- indexing ----------------------------------------------------------------------------
def _store_file(data: bytes) -> tuple[str, str]:
    sha = hashlib.sha256(data).hexdigest()
    d = os.path.join(settings.FILES_DIR, sha[:2])
    path = os.path.join(d, sha)
    if not os.path.exists(path):
        os.makedirs(d, mode=0o700, exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    return sha, path


def _header(msg: dict) -> str:
    when = f"{msg['sent_at']:%Y-%m-%d}" if msg.get("sent_at") else "?"
    who = msg.get("from_name") or msg.get("from_addr") or "?"
    return f"{when} | From: {who} <{msg.get('from_addr') or ''}> | Subject: {msg.get('subject') or ''}"


def _insert_chunks(c, message_id: int | None, document_id: int | None, ctx: str, pieces: list[tuple[int, str]],
                   paged: bool):
    if not pieces:
        return 0
    vecs = embed([f"{ctx}\n{x}" for _, x in pieces], "passage")
    db.chunks.insert(c, message_id=message_id, document_id=document_id,
                     rows=[(p if paged else None, ctx, x, v) for (p, x), v in zip(pieces, vecs, strict=False)])
    return len(pieces)


# File names of secrets (recovery codes, passwords, keys): never read nor sent to the model, neither in email
# attachments nor in the Drive (gdrive.SECRET_NAMES: "reference only" record).
SECRET_NAMES = re.compile(r"(recovery|backup)[ _-]?codes?|codes? de (secours|r[ée]cup[ée]ration)|password|passwd|"
                          r"mot[s]? de passe|\bmdp\b|\b2fa\b|\botp\b|seed[ _-]?phrase|private[ _-]?key|id_rsa|"
                          r"\.pem$|\.p12$|\.pfx$|\.kdbx$|\.env$", re.I)


def wanted(part: dict) -> bool:
    name, data = part["filename"], part["data"]
    if not data or SKIP_NAMES.search(name) or SECRET_NAMES.search(name):
        return False
    return not ((_ext(name) in IMAGE_EXT or part["ctype"].startswith("image/")) and len(data) < MIN_IMAGE)


def index_document(c, message_id: int, msg: dict, part: dict, mail_summary: str | None) -> int:
    name, data = part["filename"], part["data"]
    if db.documents.exists_attachment(c, message_id, name):
        return 0
    sha, path = _store_file(data)
    same = db.documents.text_by_sha(c, sha)
    try:
        # same file already attached to another email: reuse its text (no new transcription)
        text, pages, method = (same["text"], same["pages"], same["method"]) if same else extract(name, part["ctype"], data)
    except costs.LLMError as e:
        log.warning("transcription %s: %s", name, e)
        text, pages, method = None, None, "error"
    except Exception as e:
        if costs.transient(e):  # API unavailable: the email will be indexed again later (features/archive.catch_up)
            raise
        log.warning("extraction %s: %s: %s", name, type(e).__name__, e)
        text, pages, method = None, None, "error"
    text = (text or "").replace("\x00", "")[:MAX_DOC_CHARS] or None
    if text and len(text.strip()) < 20:
        text, method = None, "empty"
    summary = tasks.describe_document(name, _header(msg), mail_summary, text) if text else None
    doc_id = db.documents.insert_attachment(c, message_id, filename=name, mime=part["ctype"], size=len(data),
                                            sha256=sha, path=path, pages=pages, method=method,
                                            text=text, summary=summary)
    if not text:
        return 0
    ctx = f"{_header(msg)} | Attachment: {name}" + (f" — {summary[:400]}" if summary else "")
    return _insert_chunks(c, message_id, doc_id, ctx, split(text), paged=(pages or 1) > 1)


def index_message(c, msg: dict, summary: str | None) -> int:
    """Indexes the body and attachments of an email already saved in `messages` (msg: email read from Gmail,
    with its gm_msgid). Idempotent."""
    message_id = db.messages.id_for_gmail(c, msg["gm_msgid"])
    if message_id is None:
        raise LookupError(f"email {msg['gm_msgid']} missing from messages: to be saved before indexing it")
    db.chunks.delete_body(c, message_id)
    # document saved but passages missing (interrupted indexing): redo it
    db.documents.delete_unindexed_attachments(c, message_id)
    ctx = _header(msg) + (f" | Summary: {summary}" if summary else "")
    n = _insert_chunks(c, message_id, None, ctx, split(msg.get("body") or ""), paged=False)
    for part in msg.get("parts", []):
        if wanted(part):
            n += index_document(c, message_id, msg, part, summary)
    db.messages.mark_indexed(c, message_id)
    return n


def drive_header(path: str, modified) -> str:
    return f"Google Drive: {path} | modified on {modified:%Y-%m-%d}" if modified else f"Google Drive: {path}"


def index_drive_document(c, f: dict, filename: str, ctype: str, data: bytes, text: str | None = None) -> int:
    """Indexes a Drive file (replaces the previous version). `text`: text already exported (Google Docs/Slides),
    otherwise extracted from `data`. `data` is the kept copy (sendable on Telegram even if the file disappears)."""
    sha, path = _store_file(data)
    try:
        if text is not None:
            pages, method = text.count("\f") + 1, "text"
        else:
            text, pages, method = extract(filename, ctype, data)
    except costs.LLMError as e:
        log.warning("transcription %s: %s", filename, e)
        text, pages, method = None, None, "error"
    except Exception as e:
        if costs.transient(e):
            raise
        log.warning("extraction %s: %s: %s", filename, type(e).__name__, e)
        text, pages, method = None, None, "error"
    text = (text or "").replace("\x00", "")[:MAX_DOC_CHARS] or None
    if text and len(text.strip()) < 20:
        text, method = None, "empty"
    header = drive_header(f["path"], f["modified_at"])
    summary = tasks.describe_document(filename, header, None, text, origin="Google Drive") if text else None
    # old version replaced (its passages go with it)
    doc_id = db.documents.replace_external(
        c, db.documents.DRIVE, external_id=f["file_id"], source_path=f["path"], modified_at=f["modified_at"], filename=filename,
        mime=ctype, size=len(data), sha256=sha, path=path, pages=pages, method=method, text=text, summary=summary)
    if not text:
        return 0
    ctx = f"{header} | File: {filename}" + (f" — {summary[:400]}" if summary else "")
    return _insert_chunks(c, None, doc_id, ctx, split(text), paged=(pages or 1) > 1)


def _ref_why(why: str) -> str:
    """Why a file's content is not memorized, in the user's language: that is how the question will be asked
    (full-text search)."""
    if why == "secret":
        return t("sensitive file (backup codes, recovery keys, recovery codes, two-factor authentication 2FA, "
                 "passwords or keys): content deliberately not memorized, to be looked up directly in the Drive")
    return t("content not memorized ({why}: format not read)", why=why)


def reference_drive_document(c, f: dict):
    """Record of a Drive file whose content is not memorized (secret, video, archive, unreadable format):
    name, location, type, date and link, to be able to say where it is. Nothing is downloaded nor sent to the
    model."""
    where = f["path"].rsplit("/", 1)[0] if "/" in f["path"] else t("root")
    why = _ref_why(f["why"])
    words = " ".join(re.findall(r"[^\W_]+", os.path.splitext(f["name"])[0]))  # stripe_backup_code -> stripe backup code
    size = ("" if not f.get("size") else t(", {size:.1f} MB", size=f["size"] / 1e6) if f["size"] >= 1e6
            else t(", {size} KB", size=max(1, f["size"] // 1000)))
    link = f"https://drive.google.com/file/d/{f['file_id']}/view"
    text = (t("File present in {owner}'s Google Drive: “{name}” ({words}; {label}{size}). "
              "Location: My Drive / {where}. ", owner=settings.OWNER_NAME, name=f["name"], words=words,
              label=f["label"], size=size, where=where)
            + (t("Modified on {date}. ", date=f"{f['modified_at']:%d/%m/%Y}") if f.get("modified_at") else "")
            + t("{why}. Link: {link}", why=why[0].upper() + why[1:], link=link))
    doc_id = db.documents.replace_external(
        c, db.documents.DRIVE, external_id=f["file_id"], source_path=f["path"], modified_at=f.get("modified_at"), filename=f["name"],
        size=f.get("size"), method="reference", summary=text)
    ctx = f"{drive_header(f['path'], f.get('modified_at'))} | File: {f['name']} | Reference only"
    return _insert_chunks(c, None, doc_id, ctx, [(1, text)], paged=False)


# --- search -----------------------------------------------------------------------------
def search(query: str, since: str | None = None, until: str | None = None, k: int = 8) -> list[dict]:
    """Hybrid search (full text + meaning, RRF fusion, at most 3 passages per source): db.chunks.search."""
    qvec = embed([query], "query")[0]
    with db.conn() as c:
        return db.chunks.search(c, query, qvec=qvec, since=since, until=until, k=k)


def find_drive_files(query: str, k: int = 6) -> list[dict]:
    """Where a Drive file is: among the memorized files and the "reference only" records (secrets,
    videos, archives), by name, path and summary (full text) and by meaning (first passage of each file)."""
    qvec = embed([query], "query")[0]
    with db.conn() as c:
        return db.chunks.find_files(c, db.documents.DRIVE, query=query, qvec=qvec, k=k)


def stats() -> dict:
    with db.conn() as c:
        return db.chunks.stats(c)
