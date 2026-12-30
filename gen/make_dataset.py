"""Generate synthetic Egyptian Arabic invoices as HTML + exact ground truth.

Every invoice is generated from parameters, so the ground truth is exact by
construction - nothing here is parsed back out of the rendered page.
"""
import json, random, os, sys
from datetime import date, timedelta

VENDORS = [
    ("شركة النور للتوريدات الغذائية", "القاهرة", "٠١٢٢٣٤٥٦٧٨٩"),
    ("مؤسسة الأمل للتجارة والتوزيع", "الجيزة", "٠١٠٠١٢٣٤٥٦٧"),
    ("سوبر ماركت المدينة", "الإسكندرية", "٠١١٩٨٧٦٥٤٣٢"),
    ("شركة الدلتا للمواد البلاستيكية", "طنطا", "٠١٢٧٧٨٨٩٩٠٠"),
    ("مصنع الحرية للورق", "المحلة الكبرى", "٠١٠٦٥٤٣٢١٠٩"),
    ("شركة النيل للأدوات المكتبية", "القاهرة", "٠١٢٣٤٥٦٧٨٩٠"),
    ("مطبعة السلام", "المنصورة", "٠١٠١١٢٢٣٣٤٤"),
    ("شركة الفتح للتكييف والتبريد", "الزقازيق", "٠١٢٩٩٨٨٧٧٦٦"),
    ("شركة الرحمة للأدوية", "أسوان", "٠١١٤٤٥٥٦٦٧٧"),
    ("شركة الصفا لمواد البناء", "بورسعيد", "٠١٢١٢١٢١٢١٢"),
    ("شركة النخبة للتقنيات الحديثة", "القاهرة الجديدة", "٠١٠٩٨٧٦٥٤٣٢"),
    ("مخبز الرشيدي", "دمياط", "٠١٢٥٥٦٦٧٧٨٨"),
]
ITEMS = [
    ("ورق تصوير A4 رزمة ٥٠٠ ورقة", 85.0, 145.0),
    ("حبر طابعة ليزر أسود", 320.0, 480.0),
    ("كابل كهرباء ٣ مم", 12.5, 25.0),
    ("زيت محرك ٥ لتر", 210.0, 295.0),
    ("أرز مصري ١٠ كجم", 130.0, 180.0),
    ("سكر أبيض ٥ كجم", 45.0, 62.0),
    ("مياه معدنية ١.٥ لتر", 4.0, 7.5),
    ("صابون سائل ٤ لتر", 55.0, 89.0),
    ("لمبة ليد ١٢ وات", 38.0, 65.0),
    ("كرسي مكتب دوار", 950.0, 1450.0),
    ("تونر ليزر متوافق", 240.0, 375.0),
    ("دقيق فاخر ٢٥ كجم", 290.0, 340.0),
    ("ورق فويل ٥٠ متر", 22.0, 39.0),
    ("منظف أرضيات ٣ لتر", 34.0, 52.0),
    ("ماسورة بلاستيك ٢ بوصة", 18.0, 31.5),
    ("شريط لحام كهربائي", 6.0, 12.0),
]
MONTHS_AR = ["يناير","فبراير","مارس","أبريل","مايو","يونيو","يوليو","أغسطس","سبتمبر","أكتوبر","نوفمبر","ديسمبر"]
AR_DIGITS = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")

def ar_digits(s): return s.translate(AR_DIGITS)

def fmt(x, arabic=False, thousands=None):
    thousands = (x >= 1000) if thousands is None else thousands
    s = f"{x:,.2f}" if thousands else f"{x:.2f}"
    return ar_digits(s) if arabic else s

def make_invoice(rng, idx):
    vendor, city, phone = VENDORS[rng.randrange(len(VENDORS))]
    tax_rate = rng.choice([14, 14, 14, 15, 5])
    n_items = rng.randint(2, 6)
    picked = rng.sample(ITEMS, n_items)
    items = []
    for desc, lo, hi in picked:
        qty = rng.choice([1, 1, 2, 2, 3, 4, 5, 6, 8, 10, 12])
        unit = round(rng.uniform(lo, hi), 2)
        amount = round(qty * unit, 2)
        items.append({"description": desc, "qty": qty, "unit_price": unit, "amount": amount})
    subtotal = round(sum(i["amount"] for i in items), 2)
    tax = round(subtotal * tax_rate / 100.0, 2)
    total = round(subtotal + tax, 2)
    d = date(2026, 1, 1) + timedelta(days=rng.randrange(340))
    inv = {
        "id": f"inv_{idx:03d}",
        "invoice_number": f"INV-{rng.randint(1000, 9999)}" if rng.random() < 0.6 else str(rng.randint(10000, 99999)),
        "vendor": vendor,
        "vendor_city": city,
        "vendor_phone": phone,
        "date": d.isoformat(),
        "currency": "EGP",
        "items": items,
        "subtotal": subtotal,
        "tax_rate": tax_rate,
        "tax": tax,
        "total": total,
    }
    return inv

def date_display(rng, iso):
    y, m, dd = iso.split("-")
    style = rng.randrange(4)
    if style == 0: return f"{dd}/{m}/{y}"
    if style == 1: return f"{y}-{m}-{dd}"
    if style == 2: return f"{int(dd)} {MONTHS_AR[int(m)-1]} {y}"
    return ar_digits(f"{dd}/{m}/{y}")

def render_html(inv, rng):
    arabic_digits = rng.random() < 0.35
    disp = lambda x: fmt(x, arabic_digits)
    rows = ""
    for i, it in enumerate(inv["items"], 1):
        qty = ar_digits(str(it["qty"])) if arabic_digits else str(it["qty"])
        rows += f"""<tr><td class="c">{ar_digits(str(i)) if arabic_digits else i}</td><td class="d">{it['description']}</td>
        <td class="n">{qty}</td><td class="n">{disp(it['unit_price'])}</td><td class="n">{disp(it['amount'])}</td></tr>"""
    accent = rng.choice(["#1f3b73", "#0b6b4f", "#7a1f2b", "#333333"])
    title = rng.choice(["فاتورة ضريبية", "فاتورة مبيعات", "فاتورة"])
    return f"""<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8">
<style>
@page {{ size: A4; margin: 14mm; }}
body {{ font-family: "Noto Naskh Arabic","Noto Sans Arabic",serif; direction: rtl; color:#111; font-size:12.5pt; }}
.hdr {{ display:flex; justify-content:space-between; align-items:flex-start; border-bottom:3px solid {accent}; padding-bottom:8px; }}
.v {{ font-size:17pt; font-weight:700; color:{accent}; }}
.meta {{ font-size:11pt; line-height:1.7; text-align:left; direction:rtl; }}
h1 {{ font-size:15pt; margin:14px 0 6px; color:{accent}; }}
table {{ width:100%; border-collapse:collapse; margin-top:10px; font-size:11.5pt; }}
th {{ background:{accent}; color:#fff; padding:6px; font-weight:700; }}
td {{ border-bottom:1px solid #ccc; padding:6px; }}
td.n {{ text-align:left; font-variant-numeric: tabular-nums; white-space:nowrap; }}
td.c {{ text-align:center; }}
td.d {{ text-align:right; }}
.tot {{ margin-top:14px; width:55%; margin-right:auto; }}
.tot td {{ border:none; padding:4px 6px; }}
.tot .lbl {{ text-align:right; color:#333; }}
.tot .val {{ text-align:left; font-variant-numeric: tabular-nums; }}
.grand td {{ border-top:2px solid {accent}; font-weight:700; font-size:13pt; }}
.foot {{ margin-top:22px; font-size:10pt; color:#555; border-top:1px dashed #999; padding-top:8px; }}
</style></head><body>
<div class="hdr">
  <div><div class="v">{inv['vendor']}</div>
    <div style="font-size:10.5pt;color:#444">{inv['vendor_city']} — ت: {inv['vendor_phone']}<br>س.ت: {rng.randint(10000,99999)} — بطاقة ضريبية: {rng.randint(100,999)}-{rng.randint(100,999)}-{rng.randint(100,999)}</div></div>
  <div class="meta"><b>{title}</b><br>رقم الفاتورة: <b>{inv['invoice_number']}</b><br>التاريخ: {date_display(rng, inv['date'])}<br>العملة: جنيه مصري</div>
</div>
<h1>تفاصيل الأصناف</h1>
<table><thead><tr><th style="width:6%">م</th><th>البيان</th><th style="width:10%">الكمية</th><th style="width:16%">سعر الوحدة</th><th style="width:16%">الإجمالي</th></tr></thead>
<tbody>{rows}</tbody></table>
<table class="tot">
  <tr><td class="lbl">المجموع الفرعي</td><td class="val">{disp(inv['subtotal'])}</td></tr>
  <tr><td class="lbl">ضريبة القيمة المضافة ({ar_digits(str(inv['tax_rate'])) if arabic_digits else inv['tax_rate']}%)</td><td class="val">{disp(inv['tax'])}</td></tr>
  <tr class="grand"><td class="lbl">الإجمالي المستحق</td><td class="val">{disp(inv['total'])} ج.م</td></tr>
</table>
<div class="foot">شكراً لتعاملكم معنا. هذه الفاتورة صادرة إلكترونياً ولا تحتاج إلى توقيع.</div>
</body></html>"""

def main(n=100, seed=20261230, outdir="data/raw"):
    os.makedirs(outdir, exist_ok=True)
    rng = random.Random(seed)
    gt = []
    # class mix: 34 clean digital PDF, 33 phone photo, 33 degraded scan
    classes = ["clean"] * 34 + ["photo"] * 33 + ["scan"] * 33
    rng.shuffle(classes)
    for i in range(n):
        inv = make_invoice(rng, i)
        inv["class"] = classes[i]
        html = render_html(inv, rng)
        with open(os.path.join(outdir, f"{inv['id']}.html"), "w", encoding="utf-8") as f:
            f.write(html)
        gt.append(inv)
    with open("data/ground_truth.jsonl", "w", encoding="utf-8") as f:
        for inv in gt:
            f.write(json.dumps(inv, ensure_ascii=False) + "\n")
    print(f"wrote {n} invoices to {outdir}; ground truth data/ground_truth.jsonl")

if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 100)
