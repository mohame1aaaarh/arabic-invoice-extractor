"""Arithmetic and consistency checks; they lower confidence instead of silently fixing values."""
from .normalize import parse_number

TOL = 0.05

def check_arithmetic(doc):
    """Return (issues: list[str], penalties: dict[field] -> confidence multiplier)."""
    issues, pen = [], {}
    sub = parse_number(doc.get("subtotal"))
    tax = parse_number(doc.get("tax"))
    tot = parse_number(doc.get("total"))
    rate = parse_number(doc.get("tax_rate"))
    items = doc.get("items") or []
    amounts = [parse_number(i.get("amount")) for i in items]
    amounts_ok = [a for a in amounts if a is not None]

    if items and sub is not None and len(amounts_ok) == len(items):
        if abs(sum(amounts_ok) - sub) > TOL:
            issues.append(f"items_sum={round(sum(amounts_ok),2)} != subtotal={sub}")
            pen["subtotal"] = 0.5; pen["items"] = 0.5
    if sub is not None and tax is not None and tot is not None:
        if abs(sub + tax - tot) > TOL:
            issues.append(f"subtotal+tax={round(sub+tax,2)} != total={tot}")
            pen["total"] = 0.5; pen["tax"] = pen.get("tax", 1) * 0.7
    if sub is not None and tax is not None and rate is not None and sub > 0:
        expected = sub * rate / 100.0
        if abs(expected - tax) > max(TOL, 0.01 * max(expected, 1)):
            issues.append(f"tax_rate {rate}% on {sub} = {round(expected,2)} != printed tax {tax}")
            pen["tax_rate"] = 0.5; pen["tax"] = pen.get("tax", 1) * 0.7
    for i, it in enumerate(items):
        q, u, a = parse_number(it.get("qty")), parse_number(it.get("unit_price")), parse_number(it.get("amount"))
        if q is not None and u is not None and a is not None and abs(q * u - a) > TOL:
            issues.append(f"item[{i}] qty*unit_price={round(q*u,2)} != amount={a}")
            pen["items"] = min(pen.get("items", 1), 0.6)
    return issues, pen
