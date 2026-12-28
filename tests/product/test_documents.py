"""Real files: reading them, keeping the original, trying again."""
import base64

import pytest

from make_pdf import pdf_with_encoded_text

TEXT = "The backup generator is tested on the first Tuesday of every month by the facilities team."


def upload(person, name, content: bytes, **more):
    return person.post("/api/documents", json={"name": name, "sizeBytes": len(content), "base64": base64.b64encode(content).decode(), **more})


def test_a_pdf_as_programs_really_write_them(people):
    theo = people("theo")
    d = upload(theo, "generator.pdf", pdf_with_encoded_text(TEXT)).json()
    assert d["status"] == "Indexed" and theo.get(f"/api/documents/{d['id']}").json()["text"].strip() == TEXT
    answer = theo.post("/api/assistant/ask", json={"question": "When is the backup generator tested?"}).json()
    assert answer["confidence"] == "Unverified document" and answer["citations"][0]["id"] == d["id"] and "first Tuesday" in answer["answer"]


def test_the_original_can_be_downloaded(people):
    theo, content = people("theo"), pdf_with_encoded_text(TEXT)
    d = upload(theo, 'büro "plan".pdf', content).json()
    res = people("maya").get(f"/api/documents/{d['id']}/file")
    assert res.content == content and d["hasFile"]
    assert res.headers["content-disposition"].startswith("attachment;") and res.headers["x-content-type-options"] == "nosniff"
    assert "b%C3%BCro" in res.headers["content-disposition"] and res.headers["content-type"] == "application/octet-stream"


def test_downloads_follow_the_permissions(people):
    d = upload(people("maya"), "vault.txt", b"Vault path for the payroll export.", knowledgeId="k-9").json()
    path = f"/api/documents/{d['id']}/file"
    assert people("maya").get(path).status_code == people("marcus").get(path).status_code == 200
    assert people("theo").get(path).status_code == people("omar").get(path).status_code == 404
    assert people(None).get(path).status_code == 401


def test_a_document_from_before_files_were_kept(people):
    theo = people("theo")
    assert theo.get("/api/documents/d-1").json()["hasFile"] is False and theo.get("/api/documents/d-1/file").status_code == 404


@pytest.mark.parametrize("content", [b"%PDF-1.4 broken", b"", b"\x00\xff" * 500], ids=["broken", "empty", "noise"])
def test_unreadable_files_say_so(people, content):
    d = upload(people("theo"), "scan.pdf", content).json()
    assert d["status"] == "Failed" and "No text could be read" in d["problem"]


def test_trying_again(people, database):
    theo = people("theo")
    d = upload(theo, "generator.pdf", pdf_with_encoded_text(TEXT)).json()
    assert theo.post(f"/api/documents/{d['id']}/retry").status_code == 409
    database("UPDATE documents SET status = 'Failed', text = '' WHERE id = %s", (d["id"],))  # as an older version left it
    assert people("maya").post(f"/api/documents/{d['id']}/retry").status_code == 403
    assert theo.post(f"/api/documents/{d['id']}/retry").json()["status"] == "Indexed"
    bad = upload(theo, "scan.pdf", b"%PDF-1.4 broken").json()
    assert theo.post(f"/api/documents/{bad['id']}/retry").status_code == 422


def test_the_limit_fits_the_host(people, monkeypatch):
    big = {"name": "big.txt", "sizeBytes": 4 * 1_048_576, "text": "x"}
    assert people("theo").post("/api/documents", json=big).status_code == 201
    from app.routers import documents

    monkeypatch.setattr(documents, "max_file_bytes", lambda: documents.VERCEL_FILE_BYTES)
    res = people("theo").post("/api/documents", json=big)
    assert res.status_code == 413 and "3 MB" in res.json()["error"]


def test_deleting_removes_the_file(people, database):
    theo = people("theo")
    d = upload(theo, "gone.txt", TEXT.encode()).json()
    assert theo.delete(f"/api/documents/{d['id']}").status_code == 200
    assert database("SELECT count(*) FROM document_files WHERE document_id = %s", (d["id"],)) == [(0,)]
