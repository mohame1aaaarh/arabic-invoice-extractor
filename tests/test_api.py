import io, json
import pytest
from fastapi.testclient import TestClient
from app import main as service

FAKE = {
    "id": "doc", "config": "vlm", "provider": "gemini:test",
    "fields": {"invoice_number": "INV-1", "vendor": "شركة", "date": "2026-01-01", "currency": "EGP",
               "subtotal": 100.0, "tax_rate": 14.0, "tax": 14.0, "total": 114.0},
    "items": [{"description": "ورق", "qty": 1, "unit_price": 100.0, "amount": 100.0}],
    "confidence": {"total": 0.9}, "review": [], "issues": [],
    "latency_s": 0.1, "tokens_in": 1, "tokens_out": 1, "cost_usd": 0.0001, "unreadable": [],
}

@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(service, "extract", lambda *a, **k: dict(FAKE))
    return TestClient(service.app)

def _pdf():
    return {"file": ("inv.pdf", io.BytesIO(b"%PDF-1.4 fake"), "application/pdf")}

def test_healthz(client):
    assert client.get("/healthz").json()["status"] == "ok"

def test_extract_returns_contract(client):
    r = client.post("/v1/extract", files=_pdf())
    assert r.status_code == 200
    body = r.json()
    assert body["schema_version"] == "1.0"
    assert body["fields"]["total"] == 114.0
    assert "confidence" in body and "review" in body

def test_async_job_lifecycle(client):
    r = client.post("/v1/jobs", files=_pdf())
    assert r.status_code == 202
    jid = r.json()["job_id"]
    for _ in range(50):
        s = client.get(f"/v1/jobs/{jid}").json()
        if s["status"] in ("done", "error"): break
    assert s["status"] == "done" and s["result"]["fields"]["total"] == 114.0

def test_unknown_job_is_404(client):
    assert client.get("/v1/jobs/nope").status_code == 404

def test_schema_is_published(client):
    body = client.get("/v1/schema").json()
    assert body["schema_version"] == "1.0" and "json_schema" in body

def test_rejects_unsupported_type(client):
    r = client.post("/v1/extract", files={"file": ("a.txt", io.BytesIO(b"x"), "text/plain")})
    assert r.status_code == 400

def test_batch_lifecycle(client):
    files = [("files", (f"inv{i}.pdf", io.BytesIO(b"%PDF-1.4 fake"), "application/pdf")) for i in range(3)]
    r = client.post("/v1/batches", files=files)
    assert r.status_code == 202
    bid = r.json()["batch_id"]
    for _ in range(80):
        b = client.get(f"/v1/batches/{bid}").json()
        if b["status"] == "done": break
    assert b["total"] == 3 and b["done"] == 3
    assert all(i["status"] == "done" for i in b["items"])
    csv_body = client.get(f"/v1/batches/{bid}/export.csv")
    assert csv_body.status_code == 200 and "invoice_number" in csv_body.text
    xlsx = client.get(f"/v1/batches/{bid}/export.xlsx")
    assert xlsx.status_code == 200 and xlsx.content[:2] == b"PK"

def test_batch_rejects_unknown_id(client):
    assert client.get("/v1/batches/nope").status_code == 404
