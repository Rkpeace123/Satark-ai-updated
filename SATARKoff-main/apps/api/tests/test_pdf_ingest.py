"""PDF ingest works (pypdf installed): a PDF upload chunks + becomes retrievable."""
import importlib

import pytest

from app.config import settings


def _make_pdf(text: str) -> bytes:
    stream = b"BT /F1 12 Tf 72 700 Td (" + text.encode() + b") Tj ET"
    objs = [
        b"<</Type/Catalog/Pages 2 0 R>>",
        b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
        b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>",
        b"<</Length " + str(len(stream)).encode() + b">>stream\n" + stream + b"\nendstream",
        b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",
    ]
    body = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, payload in enumerate(objs, 1):
        offsets.append(len(body))
        body += str(i).encode() + b" 0 obj\n" + payload + b"\nendobj\n"
    xref = len(body)
    n = len(objs) + 1
    body += b"xref\n0 " + str(n).encode() + b"\n0000000000 65535 f \n"
    for off in offsets:
        body += ("%010d 00000 n \n" % off).encode()
    body += b"trailer<</Size " + str(n).encode() + b"/Root 1 0 R>>\nstartxref\n" + str(xref).encode() + b"\n%%EOF"
    return bytes(body)


@pytest.fixture()
def fresh_store(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "CHROMA_DIR", str(tmp_path / "vec"))
    monkeypatch.setattr(settings, "CHROMA_URL", "")
    import app.intelligence.assist.rag.store as store

    importlib.reload(store)
    yield


def test_pypdf_is_available():
    import pypdf  # noqa: F401


def test_pdf_ingest_chunks_and_is_retrievable(fresh_store):
    from app.intelligence.assist.rag.ingest import ingest_bytes
    from app.intelligence.assist.rag.service import answer

    pdf = _make_pdf("Fisheries household income survey module reference questions")
    info = ingest_bytes(bucket="survey_generation", filename="plfs.pdf", data=pdf, mime_type="application/pdf")
    assert info["chunk_count"] >= 1

    result = answer(question="fisheries income questions", bucket="survey_generation", k=5)
    filenames = [(s.get("metadata") or {}).get("filename") for s in result["sources"]]
    assert "plfs.pdf" in filenames
