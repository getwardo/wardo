"""Facts learned from emails and documents: the user's profile in `facts`.

- Initial pass (`wardo facts-import`): Sonnet reads the summaries of all emails and documents (oldest
  to newest, in batches), with the facts already known, and returns operations (ajouter / preciser / terminer).
  The service runs it and resumes it after a failure (Postgres lock), with a cap in $.
- Ongoing (once a day, after the initial pass): emails where triage spotted a fact (`messages.fact_hints`) and new
  documents go through the same Sonnet; changes are reported in the 08:00 review (↩️ button to undo).
- Automatic: facts drawn from emails (`source='email'`) are HINTS (never instructions, used neither for drafts nor
  for the bank) until the user has validated them (`/memory` → ✅ Validate the category).
- A fact the user said himself is never replaced by an email: the change is proposed to him (button).
- An older email never modifies a fact established by a more recent source (`seen_at`).
"""
import json
import logging
import re
from datetime import date, datetime

from .. import clock, db
from ..channels.base import Button, Click, Command, Message, kb, notify
from ..i18n import t
from ..llm import costs, schemas, tasks
from ..memory import rag
from ..settings import settings

log = logging.getLogger(__name__)
LOCK = 73020            # Postgres lock: one pass at a time
BATCH = 120             # items per call to Sonnet
DEFAULT_BUDGET = 4.0    # $ for the initial pass
DAILY_HOUR = 6          # daily pass from 06:00 (home time), before the 08:00 review
CATS = [*schemas.FACT_CATEGORIES, None]  # index of the /memory buttons; None = misc (preferences...)
ICONS = {"identity": "🪪", "housing": "🏠", "relatives": "👥", "work": "💼", "vehicle": "🚗", "contracts": "📄",
         "providers": "🔧", "admin": "🏛", "health": "🩺", None: "📌"}
PER_PAGE = 20


def _label(cat: str | None) -> str:
    """Display name of a fact category (llm.schemas.FACT_CATEGORIES keys; None or "misc" = misc)."""
    labels = {"identity": t("identity"), "housing": t("housing"), "relatives": t("family and friends"),
              "work": t("work"), "vehicle": t("vehicle"), "contracts": t("contracts and subscriptions"),
              "providers": t("service providers"), "admin": t("administrative"), "health": t("health")}
    if cat in labels:
        return labels[cat]
    return t("misc") if cat in (None, "misc") else str(cat)

# last line of defense against secrets (the instructions already exclude them): IBAN, card numbers
SECRET = re.compile(r"\b[A-Z]{2}\d{2}(?:\s?[A-Z0-9]{4}){3,}|\b(?:\d[ -]?){13,19}\b|mot de passe|password", re.I)


def _norm(text: str) -> str:
    return " ".join(text.lower().split()).rstrip(".")


def _day(s) -> date | None:
    try:
        return date.fromisoformat(str(s)[:10]) if s else None
    except ValueError:
        return None


# --- reading the sources ------------------------------------------------------------------------
def _sources(c, limit: int, live: bool) -> list[dict]:
    """Emails and documents not yet read for facts, oldest to newest. live: only the emails where triage spotted a
    fact (the others are marked read without a call), and all new documents."""
    if live:
        db.messages.skip_facts_without_hints(c)
    mails = db.messages.unread_for_facts(c, limit)
    docs = db.documents.unread_for_facts(c, limit)
    epoch = datetime(1970, 1, 1, tzinfo=settings.TZ)
    return sorted(mails + docs, key=lambda r: r["at"] or epoch)[:limit]


def _fmt_item(n: int, r: dict) -> str:
    when = f"{r['at']:%Y-%m-%d}" if r["at"] else "?"
    who = f"{r['from_name'] or ''} <{r['from_addr'] or ''}>".strip()
    mine = " (sent by the user)" if r["is_mine"] else ""
    if r["kind"] == "m":
        line = f"[{n}] {when} | email from {who}{mine} | subject: {r['subject'] or ''} | summary: {r['summary']}"
        if r["fact_hints"]:
            line += f" | facts spotted at triage: {r['fact_hints']}"
        return line
    where = (f"Drive: {r['source_path']}" if r["source_path"] else
             f"attachment \"{r['filename']}\" of an email from {who}{mine} (subject: {r['subject'] or ''})")
    return f"[{n}] {when} | {where} | summary: {r['summary']}"


def _known(c) -> tuple[str, dict]:
    rows = db.facts.active(c)
    lines = []
    for f in rows:
        origin = ("said by the user" if f["source"] == "user" else
                  f"source of {f['seen_at']:%Y-%m-%d}" if f["seen_at"] else "source ?")
        end = f" (ended on {f['valid_until']:%Y-%m-%d})" if f["valid_until"] else ""
        lines.append(f"[{f['id']}] {f['category'] or 'misc'}/{f['subject'] or '-'} ({origin}): {f['text']}{end}")
    return "\n".join(lines), {f["id"]: f for f in rows}


# --- applying the operations -------------------------------------------------------------------
def _change(c, fact_id: int, kind: str, prev: dict | None, announce: bool):
    if not announce and kind != "proposal":  # initial pass: no list of changes to announce
        return
    db.facts.add_change(c, fact_id, kind=kind, prev=prev)


def apply_ops(c, ops: list, items: list[dict], known: dict, live: bool) -> dict:
    """Applies Sonnet's operations. Safeguards: valid source, no secret, no duplicate, a fact said by the user is
    only proposed, an older source does not modify a more recent fact."""
    st = {"added": 0, "refined": 0, "ended": 0, "proposed": 0, "ignored": 0}
    texts = {_norm(f["text"]) for f in known.values()}
    for op in ops:
        text = (op.text or "").strip()
        if not (1 <= op.source <= len(items)) or not text or SECRET.search(text):
            st["ignored"] += 1
            continue
        src = items[op.source - 1]
        ref = (src["message_id"], src["document_id"], src["at"])
        cat = op.category if op.category in schemas.FACT_CATEGORIES else None
        subject = (op.subject or "").strip().lower()[:80] or None
        if op.op == "add":
            if _norm(text) in texts:
                st["ignored"] += 1
                continue
            fid = db.facts.add_from_source(c, text, category=cat, subject=subject, message_id=ref[0], document_id=ref[1],
                                          seen_at=ref[2])
            texts.add(_norm(text))
            _change(c, fid, "add", None, live)
            st["added"] += 1
            continue
        f = known.get(op.fact_id)
        if not f or (f["seen_at"] and src["at"] and src["at"] < f["seen_at"]):
            st["ignored"] += 1  # unknown fact, or a source older than what we know
            continue
        end = _day(op.until) or (src["at"].date() if src["at"] else clock.home_today())
        if f["source"] == "user":  # never replaced without him: proposal (inactive fact) + button
            if db.facts.proposal_exists(c, f["id"], text):
                continue
            fid = db.facts.add_proposal(c, text, category=cat or f["category"], subject=subject or f["subject"],
                                        message_id=ref[0], document_id=ref[1], seen_at=ref[2], proposed_for=f["id"])
            _change(c, fid, "proposal", None, live)
            st["proposed"] += 1
        elif op.op == "refine":
            _change(c, f["id"], "refine", f, live)
            db.facts.refine(c, f["id"], text=text, category=cat, subject=subject, message_id=ref[0], document_id=ref[1],
                            seen_at=ref[2])
            texts.add(_norm(text))
            st["refined"] += 1
        elif op.op == "end" and not f["valid_until"]:
            _change(c, f["id"], "end", f, live)
            db.facts.end(c, f["id"], end)
            st["ended"] += 1
        else:
            st["ignored"] += 1
    return st


def _mark(c, items: list[dict]):
    for kind, repo in (("m", db.messages), ("d", db.documents)):
        ids = [r["id"] for r in items if r["kind"] == kind]
        if ids:
            repo.mark_facts_read(c, ids)


def _batch(c, items: list[dict], live: bool, st: dict):
    """One batch; if the answer is incomplete (too long), it is split in two."""
    known_text, known = _known(c)
    try:
        ops = tasks.learn_facts(known_text, "\n".join(_fmt_item(i, r) for i, r in enumerate(items, 1)))
    except costs.LLMError as e:
        if len(items) > 10:
            half = len(items) // 2
            _batch(c, items[:half], live, st)
            _batch(c, items[half:], live, st)
            return
        log.warning("facts: batch of %d item(s) skipped: %s", len(items), e)
        st["errors"] = st.get("errors", 0) + len(items)
        _mark(c, items)
        return
    with c.transaction():
        for k, v in apply_ops(c, ops, items, known, live).items():
            st[k] = st.get(k, 0) + v
        _mark(c, items)
    st["read"] = st.get("read", 0) + len(items)


def _facts_cost(c) -> float:
    return sum(costs.token_cost(r["model"], r["i"], r["o"], r["cw"], r["cr"])
               for r in db.usage.totals_by_model_for(c, "facts"))


# --- initial pass -------------------------------------------------------------------------------
def estimate() -> str:
    """Size of the initial pass and estimated cost (no call)."""
    with db.conn() as c:
        m = db.messages.facts_backlog(c)
        d = db.documents.facts_backlog(c)
    n, chars = m["n"] + d["n"], m["ch"] + d["ch"]
    batches = max(1, -(-n // BATCH))
    tok_in = chars / 3.2 + batches * (1500 + 6000)  # summaries + instructions + known facts (~6 k tokens on average)
    tok_out = batches * 5000                         # operations + thinking
    pi, po = settings.PRICES[settings.MODEL_WRITE]
    cost = (tok_in * pi + tok_out * po) / 1e6
    return t("{mails} emails and {docs} documents to read ({mchars:.2f} M characters), {batches} batches of {size}: "
             "≈ {tok_in:.0f} k input tokens, {tok_out:.0f} k output, estimated cost ≈ {cost:.2f} $ ({model}).",
             mails=m["n"], docs=d["n"], mchars=chars / 1e6, batches=batches, size=BATCH, tok_in=tok_in / 1e3,
             tok_out=tok_out / 1e3, cost=cost, model=settings.MODEL_WRITE)


def schedule(budget: float | None) -> str:
    with db.tx() as c:
        req = json.dumps({"at": datetime.now(settings.TZ).isoformat(timespec="seconds"),
                          "budget": budget or DEFAULT_BUDGET, "cost0": round(_facts_cost(c), 4)})
        db.job_state.put(c, "facts_import", key="request", value=req)
        db.job_state.delete(c, "facts_import", key="paused")
    return t("Initial pass requested (cap {budget:g} $): the service starts it within 10 minutes and resumes it "
             "on its own after a failure; Telegram message at the end. ", budget=budget or DEFAULT_BUDGET) + estimate()


def import_done() -> bool:
    """The requested initial pass is finished or paused at its cap (or none was requested)."""
    with db.conn() as c:
        raw = db.job_state.get(c, "facts_import", key="request")
        return not raw or raw in (db.job_state.get(c, "facts_import", key="done"),
                                  db.job_state.get(c, "facts_import", key="paused"))


def import_job() -> dict | None:
    """Runs or resumes the requested initial pass. A transient failure interrupts it (exception): resumed later."""
    with db.conn() as c:
        raw = db.job_state.get(c, "facts_import", key="request")
        if not raw or raw in (db.job_state.get(c, "facts_import", key="done"), db.job_state.get(c, "facts_import", key="paused")):
            return None
    req = json.loads(raw)
    with db.advisory_lock(LOCK) as ok:  # held for the whole pass (dedicated connection)
        if not ok:
            return None
        st: dict = {}
        with db.conn() as c:
            while True:
                spent = _facts_cost(c) - req["cost0"]
                items = _sources(c, BATCH, live=False)
                if not items:
                    break
                if spent >= req["budget"]:
                    db.job_state.put(c, "facts_import", key="paused", value=raw)
                    notify(Message(t("⏸ Learned facts: cap of {budget:g} $ reached ({spent:.2f} $). Still to read: "
                                     "{left}\nTo continue: wardo facts-import --budget <amount>.",
                                     budget=req["budget"], spent=spent, left=estimate())))
                    return None
                _batch(c, items, live=False, st=st)
                log.info("facts: %s (%.2f $)", st, spent)
            db.job_state.put(c, "facts_import", key="done", value=raw)
            st["cost_usd"] = round(_facts_cost(c) - req["cost0"], 2)
            st["by_category"] = db.facts.count_by_category(c)
        return st


def import_message(st: dict) -> str:
    cats = ", ".join(f"{_label(k)} {n}" for k, n in st.get("by_category", {}).items())
    return t("🧠 Profile done: {added} facts learned from your emails and documents ({read} read, {refined} refined, "
             "{ended} ended, {cost} $).\n{cats}\nThey are hints until you validate them: /memory to see them, delete "
             "some, validate a category.", added=st.get("added", 0), read=st.get("read", 0),
             refined=st.get("refined", 0), ended=st.get("ended", 0), cost=st.get("cost_usd", 0), cats=cats)


# --- ongoing ------------------------------------------------------------------------------
def tick() -> int:
    """Once a day (after DAILY_HOUR), only once the initial pass is done."""
    with db.conn() as c:
        if not db.job_state.get(c, "facts_import", key="done"):
            return 0
        now = datetime.now(settings.TZ)
        if now.hour < DAILY_HOUR or db.job_state.get(c, "facts_daily", key="last_day") == now.date().isoformat():
            return 0
    with db.advisory_lock(LOCK) as ok:
        if not ok:
            return 0
        st: dict = {}
        with db.conn() as c:
            while items := _sources(c, BATCH, live=True):
                _batch(c, items, live=True, st=st)
            db.job_state.put(c, "facts_daily", key="last_day", value=now.date().isoformat())
        if st:
            log.info("facts of the day: %s", st)
        return st.get("read", 0)


# --- morning review: changes, undo, proposals -----------------------------------------
def morning_message() -> Message | None:
    with db.tx() as c:
        rows = db.facts.unannounced_changes(c)
        if not rows:
            return None
        db.facts.mark_announced(c, [r["id"] for r in rows])
    lines, buttons = [t("🧠 Learned from your emails:")], []
    for i, r in enumerate(rows[:12], 1):
        if r["kind"] == "add":
            lines.append(f"{i}. ➕ {r['text']}")
        elif r["kind"] == "refine":
            lines.append(f"{i}. ✏️ {r['prev_text']} → {r['text']}")
        elif r["kind"] == "end":
            lines.append(t("{i}. 🔚 no longer true since {until:%d/%m/%Y}: {text}", i=i, until=r["valid_until"],
                           text=r["text"]))
        else:
            lines.append(t("{i}. ❓ An email says: {text} — you had told me: {old}. Shall I replace it?", i=i,
                           text=r["text"], old=r["old_text"]))
        buttons += ([(f"✅ {i}", f"fy:{r['id']}"), (f"🙈 {i}", f"fn:{r['id']}")] if r["kind"] == "proposal"
                    else [(f"↩️ {i}", f"fu:{r['id']}")])
    if len(rows) > 12:
        lines.append(t("… and {n} other(s): /memory", n=len(rows) - 12))
    lines.append(t("↩️ undoes a change (otherwise it is automatic)."))
    return Message("\n".join(lines), kb(*[buttons[i:i + 6] for i in range(0, len(buttons), 6)]))


def undo(change_id: int) -> str:
    with db.tx() as c:
        ch = db.facts.undo_change(c, change_id)
        if not ch:
            return t("already done")
        if ch["kind"] == "add":
            db.facts.retire(c, ch["fact_id"])
            return t("forgotten")
        if ch["kind"] == "refine":
            db.facts.restore(c, ch["fact_id"], text=ch["prev_text"], seen_at=ch["prev_seen_at"], message_id=ch["prev_message_id"],
                             document_id=ch["prev_document_id"], confirmed=ch["prev_confirmed"])
            return t("previous version restored")
        db.facts.end(c, ch["fact_id"], None)
        return t("still true")


def answer_proposal(change_id: int, yes: bool) -> str:
    """An email contradicts a fact said by the user: he chooses."""
    with db.tx() as c:
        fact_id = db.facts.close_proposal(c, change_id)
        if fact_id is None:
            return t("already handled")
        f = db.facts.get(c, fact_id)
        if not yes:
            db.facts.delete(c, f["id"])
            return t("I keep what you had told me")
        end = f["seen_at"].date() if f["seen_at"] else clock.home_today()
        db.facts.end(c, f["proposed_for"], end)
        db.facts.accept_proposal(c, f["id"])
        return t("replaced")


# --- /memory ---------------------------------------------------------------------------------------
def overview() -> Message:
    with db.conn() as c:
        rows = db.facts.active_provenance(c)
    if not rows:
        return Message(t("I don't know anything about you yet: tell me what I should remember."))
    said = sum(r["source"] == "user" for r in rows)
    ok = sum(r["source"] != "user" and r["confirmed"] for r in rows)
    text = t("🧠 What I know about you: {n} facts — {said} said by you, {ok} validated, {mails} drawn from your "
             "emails (hints, to validate).\nPick a category:", n=len(rows), said=said, ok=ok,
             mails=len(rows) - said - ok)
    counts = {}
    for r in rows:
        k = r["category"] if r["category"] in schemas.FACT_CATEGORIES else None
        counts[k] = counts.get(k, 0) + 1
    btns = [(f"{ICONS[cat]} {_label(cat)} ({counts[cat]})", f"fm:{i * 100}")
            for i, cat in enumerate(CATS) if counts.get(cat)]
    return Message(text, kb(*[btns[i:i + 2] for i in range(0, len(btns), 2)]))


def category_view(arg: int) -> Message:
    idx, page = divmod(arg, 100)
    if not 0 <= idx < len(CATS):
        return Message(t("Unknown category."))
    with db.conn() as c:
        rows = db.facts.active_in_category(c, CATS[idx], list(schemas.FACT_CATEGORIES))
    chunk = rows[page * PER_PAGE:(page + 1) * PER_PAGE]
    cat = CATS[idx]
    lines = [f"{ICONS[cat]} {_label(cat).capitalize()} ({len(rows)})"
             + (t(", page {page}", page=page + 1) if len(rows) > PER_PAGE else "")
             + t(" — 🗣 said by you, ✅ validated, 📧 drawn from an email")]
    btns = []
    for i, f in enumerate(chunk, 1):
        mark = "🗣" if f["source"] == "user" else "✅" if f["confirmed"] else "📧"
        when = f" ({f['seen_at']:%m/%Y})" if f["source"] != "user" and f["seen_at"] else ""
        end = t(" — until {until:%d/%m/%Y}", until=f["valid_until"]) if f["valid_until"] else ""
        lines.append(f"{i}. {mark} {f['text']}{when}{end}")
        btns.append((f"🗑 {i}", f"fo:{f['id']}"))
    rows_kb = [btns[i:i + 5] for i in range(0, len(btns), 5)]
    extra = []
    if any(f["source"] != "user" and not f["confirmed"] for f in rows):
        extra.append((t("✅ Validate all"), f"fv:{idx}"))
    if len(rows) > (page + 1) * PER_PAGE:
        extra.append((t("➡️ More"), f"fm:{idx * 100 + page + 1}"))
    lines.append(t("🗑 forgets a fact; “Validate all”: these facts become trusted (drafts, bank)."))
    return Message("\n".join(lines), kb(*rows_kb, extra))


def forget(fact_id: int) -> str:
    with db.conn() as c:
        text = db.facts.forget(c, fact_id)
    return t("forgotten: {text}", text=text[:120]) if text is not None else t("already forgotten")


def validate(idx: int) -> str:
    if not 0 <= idx < len(CATS):
        return t("unknown category")
    with db.conn() as c:
        n = db.facts.confirm_category(c, CATS[idx], list(schemas.FACT_CATEGORIES))
    return t("{n} fact(s) validated", n=n)


# --- facts seen by the conversation and the drafts ------------------------------------------------
def list_facts(trusted_only: bool = False) -> list[dict]:
    """source = 'user' (said by him, in an exchange with no external content read), 'read' (remembered
    during an exchange where emails/documents had been read) or 'email' (drawn from emails and documents: this
    module). The last two are hints, never instructions, unless the user has validated them (confirmed)."""
    with db.conn() as c:
        return db.facts.active_summary(c, trusted_only)


def facts_text() -> str:
    return tasks.format_facts(list_facts())


# --- commands and buttons (full list: features/commands.py; the channel routes) --------------------------
def _cmd_memory(args: list[str]) -> None:
    st = rag.stats()
    notify(Message(t("🗄 Memory: {mails} emails (since {since:%d/%m/%Y}), {docs} documents, {passages} passages "
                     "indexed (including {drive} Drive documents).", mails=st["mails"], since=st["since"],
                     docs=st["documents"], passages=st["passages"], drive=st["drive"]) if st["since"]
                   else t("🗄 Memory empty.")))
    notify(overview())


def _facts_button(click: Click, action: str, n: int) -> None:
    """fm: a /memory category (page: n % 100); fo: forget a fact (the message keeps its other buttons);
    fv: validate all; fu: undo a learned change; fy: / fn: proposed change to a fact the user said."""
    if action == "fm":
        click.ack()
        notify(category_view(n))
        click.again()  # it can be reopened
    elif action == "fo":
        click.ack(forget(n))
    else:
        label = (validate(n) if action == "fv" else undo(n) if action == "fu"
                 else answer_proposal(n, action == "fy"))
        click.ack(label[:190])
        if action == "fv":
            click.close(label)


COMMANDS = (Command(("/memory", "/memoire"), _cmd_memory, lambda: t("What I know about you")),)
BUTTONS = (Button(("fm", "fo", "fv", "fu", "fy", "fn"), _facts_button),)
