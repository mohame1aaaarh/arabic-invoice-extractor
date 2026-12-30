"""Minimal Gemini REST client (JSON mode) with retries and usage accounting."""
import base64, json, os, time, urllib.request, urllib.error

MODEL = os.environ.get("GEMINI_MODEL", "gemini-flash-lite-latest")
RETRIES = {"429": 0, "5xx": 0, "timeout": 0}   # measured, not guessed
BASE = "https://generativelanguage.googleapis.com/v1beta/models"
KEY_FILE = os.environ.get("GEMINI_KEY_FILE", "/home/sandbox/.vault/google-ai-studio-gemini-api-5c50d5/password")

def _key():
    k = os.environ.get("GEMINI_API_KEY")
    if k: return k.strip()
    with open(KEY_FILE) as f: return f.read().strip()

def generate(parts, schema=None, model=MODEL, temperature=0.0, timeout=120, retries=4):
    body = {
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {"temperature": temperature, "responseMimeType": "application/json"},
    }
    if schema: body["generationConfig"]["responseSchema"] = schema
    url = f"{BASE}/{model}:generateContent?key={_key()}"
    data = json.dumps(body).encode()
    last = None
    for attempt in range(retries):
        req = urllib.request.Request(url, data=data, method="POST", headers={"Content-Type": "application/json"})
        t0 = time.time()
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                d = json.loads(r.read())
            txt = "".join(p.get("text", "") for p in d["candidates"][0]["content"]["parts"])
            usage = d.get("usageMetadata", {})
            return {
                "json": json.loads(txt),
                "latency_s": time.time() - t0,
                "tokens_in": usage.get("promptTokenCount", 0),
                "tokens_out": usage.get("candidatesTokenCount", 0),
            }
        except urllib.error.HTTPError as e:
            code = e.code
            body_txt = e.read()[:300]
            last = f"HTTP {code}: {body_txt}"
            if code == 429:
                RETRIES["429"] += 1
                time.sleep(min(8 * (2 ** attempt), 70)); continue
            if code in (500, 502, 503, 504):
                RETRIES["5xx"] += 1
                time.sleep(min(2 ** attempt, 20) + 0.5 * attempt); continue
            raise RuntimeError(f"gemini {model} {last}")
        except Exception as e:
            last = f"{type(e).__name__}: {e}"
            RETRIES["timeout"] += 1
            time.sleep(min(2 ** attempt, 20)); continue
    raise RuntimeError(f"gemini {model} failed after {retries}: {last}")

def file_part(path):
    ext = os.path.splitext(path)[1].lower()
    mime = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".pdf": "application/pdf"}[ext]
    with open(path, "rb") as f:
        return {"inline_data": {"mime_type": mime, "data": base64.b64encode(f.read()).decode()}}
