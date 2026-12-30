"""HTTP service: one document in, the fixed JSON contract out.

Sync for normal documents, async + webhook for slow ones, everything the same
extraction pipeline underneath.
"""
import json, os, shutil, sys, time, urllib.request, uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Optional

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, Response

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app.config import settings
from app.schemas import ExtractionResult, JobAccepted, JobStatus, SCHEMA_VERSION
from app.batches import BatchRunner, BatchStore
from app.store import JobStore
from extract.pipeline import extract

app = FastAPI(title="Arabic Invoice Extraction", version=SCHEMA_VERSION,
              description="Turns an Arabic invoice (PDF or photo) into validated structured JSON.")
store = JobStore(os.path.join(settings.storage_dir, "jobs.db"))
batch_store = BatchStore(os.path.join(settings.storage_dir, "batches.db"))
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


batch_runner = BatchRunner(batch_store, _run, settings.batch_workers)
BATCH_DIR = os.path.join(settings.storage_dir, "batch_uploads")
os.makedirs(BATCH_DIR, exist_ok=True)


@app.post("/v1/batches", status_code=202)
def submit_batch(files: list[UploadFile] = File(...)):
    """Upload many invoices at once. Returns at once; poll the batch for progress."""
    saved = []
    for f in files:
        ext = os.path.splitext(f.filename or "")[1].lower()
        if ext not in ALLOWED:
            continue
        path = os.path.join(BATCH_DIR, f"{uuid.uuid4().hex}{ext}")
        with open(path, "wb") as out:
            shutil.copyfileobj(f.file, out)
        saved.append((f.filename or os.path.basename(path), path))
    if not saved:
        raise HTTPException(400, "no supported files in the upload")
    bid = batch_store.create(saved, settings.provider, settings.mode)
    batch_runner.start(bid)
    return {"batch_id": bid, "status_url": f"/v1/batches/{bid}", "accepted": len(saved)}


@app.get("/v1/batches/{batch_id}")
def get_batch(batch_id: str):
    b = batch_store.get(batch_id)
    if not b: raise HTTPException(404, "unknown batch id")
    return b


@app.post("/v1/batches/{batch_id}/resume", status_code=202)
def resume_batch(batch_id: str):
    b = batch_store.get(batch_id)
    if not b: raise HTTPException(404, "unknown batch id")
    batch_runner.resume(batch_id)
    return {"batch_id": batch_id, "resumed": len(batch_store.pending(batch_id))}


@app.get("/v1/batches/{batch_id}/export.csv")
def export_csv(batch_id: str):
    b = batch_store.get(batch_id)
    if not b: raise HTTPException(404, "unknown batch id")
    return Response(content=batch_store.to_csv(batch_id), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="batch-{batch_id}.csv"'})


@app.get("/v1/batches/{batch_id}/export.xlsx")
def export_xlsx(batch_id: str):
    b = batch_store.get(batch_id)
    if not b: raise HTTPException(404, "unknown batch id")
    return Response(content=batch_store.to_xlsx(batch_id).getvalue(),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="batch-{batch_id}.xlsx"'})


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
<style>body{font-family:"Noto Naskh Arabic",system-ui;margin:28px;max-width:1100px;color:#111}
.drop{border:2px dashed #888;border-radius:12px;padding:22px;text-align:center;margin:14px 0}
pre{background:#0f172a;color:#e2e8f0;padding:14px;border-radius:10px;overflow:auto;direction:ltr;text-align:left;font-size:12.5px}
button{padding:9px 18px;font-size:15px;border-radius:8px;border:0;background:#1f3b73;color:#fff;cursor:pointer;margin:4px}
table{border-collapse:collapse;width:100%;margin-top:14px;font-size:14px}th,td{border-bottom:1px solid #ddd;padding:7px;text-align:right}
th{background:#f3f4f6}.bad{color:#b91c1c;font-weight:700}.ok{color:#15803d;font-weight:700}.warn{color:#b45309;font-weight:700}
.tabs{margin:10px 0}.tabs button{background:#e5e7eb;color:#111}.tabs button.active{background:#1f3b73;color:#fff}
</style></head><body>
<h2>استخراج بيانات فواتير عربية</h2>
<p>فاتورة واحدة أو دفعة كاملة. النظام يرجّع JSON بالبنود والمجموع والضريبة، مع درجة ثقة لكل حقل والحقول اللي محتاجة مراجعة.</p>
<div class="tabs"><button id="t1" class="active" onclick="tab(1)">فاتورة واحدة</button><button id="t2" onclick="tab(2)">دفعة فواتير</button></div>

<div id="p1">
  <div class="drop"><input type="file" id="f" accept=".pdf,.jpg,.jpeg,.png"><br><br><button onclick="one()">استخرج</button></div>
  <div id="out"></div>
</div>

<div id="p2" style="display:none">
  <div class="drop"><input type="file" id="fs" multiple accept=".pdf,.jpg,.jpeg,.png"><br><br>
  <button onclick="batch()">ارفع وابدأ</button> <span id="prog"></span></div>
  <div id="bout"></div>
</div>

<script>
function tab(n){document.getElementById('p1').style.display=n==1?'block':'none';
  document.getElementById('p2').style.display=n==2?'block':'none';
  document.getElementById('t1').className=n==1?'active':'';document.getElementById('t2').className=n==2?'active':'';}

async function one(){
  const f=document.getElementById('f').files[0]; if(!f){alert('اختار ملف');return;}
  document.getElementById('out').innerHTML='<p>جاري المعالجة...</p>';
  const fd=new FormData(); fd.append('file',f);
  const r=await fetch('/v1/extract',{method:'POST',body:fd}); const j=await r.json();
  if(!r.ok){document.getElementById('out').innerHTML='<pre>'+JSON.stringify(j,null,2)+'</pre>';return;}
  const cls=j.status==='ok'?'ok':'bad';
  document.getElementById('out').innerHTML='<p class="'+cls+'">الحالة: '+j.status+
    (j.review.length? ' — راجع: '+j.review.join(', '):'')+'</p><pre>'+JSON.stringify(j,null,2)+'</pre>';
}

let poll=null;
async function batch(){
  const fs=document.getElementById('fs').files; if(!fs.length){alert('اختار ملفات');return;}
  const fd=new FormData(); for(const f of fs) fd.append('files',f);
  const r=await fetch('/v1/batches',{method:'POST',body:fd}); const j=await r.json();
  if(!r.ok){document.getElementById('bout').innerHTML='<pre>'+JSON.stringify(j,null,2)+'</pre>';return;}
  const id=j.batch_id; document.getElementById('prog').textContent='الدفعة: '+id;
  if(poll) clearInterval(poll);
  poll=setInterval(async()=>{
    const b=await (await fetch('/v1/batches/'+id)).json();
    document.getElementById('prog').textContent='خلص '+b.done+' من '+b.total+
      (b.status==='done'?' — تم':' — شغال...');
    let rows='';
    for(const it of b.items){
      const f=(it.result&&it.result.fields)||{};
      const cls=it.status==='error'?'bad':(it.review_count?'warn':'ok');
      rows+='<tr><td>'+it.filename+'</td><td class="'+cls+'">'+it.status+'</td><td>'+(f.invoice_number||'')+
        '</td><td>'+(f.vendor||'')+'</td><td>'+(f.total??'')+'</td><td>'+((it.review_count)||0)+
        '</td><td>'+((it.result&&it.result.review)||[]).join(', ')+'</td></tr>';
    }
    document.getElementById('bout').innerHTML='<p><a href="/v1/batches/'+id+'/export.xlsx">تحميل Excel</a> · '+
      '<a href="/v1/batches/'+id+'/export.csv">CSV</a></p><table><thead><tr><th>الملف</th><th>الحالة</th>'+
      '<th>رقم الفاتورة</th><th>المورد</th><th>الإجمالي</th><th>حقول للمراجعة</th><th>الحقول</th></tr></thead><tbody>'+
      rows+'</tbody></table>';
    if(b.status==='done') clearInterval(poll);
  },2500);
}
</script></body></html>"""
