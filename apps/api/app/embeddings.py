"""Embeddings + pgvector retrieval.

Provider interface: `embed(texts) -> list[list[float]]` plus a model/version
string stored on every row. The default provider is a deterministic, local
feature-hashing embedder (unigrams + bigrams, signed hashing, L2-normalised),
so the system runs without any external AI key. A neural provider can replace
it by implementing the same function and model name; existing rows are then
re-indexed because the model string differs.
"""
from __future__ import annotations

import hashlib
import logging
import math
import re
import time

import psycopg

from .common import User, document_visibility_sql, visibility_sql

log = logging.getLogger("brainbridge")

DIM = 256
MODEL = "bb-hash-embed v1 (256d, uni+bigram)"

_STOP = set(
    "a an the and or of to in on for is are was be how do does what who when where why which with i we you it this that my our me can should from at by as if".split()
)


def tokens(text: str) -> list[str]:
    """Same normalisation as the lexical retriever (lowercase, strip punctuation, crude stemming)."""
    words = re.sub(r"[^a-z0-9$ ]+", " ", text.lower()).split()
    return [re.sub(r"(ing|ed|es|s)$", "", w) for w in words if len(w) > 1 and w not in _STOP]


def _bucket(feature: str) -> tuple[int, float]:
    h = hashlib.blake2b(feature.encode(), digest_size=8).digest()
    n = int.from_bytes(h, "little")
    return n % DIM, (1.0 if (n >> 63) & 1 else -1.0)


def embed(texts: list[str]) -> list[list[float]]:
    out = []
    for text in texts:
        vec = [0.0] * DIM
        toks = tokens(text)
        feats = toks + [f"{a}_{b}" for a, b in zip(toks, toks[1:])]
        for f in feats:
            i, sign = _bucket(f)
            vec[i] += sign * (0.6 if "_" in f else 1.0)
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        out.append([v / norm for v in vec])
    return out


def _literal(vec: list[float]) -> str:
    return "[" + ",".join(f"{v:.6f}" for v in vec) + "]"


def chunks_for(item: dict) -> list[str]:
    """One chunk for the summary, one per group of steps/exceptions: small, citable units."""
    head = f"{item['title']}. {item['area']}. {item['description']}"
    parts = [head]
    steps = list(item.get("steps") or [])
    for i in range(0, len(steps), 4):
        parts.append(f"{item['title']} steps: " + " ".join(steps[i : i + 4]))
    exc = list(item.get("exceptions") or []) + list(item.get("contacts") or [])
    if exc:
        parts.append(f"{item['title']} exceptions and contacts: " + " ".join(exc))
    return parts


def reindex_item(conn: psycopg.Connection, item_id: str) -> int:
    """(Re)build the chunks for one knowledge item. Only Verified items are indexed for retrieval."""
    conn.execute("DELETE FROM embeddings WHERE knowledge_item_id = %s", (item_id,))
    item = conn.execute(
        "SELECT id, organization_id, title, area, description, steps, exceptions, contacts, status FROM knowledge_items WHERE id = %s",
        (item_id,),
    ).fetchone()
    if not item or item["status"] != "Verified":
        return 0
    parts = chunks_for(item)
    for text, vec in zip(parts, embed(parts)):
        conn.execute(
            "INSERT INTO embeddings (organization_id, knowledge_item_id, chunk, embedding, model) VALUES (%s, %s, %s, %s::vector, %s)",
            (item["organization_id"], item["id"], text, _literal(vec), MODEL),
        )
    return len(parts)


def reindex_org(conn: psycopg.Connection, org_id: str) -> None:
    for row in conn.execute("SELECT id FROM knowledge_items WHERE organization_id = %s", (org_id,)).fetchall():
        reindex_item(conn, row["id"])


PASSAGE_WORDS = 120
MIN_MATCH = 0.6  # share of the question's meaningful words a passage must contain
_SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+")


def split_text(text: str) -> list[str]:
    """Splits document text into passages of about PASSAGE_WORDS words, keeping sentences whole.
    The last sentence of a passage is repeated at the start of the next one, so a fact is not cut from its context."""
    sentences: list[list[str]] = []
    for part in _SENTENCE.split(text):
        words = part.split()
        # Text without punctuation (tables, some PDFs) is cut into fixed pieces.
        sentences += [words[n : n + PASSAGE_WORDS] for n in range(0, len(words), PASSAGE_WORDS)]
    passages: list[str] = []
    current: list[list[str]] = []
    size = 0
    for sentence in sentences:
        if current and size + len(sentence) > PASSAGE_WORDS:
            passages.append(" ".join(w for s in current for w in s))
            current = current[-1:] if len(current[-1]) <= 40 else []
            size = sum(len(s) for s in current)
        current.append(sentence)
        size += len(sentence)
    if current:
        passages.append(" ".join(w for s in current for w in s))
    return passages


BATCH_DOCUMENTS = 20
BATCH_SECONDS = 5.0
MAX_INDEX_ATTEMPTS = 3
RETRY_MINUTES = 5  # before the second attempt; twice as long before the third

_UNINDEXED = """btrim(d.text) <> '' AND d.status IN ('Indexed', 'Processing')
  AND NOT EXISTS (SELECT 1 FROM document_chunks c WHERE c.document_id = d.id AND c.model = %s)"""


def _write_passages(conn: psycopg.Connection, document_id: str) -> int:
    """Replaces the passages of one document. The row lock stops two processes from doing this at the same time."""
    doc = conn.execute("SELECT id, organization_id, text FROM documents WHERE id = %s FOR UPDATE", (document_id,)).fetchone()
    passages = split_text(doc["text"] or "") if doc else []
    vectors = embed(passages)
    conn.execute("DELETE FROM document_chunks WHERE document_id = %s", (document_id,))
    if passages:
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO document_chunks (organization_id, document_id, position, chunk, embedding, model) VALUES (%s, %s, %s, %s, %s::vector, %s)",
                [(doc["organization_id"], doc["id"], n, p, _literal(v), MODEL) for n, (p, v) in enumerate(zip(passages, vectors))],
            )
    return len(passages)


def index_document(conn: psycopg.Connection, document_id: str) -> bool:
    """Makes one document searchable and sets its status to what really happened.

    Everything is written or nothing is. After a failure the document stays 'Processing' and is tried again later;
    after MAX_INDEX_ATTEMPTS failures it becomes 'Failed'. It is 'Indexed' only when its passages exist.
    """
    try:
        with conn.transaction():
            found = _write_passages(conn, document_id)
            conn.execute("UPDATE documents SET status = %s WHERE id = %s", ("Indexed" if found else "Failed", document_id))
            conn.execute("DELETE FROM document_index_failures WHERE document_id = %s", (document_id,))
        return found > 0
    except psycopg.OperationalError:
        raise  # the connection itself is gone, so there is nothing to record on it
    except Exception as e:
        row = conn.execute(
            """INSERT INTO document_index_failures AS f (document_id, attempts, retry_at)
               VALUES (%s, 1, now() + make_interval(mins => %s))
               ON CONFLICT (document_id) DO UPDATE SET attempts = f.attempts + 1,
                 retry_at = now() + make_interval(mins => %s * (f.attempts + 1))
               RETURNING attempts""",
            (document_id, RETRY_MINUTES, RETRY_MINUTES),
        ).fetchone()
        status = "Failed" if row["attempts"] >= MAX_INDEX_ATTEMPTS else "Processing"
        conn.execute("UPDATE documents SET status = %s WHERE id = %s", (status, document_id))
        # Only the kind of error: the message could contain document text.
        log.warning("Indexing document %s failed (attempt %s): %s", document_id, row["attempts"], type(e).__name__)
        return False


def mark_unindexed_documents(conn: psycopg.Connection) -> None:
    """Documents stored before indexing existed say 'Indexed' although they are not. Show them as waiting instead."""
    conn.execute(f"UPDATE documents d SET status = 'Processing' WHERE d.status = 'Indexed' AND {_UNINDEXED}", (MODEL,))


def index_missing_documents(
    conn: psycopg.Connection, limit: int = BATCH_DOCUMENTS, seconds: float = BATCH_SECONDS, org_id: str | None = None
) -> int:
    """Indexes one batch of waiting documents and returns how many succeeded. Stops at `limit` documents or `seconds`,
    whichever comes first; the rest waits for the next batch. Documents another process is working on are skipped."""
    started = time.monotonic()
    rows = conn.execute(
        f"""SELECT d.id FROM documents d WHERE {_UNINDEXED} AND (%s::text IS NULL OR d.organization_id = %s)
              AND NOT EXISTS (SELECT 1 FROM document_index_failures f WHERE f.document_id = d.id AND f.retry_at > now())
            ORDER BY d.updated_at, d.id LIMIT %s FOR UPDATE OF d SKIP LOCKED""",
        (MODEL, org_id, org_id, limit),
    ).fetchall()
    done = 0
    for row in rows:
        done += index_document(conn, row["id"])
        if time.monotonic() - started >= seconds:
            break
    return done


def document_passages(conn: psycopg.Connection, user: User, question: str, limit: int = 2) -> list[dict]:
    """The best passage of each matching document. Only documents this user may see are searched."""
    terms = list(dict.fromkeys(tokens(question)))
    if not terms:
        return []
    where, params = document_visibility_sql(user, "d")
    vec = _literal(embed([question])[0])
    rows = conn.execute(
        f"""
        SELECT d.id, d.name, d.uploaded_by, c.chunk, 1 - (c.embedding <=> %s::vector) AS sim
        FROM document_chunks c JOIN documents d ON d.id = c.document_id
        WHERE {where} AND c.organization_id = d.organization_id AND c.model = %s
        ORDER BY sim DESC, c.id
        LIMIT 40
        """,
        (vec, *params, MODEL),
    ).fetchall()
    best: dict[str, dict] = {}
    for r in rows:
        words = set(tokens(r["chunk"]))
        matched = sum(1 for t in terms if t in words)
        match = matched / len(terms)
        if matched < min(2, len(terms)) or match < MIN_MATCH:
            continue
        hit = {**r, "match": match, "score": match * (1 + float(r["sim"]))}
        if r["id"] not in best or hit["score"] > best[r["id"]]["score"]:
            best[r["id"]] = hit
    return sorted(best.values(), key=lambda h: -h["score"])[:limit]


def semantic_scores(conn: psycopg.Connection, user: User, question: str, limit: int = 20) -> dict[str, float]:
    """Best cosine similarity per knowledge item, searched ONLY within items the user may see (authorization before retrieval)."""
    where, params = visibility_sql(user, "k")
    vec = _literal(embed([question])[0])
    rows = conn.execute(
        f"""
        SELECT e.knowledge_item_id AS id, MAX(1 - (e.embedding <=> %s::vector)) AS sim
        FROM embeddings e JOIN knowledge_items k ON k.id = e.knowledge_item_id
        WHERE {where} AND e.organization_id = k.organization_id AND k.status = 'Verified'
        GROUP BY e.knowledge_item_id
        ORDER BY sim DESC
        LIMIT %s
        """,
        (vec, *params, limit),
    ).fetchall()
    return {r["id"]: float(r["sim"]) for r in rows}
