"""Task 4/5 - REST API, background processing, database and search (needs PostgreSQL + pgvector).

Uses the database in TEST_DATABASE_URL (default: local docintel_test). Jobs run in-process
(QUEUE_MODE=sync) and the LLM is mocked, so no Redis or API key is needed.
"""
import os

import pytest

TEST_DB = os.environ.get("TEST_DATABASE_URL", "postgresql+psycopg://docintel:docintel@localhost:5432/docintel_test")
os.environ.update({"DATABASE_URL": TEST_DB, "QUEUE_MODE": "sync", "EMBEDDING_PROVIDER": "hash", "API_KEY": "test-key"})

from sqlalchemy import create_engine, text  # noqa: E402

try:
    create_engine(TEST_DB).connect().close()
except Exception:  # noqa: BLE001
    pytest.skip("PostgreSQL test database not available", allow_module_level=True)

from fastapi.testclient import TestClient  # noqa: E402

from app import samples  # noqa: E402
from app.db import get_engine, init_db  # noqa: E402
from app.db.models import Base  # noqa: E402
from app.extraction.providers import LLMError, MockProvider  # noqa: E402
from tests.conftest import truth_to_llm_json  # noqa: E402

H = {"X-API-Key": "test-key"}
KNOWN: dict[str, samples.InvoiceTruth] = {}


def _responder(prompt: str):
    if "FAIL-LLM" in prompt:
        return LLMError("provider unavailable", retryable=False)
    return {"invoices": [truth_to_llm_json(t) for num, t in KNOWN.items() if num in prompt]}


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    os.environ["STORAGE_DIR"] = str(tmp_path_factory.mktemp("storage"))
    engine = get_engine()
    Base.metadata.drop_all(engine)
    init_db(engine)
    import app.extraction.extractor as ex
    original = ex.get_provider
    ex.get_provider = lambda name=None: MockProvider(_responder)
    from app.main import app
    with TestClient(app) as c:
        yield c
    ex.get_provider = original


def _upload(client, *files):
    r = client.post("/api/v1/documents", headers=H, files=[("files", f) for f in files])
    assert r.status_code == 202, r.text
    return r.json()


def _truth(seed, **kw):
    t = samples.make_invoice(seed, **kw)
    KNOWN[t.invoice_number] = t
    return t


def test_api_key_required(client):
    assert client.get("/api/v1/documents").status_code == 401
    assert client.get("/api/v1/documents", headers={"X-API-Key": "wrong"}).status_code == 401
    assert client.get("/health").status_code == 200


def test_upload_multiple_files_and_get_results(client):
    a, b = _truth(101), _truth(102)
    res = _upload(client, ("a.pdf", samples.invoice_pdf(a), "application/pdf"),
                  ("b.xlsx", samples.invoice_xlsx(b), "application/octet-stream"))
    assert res["accepted"] == 2 and res["rejected"] == 0
    ids = [i["document_id"] for i in res["items"]]

    status = client.get(f"/api/v1/documents/{ids[0]}", headers=H).json()
    assert status["status"] == "completed" and status["progress"] == 100
    assert [e["event"] for e in status["history"]] == ["uploaded", "started", "text_extracted", "fields_extracted", "completed"]

    results = client.get(f"/api/v1/documents/{ids[1]}/results", headers=H).json()
    inv = results["invoices"][0]
    assert inv["invoice_number"] == b.invoice_number and inv["total"] == b.total
    assert inv["validation_status"] == "valid" and len(inv["line_items"]) == len(b.line_items)
    assert results["document"]["file_type"] == "xlsx"

    pages = client.get(f"/api/v1/documents/{ids[0]}/pages", headers=H).json()
    assert a.invoice_number in pages[0]["text"]


def test_rejected_uploads_are_reported_per_file(client):
    t = _truth(103)
    res = _upload(client, ("ok.csv", samples.invoice_csv(t), "text/csv"), ("evil.exe", b"MZ..", "application/octet-stream"),
                  ("../../etc/passwd.pdf", b"", "application/pdf"))
    assert res["accepted"] == 1 and res["rejected"] == 2
    errors = [i["error"] for i in res["items"] if not i["accepted"]]
    assert "not supported" in errors[0] and "empty" in errors[1]


def test_corrupted_file_fails_with_reason(client):
    res = _upload(client, ("broken.pdf", b"%PDF-1.4 nothing useful here", "application/pdf"))
    doc = client.get(f"/api/v1/documents/{res['items'][0]['document_id']}", headers=H).json()
    assert doc["status"] == "failed" and doc["error_stage"] == "processing" and doc["error_code"] == "corrupted_file"


def test_failed_job_can_be_reprocessed(client):
    t = _truth(104)
    t_fail = samples.make_invoice(104)
    t_fail.invoice_number = "FAIL-LLM-1"
    res = _upload(client, ("f.pdf", samples.invoice_pdf(t_fail), "application/pdf"))
    doc_id = res["items"][0]["document_id"]
    assert client.get(f"/api/v1/documents/{doc_id}", headers=H).json()["error_stage"] == "extraction"

    # "Fix" the provider outage, then reprocess all failed jobs.
    KNOWN["FAIL-LLM-1"] = t
    import app.extraction.extractor as ex
    ex.get_provider = lambda name=None: MockProvider(lambda p: {"invoices": [truth_to_llm_json(t_fail)]} if "FAIL-LLM-1" in p else _responder(p))
    r = client.post("/api/v1/documents/reprocess-failed", headers=H).json()
    assert doc_id in r["document_ids"]
    doc = client.get(f"/api/v1/documents/{doc_id}", headers=H).json()
    assert doc["status"] == "completed" and doc["attempts"] == 2
    assert "requeued" in [e["event"] for e in doc["history"]]
    ex.get_provider = lambda name=None: MockProvider(_responder)


def test_duplicate_upload_is_flagged(client):
    t = _truth(105)
    pdf = samples.invoice_pdf(t)
    first = _upload(client, ("dup.pdf", pdf, "application/pdf"))
    second = _upload(client, ("dup-again.pdf", pdf, "application/pdf"))
    assert second["items"][0]["identical_to"] == first["items"][0]["document_id"]
    res = client.get(f"/api/v1/documents/{second['items'][0]['document_id']}/results", headers=H).json()
    assert res["document"]["status"] == "needs_review"
    assert "duplicate_invoice" in [i["code"] for i in res["invoices"][0]["issues"]]


def test_manual_correction_is_audited_and_revalidated(client):
    t = _truth(106, wrong_total=True)
    res = _upload(client, ("wrong.pdf", samples.invoice_pdf(t), "application/pdf"))
    doc_id = res["items"][0]["document_id"]
    inv = client.get(f"/api/v1/documents/{doc_id}/results", headers=H).json()["invoices"][0]
    assert inv["validation_status"] == "needs_review"

    fixed = round(t.subtotal + t.tax, 2)
    r = client.patch(f"/api/v1/invoices/{inv['id']}", headers=H,
                     json={"fields": {"total": str(fixed)}, "corrected_by": "reviewer", "reason": "supplier typo"})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["total"] == fixed and out["validation_status"] == "valid" and out["confidence"]["total"] == 1.0
    assert out["corrections"][0]["old_value"] == f"{t.total:.2f}" and out["corrections"][0]["new_value"] == f"{fixed:.2f}"
    assert client.get(f"/api/v1/documents/{doc_id}", headers=H).json()["status"] == "completed"

    bad = client.patch(f"/api/v1/invoices/{inv['id']}", headers=H, json={"fields": {"currency": "DOLLARS"}})
    assert bad.status_code == 422
    assert client.patch(f"/api/v1/invoices/{inv['id']}", headers=H, json={"fields": {"id": "x"}}).status_code == 422


def test_keyword_search_and_filters(client):
    t = _truth(107)
    _upload(client, ("k.pdf", samples.invoice_pdf(t), "application/pdf"))
    hits = client.get("/api/v1/search", headers=H, params={"q": t.invoice_number, "mode": "keyword"}).json()
    assert hits[0]["invoice"]["invoice_number"] == t.invoice_number
    # full-text search over page text: a line-item word
    word = t.line_items[0].description.split()[0]
    hits = client.get("/api/v1/search", headers=H, params={"q": word, "mode": "keyword"}).json()
    assert any(h["invoice"]["invoice_number"] == t.invoice_number for h in hits)
    hits = client.get("/api/v1/search", headers=H, params={"min_total": t.total, "max_total": t.total, "mode": "keyword"}).json()
    assert {h["invoice"]["invoice_number"] for h in hits} >= {t.invoice_number}
    hits = client.get("/api/v1/search", headers=H, params={"status": "needs_review", "mode": "keyword"}).json()
    assert all(h["invoice"]["validation_status"] == "needs_review" for h in hits)


def test_semantic_and_hybrid_search(client):
    t = _truth(108)
    _upload(client, ("s.pdf", samples.invoice_pdf(t), "application/pdf"))
    for mode in ("semantic", "hybrid"):
        q = f"invoice from {t.supplier_name.split()[0]} for {t.line_items[0].description}"
        hits = client.get("/api/v1/search", headers=H, params={"q": q, "mode": mode}).json()
        assert hits, mode
        assert t.invoice_number in [h["invoice"]["invoice_number"] for h in hits[:5]], mode


def test_hybrid_search_does_not_pad_keyword_hits_with_weak_meaning_matches(client):
    a, b = _truth(111), _truth(112)
    _upload(client, ("ha.pdf", samples.invoice_pdf(a), "application/pdf"), ("hb.pdf", samples.invoice_pdf(b), "application/pdf"))
    q = a.invoice_number
    hybrid = client.get("/api/v1/search", headers=H, params={"q": q, "mode": "hybrid"}).json()
    assert [h["invoice"]["invoice_number"] for h in hybrid] == [q]
    semantic = client.get("/api/v1/search", headers=H, params={"q": q, "mode": "semantic"}).json()
    assert len(semantic) >= 2  # semantic mode itself ranks every invoice by closeness


def test_pdf_vs_pdf_and_pdf_vs_excel_endpoints(client):
    a, b = _truth(109), _truth(110)
    docs = _upload(client, ("a1.pdf", samples.invoice_pdf(a), "application/pdf"), ("b1.pdf", samples.invoice_pdf(b), "application/pdf"))
    ids = [i["document_id"] for i in docs["items"]]
    scan = _upload(client, ("a1-scan.png", samples.image_bytes(samples.render_png(samples.invoice_pdf(a), dpi=250), "PNG"), "image/png"))
    inv_a = client.get(f"/api/v1/documents/{ids[0]}/results", headers=H).json()["invoices"][0]["id"]
    inv_scan = client.get(f"/api/v1/documents/{scan['items'][0]['document_id']}/results", headers=H).json()["invoices"][0]["id"]
    cmp = client.post("/api/v1/verify/compare", headers=H, json={"left_invoice_id": inv_a, "right_invoice_id": inv_scan}).json()
    assert cmp["status"] == "match", cmp

    ledger = _upload(client, ("ledger.xlsx", samples.ledger_xlsx([a, samples.make_invoice(110, wrong_total=True)]), "application/octet-stream"))
    ledger_doc = client.get(f"/api/v1/documents/{ledger['items'][0]['document_id']}", headers=H).json()
    assert ledger_doc["document_kind"] == "ledger" and ledger_doc["status"] == "completed" and ledger_doc["invoice_count"] == 0
    rows = client.get(f"/api/v1/documents/{ledger_doc['id']}/ledger", headers=H).json()["rows"]
    assert [r["invoice_number"] for r in rows] == [a.invoice_number, b.invoice_number]
    rep = client.post("/api/v1/verify/reconcile", headers=H,
                      json={"document_ids": ids, "ledger_document_id": ledger["items"][0]["document_id"]}).json()
    assert rep["summary"]["matched_ok"] == 1 and rep["summary"]["matched_with_differences"] == 1


def test_list_stats_and_download(client):
    docs = client.get("/api/v1/documents", headers=H, params={"status": "completed"}).json()
    assert docs and all(d["status"] == "completed" for d in docs)
    stats = client.get("/api/v1/stats", headers=H).json()
    assert stats["documents"]["completed"] >= 1 and stats["documents"]["failed"] >= 1
    r = client.get(f"/api/v1/documents/{docs[0]['id']}/file", headers=H)
    assert r.status_code == 200 and len(r.content) > 100
    assert client.get("/api/v1/documents/00000000-0000-0000-0000-000000000000", headers=H).status_code == 404
