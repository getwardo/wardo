"""Integration tests (marker `db`) of the memory: pgvector, hybrid search in SQL, messages / documents / chunks /
entities repositories, conversation tools.

Throwaway database: see pg.py (TEST_DATABASE_URL, Postgres started by scripts/check.sh).
"""
import importlib
from datetime import datetime

import numpy as np
import psycopg
import pytest

from assistant import db
from assistant.db import pool, text_search
from assistant.db.repositories import chunks as chunks_repo
from pg import sql

migrate_mod = importlib.import_module("assistant.db.migrate")

pytestmark = pytest.mark.db

DIM = 768


def _unit(rng, n: int, centers: np.ndarray | None = None) -> np.ndarray:
    """Normalized vectors; around centers (clustered data, like real texts) if given."""
    v = rng.normal(size=(n, DIM))
    if centers is not None:
        v = centers[rng.integers(0, len(centers), n)] + 0.6 * v
    return (v / np.linalg.norm(v, axis=1, keepdims=True)).astype(np.float32)


def _parse(text: str) -> np.ndarray:
    return np.array([float(x) for x in text.strip("[]").split(",")], dtype=np.float32)


def _versions(url: str) -> list[int]:
    return [r["version"] for r in sql(url, "SELECT version FROM schema_migrations ORDER BY 1")]


# --- migration --------------------------------------------------------------------------------------------
def test_without_the_vector_extension_the_migration_stops(make_db):
    url = make_db(vector=False)
    pool.use(url)
    with pytest.raises(RuntimeError, match="CREATE EXTENSION vector"):
        db.migrate()
    assert _versions(url) == []  # rolled back, nothing created
    assert not sql(url, "SELECT 1 FROM information_schema.tables WHERE table_name = 'chunks'")
    sql(url, "CREATE EXTENSION vector")  # as superuser, then run again
    db.migrate()
    assert _versions(url) == [m.version for m in migrate_mod.available()]


# --- hybrid search: SQL (pgvector) against a reference implementation (exact vectors in numpy) ---------
WORDS = ["invoice", "rent", "plumber", "insurance", "bank", "trip", "ticket", "plane", "hotel", "contract", "lease",
         "apartment", "taxes", "notary", "doctor", "parcel", "order", "refund", "garage", "electricity"]


def _corpus(rng, n_msgs: int = 120, per_msg: int = 8, n_drive: int = 60):
    """Emails (dates over 2025) with passages of the body and of an attachment, Drive files; clustered vectors."""
    centers = rng.normal(size=(25, DIM))
    vecs: dict[int, np.ndarray] = {}
    with db.tx() as c:
        for i in range(n_msgs):
            mid = c.execute("INSERT INTO messages(source, external_id, thread_external_id, sent_at, from_addr, subject,"
                            " importance) VALUES ('gmail', %s, %s, %s, 'x@ex.com', %s, 'info') RETURNING id",
                            (str(10_000 + i), str(i // 3), datetime(2025, 1 + i % 12, 1 + i % 28, 9),
                             f"subject {i}")).fetchone()["id"]
            doc = db.documents.insert_attachment(c, mid, filename=f"att{i}.pdf", mime="application/pdf", size=1,
                                                 sha256="s", path="/p", pages=1, method="text",
                                                 text="t", summary="s")
            for target in (None, doc):
                rows = [(None, "ctx", " ".join(rng.choice(WORDS, 12)), v) for v in _unit(rng, per_msg // 2, centers)]
                db.chunks.insert(c, message_id=mid, document_id=target, rows=rows)
        for i in range(n_drive):
            doc = db.documents.replace_external(c, "drive", external_id=f"F{i}", source_path=f"Folder/f{i}.pdf",
                                                modified_at=datetime(2024, 1 + i % 12, 3), filename=f"{WORDS[i % 20]}{i}.pdf",
                                                method="text", text="t", summary=" ".join(rng.choice(WORDS, 5)))
            db.chunks.insert(c, message_id=None, document_id=doc, rows=[(None, "ctx", " ".join(rng.choice(WORDS, 12)), v)
                                            for v in _unit(rng, 2, centers)])
        for r in c.execute("SELECT id, embedding::text AS v FROM chunks"):
            vecs[r["id"]] = _parse(r["v"])
    return centers, vecs


_REF_FROM = ("chunks ch LEFT JOIN messages m ON m.id = ch.message_id "
             "LEFT JOIN documents d ON d.id = ch.document_id")
_REF_DATE = """(%(d1)s::date IS NULL OR coalesce(m.sent_at, d.modified_at) >= %(d1)s::date)
               AND (%(d2)s::date IS NULL OR coalesce(m.sent_at, d.modified_at) < %(d2)s::date + 1)"""


def _reference_search(c, vecs: dict[int, np.ndarray], query: str, qvec: np.ndarray, since=None, until=None,
                k: int = 8) -> list[int]:
    """Reference ranking: exact vectors compared in numpy (300 candidates, then date filter), full text in SQL (in the
    instance's text search configuration), RRF fusion and cap per source in Python; full text ties broken by id."""
    params = {"q": query, "d1": since, "d2": until}
    cfg = text_search.config()
    fts = c.execute(
        f"""WITH q AS (SELECT to_tsquery({cfg}, replace(plainto_tsquery({cfg}, %(q)s)::text, ' & ', ' | ')) AS q)
            SELECT ch.id FROM {_REF_FROM}, q
            WHERE q.q <> ''::tsquery AND ch.tsv @@ q.q AND {_REF_DATE}
            ORDER BY ts_rank_cd(ch.tsv, q.q) DESC, ch.id LIMIT 40""", params).fetchall()
    ids = np.array(sorted(vecs))
    mat = np.stack([vecs[i] for i in ids])
    top = np.argsort(-(mat @ qvec))[:300]
    cand = [int(i) for i in ids[top]]
    ok = {r["id"] for r in c.execute(f"SELECT ch.id FROM {_REF_FROM} WHERE ch.id = ANY(%(ids)s) AND {_REF_DATE}",
                                     {**params, "ids": cand}).fetchall()}
    sem = [i for i in cand if i in ok][:40]
    score: dict[int, float] = {}
    for ranking in ([r["id"] for r in fts], sem):
        for rank, cid in enumerate(ranking):
            score[cid] = score.get(cid, 0) + 1 / (60 + rank)
    best = sorted(score, key=score.get, reverse=True)[:40]  # type: ignore[arg-type]
    src = {r["id"]: (r["message_id"], r["document_id"]) for r in c.execute(
        "SELECT id, message_id, document_id FROM chunks WHERE id = ANY(%s)", (best,)).fetchall()}
    out, per_source = [], {}
    for cid in best:
        if per_source.get(src[cid], 0) >= 3:
            continue
        per_source[src[cid]] = per_source.get(src[cid], 0) + 1
        out.append(cid)
        if len(out) >= k:
            break
    return out


def test_hybrid_search_same_ranking_as_the_reference(fresh):
    db.migrate()
    rng = np.random.default_rng(3)
    centers, vecs = _corpus(rng)
    cases = [("invoice rent", None, None), ("ticket plane hotel", None, None), ("notary", "2025-03-01", "2025-09-30"),
             ("garage parcel order", "2025-06-01", None), ("", None, None), ("absentword", None, "2025-12-31")]
    with db.conn() as c:
        for n, (query, d1, d2) in enumerate(cases):
            # question close to a cluster; rounded to float16 like the passages (the search turns it into a halfvec:
            # without this rounding, two nearly tied passages could swap)
            q = centers[n] / np.linalg.norm(centers[n])
            q = q.astype(np.float16).astype(np.float32)
            for k in (8, 40):
                ref = _reference_search(c, vecs, query, q, d1, d2, k)
                got = [r["id"] for r in db.chunks.search(c, query, qvec=q, since=d1, until=d2, k=k)]
                assert got == ref, (query, d1, d2, k)


def test_filtered_search_does_not_come_back_empty(fresh):
    """Very selective filter (one day): looking only at the 300 nearest vectors of the whole corpus could keep none of
    them; the iterative index scan finds those of the day."""
    db.migrate()
    rng = np.random.default_rng(5)
    centers, vecs = _corpus(rng, n_msgs=400, per_msg=4, n_drive=0)
    with db.conn() as c:
        day = c.execute("SELECT sent_at::date AS d FROM messages ORDER BY id LIMIT 1").fetchone()["d"].isoformat()
        q = (centers[0] / np.linalg.norm(centers[0])).astype(np.float32)
        new = db.chunks.search(c, "absentword", qvec=q, since=day, until=day, k=8)
        assert new and all(r["sent_at"].date().isoformat() == day for r in new)
        expected = c.execute(f"SELECT count(*) AS n FROM {_REF_FROM} WHERE {_REF_DATE}",
                             {"d1": day, "d2": day}).fetchone()["n"]
        assert len(new) == min(8, expected)


def test_find_drive_file(fresh):
    db.migrate()
    rng = np.random.default_rng(9)
    centers, vecs = _corpus(rng, n_msgs=5, n_drive=60)
    with db.conn() as c:
        q = (centers[1] / np.linalg.norm(centers[1])).astype(np.float16).astype(np.float32)
        got = db.chunks.find_files(c, "drive", query="notary", qvec=q, k=6)
        # reference: first passage of each file, numpy + full text, RRF in Python
        cfg = text_search.config()
        docs = c.execute(
            f"""SELECT DISTINCT ON (d.id) d.id, ch.id AS chunk,
                      ts_rank_cd(to_tsvector({cfg}, d.filename || ' ' || coalesce(d.source_path, '') || ' ' ||
                                 coalesce(left(d.summary, 2000), '')),
                                 to_tsquery({cfg}, replace(plainto_tsquery({cfg}, 'notary')::text, ' & ', ' | ')))
                      AS fts
               FROM documents d JOIN chunks ch ON ch.document_id = d.id
               WHERE d.source = 'drive' ORDER BY d.id, ch.seq""").fetchall()
    mat = np.stack([vecs[d["chunk"]] for d in docs])
    sem = np.argsort(-(mat @ q))[:30]
    fts = sorted((i for i, d in enumerate(docs) if d["fts"] > 0), key=lambda i: -docs[i]["fts"])[:30]
    score: dict[int, float] = {}
    for ranking in (list(sem), fts):
        for rank, i in enumerate(ranking):
            score[int(i)] = score.get(int(i), 0) + 1 / (60 + rank)
    ref = [docs[i]["id"] for i in sorted(score, key=score.get, reverse=True)[:6]]  # type: ignore[arg-type]
    assert [d["id"] for d in got] == ref
    assert all(d["external_id"].startswith("F") and d["source_path"].startswith("Folder/") for d in got)


# --- indexing, search and tools seen by the model: consistent Gmail identifiers --------------------------
def _gmail_msg(gm: int, body: str, parts=()) -> dict:
    return {"gm_msgid": gm, "thread_id": gm + 1, "sent_at": datetime(2026, 5, 4, 12), "from_addr": "notary@office.com",
            "from_name": "Notary office", "reply_to": None, "to_addrs": "me@example.com", "subject": "Deed of sale",
            "message_id_hdr": f"<{gm}@x>", "references_hdr": None, "is_mine": False, "body": body,
            "attachments": [p["filename"] for p in parts], "parts": list(parts)}


class Recorder:
    """Test notification channel: keeps (name, content) of the attachments sent."""
    def __init__(self, sent: list):
        self.sent = sent

    def notify(self, message, urgency=None):
        self.sent.append(message.attachment)
        return 1


def test_indexing_then_tools(fresh, monkeypatch, cfg, tmp_path):
    from assistant.channels import base
    from assistant.features.conversation import tools
    from assistant.llm import tasks
    from assistant.memory import rag
    db.migrate()
    monkeypatch.setattr(cfg, "FILES_DIR", str(tmp_path))
    rng = np.random.default_rng(11)
    monkeypatch.setattr(rag, "embed", lambda texts, kind: _unit(rng, len(texts)))
    monkeypatch.setattr(tasks, "describe_document", lambda *a, **k: "Notarial deed of sale")
    sent = []
    monkeypatch.setattr(base, "_notifier", Recorder(sent))
    gm = 1789123456789012345  # real Gmail identifier: beyond 32-bit integers
    part = {"filename": "deed.txt", "ctype": "text/plain", "data": ("Sale price of the apartment: 250,000 euros. "
                                                                    * 40).encode()}
    msg = _gmail_msg(gm, "Hello, here is the deed of sale signed at the notary's office.", [part])
    with db.tx() as c:
        mid = db.messages.insert_gmail(c, msg, importance="action", summary="Deed of sale", body=msg["body"])
    with db.conn() as c:
        n = rag.index_message(c, msg, "Deed of sale")
        assert n >= 2
        assert c.execute("SELECT indexed_at FROM messages WHERE id = %s", (mid,)).fetchone()["indexed_at"]
        doc = c.execute("SELECT id, source, message_id FROM documents").fetchone()
        assert (doc["source"], doc["message_id"]) == ("gmail", mid)
        assert rag.index_message(c, msg, "Deed of sale") == 1  # idempotent: body redone, attachment kept
    # search: the passages return the Gmail identifier (the one the model sees and sends back)
    q = rag.embed(["apartment price"], "query")[0]
    with db.conn() as c:
        rows = db.chunks.search(c, "sale price apartment", qvec=q)
    assert rows and {r["gm_msgid"] for r in rows} == {gm}
    out = tools.search_memory("sale price apartment", None, None)
    assert f"gm_msgid={gm}" in out and f"document_id={doc['id']}" in out
    # read_email with the identifier received, then the attachment by its document_id
    read = tools.read_email(gm)
    assert f"gm_msgid={gm}" in read and f"document_id={doc['id']}" in read and "deed of sale signed" in read
    assert f"Document {doc['id']}" in tools.read_document(doc["id"], 1)
    assert "deed.txt sent" in tools.send_attachment(None, "", document_id=doc["id"])
    assert "deed.txt sent" in tools.send_attachment(gm, "deed", None)  # local copy, by gm_msgid
    assert [s[0] for s in sent] == ["deed.txt", "deed.txt"]
    assert rag.stats()["passages"] == n  # body redone, same count


def test_rag_index_of_an_unsaved_email_refused(fresh, monkeypatch):
    from assistant.memory import rag
    db.migrate()
    monkeypatch.setattr(rag, "embed", lambda texts, kind: np.zeros((len(texts), DIM), dtype=np.float32))
    with db.conn() as c, pytest.raises(LookupError):
        rag.index_message(c, _gmail_msg(5, "x"), None)


def test_drive_replacement_and_removal(fresh, monkeypatch, cfg, tmp_path):
    from assistant.llm import tasks
    from assistant.memory import rag
    db.migrate()
    monkeypatch.setattr(cfg, "FILES_DIR", str(tmp_path))
    monkeypatch.setattr(rag, "embed", lambda texts, kind: _unit(np.random.default_rng(1), len(texts)))
    monkeypatch.setattr(tasks, "describe_document", lambda *a, **k: "Lease")
    f = {"file_id": "F9", "path": "Apartment/lease.txt", "modified_at": datetime(2026, 1, 1)}
    with db.conn() as c:
        rag.index_drive_document(c, f, "lease.txt", "text/plain", b"Lease contract of the apartment " * 10)
        first = c.execute("SELECT id FROM documents WHERE external_id = 'F9'").fetchone()["id"]
        rag.index_drive_document(c, f, "lease.txt", "text/plain", b"New lease of the apartment " * 10)
        rows = c.execute("SELECT id, source, source_path FROM documents WHERE external_id = 'F9'").fetchall()
        assert len(rows) == 1 and rows[0]["id"] != first and rows[0]["source"] == "drive"
        db.documents.external_gone(c, "drive", external_id="F9")
        assert c.execute("SELECT gone_at FROM documents WHERE external_id = 'F9'").fetchone()["gone_at"]
        db.documents.external_present(c, "drive", external_id="F9", source_path="Archives/lease.txt")
        r = c.execute("SELECT gone_at, source_path FROM documents WHERE external_id = 'F9'").fetchone()
        assert r == {"gone_at": None, "source_path": "Archives/lease.txt"}
        assert db.chunks.count_for_source(c, "drive") >= 1
        db.documents.delete_external(c, "drive", external_id="F9")
        assert db.chunks.count_for_source(c, "drive") == 0


def test_halfvec_is_float16():
    v = np.random.default_rng(2).normal(size=DIM).astype(np.float32)
    assert np.array_equal(_parse(chunks_repo.halfvec(v)), v.astype(np.float16).astype(np.float32))


# --- entities ----------------------------------------------------------------------------------------
def test_entities_repository(fresh):
    db.migrate()
    e = db.entities
    with db.tx() as c:
        biz = e.create_business(c, "Acme", description="Web studio")
        shop = e.create_business(c, "Shop", status="paused")
        acme = e.create_party(c, "organization", name="ACME", domains=["ACME.com"], notes="supplier")
        bob = e.create_party(c, "person", name="Bob Martin", emails=[" Bob@Acme.COM "])
        mid = c.execute("INSERT INTO messages(source, external_id) VALUES ('gmail', '1') RETURNING id").fetchone()["id"]
        tid = c.execute("INSERT INTO topics(kind, title) VALUES ('other', 't') RETURNING id").fetchone()["id"]
        acc = c.execute("INSERT INTO bank_accounts(ident_hash, uid) VALUES ('h', 'u') RETURNING id").fetchone()["id"]
        tx = c.execute("INSERT INTO bank_transactions(account_id, ext_id, status, amount, currency, day, "
                       "counterparty_key, raw) VALUES (%s, 'r:1', 'BOOK', -10, 'EUR', '2026-01-01', 'acme', '{}') "
                       "RETURNING id", (acc,)).fetchone()["id"]
        doc = db.documents.replace_external(c, "drive", external_id="F1", source_path="a", modified_at=None, filename="a",
                                            method="empty")
    with db.conn() as c:
        assert e.business_by_name(c, "acme")["id"] == biz
        assert [b["name"] for b in e.list_businesses(c)] == ["Acme", "Shop"]
        assert [b["name"] for b in e.list_businesses(c, "active")] == ["Acme"]
        e.set_business_status(c, shop, "closed")
        assert e.get_business(c, shop)["status"] == "closed"
        with pytest.raises(psycopg.errors.UniqueViolation):
            e.create_business(c, "ACME")
        with pytest.raises(psycopg.errors.CheckViolation):
            e.create_business(c, "Other", status="finished")
        # find by address: exact first, otherwise the organization's domain
        assert e.find_by_email(c, "BOB@acme.com")["id"] == bob
        assert e.find_by_email(c, "accounting@acme.com")["id"] == acme
        assert e.find_by_email(c, "x@elsewhere.com") is None
        assert e.find_by_domain(c, "@acme.com")["id"] == acme
        assert e.get_party(c, bob)["emails"] == ["bob@acme.com"] and e.get_party(c, acme)["domains"] == ["acme.com"]
        e.add_address(c, bob, email="bob@acme.com")  # already his: no effect
        with pytest.raises(ValueError):
            e.add_address(c, acme, email="bob@acme.com")  # someone else's
        with pytest.raises(psycopg.errors.CheckViolation):
            c.execute("INSERT INTO party_addresses(party_id, kind, value) VALUES (%s, 'email', 'no-at-sign')", (bob,))
        with pytest.raises(psycopg.errors.CheckViolation):
            e.create_party(c, "robot", name="R2")
        assert [p["name"] for p in e.list_parties(c, "person")] == ["Bob Martin"]
        # links
        l1 = e.link(c, acme, target="message", target_id=mid, role="sender")
        assert e.link(c, acme, target="message", target_id=mid, role="sender") == l1  # idempotent
        assert e.link(c, acme, target="message", target_id=mid) != l1                # other role (none): other link
        assert e.link(c, acme, target="message", target_id=mid) == e.link(c, acme, target="message", target_id=mid)
        e.link(c, acme, target="topic", target_id=tid)
        e.link(c, acme, target="transaction", target_id=tx, role="supplier")
        e.link(c, acme, target="document", target_id=doc)
        e.link(c, acme, target="business", target_id=biz, role="supplier")
        e.link(c, bob, target="message", target_id=mid, role="sender")
        links = e.links_of(c, acme)
        assert [(x["target"], x["target_id"], x["role"]) for x in links] == [
            ("message", mid, "sender"), ("message", mid, None), ("topic", tid, None),
            ("transaction", tx, "supplier"), ("document", doc, None), ("business", biz, "supplier")]
        assert [x["target_id"] for x in e.links_of(c, acme, "business")] == [biz]
        assert sorted((p["name"], p["role"] or "-") for p in e.parties_of(c, "message", mid)) == [
            ("ACME", "-"), ("ACME", "sender"), ("Bob Martin", "sender")]
        with pytest.raises(psycopg.errors.CheckViolation):  # exactly one object per link
            c.execute("INSERT INTO party_links(party_id, message_id, topic_id) VALUES (%s, %s, %s)", (acme, mid, tid))
        with pytest.raises(psycopg.errors.CheckViolation):
            c.execute("INSERT INTO party_links(party_id) VALUES (%s)", (acme,))
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            e.link(c, acme, target="topic", target_id=999)
        # cascading deletes: the linked object, then the entity
        c.execute("DELETE FROM topics WHERE id = %s", (tid,))
        assert len(e.links_of(c, acme)) == 5
        e.unlink(c, e.links_of(c, acme, "document")[0]["id"])
        assert len(e.links_of(c, acme)) == 4
        c.execute("DELETE FROM parties WHERE id = %s", (acme,))
        assert c.execute("SELECT count(*) n FROM party_links WHERE party_id = %s", (acme,)).fetchone()["n"] == 0
        assert c.execute("SELECT count(*) n FROM party_addresses WHERE party_id = %s", (acme,)).fetchone()["n"] == 0
        assert e.find_by_email(c, "accounting@acme.com") is None
        assert e.find_by_email(c, "bob@acme.com")["id"] == bob
