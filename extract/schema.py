"""Response schema and prompt for the extraction model."""

CONF_FIELDS = ["invoice_number", "vendor", "date", "currency", "items", "subtotal", "tax_rate", "tax", "total"]

def _num(): return {"type": "number", "nullable": True}

RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "invoice_number": {"type": "string", "nullable": True},
        "vendor": {"type": "string", "nullable": True},
        "date": {"type": "string", "nullable": True},
        "currency": {"type": "string", "nullable": True},
        "items": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "description": {"type": "string"},
                "qty": _num(), "unit_price": _num(), "amount": _num(),
            },
            "required": ["description"],
        }},
        "subtotal": _num(), "tax_rate": _num(), "tax": _num(), "total": _num(),
        "confidence": {"type": "object", "properties": {f: {"type": "number"} for f in CONF_FIELDS}},
        "unreadable": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["items", "confidence"],
}

PROMPT = """You are an invoice data extractor. The attached document is an Arabic invoice (right-to-left).

Transcribe exactly what is printed. Do not compute, correct, or normalise arithmetic - if the
printed total looks wrong, transcribe the printed total anyway.

Rules:
- Digits may be Arabic-Indic (٠١٢٣٤٥٦٧٨٩). Always return Western digits (0-9).
- Numbers: plain JSON numbers, no thousands separators, no currency symbols, dot as decimal mark.
- invoice_number: as printed, including any prefix (e.g. INV-9487).
- vendor: the seller's name exactly as printed.
- date: the invoice date as YYYY-MM-DD.
- currency: ISO code (EGP for Egyptian pound, SAR, AED, USD ...).
- items: one entry per printed line item, in printed order. description is the printed item text.
  qty, unit_price and amount are the printed numbers for that row.
- subtotal, tax_rate (the percentage number, e.g. 14), tax, total: the printed totals.
- If a value is not present or not legible, return null for it and put its field name in
  "unreadable". Never guess a number.
- confidence: for every field above, a number from 0 to 1 = your probability that the value you
  returned is exactly what is printed. Use 0 when the field is null. Be honest: 0.6 means
  "probably right", 0.99 means "clearly legible".
Return only JSON matching the schema."""
