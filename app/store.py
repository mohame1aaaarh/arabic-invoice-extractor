"""SQLite job store: survives a restart, no external service needed."""
import json, os, sqlite3, threading, time, uuid

class JobStore:
    def __init__(self, path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self.path = path
        self._lock = threading.Lock()
        with self._conn() as c:
            c.execute("""CREATE TABLE IF NOT EXISTS jobs(
                id TEXT PRIMARY KEY, status TEXT, created_at REAL, updated_at REAL,
                filename TEXT, result TEXT, error TEXT, webhook TEXT)""")
            c.execute("""CREATE TABLE IF NOT EXISTS stats(
                id INTEGER PRIMARY KEY CHECK (id = 1), requests INTEGER DEFAULT 0,
                errors INTEGER DEFAULT 0, cost_usd REAL DEFAULT 0, latencies TEXT DEFAULT '[]')""")
            c.execute("INSERT OR IGNORE INTO stats(id) VALUES (1)")

    def _conn(self):
        c = sqlite3.connect(self.path, timeout=30)
        c.row_factory = sqlite3.Row
        return c

    def create(self, filename, webhook=None):
        jid = uuid.uuid4().hex[:16]
        now = time.time()
        with self._lock, self._conn() as c:
            c.execute("INSERT INTO jobs(id,status,created_at,updated_at,filename,webhook) VALUES(?,?,?,?,?,?)",
                      (jid, "queued", now, now, filename, webhook))
        return jid

    def set(self, jid, status, result=None, error=None):
        with self._lock, self._conn() as c:
            c.execute("UPDATE jobs SET status=?, updated_at=?, result=?, error=? WHERE id=?",
                      (status, time.time(), json.dumps(result, ensure_ascii=False) if result else None, error, jid))

    def get(self, jid):
        with self._conn() as c:
            row = c.execute("SELECT * FROM jobs WHERE id=?", (jid,)).fetchone()
        if not row: return None
        out = dict(row)
        out["result"] = json.loads(out["result"]) if out["result"] else None
        return out

    def record(self, latency_s, cost_usd, error=False):
        with self._lock, self._conn() as c:
            row = c.execute("SELECT requests, errors, cost_usd, latencies FROM stats WHERE id=1").fetchone()
            lat = json.loads(row["latencies"]); lat.append(round(latency_s, 2)); lat = lat[-500:]
            c.execute("UPDATE stats SET requests=?, errors=?, cost_usd=?, latencies=? WHERE id=1",
                      (row["requests"] + 1, row["errors"] + (1 if error else 0),
                       round(row["cost_usd"] + cost_usd, 6), json.dumps(lat)))

    def stats(self):
        with self._conn() as c:
            row = c.execute("SELECT * FROM stats WHERE id=1").fetchone()
        lat = sorted(json.loads(row["latencies"]))
        p95 = lat[min(len(lat) - 1, int(0.95 * len(lat)))] if lat else None
        return {"requests": row["requests"], "errors": row["errors"],
                "cost_usd": round(row["cost_usd"], 4), "p95_latency_s": p95,
                "mean_latency_s": round(sum(lat) / len(lat), 2) if lat else None}
