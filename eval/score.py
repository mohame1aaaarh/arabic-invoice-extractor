"""Field-by-field scoring against the generated ground truth."""
from extract.normalize import norm_text, norm_invoice_no, money_eq, parse_date, parse_number

SCALAR_FIELDS = ["invoice_number", "vendor", "date", "currency", "subtotal", "tax_rate", "tax", "total"]

def score_doc(pred, truth):
    f = pred["fields"]
    r = {}
    r["invoice_number"] = norm_invoice_no(f.get("invoice_number")) == norm_invoice_no(truth["invoice_number"])
    r["vendor"] = norm_text(f.get("vendor")) == norm_text(truth["vendor"])
    r["date"] = (parse_date(f.get("date")) or f.get("date")) == truth["date"]
    r["currency"] = (f.get("currency") or "").upper().startswith("EGP")
    for k in ("subtotal", "tax", "total"):
        r[k] = money_eq(f.get(k), truth[k])
    r["tax_rate"] = money_eq(f.get("tax_rate"), truth["tax_rate"])
    # items
    pi, ti = pred["items"], truth["items"]
    r["item_count"] = len(pi) == len(ti)
    r["item_amounts"] = (len(pi) == len(ti) and all(money_eq(a.get("amount"), b["amount"]) for a, b in zip(pi, ti)))
    r["item_qty"] = (len(pi) == len(ti) and all(money_eq(a.get("qty"), b["qty"]) for a, b in zip(pi, ti)))
    r["item_descriptions"] = (len(pi) == len(ti) and all(norm_text(a.get("description")) == norm_text(b["description"]) for a, b in zip(pi, ti)))
    r["whole_invoice"] = all(r[k] for k in ["invoice_number", "vendor", "date", "subtotal", "tax", "total", "item_count", "item_amounts"])
    return r

def score_set(preds, truths):
    import statistics
    by_id = {t["id"]: t for t in truths}
    rows, lat, tin, tout = [], [], [], []
    for p in preds:
        t = by_id[p["id"]]
        s = score_doc(p, t)
        s["id"] = p["id"]; s["class"] = t["class"]; s["config"] = p["config"]
        rows.append(s); lat.append(p["latency_s"]); tin.append(p["tokens_in"]); tout.append(p["tokens_out"])
    keys = [k for k in rows[0] if k not in ("id", "class", "config")]
    summary = {k: round(sum(1 for r in rows if r[k]) / len(rows), 4) for k in keys}
    by_class = {}
    for cls in sorted({r["class"] for r in rows}):
        sub = [r for r in rows if r["class"] == cls]
        by_class[cls] = {k: round(sum(1 for r in sub if r[k]) / len(sub), 4) for k in keys}
    lat_sorted = sorted(lat)
    p95 = lat_sorted[min(len(lat_sorted) - 1, int(0.95 * len(lat_sorted)))]
    return {"n": len(rows), "fields": summary, "by_class": by_class,
            "latency_mean_s": round(statistics.mean(lat), 2), "latency_p95_s": round(p95, 2),
            "tokens_in_mean": round(statistics.mean(tin)), "tokens_out_mean": round(statistics.mean(tout)),
            "rows": rows}

def flag_stats(preds, truths):
    """How useful the unsure-field handoff is: precision and recall of the review flags."""
    by_id = {t["id"]: t for t in truths}
    flagged_right = flagged_wrong = unflagged_wrong = flagged_total = 0
    for p in preds:
        s = score_doc(p, by_id[p["id"]])
        for f in ["invoice_number", "vendor", "date", "subtotal", "tax_rate", "tax", "total", "item_amounts"]:
            key = "items" if f == "item_amounts" else f
            ok = s[f]
            if key in p["review"]:
                flagged_total += 1
                if ok: flagged_right += 1
                else: flagged_wrong += 1
            elif not ok:
                unflagged_wrong += 1
    prec = flagged_wrong / flagged_total if flagged_total else 0.0
    rec = flagged_wrong / (flagged_wrong + unflagged_wrong) if (flagged_wrong + unflagged_wrong) else 0.0
    return {"flagged_fields": flagged_total, "flag_precision": round(prec, 4), "flag_recall": round(rec, 4),
            "wrong_unflagged": unflagged_wrong, "wrong_flagged": flagged_wrong}
