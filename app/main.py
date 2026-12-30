"""HTTP service: one document in, the fixed JSON contract out.

Sync for normal documents, async + webhook for slow ones, everything the same
extraction pipeline underneath.
"""
import json, os, shutil, sys, time, urllib.request, uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Optional

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app.config import settings
from app.schemas import ExtractionResult, JobAccepted, JobStatus, SCHEMA_VERSION
from app.store import JobStore
from extract.pipeline import extract

app = FastAPI(title="Arabic Invoice Extraction", version=SCHEMA_VERSION,
              description="Turns an Arabic invoice (PDF or photo) into validated structured JSON.")
store = JobStore(os.path.join(settings.storage_dir, "jobs.db"))
pool = ThreadPoolExecutor(max_workers=settings.workers)
UPLOAD_DIR = os.path.join(settings.storage_dir, "uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)
ALLOWED = (".pdf", ".jpg", ".jpeg", ".png")


def _save(upload: UploadFile) -> str:
    ext = os.path.splitext(upload.filename or "")[1].lower()
    if ext not in ALLOWED:
        raise HTTPException(400, f"unsupported file type '{ext}'; allowed: {', '.join(ALLOWED)}")
    path = os.path.join(UPLOAD_DIR, f"{uuid.uuid4().hex}{ext}")
    size = 0
    with open(path, "wb") as f:
        while chunk := upload.file.read(1 << 20):
            size += len(chunk)
            if size > settings.max_upload_mb * 1024 * 1024:
                f.close(); os.unlink(path)
                raise HTTPException(413, f"file larger than {settings.max_upload_mb} MB")
            f.write(chunk)
    return path


def _run(path: str) -> dict:
    t0 = time.time()
    try:
        rec = extract(path, settings.mode, doc_id=os.path.basename(path).split(".")[0],
                      provider_spec=settings.provider)
        store.record(time.time() - t0, rec.get("cost_usd", 0))
        rec["meta"] = {"provider": rec["provider"], "mode": rec["config"],
                       "latency_s": rec["latency_s"], "cost_usd": rec.get("cost_usd", 0),
                       "tokens_in": rec.get("tokens_in", 0), "tokens_out": rec.get("tokens_out", 0)}
        rec.setdefault("status", "needs_review" if rec.get("review") else "ok")
        rec["schema_version"] = SCHEMA_VERSION
        return ExtractionResult(**rec).model_dump()
    except Exception as e:
        store.record(time.time() - t0, 0, error=True)
        raise


def _post_webhook(url, payload):
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, data=json.dumps(payload).encode(),
                                         headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req, timeout=settings.webhook_timeout) as r:
                if 200 <= r.status < 300: return
        except Exception:
            time.sleep(2 ** attempt)


def _job(jid, path, webhook):
    store.set(jid, "running")
    try:
        result = _run(path)
        store.set(jid, "done", result=result)
        if webhook: _post_webhook(webhook, {"job_id": jid, "status": "done", "result": result})
    except Exception as e:
        store.set(jid, "error", error=str(e))
        if webhook: _post_webhook(webhook, {"job_id": jid, "status": "error", "error": str(e)})
    finally:
        try: os.unlink(path)
        except OSError: pass


@app.post("/v1/extract", response_model=ExtractionResult)
def extract_sync(file: UploadFile = File(...)):
    """Extract now and return the result. Use /v1/jobs for documents that may take a while."""
    path = _save(file)
    try:
        return _run(path)
    finally:
        try: os.unlink(path)
        except OSError: pass


@app.post("/v1/jobs", response_model=JobAccepted, status_code=202)
def submit_job(file: UploadFile = File(...), webhook_url: Optional[str] = Form(None)):
    """Submit and return immediately. Poll /v1/jobs/{id} or pass webhook_url."""
    path = _save(file)
    jid = store.create(file.filename or "upload", webhook_url)
    pool.submit(_job, jid, path, webhook_url)
    return JobAccepted(job_id=jid, status="queued", status_url=f"/v1/jobs/{jid}")


@app.get("/v1/jobs/{job_id}", response_model=JobStatus)
def job_status(job_id: str):
    row = store.get(job_id)
    if not row: raise HTTPException(404, "unknown job id")
    return JobStatus(job_id=job_id, status=row["status"], result=row["result"], error=row["error"])


@app.get("/v1/schema")
def schema():
    """The contract, machine-readable. Versioned with the service."""
    return JSONResponse({"schema_version": SCHEMA_VERSION,
                         "json_schema": ExtractionResult.model_json_schema()})


@app.get("/healthz")
def healthz():
    return {"status": "ok", "provider": settings.provider, "mode": settings.mode}


def _eval_metrics():
    root = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "eval", "results")
    out = []
    if os.path.isdir(root):
        for name in sorted(os.listdir(root)):
            if name.endswith(".metrics.json"):
                with open(os.path.join(root, name), encoding="utf-8") as f:
                    out.append(json.load(f))
    return out


@app.get("/metrics.json")
def metrics_json():
    return {"live": store.stats(), "eval": _eval_metrics()}


@app.get("/metrics", response_class=HTMLResponse)
def metrics_page():
    evals = _eval_metrics()
    live = store.stats()
    rows = ""
    for m in evals:
        f = m.get("fields", {})
        rows += (f"<tr><td>{m.get('config')}</td><td>{m.get('provider','default')}</td><td>{m.get('n')}</td>"
                 f"<td>{f.get('whole_invoice',0):.0%}</td><td>{f.get('total',0):.0%}</td>"
                 f"<td>{f.get('subtotal',0):.0%}</td><td>{f.get('date',0):.0%}</td>"
                 f"<td>{f.get('invoice_number',0):.0%}</td><td>{f.get('item_amounts',0):.0%}</td>"
                 f"<td>{f.get('item_descriptions',0):.0%}</td>"
                 f"<td>{m.get('latency_p95_s','-')}s</td><td>${m.get('cost_per_invoice_usd','-')}</td></tr>")
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>Metrics</title>
<style>body{{font-family:system-ui;margin:32px;color:#111}}table{{border-collapse:collapse;width:100%}}
th,td{{border-bottom:1px solid #ddd;padding:8px;text-align:left;font-size:14px}}th{{background:#f4f4f4}}
.k{{display:inline-block;margin-right:28px}}.k b{{font-size:22px;display:block}}</style></head><body>
<h2>Extraction metrics</h2>
<p>Eval numbers are measured on the 100-invoice reference set; live numbers are this service since start.</p>
<p><span class="k">Requests<b>{live['requests']}</b></span><span class="k">Errors<b>{live['errors']}</b></span>
<span class="k">p95 latency<b>{live['p95_latency_s']}s</b></span><span class="k">Mean latency<b>{live['mean_latency_s']}s</b></span>
<span class="k">Cost to date<b>${live['cost_usd']}</b></span></p>
<table><thead><tr><th>config</th><th>provider</th><th>n</th><th>whole invoice</th><th>total</th><th>subtotal</th>
<th>date</th><th>invoice no</th><th>item amounts</th><th>item text</th><th>p95</th><th>cost/invoice</th></tr></thead>
<tbody>{rows}</tbody></table>
<p><a href="/docs">OpenAPI docs</a> · <a href="/v1/schema">JSON schema</a> · <a href="/">Demo</a></p>
</body></html>"""


@app.get("/", response_class=HTMLResponse)
def demo():
    return """<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8"><title>استخراج بيانات الفواتير</title>
<style>body{font-family:"Noto Naskh Arabic",system-ui;margin:32px;max-width:900px;color:#111}
.drop{border:2px dashed #888;border-radius:12px;padding:36px;text-align:center;margin:18px 0}
pre{background:#0f172a;color:#e2e8f0;padding:16px;border-radius:10px;overflow:auto;direction:ltr;text-align:left;font-size:13px}
button{padding:10px 22px;font-size:16px;border-radius:8px;border:0;background:#1f3b73;color:#fff;cursor:pointer}
.bad{color:#b91c1c;font-weight:700}.ok{color:#15803d;font-weight:700}</style></head><body>
<h2>استخراج بيانات فاتورة عربية</h2>
<p>ارفع صورة أو PDF، والنظام يرجّع JSON بالبنود والمجموع والضريبة، مع درجة ثقة لكل حقل والحقول اللي محتاجة مراجعة.</p>
<div class="drop"><input type="file" id="f" accept=".pdf,.jpg,.jpeg,.png"><br><br>
<button onclick="go()">استخرج</button></div>
<div id="out"></div>
<script>
async function go(){
  const f=document.getElementById('f').files[0]; if(!f){alert('اختار ملف');return;}
  document.getElementById('out').innerHTML='<p>جاري المعالجة...</p>';
  const fd=new FormData(); fd.append('file',f);
  try{
    const r=await fetch('/v1/extract',{method:'POST',body:fd});
    const j=await r.json();
    if(!r.ok){document.getElementById('out').innerHTML='<pre>'+JSON.stringify(j,null,2)+'</pre>';return;}
    const cls=j.status==='ok'?'ok':'bad';
    document.getElementById('out').innerHTML='<p class="'+cls+'">الحالة: '+j.status+
      (j.review.length? ' — راجع: '+j.review.join(', '):'')+'</p><pre>'+JSON.stringify(j,null,2)+'</pre>';
  }catch(e){document.getElementById('out').innerHTML='<pre>'+e+'</pre>';}
}
</script></body></html>"""
