"""Render invoice HTML to PDF (clean) or to degraded phone-photo / scan images."""
import json, os, random, subprocess, sys
from PIL import Image, ImageFilter, ImageEnhance, ImageDraw
import fitz  # pymupdf

CHROME = "/usr/bin/google-chrome"

def html_to_pdf(html_path, pdf_path):
    subprocess.run([CHROME, "--headless=new", "--no-sandbox", "--disable-gpu",
                    "--no-pdf-header-footer", "--run-all-compositor-stages-before-draw",
                    "--virtual-time-budget=3000",
                    f"--print-to-pdf={pdf_path}", "file://" + os.path.abspath(html_path)],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

def pdf_to_img(pdf_path, dpi):
    doc = fitz.open(pdf_path)
    page = doc[0]
    pix = page.get_pixmap(dpi=dpi)
    img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    doc.close()
    return img

def _persp_coeffs(w, h, jitter):
    """Coefficients mapping the output quad back to the source rectangle."""
    dx = [jitter[0], jitter[1], jitter[2], jitter[3]]
    src = [(0, 0), (w, 0), (w, h), (0, h)]
    dst = [(0 + dx[0], 0 + dx[1]), (w - dx[1], 0 + dx[0]),
           (w - dx[2], h - dx[3]), (0 + dx[3], h - dx[2])]
    A, B = [], []
    for (x, y), (u, v) in zip(dst, src):
        A.append([x, y, 1, 0, 0, 0, -u * x, -u * y]); B.append(u)
        A.append([0, 0, 0, x, y, 1, -v * x, -v * y]); B.append(v)
    # solve 8x8 linear system with plain Gaussian elimination
    n = 8
    M = [row[:] + [B[i]] for i, row in enumerate(A)]
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(M[r][c])); M[c], M[p] = M[p], M[c]
        pv = M[c][c] or 1e-9
        for r in range(n):
            if r != c:
                f = M[r][c] / pv
                for k in range(c, n + 1): M[r][k] -= f * M[c][k]
    return [M[i][n] / (M[i][i] or 1e-9) for i in range(n)]

def photo_degrade(img, rng):
    img = img.convert("RGB")
    w, h = img.size
    # mild perspective, as if held by hand
    j = rng.randint(6, 26)
    coeffs = _persp_coeffs(w, h, (j, rng.randint(4, 20), rng.randint(6, 30), rng.randint(4, 18)))
    img = img.transform((w, h), Image.PERSPECTIVE, coeffs, Image.BICUBIC, fillcolor=(250, 250, 248))
    img = img.rotate(rng.uniform(-2.5, 2.5), expand=True, fillcolor=(250, 250, 248), resample=Image.BICUBIC)
    # uneven lighting: soft radial bright spot + corner shadow
    w, h = img.size
    grad = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(grad)
    cx, cy = rng.randint(int(w*0.2), int(w*0.8)), rng.randint(int(h*0.2), int(h*0.7))
    r = int(max(w, h) * rng.uniform(0.7, 1.1))
    for i in range(24, 0, -1):
        d.ellipse([cx - r*i/24, cy - r*i/24, cx + r*i/24, cy + r*i/24], fill=int(255*(1 - i/28)))
    grad = grad.filter(ImageFilter.GaussianBlur(60))
    shadow = ImageEnhance.Brightness(img).enhance(0.55)
    img = Image.composite(img, shadow, grad)
    img = ImageEnhance.Brightness(img).enhance(rng.uniform(0.95, 1.1))
    img = ImageEnhance.Color(img).enhance(rng.uniform(0.85, 1.05))
    img = img.filter(ImageFilter.GaussianBlur(rng.uniform(0.4, 1.2)))
    import numpy as np
    arr = np.asarray(img).astype(np.int16)
    sigma = rng.uniform(3, 8)
    noise = np.random.default_rng(rng.randrange(1 << 30)).normal(0, sigma, arr.shape)
    img = Image.fromarray(np.clip(arr + noise, 0, 255).astype(np.uint8))
    return img

def scan_degrade(img, rng):
    img = img.convert("L")
    w, h = img.size
    j = rng.randint(3, 12)
    coeffs = _persp_coeffs(w, h, (j, rng.randint(2, 8), rng.randint(3, 12), rng.randint(2, 8)))
    img = img.transform((w, h), Image.PERSPECTIVE, coeffs, Image.BICUBIC, fillcolor=245)
    img = img.rotate(rng.uniform(-1.2, 1.2), expand=True, fillcolor=245, resample=Image.BICUBIC)
    img = img.filter(ImageFilter.GaussianBlur(rng.uniform(0.8, 1.8)))
    img = ImageEnhance.Contrast(img).enhance(rng.uniform(0.55, 0.8))
    img = ImageEnhance.Brightness(img).enhance(rng.uniform(1.0, 1.18))
    # speckle + fold line
    d = ImageDraw.Draw(img)
    for _ in range(rng.randint(150, 600)):
        x, y = rng.randrange(img.width), rng.randrange(img.height)
        d.point((x, y), fill=rng.randint(0, 90))
    if rng.random() < 0.4:
        y = rng.randint(int(img.height*0.3), int(img.height*0.8))
        d.line([(0, y), (img.width, y + rng.randint(-6, 6))], fill=rng.randint(120, 170), width=rng.randint(1, 3))
    return img

def main(start=0, end=None):
    gt = [json.loads(l) for l in open("data/ground_truth.jsonl", encoding="utf-8")]
    rng = random.Random(7)
    os.makedirs("data/pdf", exist_ok=True); os.makedirs("data/images", exist_ok=True)
    for inv in gt[start:end]:
        html = f"data/raw/{inv['id']}.html"
        pdf = f"data/pdf/{inv['id']}.pdf"
        html_to_pdf(html, pdf)
        cls = inv["class"]
        if cls == "clean":
            inv["file"] = pdf
        elif cls == "photo":
            img = photo_degrade(pdf_to_img(pdf, 150), rng)
            inv["file"] = f"data/images/{inv['id']}.jpg"
            img.save(inv["file"], quality=rng.randint(55, 75))
        else:
            img = scan_degrade(pdf_to_img(pdf, 100), rng)
            inv["file"] = f"data/images/{inv['id']}.jpg"
            img.save(inv["file"], quality=rng.randint(22, 40))
    with open("data/ground_truth.jsonl", "w", encoding="utf-8") as f:
        for inv in gt:
            f.write(json.dumps(inv, ensure_ascii=False) + "\n")
    print("rendered", len(gt[start:end]))

if __name__ == "__main__":
    a = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    b = int(sys.argv[2]) if len(sys.argv) > 2 else None
    main(a, b)
