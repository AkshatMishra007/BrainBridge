"""RAG assistant: hybrid (lexical + pgvector), permission-aware.

Verified knowledge always comes first. Uploaded documents are searched as well, but nobody has reviewed their text,
so anything quoted from them is labelled as unverified and cited as a document.

The answer quotes the stored text. If the organization has switched on "aiAnswers" and the server has a key for the AI
service, that service writes it from the same sources instead, and must cite them; otherwise the quoted answer is used.
Restricted items are never sent there. `provider` always says which of the two it was.

Every answer is saved for the person who asked, together with the items and documents it names. Whether they may still
see those is checked each time it is shown.
"""
from __future__ import annotations

import re

import psycopg
from fastapi import APIRouter, Body, Depends

from .. import ai_provider, embeddings
from ..common import (
    REVIEWERS, HttpError, User, audit, current_user, document_visibility_sql, fmt_date, name_of, new_id, org_settings, relative,
    require_role, visibility_sql,
)
from ..db import all_, jsonb, read, tx
from ..disclosure import person_ref, visible_items
from .knowledge import is_overdue

router = APIRouter(prefix="/api")

PROVIDER = "bb-hybrid v2 (lexical + pgvector, permission-aware)"
SEMANTIC_MIN = 0.55
OVERDUE_WEIGHT = 0.5  # knowledge whose review is overdue still answers, but after equally good current knowledge
HISTORY = 50
REFUSAL = (
    "I could not find verified knowledge or an uploaded document that answers this, so I will not guess. "
    "Consider capturing this through an interview or asking the likely owner."
)
WITHDRAWN = "This answer used sources that you cannot open any more. Ask the question again to get one from what you can see now."


def _knowledge_matches(conn: psycopg.Connection, user: User, q: str, terms: list[str]) -> tuple[list[dict], dict[str, float]]:
    tokens = embeddings.tokens
    need = min(2, len(terms))
    # Authorization happens BEFORE retrieval: only tenant-visible, verified items are candidates.
    where, params = visibility_sql(user, "k")
    candidates = all_(
        conn, f"SELECT k.* FROM knowledge_items k WHERE {where} AND k.status = 'Verified' ORDER BY k.created_at", params,
    )
    semantic = embeddings.semantic_scores(conn, user, q) if terms else {}
    scored = []
    for k in candidates:
        title, area = tokens(k["title"]), tokens(k["area"])
        body_toks = tokens(" ".join([k["description"], *(k["steps"] or []), *(k["exceptions"] or []), *(k["contacts"] or [])]))
        score = 0
        matched: list[str] = []
        for t in terms:
            hit = title.count(t) * 3 + area.count(t) * 2 + body_toks.count(t)
            if hit:
                matched.append(t)
            score += hit
        lexical = score * (len(matched) / max(1, len(terms)))
        cos = semantic.get(k["id"], 0.0)
        lexical_pass = len(matched) >= need and lexical >= 1.5
        semantic_pass = bool(terms) and cos >= SEMANTIC_MIN and len(matched) >= need
        if lexical_pass or semantic_pass:
            weight = OVERDUE_WEIGHT if is_overdue(k) else 1
            scored.append({"k": k, "score": lexical * (1 + cos) * weight, "matched": matched})
    scored.sort(key=lambda r: -r["score"])
    return scored[:3], semantic


def _find_answer(conn: psycopg.Connection, user: User, q: str) -> tuple[dict, list[dict], list[str] | None]:
    """The quoted answer, everything it names, and the texts an AI service may use for a better one (None: it may not)."""
    tokens = embeddings.tokens
    terms = list(dict.fromkeys(tokens(q)))
    scored, semantic = _knowledge_matches(conn, user, q, terms)
    passages = embeddings.document_passages(conn, user, q)
    settings = org_settings(conn, user.org_id)
    show = bool(settings.get("showCitations"))
    clean = lambda text: text if show else re.sub(r" \[\d+\]", "", text)  # noqa: E731
    base = {
        "provider": PROVIDER, "generated": False, "sources": [], "citations": [],
        "retrieval": {"model": embeddings.MODEL, "semantic": {kid: round(v, 4) for kid, v in semantic.items()}},
    }

    def quote(p: dict, n: int) -> str:
        return f'"{p["chunk"]}" [{n}]\nSource: {p["name"]}, uploaded by {name_of(conn, p["uploaded_by"])}.'

    def cite(p: dict, n: int) -> dict:
        return {"n": n, "kind": "document", "id": p["id"], "title": p["name"], "owner": name_of(conn, p["uploaded_by"]), "verifiedAt": None}

    if not scored and not passages:
        return {**base, "answer": REFUSAL, "confidence": "Insufficient evidence"}, [], None

    if not scored:
        intro = "This comes from an uploaded document. It has not been verified by a reviewer, so check it before relying on it."
        answer = {
            **base,
            "answer": clean("\n\n".join([intro, *(quote(p, n + 1) for n, p in enumerate(passages))])),
            "confidence": "Unverified document",
            "sources": [p["name"] for p in passages],
            "citationsHidden": not show,
            "citations": [cite(p, n + 1) for n, p in enumerate(passages)] if show else [],
        }
        texts = [f'Uploaded document "{p["name"]}": {p["chunk"]}' for p in passages]
        return answer, [{"kind": "document", "id": p["id"]} for p in passages], None if _any_restricted(conn, passages) else texts

    top = scored[0]["k"]
    parts = [f"{top['description']}"]
    if top["steps"]:
        parts.append("Steps: " + " ".join(f"({n + 1}) {s}" for n, s in enumerate(top["steps"])) + " [1]")
    if top["exceptions"]:
        parts.append(f"Exceptions: {'; '.join(top['exceptions'])} [1]")
    if top["contacts"]:
        parts.append(f"Contacts: {', '.join(top['contacts'])}.")
    for n, r in enumerate(scored[1:]):
        parts.append(f"Related: {r['k']['title']} — {r['k']['description']} [{n + 2}]")
    footer = f"Owner: {name_of(conn, top['owner_id'])}. Last verified {fmt_date(top['verified_at'])}."
    if is_overdue(top):
        footer += f" Its next review was due on {fmt_date(top['review_date'])}, so check that it is still right."
    parts.append(footer)

    ratio = len(scored[0]["matched"]) / max(1, len(terms))
    # A weak match on verified knowledge may leave the real answer in a document: add it, clearly labelled.
    extra = [p for p in passages if ratio < embeddings.MIN_MATCH < p["match"]][:1]
    for p in extra:
        parts.append(f"An uploaded document may also help. It has not been verified by a reviewer.\n{quote(p, len(scored) + 1)}")

    doc_where, doc_params = document_visibility_sql(user, "d")
    docs = all_(
        conn,
        f"""SELECT d.id, d.name, d.text,
                  COALESCE(ARRAY(SELECT l.knowledge_item_id FROM document_links l WHERE l.document_id = d.id), '{{}}') AS linked
           FROM documents d WHERE {doc_where} AND d.status = 'Indexed' ORDER BY d.updated_at DESC""",
        doc_params,
    )
    top_ids = {r["k"]["id"] for r in scored}
    linked = [d for d in docs if any(i in top_ids for i in (d["linked"] or []))]
    linked_ids = {d["id"] for d in linked}
    matched_docs = [d for d in docs if d["id"] not in linked_ids and any(t in terms for t in tokens(d["text"] + " " + d["name"]))]
    related_docs = [d for d in linked + matched_docs if d["id"] not in {p["id"] for p in extra}][:3]

    answer = {
        **base,
        "answer": clean("\n\n".join(parts)),
        "confidence": "High confidence" if ratio >= 0.6 else "Partial evidence",
        "sources": [r["k"]["title"] for r in scored] + [p["name"] for p in extra] + [d["name"] for d in related_docs],
        "citationsHidden": not show,
        "citations": [
            {"n": n + 1, "kind": "knowledge", "id": r["k"]["id"], "title": r["k"]["title"], "owner": name_of(conn, r["k"]["owner_id"]), "verifiedAt": fmt_date(r["k"]["verified_at"])}
            for n, r in enumerate(scored if show else [])
        ] + [cite(p, len(scored) + 1) for p in (extra if show else [])],
        "footer": footer,
    }
    refs = [{"kind": "knowledge", "id": r["k"]["id"]} for r in scored] + [{"kind": "document", "id": d["id"]} for d in extra + related_docs]
    texts = None
    if not any(r["k"]["confidentiality"] == "Restricted" for r in scored) and not _any_restricted(conn, extra):
        texts = [_as_source(r["k"]) for r in scored] + [f'Uploaded document "{p["name"]}": {p["chunk"]}' for p in extra]
    return answer, refs, texts


def _any_restricted(conn: psycopg.Connection, passages: list[dict]) -> bool:
    """A document that supports a Restricted item is as confidential as the item."""
    return bool(all_(
        conn,
        """SELECT 1 FROM document_links l JOIN knowledge_items k ON k.id = l.knowledge_item_id
           WHERE l.document_id = ANY(%s) AND k.confidentiality = 'Restricted' LIMIT 1""",
        ([p["id"] for p in passages],),
    ))


def _as_source(k: dict) -> str:
    lines = [f'Verified knowledge "{k["title"]}" ({k["area"]}): {k["description"]}']
    for label, key in (("Steps", "steps"), ("Exceptions", "exceptions"), ("Contacts", "contacts")):
        if k[key]:
            lines.append(f"{label}: " + " ".join(f"({n + 1}) {s}" for n, s in enumerate(k[key])))
    return "\n".join(lines)


def _write_with_ai(q: str, answer: dict, texts: list[str]) -> dict:
    """The same sources and citations, but phrased as an answer to the question. Falls back to the quoted answer."""
    ai = ai_provider.grounded_answer(q, texts)
    if not ai:
        return answer
    text, unverified = ai["answer"], [n for n in ai["used"] if texts[n - 1].startswith("Uploaded document ")]
    if unverified:
        text += f"\n\nNot verified by a reviewer: {', '.join(f'uploaded document [{n}]' for n in unverified)}."
    if answer.get("footer"):
        text += f"\n\n{answer['footer']}"
    if answer["citationsHidden"]:
        text = re.sub(r" ?\[\d+\]", "", text)
    return {**answer, "answer": text, "generated": True, "provider": f"{ai['provider']}, grounded in {PROVIDER}"}


@router.post("/assistant/ask")
def ask(body: dict = Body(default={}), user: User = Depends(current_user)):
    question = body.get("question")
    q = ("" if question is None else str(question)).strip()
    if not q:
        raise HttpError(422, "Ask a question.")
    if len(q) > 2000:
        raise HttpError(422, "The question is too long (2000 characters max).")
    with tx() as conn:
        answer, refs, texts = _find_answer(conn, user, q)
        use_ai = texts is not None and bool(org_settings(conn, user.org_id)["aiAnswers"]) and ai_provider.configured()
    if use_ai:  # outside the transaction, because the service can take several seconds
        answer = _write_with_ai(q, answer, texts)
    answer.pop("footer", None)
    message_id = new_id("m")
    with tx() as conn:
        audit(conn, user.org_id, user.id, "Assistant query", f"{user.name} asked{{0}}", "info",
              [person_ref(user, f": {q[:80]}", hidden=" a question")])
        saved = {key: value for key, value in answer.items() if key != "retrieval"}
        conn.execute(
            "INSERT INTO assistant_messages (id, organization_id, user_id, question, answer, refs) VALUES (%s,%s,%s,%s,%s,%s)",
            (message_id, user.org_id, user.id, q, jsonb(saved), jsonb(refs)),
        )
    return {**answer, "id": message_id}


# ------------------------------------------------------------------ saved answers


def _hidden_refs(conn: psycopg.Connection, user: User, messages: list[dict]) -> set[str]:
    """IDs of the messages that name something this person may not see (any more)."""
    ids = {kind: {r["id"] for m in messages for r in m["refs"] if r["kind"] == kind} for kind in ("knowledge", "document")}
    where, params = document_visibility_sql(user, "d")
    allowed = {
        "knowledge": visible_items(conn, user, ids["knowledge"]),
        "document": {r["id"] for r in all_(conn, f"SELECT d.id FROM documents d WHERE {where} AND d.id = ANY(%s)", (*params, list(ids["document"])))},
    }
    return {m["id"] for m in messages if any(r["id"] not in allowed[r["kind"]] for r in m["refs"])}


@router.get("/assistant/history")
def history(user: User = Depends(current_user)):
    """The person's own last questions, oldest first."""
    with read() as conn:
        rows = all_(
            conn,
            """SELECT m.*, EXISTS (SELECT 1 FROM knowledge_items k WHERE k.updated_at > m.created_at
                 AND k.id IN (SELECT r->>'id' FROM jsonb_array_elements(m.refs) r WHERE r->>'kind' = 'knowledge')) AS changed
               FROM assistant_messages m WHERE m.user_id = %s ORDER BY m.created_at DESC, m.id DESC LIMIT %s""",
            (user.id, HISTORY),
        )[::-1]
        hidden = _hidden_refs(conn, user, rows)
    out = []
    for m in rows:
        answer = m["answer"]
        if m["id"] in hidden:
            answer = {"answer": WITHDRAWN, "confidence": "Withdrawn", "sources": [], "citations": [], "provider": answer["provider"], "generated": False}
        out.append({
            **answer, "id": m["id"], "question": m["question"], "feedback": m["feedback"], "time": relative(m["created_at"]),
            "sourcesChanged": m["changed"] and m["id"] not in hidden,
        })
    return out


@router.delete("/assistant/history")
def clear_history(user: User = Depends(current_user)):
    with tx() as conn:
        conn.execute("DELETE FROM assistant_messages WHERE user_id = %s", (user.id,))
    return {"ok": True}


@router.post("/assistant/messages/{message_id}/feedback")
def give_feedback(message_id: str, body: dict = Body(default={}), user: User = Depends(current_user)):
    value = body.get("value")
    if value not in ("helpful", "not_helpful", None):
        raise HttpError(422, "value must be helpful or not_helpful.")
    note = str(body.get("note") or "").strip()[:500] or None
    with tx() as conn:
        if not conn.execute(
            "UPDATE assistant_messages SET feedback = %s, feedback_note = %s WHERE id = %s AND user_id = %s", (value, note, message_id, user.id)
        ).rowcount:
            raise HttpError(404, "Answer not found")
    return {"ok": True, "feedback": value}


@router.get("/assistant/feedback")
def unhelpful_answers(user: User = Depends(current_user)):
    """Questions that were not answered well, so that Reviewers can see what is missing or wrong."""
    require_role(user, REVIEWERS, "see feedback on answers")
    with tx() as conn:
        rows = all_(
            conn,
            """SELECT * FROM assistant_messages WHERE organization_id = %s AND feedback = 'not_helpful' ORDER BY created_at DESC LIMIT 30""",
            (user.org_id,),
        )
        return [
            {"id": m["id"], "question": m["question"], "note": m["feedback_note"], "askedBy": name_of(conn, m["user_id"]), "time": relative(m["created_at"]),
             "confidence": m["answer"]["confidence"], "sources": m["answer"]["sources"]}
            for m in rows
        ]
