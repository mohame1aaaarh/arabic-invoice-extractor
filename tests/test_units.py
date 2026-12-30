from extract.normalize import norm_digits, parse_number, parse_date, norm_text, norm_invoice_no, money_eq
from extract.validate import check_arithmetic
from extract.merge import merge
from extract.postprocess import repair_description

def test_arabic_digits_and_numbers():
    assert norm_digits("١٢٣٤") == "1234"
    assert parse_number("٢٬٤٨٥٫٤١ ج.م") == 2485.41
    assert parse_number("1,234.50 EGP") == 1234.5
    assert parse_number("لا يوجد") is None

def test_dates():
    assert parse_date("17/06/2026") == "2026-06-17"
    assert parse_date("٢٠٢٦-٠٦-١٧") == "2026-06-17"
    assert parse_date("17 يونيو 2026") == "2026-06-17"

def test_arabic_text_normalisation():
    assert norm_text("شركة الأمل") == norm_text("شركه الامل")
    assert norm_text("کابل") == norm_text("كابل")      # Persian kaf
    assert norm_invoice_no("inv-9487") == norm_invoice_no("INV 9487")

def test_arithmetic_flags_a_bad_total():
    doc = {"subtotal": 100.0, "tax": 14.0, "total": 130.0, "tax_rate": 14.0,
           "items": [{"qty": 1, "unit_price": 100.0, "amount": 100.0}]}
    issues, pen = check_arithmetic(doc)
    assert any("total" in i for i in issues)
    assert pen["total"] < 1

def test_arithmetic_accepts_a_consistent_invoice():
    doc = {"subtotal": 200.0, "tax": 28.0, "total": 228.0, "tax_rate": 14.0,
           "items": [{"qty": 2, "unit_price": 100.0, "amount": 200.0}]}
    issues, pen = check_arithmetic(doc)
    assert issues == [] and pen == {}

def test_two_pass_agreement_raises_confidence():
    base = {"id": "x", "config": "vlm", "provider": "p", "issues": [], "unreadable": [],
            "fields": {"total": 10.0, "vendor": "شركة النور", "date": "2026-01-02", "subtotal": 9.0,
                       "tax": 1.0, "tax_rate": 11.1, "invoice_number": "INV-1", "currency": "EGP"},
            "confidence": {"total": 0.8, "vendor": 0.8, "date": 0.8, "subtotal": 0.8, "tax": 0.8,
                           "tax_rate": 0.8, "invoice_number": 0.8, "currency": 0.8, "items": 0.9},
            "items": [{"description": "ورق", "qty": 1, "unit_price": 9.0, "amount": 9.0}],
            "latency_s": 1, "tokens_in": 1, "tokens_out": 1}
    same = {**base, "fields": dict(base["fields"]), "items": [dict(base["items"][0])]}
    merged = merge(base, same)
    assert merged["confidence"]["total"] >= 0.99 and merged["review"] == []

def test_disagreement_is_flagged():
    base = {"id": "x", "config": "vlm", "provider": "p", "issues": [], "unreadable": [],
            "fields": {"total": 10.0, "vendor": "شركة النور", "date": "2026-01-02", "subtotal": 9.0,
                       "tax": 1.0, "tax_rate": 11.1, "invoice_number": "INV-1", "currency": "EGP"},
            "confidence": {"total": 0.9, "vendor": 0.9, "date": 0.9, "subtotal": 0.9, "tax": 0.9,
                           "tax_rate": 0.9, "invoice_number": 0.9, "currency": 0.9, "items": 0.9},
            "items": [{"description": "ورق", "qty": 1, "unit_price": 9.0, "amount": 9.0}],
            "latency_s": 1, "tokens_in": 1, "tokens_out": 1}
    other = {**base, "fields": {**base["fields"], "total": 12.0}}
    merged = merge(base, other)
    assert merged["fields"]["total"] == 10.0 and "total" in merged["review"]

def test_unit_repair_does_not_touch_real_words():
    assert repair_description("زيت محرك ٥ رتل") == "زيت محرك ٥ لتر"
    assert repair_description("دقيق فاخر ٢٥ مجك") == "دقيق فاخر ٢٥ كجم"
    assert repair_description("ورق فويل ٥٠ متر") == "ورق فويل ٥٠ متر"
