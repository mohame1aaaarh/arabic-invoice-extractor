"""One document in, one structured record out: model call -> normalise -> arithmetic checks -> review flags."""
import os, time
from . import ocr, schema, validate
from .preprocess import upscale
from .merge import merge
from .postprocess import apply as postprocess
from .providers.registry import get_provider
from .normalize import parse_number, parse_date, norm_digits

REVIEW_THRESHOLD = 0.75
CONFIGS = ("vlm", "ocr_text", "hybrid", "vlm_2pass")

def _parts(config, path):
    parts = []
    if config in ("vlm", "hybrid"):
        parts.append({"kind": "document", "path": path})
    if config in ("ocr_text", "hybrid"):
        text, _ = ocr.ocr_text(path)
        parts.append({"kind": "text", "text": "OCR text layer from the same document (may contain errors):\n\n" + text[:12000]})
    return parts

def _run(path, config, doc_id, provider, t0):
    out = provider.extract(_parts(config, path), schema.PROMPT, schema.RESPONSE_SCHEMA)
    raw = out.json

    fields = {f: raw.get(f) for f in ("invoice_number", "vendor", "date", "currency", "subtotal", "tax_rate", "tax", "total")}
    fields["date"] = parse_date(fields["date"]) or fields["date"]
    for f in ("subtotal", "tax_rate", "tax", "total"):
        fields[f] = parse_number(fields[f])
    fields["invoice_number"] = norm_digits(fields["invoice_number"])
    items = []
    for it in raw.get("items") or []:
        items.append({
            "description": it.get("description"),
            "qty": parse_number(it.get("qty")),
            "unit_price": parse_number(it.get("unit_price")),
            "amount": parse_number(it.get("amount")),
        })

    conf = {f: float((raw.get("confidence") or {}).get(f) or 0.0) for f in schema.CONF_FIELDS}
    for f, v in fields.items():
        if v is None: conf[f] = 0.0
    if not items: conf["items"] = 0.0

    issues, pen = validate.check_arithmetic({**fields, "items": items})
    for f, mult in pen.items():
        conf[f] = round(conf.get(f, 0) * mult, 3)

    review = sorted([f for f, c in conf.items() if c < REVIEW_THRESHOLD] + [f for f in pen if f not in conf or conf[f] < REVIEW_THRESHOLD])
    review = sorted(set(review))
    return {
        "id": doc_id, "config": config,
        "fields": fields, "items": items, "confidence": conf,
        "review": review, "issues": issues,
        "status": "needs_review" if review else "ok",
        "latency_s": round(time.time() - t0, 2),
        "tokens_in": out.tokens_in, "tokens_out": out.tokens_out,
        "cost_usd": out.cost_usd, "provider": provider.spec,
        "unreadable": raw.get("unreadable") or [],
    }


def extract(path, config="vlm", doc_id=None, provider_spec=None, factor=2.0):
    """vlm_2pass reads the document twice (second time upscaled) and merges by agreement."""
    t0 = time.time()
    provider = get_provider(provider_spec)
    if config == "vlm_2pass":
        p1 = _run(path, "vlm", doc_id, provider, t0)
        up = upscale(path, factor)
        try:
            p2 = _run(up, "vlm", doc_id, provider, t0)
        finally:
            import os; os.unlink(up)
        p1["config"] = p2["config"] = config
        return postprocess(merge(p1, p2))
    return postprocess(_run(path, config, doc_id, provider, t0))
