"""Adapter for an Arabic-specialist local OCR + a local LLM (Nuqta-Arabic-OCR).

Nuqta is an OCR model, not an extractor: this adapter runs OCR locally to get
the Arabic text layer, then hands the text to whatever text model is configured.
It is wired but not enabled by default - the reference machine has no GPU, so a
4B model is not usable in a request path there. Point OCR_ENDPOINT at a running
server (vLLM / transformers serve) to enable it.
"""
import json, os, time, urllib.request
from .base import Provider, ProviderResult

class NuqtaProvider(Provider):
    name = "nuqta"
    default_model = "nuqta-0.8b"
    price_in_per_m = 0.0
    price_out_per_m = 0.0

    def __init__(self, model="", **kw):
        super().__init__(model, **kw)
        self.endpoint = os.environ.get("OCR_ENDPOINT", "")

    def ocr(self, path):
        if not self.endpoint:
            raise RuntimeError(
                "nuqta provider needs OCR_ENDPOINT (a running Nuqta/vLLM server). "
                "See docs/models.md for how it is served and measured.")
        with open(path, "rb") as f:
            payload = json.dumps({"image_b64": __import__("base64").b64encode(f.read()).decode()}).encode()
        req = urllib.request.Request(self.endpoint, data=payload, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=300) as r:
            return json.loads(r.read())["text"]

    def extract(self, doc_part, prompt, schema):
        raise RuntimeError("nuqta is an OCR provider: use it through the ocr_text/hybrid config, not as an extractor.")
