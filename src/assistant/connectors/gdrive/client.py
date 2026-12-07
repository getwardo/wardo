"""Google Drive (read only, drive.readonly scope).

Step 1: inventory (wardo drive-inventory). Reads only the metadata (files.list): no file downloaded,
no call to Claude, nothing written to the database. Used to choose excluded folders, types and budget before the
import into the document memory.
"""
import json
import logging
import math
import time as _time
from collections import defaultdict
from datetime import datetime

from ... import db
from ...i18n import t
from ...llm import costs
from ...memory import rag
from ...settings import settings
from ..base import Alert, Emit
from ..google import oauth

API = "https://www.googleapis.com/drive/v3"
FOLDER = "application/vnd.google-apps.folder"
SHORTCUT = "application/vnd.google-apps.shortcut"
MAX_SIZE = 50 * 1024 * 1024
FIELDS = ("nextPageToken, files(id, name, mimeType, size, parents, ownedByMe, driveId, modifiedTime, "
          "shortcutDetails, capabilities/canDownload)")

GOOGLE = {"application/vnd.google-apps.document": "google_doc",
          "application/vnd.google-apps.spreadsheet": "google_sheet",
          "application/vnd.google-apps.presentation": "google_slides"}
OFFICE_OK = {".docx"}                      # extractor already in place
SHEET_OK = {".xlsx", ".xlsm"}             # openpyxl
OFFICE_OTHER = {".doc", ".odt", ".rtf", ".xls", ".ods", ".pptx", ".ppt", ".odp", ".pages", ".numbers", ".key"}
ARCHIVE = {".zip", ".rar", ".7z", ".gz", ".tgz", ".tar", ".bz2", ".xz", ".dmg", ".iso"}
INDEXABLE = {"pdf", "google_doc", "google_sheet", "google_slides", "docx", "spreadsheet", "text", "image"}
LABELS = {"pdf": "PDF", "google_doc": "Google Docs", "google_sheet": "Google Sheets", "google_slides": "Google Slides",
          "docx": "Word (.docx)", "spreadsheet": "Excel (.xlsx)", "other_office": "other office (xls, pptx, doc, odt…)",
          "text": "text",
          "image": "images > 60 KB", "small_image": "images ≤ 60 KB (ignored)", "video": "videos", "audio": "audio",
          "archive": "archives", "google_other": "other Google (Forms, Drawings…)", "other": "other"}


def api(path: str, params: dict | None = None) -> dict:
    return oauth.api("GET", path, params, base=API)


def kind(f: dict) -> str:
    mime, ext, size = f["mimeType"], rag._ext(f["name"]), int(f.get("size") or 0)
    if mime in GOOGLE:
        return GOOGLE[mime]
    if mime.startswith("application/vnd.google-apps."):
        return "google_other"
    if mime == "application/pdf" or ext == ".pdf":
        return "pdf"
    if ext in OFFICE_OK:
        return "docx"
    if ext in SHEET_OK:
        return "spreadsheet"
    if ext in OFFICE_OTHER:
        return "other_office"
    if mime.startswith("image/") or ext in rag.IMAGE_EXT:
        return "image" if size >= rag.MIN_IMAGE else "small_image"
    if mime.startswith("video/"):
        return "video"
    if mime.startswith("audio/"):
        return "audio"
    if ext in ARCHIVE or "zip" in mime or "compressed" in mime:
        return "archive"
    if ext in rag.TEXT_EXT or mime.startswith("text/"):
        return "text"
    return "other"


def list_all() -> list[dict]:
    out, page = [], None
    while True:
        p = {"q": "trashed = false", "fields": FIELDS, "pageSize": 1000, "corpora": "allDrives",
             "includeItemsFromAllDrives": "true", "supportsAllDrives": "true"}
        if page:
            p["pageToken"] = page
        data = api("/files", p)
        out += data.get("files", [])
        page = data.get("nextPageToken")
        if not page:
            return out


def _unit_costs() -> dict:
    """Costs measured on the mail memory: summary of a document, transcription call, share of scanned PDFs."""
    with db.conn() as c:
        usage = db.usage.document_costs(c, settings.MODEL_TRIAGE)
        pdf = db.documents.pdf_stats(c)
    per_call = lambda k, dflt: (costs.token_cost(settings.MODEL_TRIAGE, usage[k]["i"], usage[k]["o"], usage[k]["cw"],
                                                 usage[k]["cr"]) / usage[k]["calls"]
                                if k in usage and usage[k]["calls"] else dflt)
    return {"resume": per_call("document", 0.001), "transcription": per_call("transcription", 0.004),
            "pdf_scans": (pdf["scans"] / pdf["n"]) if pdf["n"] else 0.3,
            "pdf_pages": float(pdf["pages"] or 3)}


def _cost(k: str, n: int, u: dict) -> float:
    if k not in INDEXABLE:
        return 0.0
    c = n * u["resume"]
    if k == "image":
        c += n * u["transcription"]
    elif k == "pdf":
        c += n * u["pdf_scans"] * math.ceil(min(u["pdf_pages"], rag.MAX_OCR_PAGES) / 10) * u["transcription"]
    return c


def inventory() -> str:
    if not oauth.connected():
        return t("Google is not connected: run /google in Telegram.")
    if not oauth.has_scope(oauth.SCOPE_DRIVE):
        return t("The Google token does not have the Drive right yet: run /google again in Telegram "
                 "(and tick Google Drive).")
    try:
        root = api("/files/root", {"fields": "id"})["id"]
    except oauth.GoogleError as e:
        if e.status == 403 and ("has not been used" in str(e) or "is disabled" in str(e)):
            return t("The Google Drive API is not enabled in the Google Cloud project of the OAuth client: "
                     "console.cloud.google.com → APIs & Services → Library → Google Drive API → Enable, "
                     "then try again a few minutes later.")
        raise
    files = list_all()
    try:
        drives = {d["id"]: d["name"] for d in api("/drives", {"pageSize": 100}).get("drives", [])}
    except oauth.GoogleError:
        drives = {}
    folders = {f["id"]: f for f in files if f["mimeType"] == FOLDER}
    my_drive, root_name = t("My Drive"), t("(root)")

    def path(f: dict) -> tuple[str, list[str]]:
        """(space, folders from the root of that space)"""
        parts, seen, cur = [], set(), f
        while True:
            par = (cur.get("parents") or [None])[0]
            if par == root:
                return my_drive, parts[::-1]
            if cur.get("driveId") and par == cur["driveId"]:
                return t("Shared drive “{name}”", name=drives.get(par, par)), parts[::-1]
            if par in folders and par not in seen:
                seen.add(par)
                cur = folders[par]
                parts.append(cur["name"])
                continue
            return t("Shared with me"), parts[::-1]

    u = _unit_costs()
    by_space = defaultdict(lambda: defaultdict(lambda: [0, 0]))          # space -> type -> [n, bytes]
    by_folder = defaultdict(lambda: defaultdict(int))                    # (space, folder lvl 1-2) -> type -> n
    folder_bytes = defaultdict(int)
    big, no_dl, shortcuts, mine_elsewhere = [], 0, defaultdict(int), 0
    for f in files:
        if f["mimeType"] == FOLDER:
            continue
        space, parts = path(f)
        if f["mimeType"] == SHORTCUT:
            target = (f.get("shortcutDetails") or {}).get("targetMimeType", "")
            shortcuts["folders" if target == FOLDER else "files"] += 1
            continue
        k, size = kind(f), int(f.get("size") or 0)
        by_space[space][k][0] += 1
        by_space[space][k][1] += size
        for depth in (1, 2):
            if len(parts) >= depth:
                key = (space, "/".join(parts[:depth]))
                by_folder[key][k] += 1
                folder_bytes[key] += size
        if not parts:
            by_folder[(space, root_name)][k] += 1
            folder_bytes[(space, root_name)] += size
        if size > MAX_SIZE:
            big.append((size, f"{space}/{'/'.join(parts + [f['name']])}"))
        if not (f.get("capabilities") or {}).get("canDownload", True):
            no_dl += 1
        if f.get("ownedByMe") and space != my_drive:
            mine_elsewhere += 1

    mo = lambda b: t("{mb} MB", mb=f"{b / 1e6:,.0f}".replace(",", " "))
    out = [t("GOOGLE DRIVE INVENTORY — {n} files, {folders} folders (trash excluded; nothing was downloaded)",
             n=sum(1 for f in files if f["mimeType"] != FOLDER), folders=len(folders)),
           t("Unit costs measured on the mails: summary {summary:.2f} ct, transcription {transcription:.2f} ct/call "
             "(10 pages or 1 image), scanned PDFs {scans:.0%} (~{pages:.0f} p.)",
             summary=u["resume"] * 100, transcription=u["transcription"] * 100, scans=u["pdf_scans"],
             pages=u["pdf_pages"]), ""]
    for space, kinds in sorted(by_space.items(), key=lambda kv: kv[0] != my_drive):
        n = sum(v[0] for v in kinds.values())
        idx = sum(v[0] for k, v in kinds.items() if k in INDEXABLE)
        cost = sum(_cost(k, v[0], u) for k, v in kinds.items())
        out.append(t("== {space}: {n} files, {size}, {idx} indexable, ≈ {cost:.2f} $",
                     space=space, n=n, size=mo(sum(v[1] for v in kinds.values())), idx=idx, cost=cost))
        for k, (cnt, b) in sorted(kinds.items(), key=lambda kv: -kv[1][0]):
            est = f", ≈ {_cost(k, cnt, u):.2f} $" if k in INDEXABLE else ""
            out.append(f"   {LABELS[k]:<44} {cnt:>6}  {mo(b):>10}{est}")
        out.append("")
    out.append(t("== Folders (levels 1 and 2, 40 largest by number of files): files | indexable | images | ≈ cost"))
    rows = sorted(by_folder.items(), key=lambda kv: -sum(kv[1].values()))[:40]
    for (space, name), fkinds in sorted(rows, key=lambda kv: kv[0]):
        out.append(f"   [{space[:12]}] {name[:60]:<60} {sum(fkinds.values()):>6} | "
                   f"{sum(v for k, v in fkinds.items() if k in INDEXABLE):>6} | {fkinds.get('image', 0):>5} | "
                   f"{sum(_cost(k, v, u) for k, v in fkinds.items()):.2f} $  ({mo(folder_bytes[(space, name)])})")
    out.append("")
    if shortcuts:
        out.append(t("Shortcuts in the Drive: {files} to files, {folders} to folders.",
                     files=shortcuts["files"], folders=shortcuts["folders"]))
    if mine_elsewhere:
        out.append(t("Files I own but stored outside My Drive: {n}.", n=mine_elsewhere))
    if no_dl:
        out.append(t("Files that cannot be downloaded (owner restriction): {n}.", n=no_dl))
    if big:
        out.append(t("Files > {mb} MB ({n}): ", mb=MAX_SIZE // 1024 // 1024, n=len(big))
                   + "; ".join(f"{p} ({mo(s)})" for s, p in sorted(big, reverse=True)[:15]))
    return "\n".join(out)


# =====================================================================================================
# Import into the document memory
#
# Scope (settings drive_scope, set by `wardo drive-import`): folders of My Drive (with their
# subfolders) and/or the files at the root; a list of "never" folders (never offered).
# - file in the scope: indexed, then reindexed if it changes;
# - new file elsewhere in My Drive (outside "never", code and secrets): offered on Telegram
#   (📥 Remember / 🙈 Ignore); once accepted, it is followed like the others;
# - file deleted or trashed: marked (documents.gone_at), memory kept;
# - "Shared with me" and shared drives: ignored.
# Followed through the changes API (drive_page_token) at each pass of the loop (5 min).
# =====================================================================================================

log = logging.getLogger(__name__)

CODE_DIRS = {".git", "node_modules", "build", "dist", "vendor", "__pycache__", ".venv", "venv", ".next", "target",
             ".idea", ".vscode"}
# never in the memory (nor sent to the model): backup codes, passwords, keys
SECRET_NAMES = rag.SECRET_NAMES  # same list for the mail attachments
EXPORTS = {  # Google type -> (export for the text, export kept as a copy, extension of the copy)
    "google_doc": ("text/plain", "application/pdf", ".pdf"),
    "google_slides": ("text/plain", "application/pdf", ".pdf"),
    "google_sheet": (None, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", ".xlsx"),
}
CHANGE_FIELDS = ("nextPageToken, newStartPageToken, changes(fileId, removed, file(id, name, mimeType, size, parents, "
                 "driveId, modifiedTime, trashed, capabilities/canDownload))")
PASS_SECONDS = 240          # indexing time per pass of the loop (the rest at the next pass)
DEFAULT_BUDGET = 5.0        # $ for the initial import (pause and message beyond)


def _download(path: str, params: dict | None = None) -> bytes:
    for attempt in range(2):
        r = oauth._http.get(API + path, params=params,
                           headers={"Authorization": f"Bearer {oauth.access_token()}"}, timeout=300)
        if r.status_code == 401 and attempt == 0:
            oauth._access = None
            continue
        if r.status_code >= 400:
            raise oauth.GoogleError(r.status_code, r.text[:500])
        return r.content
    raise oauth.GoogleError(401, "token refused")


def _transient(e: BaseException) -> bool:
    if isinstance(e, oauth.Revoked):
        return True
    if isinstance(e, oauth.GoogleError):
        return e.status >= 500 or e.status == 429 or (e.status == 403 and "ateLimit" in str(e))
    return costs.transient(e)


# --- folder tree --------------------------------------------------------------------------------------
class Tree:
    """Known folders (id -> {name, parents}); completed on demand through the API."""

    def __init__(self, root: str, folders: dict | None = None):
        self.root, self.folders = root, folders or {}

    def folder(self, fid: str) -> dict | None:
        if fid not in self.folders:
            try:
                self.folders[fid] = api(f"/files/{fid}", {"fields": "id, name, parents, mimeType, trashed"})
            except oauth.GoogleError as e:
                if e.status != 404:
                    raise
                self.folders[fid] = None
        return self.folders[fid]

    def locate(self, f: dict) -> tuple[bool, list[str], list[str]]:
        """(in My Drive, ids of the parent folders from nearest to farthest, names from the root)"""
        ids, names, par, seen = [], [], (f.get("parents") or [None])[0], set()
        while par and par not in seen:
            if par == self.root:
                return True, ids, names[::-1]
            seen.add(par)
            d = self.folder(par)
            if not d or d.get("trashed"):
                break
            ids.append(par)
            names.append(d["name"])
            par = (d.get("parents") or [None])[0]
        return False, ids, names[::-1]


def _scope(c) -> dict | None:
    s = db.app_settings.get(c, "drive_scope")
    return json.loads(s) if s else None


def decide(f: dict, tree: Tree, scope: dict) -> tuple[str, str, str | None]:
    """Returns (decision, path, note). decision: pending (scope) | outside (to offer) | reference (record without
    content: secret, or unreadable file of the scope) | skipped | unsupported"""
    mine, ids, names = tree.locate(f)
    path = "/".join(names + [f["name"]])
    if not mine or f.get("driveId"):
        return "skipped", path, "hors Mon Drive"
    never = {x["id"] for x in scope.get("never", [])}
    if never & set(ids) or CODE_DIRS & set(names):
        return "skipped", path, "dossier exclu"
    if SECRET_NAMES.search(f["name"]):
        return "reference", path, "secret"
    in_scope = any((r["id"] == tree.root and not ids) or (r["id"] != tree.root and r["id"] in ids)
                   for r in scope.get("roots", []))
    k, size = kind(f), int(f.get("size") or 0)
    why = (k if k not in INDEXABLE else "trop gros" if size > MAX_SIZE
           else "telechargement interdit" if not (f.get("capabilities") or {}).get("canDownload", True) else None)
    if why:
        # in the scope: keep at least a record (name, location, link); except small images (logos)
        return ("reference" if in_scope and k != "small_image" else "unsupported"), path, why
    return ("pending" if in_scope else "outside"), path, None


def _when(s: str | None) -> datetime | None:
    return datetime.fromisoformat(s.replace("Z", "+00:00")) if s else None


def _record(c, f: dict, decision: str, path: str, note: str | None, propose: bool):
    """Updates drive_files for a seen file (full listing or change). A file to offer is marked note='a_demander':
    the message is sent afterwards (_ask), and again at the next pass if Telegram failed."""
    mod = _when(f.get("modifiedTime"))
    row = db.drive_files.get(c, f["id"])
    base = (f["name"], path, f["mimeType"], int(f.get("size") or 0) or None, mod)
    if decision == "reference" and not (row and row["approved"]):
        # record without content (nothing downloaded nor sent to the model); redone if the file changes or moves
        if not (row and row["status"] == "referenced" and row["path"] == path and row["modified_at"] == mod
                and row["name"] == f["name"]):
            info = {"file_id": f["id"], "name": f["name"], "path": path, "modified_at": mod,
                    "size": int(f.get("size") or 0) or None, "label": LABELS.get(kind(f), "file"), "why": note}
            rag.reference_drive_document(c, info)
        db.drive_files.upsert_referenced(c, f["id"], base=base, note=note)
        return
    if row and row["status"] == "referenced" and decision != "pending":
        db.documents.delete_external(c, db.documents.DRIVE, external_id=f["id"])  # no longer concerned (moved out of scope)
    if row and row["approved"]:
        status = row["status"]
        if status == "gone":  # taken out of the trash
            status = "indexed" if row["indexed_modified"] == mod else "pending"
        elif status == "error":  # new try only if the file changed
            status = "pending" if row["modified_at"] != mod else "error"
        elif status == "indexed" and row["indexed_modified"] != mod:
            status = "pending"
        db.drive_files.update_approved(c, f["id"], base=base, status=status)
        if status != "gone":
            db.documents.external_present(c, db.documents.DRIVE, external_id=f["id"], source_path=path)
        return
    if decision == "pending":
        db.drive_files.upsert_pending(c, f["id"], base)
        return
    if row:  # already seen, not kept: not asked again; only the automatic classification is refreshed
        status = row["status"] if row["status"] in ("proposed", "refused") else (
            "skipped" if decision == "outside" else decision)
        db.drive_files.update_seen(c, f["id"], base=base, status=status,
                                   note=row["note"] if status in ("proposed", "refused") else (note or "hors perimetre"))
        return
    status = "proposed" if decision == "outside" and propose else ("skipped" if decision == "outside" else decision)
    if status == "proposed":
        note = "a_demander"
    elif decision == "outside":
        note = "hors perimetre"
    db.drive_files.insert(c, f["id"], base=base, status=status, note=note)


def _gone(c, file_id: str):
    db.drive_files.mark_gone(c, file_id)
    db.documents.external_gone(c, db.documents.DRIVE, external_id=file_id)


# --- full listing (initial import, scope change, stale changes token) ----------------------------------
def reconcile(c, reset_token: bool = True) -> dict:
    """Full listing. reset_token: start from a new changes token (initial import, stale token); otherwise (daily
    re-read: paths of renamed folders, files of a trashed folder) the token is kept."""
    scope = _scope(c)
    start = api("/changes/startPageToken")["startPageToken"] if reset_token else None  # before the listing
    root = api("/files/root", {"fields": "id"})["id"]
    files = list_all()
    tree = Tree(root, {f["id"]: f for f in files if f["mimeType"] == FOLDER})
    seen, counts = set(), {}
    for f in files:
        if f["mimeType"] in (FOLDER, SHORTCUT):
            continue
        seen.add(f["id"])
        decision, path, note = decide(f, tree, scope)
        _record(c, f, decision, path, note, propose=False)
        counts[decision] = counts.get(decision, 0) + 1
    for file_id in db.drive_files.present_ids(c):
        if file_id not in seen:
            _gone(c, file_id)
    db.sync_state.put(c, "gdrive", key="root", value=root)
    if start:
        db.sync_state.put(c, "gdrive", key="page_token", value=start)
    log.info("drive: full listing %s", counts)
    return counts


# --- changes ------------------------------------------------------------------------------------------
_tree: Tree | None = None


def changes(c):
    """Applies the changes since the last pass."""
    global _tree
    scope, token = _scope(c), db.sync_state.get(c, "gdrive", key="page_token")
    root = db.sync_state.get(c, "gdrive", key="root")
    if _tree is None or _tree.root != root:
        _tree = Tree(root)
    while True:
        try:
            data = api("/changes", {"pageToken": token, "fields": CHANGE_FIELDS, "pageSize": 1000,
                                    "restrictToMyDrive": "true", "includeRemoved": "true", "spaces": "drive"})
        except oauth.GoogleError as e:
            if e.status in (400, 404, 410):  # stale token: redo the full listing
                reconcile(c)
                return
            raise
        for ch in data.get("changes", []):
            f = ch.get("file")
            if ch.get("removed") or not f or f.get("trashed"):
                _tree.folders.pop(ch["fileId"], None)
                _gone(c, ch["fileId"])
                continue
            if f["mimeType"] == FOLDER:  # renamed / moved: paths recomputed at the next pass of its files
                _tree.folders[f["id"]] = f
                continue
            if f["mimeType"] == SHORTCUT:
                continue
            decision, path, note = decide(f, _tree, scope)
            _record(c, f, decision, path, note, propose=True)
        if data.get("newStartPageToken"):
            db.sync_state.put(c, "gdrive", key="page_token", value=data["newStartPageToken"])
            return
        token = data["nextPageToken"]


def _ask(c, emit: Emit):
    """Offers the new files outside the scope: one message per file, or one per folder if there are many."""
    rows = db.drive_files.to_ask(c)
    groups: dict[str, list[dict]] = {}
    for r in rows:
        groups.setdefault(r["path"].rsplit("/", 1)[0] if "/" in r["path"] else "", []).append(r)
    for folder, items in groups.items():
        if len(items) > 3:
            first = items[0]
            names = ", ".join(r["name"] for r in items[:8]) + (f"… (+{len(items) - 8})" if len(items) > 8 else "")
            emit(Alert("gdrive", "new_files", {"folder": folder, "count": len(items), "names": names, "first": first["n"]}))
            db.drive_files.set_note(c, [r["n"] for r in items], f"lot:{first['n']}")
            continue
        for r in items:
            size = t(", {kb} KB", kb=r["size"] // 1024) if r["size"] else ""
            emit(Alert("gdrive", "new_file", {"path": r["path"], "size": size, "n": r["n"]}))
            db.drive_files.set_note(c, [r["n"]], None)


def answer(n: int, yes: bool) -> int:
    """📥 / 🙈 button: n = file or first file of a batch. Returns the number of files concerned."""
    with db.conn() as c:
        return db.drive_files.answer(c, n, yes)


# --- indexing -----------------------------------------------------------------------------------------
def _fetch(row: dict) -> tuple[str, str, bytes, str | None]:
    """Downloads a file: (name of the copy, type, content, exported text or None)."""
    k = kind({"name": row["name"], "mimeType": row["mime"], "size": row["size"]})
    fid = row["file_id"]
    if k in EXPORTS:
        text_mime, copy_mime, ext = EXPORTS[k]
        data = _download(f"/files/{fid}/export", {"mimeType": copy_mime})
        text = _download(f"/files/{fid}/export", {"mimeType": text_mime}).decode("utf-8", "replace") if text_mime else None
        if text and k == "google_slides":
            text = text.replace("\f", "\n")
        return row["name"] + ext, copy_mime, data, text
    return row["name"], row["mime"], _download(f"/files/{fid}", {"alt": "media"}), None


def _process(c, row: dict) -> int:
    try:
        name, ctype, data, text = _fetch(row)
        n = rag.index_drive_document(c, row, name, ctype, data, text)
    except Exception as e:
        if _transient(e):
            raise
        tries = row["tries"] + 1
        status = "error" if tries >= 3 else "pending"
        db.drive_files.failed(c, row["file_id"], tries=tries, status=status, note=f"{type(e).__name__}: {e}"[:300])
        log.warning("drive %s (try %d): %s: %s", row["path"], tries, type(e).__name__, e)
        return 0
    db.drive_files.indexed(c, row["file_id"])
    return n


def _spent(c) -> float:
    """Cumulative cost of the calls (for the import cap)."""
    return costs.total_cost(c)


def sync(emit: Emit) -> None:
    """One pass (5 min loop): changes, offers, indexing of the pending files."""
    if not oauth.connected() or not oauth.has_scope(oauth.SCOPE_DRIVE):
        return
    with db.conn() as c:
        if db.sync_state.get(c, "google", key="revoked") or not _scope(c):
            return
        if not db.sync_state.get(c, "gdrive", key="page_token"):
            reconcile(c)
        else:
            changes(c)
            today = datetime.now().date().isoformat()
            if db.sync_state.get(c, "gdrive", key="full_day") != today:
                reconcile(c, reset_token=False)
                db.sync_state.put(c, "gdrive", key="full_day", value=today)
        _ask(c, emit)
        importing = db.job_state.get(c, "drive_import", key="done") is None
        if importing:
            if db.job_state.get(c, "drive_import", key="paused"):
                return
            budget = float(db.job_state.get(c, "drive_import", key="budget", default=DEFAULT_BUDGET))
            if db.job_state.get(c, "drive_import", key="cost0") is None:
                db.job_state.put(c, "drive_import", key="cost0", value=_spent(c))
            cost0 = float(db.job_state.get(c, "drive_import", key="cost0"))
        deadline = _time.time() + PASS_SECONDS
        while _time.time() < deadline:
            row = db.drive_files.next_pending(c)
            if not row:
                break
            if importing and _spent(c) - cost0 > budget:  # cap of the import (not of the ongoing follow-up)
                db.job_state.put(c, "drive_import", key="paused", value="1")
                left = db.drive_files.count_pending(c)
                emit(Alert("gdrive", "import_paused", {"budget": budget, "left": left}))
                return
            _process(c, row)
        if importing and not db.drive_files.any_pending(c):
            db.job_state.put(c, "drive_import", key="done", value=datetime.now().isoformat())
            st = db.drive_files.import_counts(c)
            passages = db.chunks.count_for_source(c, db.documents.DRIVE)
            emit(Alert("gdrive", "import_done", {"ok": st["ok"], "passages": passages, "err": st["err"],
                                                 "cost": _spent(c) - cost0}))


def set_scope(folders: list[str], never: list[str], budget: float | None) -> str:
    """CLI: scope by folder names (paths from the root of My Drive; "root" (or "racine") = files at the root).
    Restarts the full listing at the next pass of the service."""
    root = api("/files/root", {"fields": "id"})["id"]
    files = list_all()
    tree = Tree(root, {f["id"]: f for f in files if f["mimeType"] == FOLDER})
    by_path = {}
    for f in tree.folders.values():
        mine, _, names = tree.locate(f)
        if mine:
            by_path["/".join(names + [f["name"]]).lower()] = f

    def resolve(names: list[str]) -> list[dict]:
        out = []
        for n in names:
            if n.lower() in ("root", "racine"):
                out.append({"id": root, "name": t("root")})
            elif n.lower() in by_path:
                out.append({"id": by_path[n.lower()]["id"], "name": n})
            else:
                raise SystemExit(t("Folder not found in My Drive: {name}", name=repr(n)))
        return out

    scope = {"roots": resolve(folders), "never": resolve(never)}
    with db.tx() as c:
        db.app_settings.put(c, "drive_scope", json.dumps(scope, ensure_ascii=False))
        db.sync_state.delete(c, "gdrive", key="page_token")  # full listing at the next pass
        db.job_state.delete(c, "drive_import", key="paused")
        db.job_state.delete(c, "drive_import", key="done")  # new import (budget counted from now, message at the end)
        db.job_state.delete(c, "drive_import", key="cost0")
        if budget is not None:
            db.job_state.put(c, "drive_import", key="budget", value=budget)
    return t("Scope: {roots}; never: {never}. The service takes care of it at the next pass (≤ 5 min).",
             roots=", ".join(r["name"] for r in scope["roots"]), never=", ".join(r["name"] for r in scope["never"]) or "-")
