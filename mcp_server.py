#!/usr/bin/env python3
"""MCP server: exposes the extraction service as a tool any agent can call.

Two transports' worth of value in one file: by default it talks to a running
service over HTTP (MCP_HTTP_URL), or imports the pipeline directly when
MCP_LOCAL=1. Protocol: JSON-RPC 2.0 over stdio (MCP 2024-11-05 subset).
"""
import base64, json, os, sys, tempfile, urllib.request

SCHEMA_VERSION = "1.0"
SERVER = {"name": "arabic-invoice-extraction", "version": "1.0.0"}
HTTP_URL = os.environ.get("MCP_HTTP_URL", "http://127.0.0.1:8000")
LOCAL = os.environ.get("MCP_LOCAL", "0") == "1"

TOOLS = [{
    "name": "extract_invoice",
    "description": "Extract structured data from an Arabic invoice (PDF or image). Returns line items, "
                   "subtotal, tax, total, date, vendor, a confidence score per field and the list of "
                   "fields a human should check.",
    "inputSchema": {
        "type": "object",
        "properties": {
            "file_path": {"type": "string", "description": "Path to a PDF/JPG/PNG on this machine"},
            "content_base64": {"type": "string", "description": "Base64 file content, if no path is available"},
            "filename": {"type": "string", "description": "Filename with extension, when using content_base64"},
        },
    },
}, {
    "name": "extract_batch",
    "description": "Extract many Arabic invoices at once and return one combined table: per-invoice status, "
                   "totals and how many fields need a human check. Uncertain invoices are listed first.",
    "inputSchema": {
        "type": "object",
        "properties": {
            "file_paths": {"type": "array", "items": {"type": "string"},
                           "description": "Paths to PDF/JPG/PNG files on this machine"},
        },
        "required": ["file_paths"],
    },
}]


def _local_extract(path):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from extract.pipeline import extract
    rec = extract(path, os.environ.get("EXTRACT_CONFIG", "vlm"),
                  doc_id=os.path.basename(path).split(".")[0])
    rec["schema_version"] = SCHEMA_VERSION
    rec["meta"] = {"provider": rec["provider"], "mode": rec["config"], "latency_s": rec["latency_s"],
                   "cost_usd": rec.get("cost_usd", 0), "tokens_in": rec.get("tokens_in", 0),
                   "tokens_out": rec.get("tokens_out", 0)}
    return rec


def _http_extract(path):
    boundary = "----mcpboundary"
    with open(path, "rb") as f:
        data = f.read()
    body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{os.path.basename(path)}\"\r\n"
            f"Content-Type: application/octet-stream\r\n\r\n").encode() + data + f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request(f"{HTTP_URL}/v1/extract", data=body, method="POST",
                                 headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    with urllib.request.urlopen(req, timeout=300) as r:
        return json.loads(r.read())


def _http_batch(paths):
    import time
    boundary = "----mcpbatch"
    body = b""
    for p in paths:
        with open(p, "rb") as f:
            body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"files\"; filename=\"{os.path.basename(p)}\"\r\n"
                     f"Content-Type: application/octet-stream\r\n\r\n").encode() + f.read() + b"\r\n"
    body += f"--{boundary}--\r\n".encode()
    req = urllib.request.Request(f"{HTTP_URL}/v1/batches", data=body, method="POST",
                                 headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    with urllib.request.urlopen(req, timeout=300) as r:
        bid = json.loads(r.read())["batch_id"]
    for _ in range(600):
        with urllib.request.urlopen(f"{HTTP_URL}/v1/batches/{bid}", timeout=60) as r:
            b = json.loads(r.read())
        if b["status"] == "done": return b
        time.sleep(2)
    return b


def call_tool(name, args):
    if name == "extract_batch":
        paths = args.get("file_paths") or []
        if not paths: raise ValueError("file_paths is required")
        if LOCAL:
            raise ValueError("batch mode needs the service: set MCP_HTTP_URL and drop MCP_LOCAL")
        b = _http_batch(paths)
        summary = [{"file": i["filename"], "status": i["status"],
                    "total": (i["result"] or {}).get("fields", {}).get("total"),
                    "review": (i["result"] or {}).get("review", []),
                    "review_count": i["review_count"] or 0} for i in b["items"]]
        return {"content": [{"type": "text", "text": json.dumps(
            {"batch_id": b["id"], "total": b["total"], "done": b["done"], "invoices": summary},
            ensure_ascii=False, indent=2)}], "isError": False}
    if name != "extract_invoice":
        raise ValueError(f"unknown tool {name}")
    tmp = None
    path = args.get("file_path")
    if not path:
        if not args.get("content_base64"):
            raise ValueError("provide file_path or content_base64")
        suffix = os.path.splitext(args.get("filename", "doc.pdf"))[1] or ".pdf"
        tmp = tempfile.NamedTemporaryFile(suffix=suffix, delete=False)
        tmp.write(base64.b64decode(args["content_base64"])); tmp.close()
        path = tmp.name
    try:
        result = _local_extract(path) if LOCAL else _http_extract(path)
    finally:
        if tmp: os.unlink(tmp.name)
    return {"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False, indent=2)}],
            "isError": False}


def handle(msg):
    method = msg.get("method")
    mid = msg.get("id")
    if method == "initialize":
        return {"jsonrpc": "2.0", "id": mid, "result": {
            "protocolVersion": "2024-11-05",
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": SERVER}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": mid, "result": {"tools": TOOLS}}
    if method == "tools/call":
        params = msg.get("params") or {}
        try:
            return {"jsonrpc": "2.0", "id": mid, "result": call_tool(params.get("name"), params.get("arguments") or {})}
        except Exception as e:
            return {"jsonrpc": "2.0", "id": mid,
                    "result": {"content": [{"type": "text", "text": f"error: {e}"}], "isError": True}}
    if method in ("notifications/initialized", "notifications/cancelled"):
        return None
    if method == "ping":
        return {"jsonrpc": "2.0", "id": mid, "result": {}}
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"method not found: {method}"}}


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line: continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        out = handle(msg)
        if out is not None:
            sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n"); sys.stdout.flush()


if __name__ == "__main__":
    main()
