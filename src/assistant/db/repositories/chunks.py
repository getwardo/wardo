"""Table `chunks`: passages of the document memory (email bodies, attachments, Drive files), in full
text (`tsv`, settings.TEXT_SEARCH_CONFIG) and as a vector (`embedding` halfvec(768), pgvector, HNSW index on inner
product).

Hybrid search in one query: full text (40 best) and vectors (40 closest), merged by
Reciprocal Rank Fusion (1 / (60 + rank), rank from 0), at most 3 passages per email or document.
Ties broken by the full-text rank, then the vector rank.
"""
from collections.abc import Sequence

import numpy as np

from .. import text_search
from .messages import GMAIL_IDS

K_FTS = K_SEM = 40      # candidates of each ranking
K_FUSED = 40            # kept after fusion, before the per-source cap
PER_SOURCE = 3          # passages at most per email / document
RRF = 60
# HNSW: candidates explored (40 by default; at least K_SEM). Filtered search (dates): iterative scan in strict
# order (pgvector 0.8): the index carries on while results are missing after the filter, instead of returning an
# incomplete list (at most hnsw.max_scan_tuples, 20,000 by default, rows scanned).
# Measured on a real mailbox (~17,000 passages, 8 questions): the e5 vectors are very close to one another, the
# recall of the first 40 is 0.94 at ef_search=200, 0.994 at 400 and 1.0 at 1000 (maximum allowed), for ~65 ms per
# question (as much as a full scan). 1000: results identical to an exact search. To review if the corpus grows a lot
# (beyond ~200,000 passages).
EF_SEARCH = 1000


def halfvec(v: np.ndarray) -> str:
    """Vector -> pgvector text, rounded to float16 by numpy (the precision of halfvec)."""
    return "[" + ",".join(map(repr, np.asarray(v).astype(np.float16).astype(np.float32).tolist())) + "]"


def insert(c, *, message_id: int | None, document_id: int | None,
           rows: Sequence[tuple[int | None, str, str, np.ndarray]]) -> None:
    """rows: (page, context, text, vector) in the order of the passages (seq = rank)."""
    with c.cursor() as cur:
        cur.executemany(
            "INSERT INTO chunks(message_id, document_id, seq, page, ctx, text, embedding) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s::halfvec)",
            [(message_id, document_id, i, page, ctx, text, halfvec(v)) for i, (page, ctx, text, v) in enumerate(rows)])


def delete_body(c, message_id: int) -> None:
    """Passages of an email's body (not those of its attachments)."""
    c.execute("DELETE FROM chunks WHERE message_id = %s AND document_id IS NULL", (message_id,))


def count_for_source(c, source: str) -> int:
    return c.execute("SELECT count(*) AS n FROM chunks ch JOIN documents d ON d.id = ch.document_id "
                     "WHERE d.source = %s", (source,)).fetchone()["n"]


_FROM = ("chunks ch LEFT JOIN messages m ON m.id = ch.message_id "
         "LEFT JOIN documents d ON d.id = ch.document_id")
# date of a passage: that of the email, or the file's modification date (Drive)
_DATE = """(%(d1)s::date IS NULL OR coalesce(m.sent_at, d.modified_at) >= %(d1)s::date)
           AND (%(d2)s::date IS NULL OR coalesce(m.sent_at, d.modified_at) < %(d2)s::date + 1)"""
def _tsquery() -> str:
    cfg = text_search.config()
    return f"to_tsquery({cfg}, replace(plainto_tsquery({cfg}, %(q)s)::text, ' & ', ' | '))"


def search(c, query: str, *, qvec: np.ndarray, since: str | None = None, until: str | None = None,
           k: int = 8) -> list[dict]:
    """Hybrid search. `qvec`: vector of the question (normalized). Returns at most k passages, the best
    first, with their source (email: gm_msgid, date, sender, subject; document: name, pages, summary, Drive)."""
    dated = since is not None or until is not None
    # full text: any of the words (OR), ranked by density
    sem_from, sem_where = (_FROM, f"WHERE {_DATE}") if dated else ("chunks ch", "")
    sql = f"""
        WITH q AS (SELECT {_tsquery()} AS q),
        fts AS (
          SELECT ch.id, row_number() OVER (ORDER BY ts_rank_cd(ch.tsv, q.q) DESC, ch.id) AS r
          FROM {_FROM}, q
          WHERE q.q <> ''::tsquery AND ch.tsv @@ q.q AND {_DATE}
          ORDER BY r LIMIT {K_FTS}),
        sem AS MATERIALIZED (
          SELECT ch.id, ch.embedding <#> %(v)s::halfvec AS dist FROM {sem_from} {sem_where}
          ORDER BY ch.embedding <#> %(v)s::halfvec LIMIT {K_SEM}),
        both_ AS (
          SELECT id, r AS fr, NULL::bigint AS sr FROM fts
          UNION ALL
          SELECT id, NULL, row_number() OVER (ORDER BY dist, id) FROM sem),
        fused AS (
          SELECT id, sum(1.0::float8 / ({RRF - 1} + coalesce(fr, sr))) AS score, min(fr) AS fr, min(sr) AS sr
          FROM both_ GROUP BY id
          ORDER BY score DESC, fr NULLS LAST, sr LIMIT {K_FUSED}),
        capped AS (
          SELECT f.*, row_number() OVER (PARTITION BY ch.message_id, ch.document_id
                                         ORDER BY f.score DESC, f.fr NULLS LAST, f.sr) AS nth
          FROM fused f JOIN chunks ch ON ch.id = f.id)
        SELECT ch.id, ch.message_id, ch.document_id, ch.page, ch.text, m.sent_at, m.from_name, m.from_addr, m.subject,
               {GMAIL_IDS}, d.filename, d.pages, d.summary AS doc_summary, d.source, d.source_path, d.method,
               d.modified_at, d.gone_at, x.score
        FROM capped x JOIN {_FROM} ON ch.id = x.id
        WHERE x.nth <= {PER_SOURCE}
        ORDER BY x.score DESC, x.fr NULLS LAST, x.sr LIMIT %(k)s"""
    params = {"q": query, "d1": since, "d2": until, "v": halfvec(qvec), "k": k}
    with c.transaction():  # HNSW settings limited to this query
        c.execute("SELECT set_config('hnsw.ef_search', %s, true), set_config('hnsw.iterative_scan', 'strict_order', true)",
                  (str(EF_SEARCH),))
        return c.execute(sql, params).fetchall()


def find_files(c, source: str, *, query: str, qvec: np.ndarray, k: int = 6) -> list[dict]:
    """Where a file of a source (Drive) is: among its documents (memorized or "reference only" records),
    by name, location and summary (full text) and by meaning (first passage of each file), RRF fusion of the
    30 best of each ranking. Few files (a few thousand): direct computation, no index."""
    return c.execute(
        f"""WITH q AS (SELECT {_tsquery()} AS q),
            docs AS (
              SELECT DISTINCT ON (d.id) d.id, d.filename, d.source_path, d.modified_at, d.gone_at, d.method, d.summary,
                     d.external_id, ch.embedding <#> %(v)s::halfvec AS dist,
                     ts_rank_cd(to_tsvector({text_search.config()}, d.filename || ' ' || coalesce(d.source_path, '') || ' ' ||
                                coalesce(left(d.summary, 2000), '')), q.q) AS fts
              FROM documents d JOIN chunks ch ON ch.document_id = d.id, q
              WHERE d.source = %(s)s ORDER BY d.id, ch.seq),
            sem AS (SELECT id, row_number() OVER (ORDER BY dist, id) AS r FROM docs ORDER BY r LIMIT 30),
            fts AS (SELECT id, row_number() OVER (ORDER BY fts DESC, id) AS r FROM docs WHERE fts > 0 ORDER BY r LIMIT 30),
            fused AS (
              SELECT id, sum(1.0::float8 / ({RRF - 1} + coalesce(sr, fr))) AS score, min(sr) AS sr, min(fr) AS fr
              FROM (SELECT id, r AS sr, NULL::bigint AS fr FROM sem UNION ALL SELECT id, NULL, r FROM fts) x
              GROUP BY id)
            SELECT docs.id, docs.filename, docs.source_path, docs.modified_at, docs.gone_at, docs.method, docs.summary,
                   docs.external_id
            FROM fused JOIN docs USING (id)
            ORDER BY fused.score DESC, fused.sr NULLS LAST, fused.fr LIMIT %(k)s""",
        {"q": query, "v": halfvec(qvec), "s": source, "k": k}).fetchall()


def stats(c) -> dict:
    return c.execute(
        """SELECT (SELECT count(*) FROM messages) AS mails, (SELECT count(*) FROM messages WHERE archived) AS archives,
                  (SELECT min(sent_at) FROM messages) AS since,
                  (SELECT count(*) FROM documents WHERE text IS NOT NULL) AS documents,
                  (SELECT count(*) FROM documents WHERE text IS NOT NULL AND source = 'drive') AS drive,
                  (SELECT count(*) FROM chunks) AS passages""").fetchone()
