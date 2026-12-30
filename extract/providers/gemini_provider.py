"""Gemini adapter. Any Gemini model works: the model id is the only variable."""
import time
from .base import Provider, ProviderResult
from .. import gemini

PRICES = {  # USD per 1M tokens (Google AI Studio standard tier, Dec 2026)
    "flash-lite": (0.30, 2.50),
    "flash": (0.30, 2.50),
    "pro": (1.25, 10.00),
}

class GeminiProvider(Provider):
    name = "gemini"
    default_model = "gemini-flash-lite-latest"

    def __init__(self, model="", **kw):
        super().__init__(model, **kw)
        tier = "pro" if "pro" in self.model else ("flash-lite" if "lite" in self.model else "flash")
        self.price_in_per_m, self.price_out_per_m = PRICES[tier]

    def document_part(self, path):
        return {"kind": "document", "path": path}

    def extract(self, parts, prompt, schema):
        t0 = time.time()
        wire = []
        for part in parts:
            if part["kind"] == "document":
                wire.append(gemini.file_part(part["path"]))
            else:
                wire.append({"text": part["text"]})
        wire.append({"text": prompt})
        out = gemini.generate(wire, schema=schema, model=self.model,
                              temperature=self.kwargs.get("temperature", 0.0))
        return ProviderResult(
            json=out["json"], latency_s=time.time() - t0,
            tokens_in=out["tokens_in"], tokens_out=out["tokens_out"],
            cost_usd=self.cost(out["tokens_in"], out["tokens_out"]),
            meta={"model": self.model},
        )
