"""Tesseract Arabic text layer."""
import os, subprocess, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TESSDATA = os.path.join(ROOT, "models", "tessdata")

def ocr_text(path):
    """Return (text, seconds). Rasterises PDFs first so one path serves both inputs."""
    work = path
    tmp = None
    if path.lower().endswith(".pdf"):
        import fitz
        doc = fitz.open(path)
        pix = doc[0].get_pixmap(dpi=200)
        tmp = tempfile.NamedTemporaryFile(suffix=".png", delete=False)
        pix.save(tmp.name); doc.close()
        work = tmp.name
    env = dict(os.environ)
    if os.path.isdir(TESSDATA):        # repo-local data when present, system data in the image otherwise
        env["TESSDATA_PREFIX"] = TESSDATA
    try:
        out = subprocess.run(["tesseract", work, "stdout", "-l", "ara+eng", "--psm", "6"],
                             capture_output=True, text=True, env=env, timeout=120)
        return out.stdout.strip(), 0.0
    finally:
        if tmp: os.unlink(tmp.name)
