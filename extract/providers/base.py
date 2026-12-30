"""One interface every model adapter implements.

The pipeline never knows which vendor answered: it hands over a document part,
a prompt and a JSON schema, and gets back a dict plus usage. Swapping models is
a config string, not a code change.
"""
from dataclasses import dataclass, field
from typing import Any

@dataclass
class ProviderResult:
    json: dict
    latency_s: float
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    raw_text: str = ""
    meta: dict = field(default_factory=dict)

class Provider:
    """Base adapter. Subclasses set name/model/price and implement extract()."""
    name = "base"
    price_in_per_m = 0.0    # USD per 1M input tokens
    price_out_per_m = 0.0   # USD per 1M output tokens

    def __init__(self, model: str = "", **kwargs):
        self.model = model or getattr(self, "default_model", "")
        self.kwargs = kwargs

    @property
    def spec(self) -> str:
        return f"{self.name}:{self.model}"

    def cost(self, tokens_in: int, tokens_out: int) -> float:
        return round(tokens_in / 1e6 * self.price_in_per_m + tokens_out / 1e6 * self.price_out_per_m, 6)

    def document_part(self, path: str) -> Any:
        """Provider-specific encoding of the input document."""
        raise NotImplementedError

    def extract(self, parts: list, prompt: str, schema: dict) -> ProviderResult:
        """parts: neutral list of {"kind":"document","path":...} / {"kind":"text","text":...}."""
        raise NotImplementedError
