"""Batch processing: many invoices at once, one table out, resumable.

State lives in SQLite, so a batch survives a refresh, a dropped connection or a
service restart: every finished item is committed as it lands, and an unfinished
item can be resumed without redoing the ones already done.
"""
import csv, io, json, os, threading, time, uuid
from concurrent.futures import ThreadPoolExecutor

class BatchStore:
    def __init__(self, db_path):
        import sqlite3
        self.db_path = db_path
        os.makedirs(os.path.dirname(db_path), exist_ok=True)
        self._lock = threading.Lock()
        with self._conn() as c:
            c.execute("""CREATE TABLE IF NOT EXISTS batches(
                id TEXT PRIMARY KEY, created_at REAL, updated_at REAL, status TEXT,
                total INTEGER, provider TEXT, mode TEXT)""")
            c.execute("""CREATE TABLE IF NOT EXISTS batch_items(
                id TEXT PRIMARY KEY, batch_id TEXT, filename TEXT, path TEXT, status TEXT,
                result TEXT, error TEXT, review_count INTEGER, total REAL, latency_s REAL,
                cost_usd REAL, updated_at REAL)""")
            c.execute("CREATE INDEX IF NOT EXISTS idx_items_batch ON batch_items(batch_id)")

    def _conn(self):
        import sqlite3
        c = sqlite3.connect(self.db_path, timeout=30)
        c.row_factory = sqlite3.Row
        return c

    # ---- batches -------------------------------------------------------
    def create(self, files, provider, mode):
        bid = uuid.uuid4().hex[:16]
        now = time.time()
        with self._lock, self._conn() as c:
            c.execute("INSERT INTO batches(id,created_at,updated_at,status,total,provider,mode) VALUES(?,?,?,?,?,?,?)",
                      (bid, now, now, "queued", len(files), provider, mode))
            for name, path in files:
                c.execute("""INSERT INTO batch_items(id,batch_id,filename,path,status,updated_at)
                             VALUES(?,?,?,?,?,?)""", (uuid.uuid4().hex[:16], bid, name, path, "queued", now))
        return bid

    def get(self, bid):
        with self._conn() as c:
            b = c.execute("SELECT * FROM batches WHERE id=?", (bid,)).fetchone()
            if not b: return None
            items = [dict(r) for r in c.execute("SELECT * FROM batch_items WHERE batch_id=?", (bid,))]
        for it in items:
            it["result"] = json.loads(it["result"]) if it["result"] else None
            it.pop("path", None)
        items.sort(key=lambda x: (-(x["review_count"] or 0), x["filename"]))
        done = sum(1 for i in items if i["status"] in ("done", "error"))
        b = dict(b)
        b["items"] = items
        b["done"] = done
        b["status"] = ("done" if done == len(items) else
                       "running" if done else "queued")
        b["review_total"] = sum(i["review_count"] or 0 for i in items)
        return b

    def pending(self, bid):
        with self._conn() as c:
            return [dict(r) for r in c.execute(
                "SELECT * FROM batch_items WHERE batch_id=? AND status IN ('queued','running')", (bid,))]

    def set_item(self, item_id, status, result=None, error=None):
        review_count = len(result.get("review", [])) if result else None
        total = (result or {}).get("fields", {}).get("total")
        with self._lock, self._conn() as c:
            c.execute("""UPDATE batch_items SET status=?, result=?, error=?, review_count=?, total=?,
                         latency_s=?, cost_usd=?, updated_at=? WHERE id=?""",
                      (status, json.dumps(result, ensure_ascii=False) if result else None, error,
                       review_count, total, (result or {}).get("meta", {}).get("latency_s"),
                       (result or {}).get("meta", {}).get("cost_usd"), time.time(), item_id))
            c.execute("UPDATE batches SET updated_at=? WHERE id=(SELECT batch_id FROM batch_items WHERE id=?)",
                      (time.time(), item_id))

    # ---- exports -------------------------------------------------------
    def to_csv(self, bid):
        b = self.get(bid)
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["file", "status", "invoice_number", "vendor", "date", "currency",
                    "subtotal", "tax_rate", "tax", "total", "items", "review_count", "review_fields"])
        for it in b["items"]:
            r = it["result"] or {}
            f = r.get("fields", {})
            w.writerow([it["filename"], it["status"], f.get("invoice_number"), f.get("vendor"),
                        f.get("date"), f.get("currency"), f.get("subtotal"), f.get("tax_rate"),
                        f.get("tax"), f.get("total"), len(r.get("items", [])),
                        it["review_count"] or 0, ";".join(r.get("review", []))])
        return buf.getvalue()

    def to_xlsx(self, bid):
        from openpyxl import Workbook
        b = self.get(bid)
        wb = Workbook()
        ws = wb.active; ws.title = "invoices"
        ws.append(["file", "status", "invoice_number", "vendor", "date", "currency",
                   "subtotal", "tax_rate", "tax", "total", "items", "review_count", "review_fields"])
        for it in b["items"]:
            r = it["result"] or {}
            f = r.get("fields", {})
            ws.append([it["filename"], it["status"], f.get("invoice_number"), f.get("vendor"),
                       f.get("date"), f.get("currency"), f.get("subtotal"), f.get("tax_rate"),
                       f.get("tax"), f.get("total"), len(r.get("items", [])),
                       it["review_count"] or 0, ", ".join(r.get("review", []))])
        items_ws = wb.create_sheet("line_items")
        items_ws.append(["file", "invoice_number", "description", "qty", "unit_price", "amount"])
        for it in b["items"]:
            r = it["result"] or {}
            inv = (r.get("fields") or {}).get("invoice_number")
            for li in r.get("items", []):
                items_ws.append([it["filename"], inv, li.get("description"), li.get("qty"),
                                 li.get("unit_price"), li.get("amount")])
        out = io.BytesIO(); wb.save(out); out.seek(0)
        return out


class BatchRunner:
    """Bounded pool. Pool size is config; the provider's own retry handles 429s."""

    def __init__(self, store, run_fn, workers):
        self.store = store
        self.run_fn = run_fn
        self.pool = ThreadPoolExecutor(max_workers=workers)

    def _one(self, item):
        self.store.set_item(item["id"], "running")
        try:
            result = self.run_fn(item["path"])
            self.store.set_item(item["id"], "done", result=result)
        except Exception as e:
            self.store.set_item(item["id"], "error", error=f"{type(e).__name__}: {e}")

    def start(self, bid):
        for item in self.store.pending(bid):
            self.pool.submit(self._one, item)

    def resume(self, bid):
        self.start(bid)
