"""Image preparation for the second pass: upscale so small Arabic text survives."""
import os, tempfile
from PIL import Image

def upscale(path, factor=2.0):
    """Return a path to an upscaled copy. PDFs are rasterised at 200 dpi first."""
    if path.lower().endswith(".pdf"):
        import fitz
        doc = fitz.open(path)
        pix = doc[0].get_pixmap(dpi=200)
        tmp = tempfile.NamedTemporaryFile(suffix=".png", delete=False)
        pix.save(tmp.name); doc.close()
        src = tmp.name
    else:
        src = path
    img = Image.open(src).convert("RGB")
    w, h = img.size
    img = img.resize((int(w * factor), int(h * factor)), Image.LANCZOS)
    out = tempfile.NamedTemporaryFile(suffix=".png", delete=False)
    img.save(out.name)
    if src != path: os.unlink(src)
    return out.name
