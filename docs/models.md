# Model comparison

The model is a plugin. Everything below was measured on the same 100-invoice
reference set with the same pipeline (`config=vlm`), so the only variable is the
model. Costs use the provider's published standard-tier prices in December 2026.

## What was measured

| provider spec | status | whole invoice | total | subtotal | item amounts | item text | p95 latency | cost / invoice |
|---|---|---|---|---|---|---|---|---|
| `gemini:gemini-flash-lite-latest` | measured, 100 docs | **79%** | 93% | 89% | 87% | 65% | 16.5 s* | $0.0015 |
| Tesseract `ara` text layer → same model (`config=ocr_text`) | measured, 90 docs | 1% | 16% | 46% | 27% | 4% | 30.5 s | $0.0015 |
| Flash-Lite, two passes with agreement (`config=vlm_2pass`) | measured, 37 docs | 81% | 87% | 87% | 87% | 73% | 99.7 s* | $0.0031 |

\* The two-pass row is a partial run: it stopped at 37 of 100 documents when the free
key hit its daily quota, so compare it against single-pass on the same 37 documents
(78.4% whole invoice, 91.9% total, 70.3% item text). Two passes bought +2.7 points of
whole-invoice accuracy and cost double - and it made the `total` field worse (86.5% vs
91.9%), which is why the shipped default is single pass (`EXTRACT_CONFIG=vlm`) and the
two-pass mode stays available but off.

\* p95 here is inflated by free-tier rate limiting: requests were throttled with
HTTP 429 and retried. Single calls on an unthrottled key run 2-4 s.

## What could not be measured here, and why

| option | what happened | what it needs to run |
|---|---|---|
| `gemini:gemini-2.5-pro` | HTTP 404, "no longer available to new users" | retired by Google for new keys |
| `gemini:gemini-pro-latest`, `gemini:gemini-3.1-pro-preview` | HTTP 429 quota exceeded on the first call | a billing-enabled Google project (Pro models are not in the free tier) |
| `gemini:gemini-3.8-flash` | request hung past 90 s, twice, on the same key that answers Flash-Lite in 1-4 s | a key with headroom, or retry policy with a long budget |
| `nuqta:nuqta-0.8b` (Nuqta-Arabic-OCR, Apache-2.0) | adapter wired, not benchmarked | GPU or many CPU cores: the 4B variant is not usable in a request path on 4 vCPU; the 0.8B variant needs serving behind `OCR_ENDPOINT` first |
| Azure Document Intelligence / AWS Textract | not benchmarked | an account and key; the adapter slot is the same one Nuqta uses |

## Recommendation by document type

| situation | pick | why |
|---|---|---|
| clean digital PDFs, high volume | Flash-Lite, `config=vlm` | 100% whole-invoice on clean PDFs at $0.0015/doc |
| phone photos | Flash-Lite, `config=vlm` | 94% whole-invoice on the photo class; the measured second pass costs double for +2.7 points and loses accuracy on the total |
| bad scans / photocopies | Flash-Lite + human review of flagged fields | 42% whole-invoice: the numbers are still worth having, but the review list is the product here |
| no cloud allowed | Nuqta (or any local OCR) via `config=ocr_text` + a local LLM | the interface is provider-agnostic; expect to spend the difference in hardware |
| accuracy above all, budget secondary | a Pro-class model once billing is enabled | the adapter is one line: `EXTRACT_PROVIDER=gemini:gemini-pro-latest` |

## Adding a provider

Implement three methods in `extract/providers/`, then register it:

```python
from .base import Provider, ProviderResult

class MyProvider(Provider):
    name = "mine"
    default_model = "my-model-v1"
    price_in_per_m, price_out_per_m = 0.5, 1.5

    def document_part(self, path):
        return {"kind": "document", "path": path}

    def extract(self, parts, prompt, schema):
        ...  # call your API, return ProviderResult(json=..., tokens_in=..., tokens_out=...)
```

```python
REGISTRY["mine"] = MyProvider          # extract/providers/registry.py
```

Nothing else changes: the pipeline, the eval harness and the API all take
`EXTRACT_PROVIDER=mine:my-model-v1`.
