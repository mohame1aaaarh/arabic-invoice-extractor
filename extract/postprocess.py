"""Deterministic repairs applied after the model answers.

Arabic OCR on invoice lines mostly fails in two predictable ways: it transposes
letters inside short unit words (لتر -> رتل, كجم -> مجك) and it emits Persian
letter variants. Both are repairable without a bigger model, because units are a
closed vocabulary. Only short tokens are touched, and only at edit distance 1,
so item names are never rewritten.
"""
import re
from .normalize import norm_digits

UNITS = {
    "لتر", "كجم", "كيلو", "جرام", "متر", "مم", "سم", "وات", "بوصة", "رزمة", "ورقة",
    "علبة", "كرتونة", "قطعة", "عدد", "باكت", "كيس", "طن", "مللي", "لترات", "عبوة",
}

def _near(a, b):
    """Same-length neighbour: one substitution, one adjacent swap, or a reversal.

    Length changes are deliberately excluded: completing "ورق" into "ورقة" would
    rewrite a correct item name, which is worse than leaving an OCR error alone.
    """
    if len(a) != len(b): return False
    if a == b: return False
    if a[::-1] == b: return True                      # رتل <-> لتر , مجك <-> كجم
    diff = [i for i in range(len(a)) if a[i] != b[i]]
    if len(diff) == 1: return True                    # one substitution
    if len(diff) == 2 and diff[1] == diff[0] + 1 and a[diff[0]] == b[diff[1]] and a[diff[1]] == b[diff[0]]:
        return True                                   # adjacent transposition
    return False

def repair_description(text):
    if not text: return text
    out = []
    for tok in str(text).split():
        clean = re.sub(r"[^\u0600-\u06FF]", "", tok)
        if 2 <= len(clean) <= 5 and clean not in UNITS:
            cands = [u for u in UNITS if _near(clean, u)]
            if len(cands) == 1:                          # only when unambiguous
                tok = tok.replace(clean, cands[0])
        out.append(tok)
    return " ".join(out)

def apply(record):
    for item in record.get("items", []):
        item["description"] = repair_description(item.get("description"))
    return record
