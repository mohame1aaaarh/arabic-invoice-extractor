"""Two-pass agreement: the same document read twice, merged field by field.

Agreement is evidence, disagreement is a signal. Fields the passes agree on get
high confidence; fields they disagree on keep the more confident reading and are
sent to review. This is where the system, not the model, buys the accuracy.
"""
from .normalize import norm_text, norm_invoice_no, money_eq, parse_date

NUM_FIELDS = ("subtotal", "tax", "total", "tax_rate")

def _same(field, a, b):
    if a is None or b is None: return False
    if field in NUM_FIELDS: return money_eq(a, b)
    if field == "date": return (parse_date(a) or a) == (parse_date(b) or b)
    if field == "invoice_number": return norm_invoice_no(a) == norm_invoice_no(b)
    if field == "vendor": return norm_text(a) == norm_text(b)
    return str(a).strip().upper() == str(b).strip().upper()

def merge(p1, p2, boost=0.99, penalty=0.55):
    out = {k: p1[k] for k in ("id", "config", "provider")}
    fields, conf, review = {}, {}, set()
    for f in p1["fields"]:
        a, b = p1["fields"].get(f), p2["fields"].get(f)
        ca, cb = p1["confidence"].get(f, 0), p2["confidence"].get(f, 0)
        if _same(f, a, b):
            fields[f] = a; conf[f] = max(ca, cb, boost)
        else:
            pick, c, other = (a, ca, cb) if ca >= cb else (b, cb, ca)
            fields[f] = pick
            conf[f] = round(min(c, other + 0.2) * penalty, 3)
            if conf[f] < 0.75: review.add(f)
    # items: agree by index when the counts match, otherwise keep the more confident pass
    i1, i2 = p1["items"], p2["items"]
    if len(i1) == len(i2):
        items = []
        agree_all = True
        for x, y in zip(i1, i2):
            same_desc = norm_text(x.get("description")) == norm_text(y.get("description"))
            same_amt = money_eq(x.get("amount"), y.get("amount"))
            if not (same_desc and same_amt): agree_all = False
            base = x if p1["confidence"].get("items", 0) >= p2["confidence"].get("items", 0) else y
            items.append({**base, "description": x.get("description") if same_desc else base.get("description")})
        conf["items"] = 0.99 if agree_all else 0.5
        if not agree_all: review.add("items")
    else:
        better = p1 if p1["confidence"].get("items", 0) >= p2["confidence"].get("items", 0) else p2
        items = better["items"]
        conf["items"] = min(better["confidence"].get("items", 0), 0.6)
        review.add("items")
    issues = sorted(set(p1.get("issues", []) + p2.get("issues", [])))
    out.update({
        "fields": fields, "items": items, "confidence": conf,
        "review": sorted(review | {f for f, c in conf.items() if c < 0.75}),
        "issues": issues,
        "status": "needs_review" if (review or any(c < 0.75 for c in conf.values())) else "ok",
        "latency_s": round(p1["latency_s"] + p2["latency_s"], 2),
        "tokens_in": p1["tokens_in"] + p2["tokens_in"],
        "tokens_out": p1["tokens_out"] + p2["tokens_out"],
        "cost_usd": round(p1.get("cost_usd", 0) + p2.get("cost_usd", 0), 6),
        "unreadable": sorted(set(p1.get("unreadable", []) + p2.get("unreadable", []))),
    })
    return out
