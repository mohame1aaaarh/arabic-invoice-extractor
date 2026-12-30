"""Provider registry: the only place that knows which models exist."""
import os
from .base import Provider
from .gemini_provider import GeminiProvider
from .nuqta_provider import NuqtaProvider

REGISTRY = {
    "gemini": GeminiProvider,
    "nuqta": NuqtaProvider,
}

DEFAULT_SPEC = os.environ.get("EXTRACT_PROVIDER", "gemini:gemini-flash-lite-latest")

def get_provider(spec: str = None) -> Provider:
    """'gemini:gemini-pro-latest' / 'nuqta:nuqta-0.8b' -> adapter instance."""
    spec = spec or DEFAULT_SPEC
    name, _, model = spec.partition(":")
    if name not in REGISTRY:
        raise ValueError(f"unknown provider '{name}'; known: {sorted(REGISTRY)}")
    return REGISTRY[name](model)
