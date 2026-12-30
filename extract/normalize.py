"""Value normalisation used by both the pipeline and the scorer."""
import re, unicodedata

AR_DIGITS = {ord(c): str(i) for i, c in enumerate("٠١٢٣٤٥٦٧٨٩")}
FA_DIGITS = {ord(c): str(i) for i, c in enumerate("۰۱۲۳۴۵۶۷۸۹")}

def norm_digits(s):
    if s is None: return None
    return str(s).translate(AR_DIGITS).translate(FA_DIGITS)

def parse_number(v):
    """'2,485.41 ج.م' / '٢٤٨٥٫٤١' -> 2485.41 ; None when not a number."""
    if v is None: return None
    if isinstance(v, (int, float)): return float(v)
    s = norm_digits(str(v)).strip()
    s = s.replace("٫", ".").replace("٬", "").replace(",", "").replace(" ", "")
    s = s.replace("ج.م", "").replace("جنيه", "").replace("EGP", "").replace("LE", "")
    s = s.replace("٪", "").replace("%", "")
    m = re.search(r"-?\d+(?:\.\d+)?", s)
    return float(m.group(0)) if m else None

MONTHS = {"يناير":1,"فبراير":2,"مارس":3,"أبريل":4,"ابريل":4,"مايو":5,"يونيو":6,"يوليو":7,
          "أغسطس":8,"اغسطس":8,"سبتمبر":9,"أكتوبر":10,"اكتوبر":10,"نوفمبر":11,"ديسمبر":12}

def parse_date(v):
    if v is None: return None
    s = norm_digits(str(v)).strip()
    m = re.search(r"(\d{4})-(\d{1,2})-(\d{1,2})", s)
    if m: return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    m = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", s)          # d/m/Y (Egypt)
    if m: return f"{int(m.group(3)):04d}-{int(m.group(2)):02d}-{int(m.group(1)):02d}"
    m = re.search(r"(\d{1,2})\s*([\u0600-\u06FF]+)\s*(\d{4})", s)
    if m and m.group(2) in MONTHS:
        return f"{int(m.group(3)):04d}-{MONTHS[m.group(2)]:02d}-{int(m.group(1)):02d}"
    return None

def norm_text(v):
    """Arabic-aware comparison key: unify alef/yaa/taa-marbuta, drop diacritics,
    tatweel and punctuation, collapse whitespace, lowercase latin."""
    if v is None: return None
    s = norm_digits(str(v))
    s = unicodedata.normalize("NFKC", s)
    s = re.sub(r"[\u064B-\u0652\u0670\u0640]", "", s)   # harakat + tatweel
    s = s.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ٱ", "ا")
    s = s.replace("ى", "ي").replace("ئ", "ي").replace("ؤ", "و").replace("ة", "ه")
    s = s.replace("\u06cc", "ي").replace("\u06a9", "ك").replace("\u06be", "ه")  # Persian yeh/kaf
    s = s.replace("\u200c", " ").replace("\u200f", "").replace("\u200e", "")  # ZWNJ / bidi marks
    s = re.sub(r"[^\w\u0600-\u06FF\.]+", " ", s)
    return re.sub(r"\s+", " ", s).strip().lower()

def norm_invoice_no(v):
    if v is None: return None
    s = norm_digits(str(v)).upper()
    s = re.sub(r"[^A-Z0-9]", "", s)
    return s or None

def money_eq(a, b, tol=0.011):
    a, b = parse_number(a), parse_number(b)
    if a is None or b is None: return False
    return abs(a - b) <= tol
