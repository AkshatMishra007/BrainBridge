"""Documents: upload/extract, list, detail, evidence links, delete and the original files."""
from __future__ import annotations

import base64
import math
import os
import re
from typing import Any
from urllib.parse import quote

import psycopg
from fastapi import APIRouter, Body, Depends
from fastapi.responses import Response

from ..common import (
    REVIEWERS, HttpError, User, audit, can_see_restricted, current_user, document_visibility_sql, name_of, new_id, relative,
    require_role, visibility_sql,
)
from ..db import all_, by, one, read, tx
from ..disclosure import document_ref, item_ref
from ..embeddings import index_document, index_missing_documents
from ..ingest import MAX_TEXT, extract_text

router = APIRouter(prefix="/api")

ALLOWED_TYPES = ["PDF", "DOCX", "TXT", "MD"]
MAX_FILE_BYTES = 20 * 1_048_576
VERCEL_FILE_BYTES = 3 * 1_048_576  # Vercel refuses requests above 4.5 MB, and a file grows by a third on its way here
NO_TEXT = "No text could be read. Scanned pages, password protection or damage are the usual reasons."


def max_file_bytes() -> int:
    return VERCEL_FILE_BYTES if os.environ.get("VERCEL") else MAX_FILE_BYTES


def serialize_document(conn: psycopg.Connection, user: User, d: dict) -> dict[str, Any]:
    return serialize_documents(conn, user, [d])[0]


def serialize_documents(conn: psycopg.Connection, user: User, docs: list[dict]) -> list[dict[str, Any]]:
    if not docs:
        return []
    ids = [d["id"] for d in docs]
    where, params = visibility_sql(user, "k")  # titles of Restricted items stay hidden here too
    linked = by(all_(
        conn,
        f"""SELECT l.document_id, k.id, k.title, k.status, k.owner_id FROM document_links l JOIN knowledge_items k ON k.id = l.knowledge_item_id
           WHERE l.document_id = ANY(%s) AND {where} ORDER BY l.created_at""",
        (ids, *params),
    ), "document_id")
    stored = {r["document_id"] for r in all_(conn, "SELECT document_id FROM document_files WHERE document_id = ANY(%s)", (ids,))}
    return [_serialize(conn, d, linked.get(d["id"], []), d["id"] in stored) for d in docs]


def _serialize(conn: psycopg.Connection, d: dict, linked: list[dict], has_file: bool) -> dict[str, Any]:
    size = int(d["size_bytes"] or 0)
    text = d["text"] or ""
    stripped = text.strip()
    return {
        "id": d["id"], "name": d["name"], "type": d["type"], "status": d["status"], "area": d["area"],
        "size": f"{size / 1_048_576:.1f} MB" if size > 1_000_000 else f"{max(1, math.floor(size / 1024 + 0.5))} KB",
        "updatedAt": relative(d["updated_at"]), "linkedItems": len(linked), "preview": text[:240],
        "uploadedBy": name_of(conn, d["uploaded_by"]), "uploadedById": d["uploaded_by"],
        "words": len(re.split(r"\s+", stripped)) if stripped else 0,
        "linked": [{"id": k["id"], "title": k["title"], "status": k["status"], "ownerId": k["owner_id"]} for k in linked],
        "hasFile": has_file,
        "problem": (NO_TEXT if not stripped else "Indexing failed several times.") if d["status"] == "Failed" else None,
    }


def _find(conn: psycopg.Connection, user: User, doc_id: str, lock: bool = False) -> dict:
    where, params = document_visibility_sql(user, "d")
    d = one(conn, f"SELECT d.* FROM documents d WHERE d.id = %s AND {where}" + (" FOR UPDATE OF d" if lock else ""), (doc_id, *params))
    if not d:
        raise HttpError(404, "Document not found")
    return d


# Evidence is part of a knowledge item, so changing it follows the rule for editing the item: its owner, or a Reviewer,
# Manager or Admin. Being able to open the document, or having uploaded it, is not enough.


def _item_for_evidence(conn: psycopg.Connection, user: User, item_id: str) -> dict:
    k = one(conn, "SELECT * FROM knowledge_items WHERE id = %s AND organization_id = %s", (item_id, user.org_id))
    if not k or not can_see_restricted(user, k):
        raise HttpError(404, "Knowledge item not found")
    if k["owner_id"] != user.id:
        require_role(user, REVIEWERS, "change the evidence of knowledge owned by someone else")
    return k


def _supports_items_of_others(conn: psycopg.Connection, user: User, doc_id: str) -> bool:
    return bool(one(
        conn,
        """SELECT 1 AS x FROM document_links l JOIN knowledge_items k ON k.id = l.knowledge_item_id
           WHERE l.document_id = %s AND k.owner_id IS DISTINCT FROM %s LIMIT 1""",
        (doc_id, user.id),
    ))


@router.get("/documents")
def list_documents(user: User = Depends(current_user)):
    # There is no background worker, so opening the page moves waiting documents along, a few at a time.
    with tx() as conn:
        index_missing_documents(conn, limit=3, seconds=2, org_id=user.org_id)
    with read() as conn:
        where, params = document_visibility_sql(user, "d")
        rows = all_(conn, f"SELECT d.* FROM documents d WHERE {where} ORDER BY d.updated_at DESC", params)
        return serialize_documents(conn, user, rows)


@router.post("/documents", status_code=201)
def add_document(body: dict = Body(default={}), user: User = Depends(current_user)):
    raw_name = body.get("name")
    name = str(raw_name if raw_name is not None else "").strip()
    typ = name.split(".")[-1].upper()
    if not name or typ not in ALLOWED_TYPES:
        raise HttpError(422, f"Supported files: {', '.join(ALLOWED_TYPES)}.")
    try:
        size = float(body.get("sizeBytes") or 0)
    except (TypeError, ValueError):
        size = 0.0
    if math.isnan(size):
        size = 0.0
    largest = max_file_bytes()
    encoded = str(body.get("base64") or "")
    # The declared size comes from the browser and cannot be trusted. Base64 is a third longer than the file.
    if size > largest or len(encoded) * 3 // 4 > largest + 3 or len(str(body.get("text") or "")) > largest:
        raise HttpError(413, f"Files must be under {largest // 1_048_576} MB.")
    content = None
    if encoded:
        try:
            content = base64.b64decode(encoded + "=" * (-len(encoded) % 4))
        except ValueError:
            raise HttpError(422, "The file did not arrive correctly. Please try again.") from None
        size = len(content)
        text = extract_text(name, content)
    else:
        text = str(body.get("text") if body.get("text") is not None else "")
        content = text.encode("utf8", errors="replace") if typ in ("TXT", "MD") else None
    status = "Processing" if text.strip() else "Failed"
    area = str(body.get("area") if body.get("area") is not None else "General")
    with tx() as conn:
        k = _item_for_evidence(conn, user, str(body["knowledgeId"])) if body.get("knowledgeId") else None
        doc_id = new_id("d")
        conn.execute(
            """INSERT INTO documents (id, organization_id, name, type, status, size_bytes, area, text, uploaded_by, updated_at)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,now())""",
            (doc_id, user.org_id, name, typ, status, int(size) or len(text), area, text[:MAX_TEXT], user.id),
        )
        if content:
            conn.execute("INSERT INTO document_files (document_id, organization_id, content) VALUES (%s,%s,%s)", (doc_id, user.org_id, content))
        indexed = status == "Processing" and index_document(conn, doc_id)
        if k:
            conn.execute("INSERT INTO document_links (document_id, knowledge_item_id) VALUES (%s,%s)", (doc_id, k["id"]))
        outcome = "was indexed" if indexed else "is waiting to be indexed" if status == "Processing" else "could not be parsed"
        audit(conn, user.org_id, user.id, "Document uploaded", f"{{0}} {outcome}", "critical" if status == "Failed" else "info",
              [document_ref(doc_id, name)])
        return serialize_document(conn, user, _find(conn, user, doc_id))


@router.get("/documents/{doc_id}")
def get_document(doc_id: str, user: User = Depends(current_user)):
    with tx() as conn:
        d = _find(conn, user, doc_id)
        text = d["text"] or ""
        return {**serialize_document(conn, user, d), "text": text[:50_000], "truncated": len(text) > 50_000}


@router.get("/documents/{doc_id}/file")
def download_document(doc_id: str, user: User = Depends(current_user)):
    """The original file. Always offered as a download: opened inside the website, a file could act in its name."""
    with tx() as conn:
        d = _find(conn, user, doc_id)
        f = one(conn, "SELECT content FROM document_files WHERE document_id = %s AND organization_id = %s", (d["id"], user.org_id))
    if not f:
        raise HttpError(404, "Only the text of this document was kept, because it was uploaded before files were stored.")
    name = re.sub(r'[\x00-\x1f"/\\]', "_", d["name"])
    return Response(
        bytes(f["content"]), media_type="application/octet-stream",
        headers={
            "Content-Disposition": f"attachment; filename=\"{name.encode('ascii', 'replace').decode().replace('?', '_')}\"; filename*=UTF-8''{quote(name)}",
            "X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store",
        },
    )


@router.post("/documents/{doc_id}/retry")
def retry_document(doc_id: str, user: User = Depends(current_user)):
    """Reads a failed document again from the stored file."""
    with tx() as conn:
        d = _find(conn, user, doc_id)
        if d["uploaded_by"] != user.id:
            require_role(user, REVIEWERS, "retry a document uploaded by someone else")
        if d["status"] != "Failed":
            raise HttpError(409, "Only a failed document can be read again.")
        f = one(conn, "SELECT content FROM document_files WHERE document_id = %s AND organization_id = %s", (d["id"], user.org_id))
    text = extract_text(d["name"], bytes(f["content"])) if f else d["text"]  # outside the transaction, because it can take a while
    if not text.strip():
        raise HttpError(422, NO_TEXT)
    with tx() as conn:
        _find(conn, user, doc_id, lock=True)
        conn.execute("DELETE FROM document_index_failures WHERE document_id = %s", (d["id"],))
        conn.execute("UPDATE documents SET text = %s, status = 'Processing', updated_at = now() WHERE id = %s", (text[:MAX_TEXT], d["id"]))
        index_document(conn, d["id"])
        return serialize_document(conn, user, _find(conn, user, doc_id))


@router.patch("/documents/{doc_id}")
def update_document_links(doc_id: str, body: dict = Body(default={}), user: User = Depends(current_user)):
    with tx() as conn:
        d = _find(conn, user, doc_id, lock=True)
        link, unlink = body.get("link"), body.get("unlink")
        if link:
            k = _item_for_evidence(conn, user, str(link))
            if k["confidentiality"] == "Restricted" and (d["uploaded_by"] != user.id or _supports_items_of_others(conn, user, d["id"])):
                require_role(user, REVIEWERS, "attach this document to a Restricted item, which hides it from colleagues who use it")
            cur = conn.execute(
                "INSERT INTO document_links (document_id, knowledge_item_id) VALUES (%s,%s) ON CONFLICT DO NOTHING",
                (d["id"], k["id"]),
            )
            if cur.rowcount:
                audit(conn, user.org_id, user.id, "Evidence linked", "{0} now supports {1}", "info",
                      [document_ref(d["id"], d["name"]), item_ref(k)])
        if unlink:
            k = _item_for_evidence(conn, user, str(unlink))
            cur = conn.execute(
                "DELETE FROM document_links WHERE document_id = %s AND knowledge_item_id = %s", (d["id"], k["id"])
            )
            if cur.rowcount:
                audit(conn, user.org_id, user.id, "Evidence unlinked", "{0} was unlinked from {1}", "info",
                      [document_ref(d["id"], d["name"]), item_ref(k)])
        if body.get("area") is not None:
            if d["uploaded_by"] != user.id:
                require_role(user, REVIEWERS, "change the area of a document uploaded by someone else")
            conn.execute("UPDATE documents SET area = %s WHERE id = %s", (str(body["area"]).strip()[:80] or "General", d["id"]))
        if link or unlink or body.get("area") is not None:
            conn.execute("UPDATE documents SET updated_at = now() WHERE id = %s", (d["id"],))
        return serialize_document(conn, user, _find(conn, user, doc_id))


@router.delete("/documents/{doc_id}")
def delete_document(doc_id: str, user: User = Depends(current_user)):
    with tx() as conn:
        d = _find(conn, user, doc_id, lock=True)
        if d["uploaded_by"] != user.id:
            require_role(user, ["Admin", "Manager"], "delete documents uploaded by someone else")
        elif _supports_items_of_others(conn, user, d["id"]):  # deleting it would remove that evidence as well
            require_role(user, REVIEWERS, "delete a document that is evidence for knowledge owned by someone else")
        conn.execute("DELETE FROM documents WHERE id = %s AND organization_id = %s", (d["id"], user.org_id))
        audit(conn, user.org_id, user.id, "Document deleted", f"{{0}} was deleted by {user.name}", "critical",
              [document_ref(d["id"], d["name"])])
        return {"ok": True}
