# Arabic invoice extraction — a system around whatever model you have

Most Arabic invoice tools are a prompt wrapped around one model. This is the
other half: a system that takes **any** vision or OCR model, plugs it in behind
one interface, and makes its output trustworthy enough to put a number in a
ledger — fixed JSON schema, arithmetic validation, a confidence score per field,
an explicit list of fields a human must check, and an evaluation harness that
produces the numbers below instead of adjectives.

Swap the model with one config line (`EXTRACT_PROVIDER=gemini:gemini-pro-latest`).
Nothing in the pipeline knows which vendor answered.

## Measured results

100 Egyptian Arabic invoices, exact ground truth, one run, one command
(`python eval/run_eval.py --config vlm`):

| whole invoice correct | clean digital PDF | phone photo | bad scan | overall |
|---|---|---|---|---|
| | **100%** | **94%** | **42%** | **79%** |

| field | accuracy | field | accuracy |
|---|---|---|---|
| invoice number | 99% | subtotal | 89% |
| vendor | 99% | tax | 90% |
| date | 94% | total | 93% |
| currency | 100% | tax rate | 98% |
| item count | 100% | item amounts | 87% |
| item quantities | 89% | item text | 65% |

- **Latency**: 2-4 s per document on an unthrottled key (mean 7.7 s / p95 16.5 s in the
  recorded run, inflated by free-tier rate limiting and retries).
- **Cost**: $0.0015 per invoice on Flash-Lite ($0.30 / $2.50 per 1M tokens).
- **Unsafe-field handoff**: of the fields the system flags for review, 70% were
  actually wrong, and it caught 59% of all wrong fields. When it says "check this",
  it is usually right to say so.
- **Model comparison** (Flash-Lite vs a Tesseract-Arabic text pipeline, and what each
  alternative needs to run): [docs/models.md](docs/models.md).

## What the system adds on top of the model

1. **Provider interface** (`extract/providers/`) — one adapter per vendor, chosen by
   config. Gemini and a local Nuqta OCR adapter ship wired.
2. **Fixed, versioned schema** (`schema_version: "1.0"`) — line items, subtotal, tax
   rate, tax, total, date, vendor, currency.
3. **Arithmetic validation** (`extract/validate.py`) — items must sum to the subtotal,
   the printed tax rate must reproduce the printed tax, subtotal + tax must equal the
   total. A failed check lowers the confidence of the fields involved instead of
   silently "fixing" a number.
4. **Per-field confidence + review list** — every field carries a 0..1 score; anything
   under the threshold (or contradicted by arithmetic) is returned in `review`.
5. **Deterministic repairs** (`extract/postprocess.py`) — Arabic OCR transposes short
   unit words (لتر → رتل, كجم → مجك). Repairing them against a closed unit vocabulary
   moved item text from 53% to 65% overall and 50% → 85% on clean PDFs, without a
   bigger model.
6. **Two-pass agreement** (`config=vlm_2pass`) — read the document twice, second time
   upscaled; agreement raises confidence, disagreement flags the field. Measured on the
   same 37 documents: whole-invoice 81.1% vs 78.4% single pass, item text 73.0% vs 70.3%,
   but the `total` field got *worse* (86.5% vs 91.9%) and the cost doubled. It ships
   available and off; the default is single pass.
7. **Evaluation harness** — dataset generator, ground truth, scorer, per-class
   breakdown, CI gate. This is what makes the numbers above reproducible.

A text-layer-only pipeline (Tesseract Arabic → LLM) scored **1%** whole-invoice on the
same set: Arabic RTL tables break the text layer. That negative result is committed in
`eval/results/ocr_text.metrics.json`, because knowing which approach fails is part of
the engineering.

## Run it

```bash
docker compose up --build          # needs GEMINI_API_KEY (or another provider's key)
```

```bash
# sync
curl -F "file=@invoice.pdf" http://localhost:8000/v1/extract

# async: submit, poll, or pass a webhook
curl -F "file=@photo.jpg" -F "webhook_url=https://example.com/hook" http://localhost:8000/v1/jobs
curl http://localhost:8000/v1/jobs/<job_id>
```

- Demo page: `http://localhost:8000/`
- OpenAPI docs: `http://localhost:8000/docs`
- JSON schema: `http://localhost:8000/v1/schema`
- Metrics: `http://localhost:8000/metrics`

Response shape:

```json
{
  "schema_version": "1.0",
  "status": "needs_review",
  "fields": {"invoice_number": "INV-8045", "vendor": "مصنع الحرية للورق",
             "date": "2026-07-24", "currency": "EGP",
             "subtotal": 1894.59, "tax_rate": 15, "tax": 284.19, "total": 2178.78},
  "items": [{"description": "ورق تصوير A4 رزمة 500 ورقة", "qty": 3, "unit_price": 145.0, "amount": 435.0}],
  "confidence": {"total": 0.99, "date": 0.55},
  "review": ["date"],
  "issues": [],
  "meta": {"provider": "gemini:gemini-flash-lite-latest", "mode": "vlm_2pass",
           "latency_s": 3.87, "cost_usd": 0.0017}
}
```

## Plug it into anything

**MCP server** — any agent or assistant can call it as a tool:

```bash
MCP_HTTP_URL=http://localhost:8000 python mcp_server.py     # speaks JSON-RPC over stdio
```

```json
{"mcpServers": {"invoices": {"command": "python",
  "args": ["/app/mcp_server.py"], "env": {"MCP_HTTP_URL": "http://localhost:8000"}}}}
```

**REST** — `POST /v1/extract` (sync), `POST /v1/jobs` (async + `webhook_url`),
`GET /v1/jobs/{id}`. Multipart upload, PDF/JPG/PNG, 15 MB default.

## Batches — the way it is actually used

A shop or an accountant does not have one invoice, they have three hundred a month.
`POST /v1/batches` takes many files at once and returns immediately:

```bash
curl -F "files=@a.pdf" -F "files=@b.jpg" -F "files=@c.pdf" http://localhost:8000/v1/batches
curl http://localhost:8000/v1/batches/<batch_id>                 # progress + combined table
curl -OJ http://localhost:8000/v1/batches/<batch_id>/export.xlsx # invoices sheet + line_items sheet
curl -OJ http://localhost:8000/v1/batches/<batch_id>/export.csv
```

- **One table, sorted by risk**: one row per invoice with status (`done` / `error`),
  invoice number, vendor, total, and how many fields need a human look. The invoices
  with the most review flags sort to the top, so the operator starts where the risk is.
- **Partial failure never sinks the batch**: one unreadable file becomes an `error` row.
- **Resumable**: every finished item is committed to SQLite as it lands. A refresh,
  a dropped connection or a service restart does not redo finished work;
  `POST /v1/batches/{id}/resume` picks up what is left.
- **Bounded pool**: `BATCH_WORKERS` (default 3) is the concurrency; it is config, not a
  constant. The provider adapter retries 429/5xx with exponential backoff.

Measured on this key: single-document latency 2-4 s when the key is not throttled, and
the free AI Studio key throttles hard above roughly 3 concurrent requests — at 8 in
flight, requests were answered with HTTP 429 and had to be retried, which is why the
shipped default is 3 and not 16. Raise `BATCH_WORKERS` on a paid key; the pipeline
does not change.

## Configuration

Every knob is an environment variable; there are no host-specific paths.

| variable | default | meaning |
|---|---|---|
| `EXTRACT_PROVIDER` | `gemini:gemini-flash-lite-latest` | `provider:model`, see [docs/models.md](docs/models.md) |
| `EXTRACT_CONFIG` | `vlm_2pass` | `vlm`, `vlm_2pass`, `ocr_text`, `hybrid` |
| `REVIEW_THRESHOLD` | `0.75` | below this confidence a field is returned for review |
| `GEMINI_API_KEY` / `GEMINI_KEY_FILE` | — | key from env, or a file path |
| `STORAGE_DIR` | `/data` | job database and uploads |
| `MAX_UPLOAD_MB` | `15` | upload limit |
| `JOB_WORKERS` | `2` | async workers |
| `OCR_ENDPOINT` | — | local OCR server for the `nuqta` provider |

## The reference set — what it is, and what it is not

`gen/make_dataset.py` renders 100 invoices from parameters: 34 clean digital PDFs,
33 phone photos (perspective, uneven light, blur, JPEG), 33 harsh scans (100 dpi,
heavy JPEG, low contrast, speckle). Ground truth is generated **with** the invoice,
not parsed back out of it, so it is exact.

It is **not** a sample of real invoices. It is one template family with varying
vendors, items, tax rates, digit styles (Western and Arabic-Indic) and date formats,
rendered at three quality levels. Real invoices bring layouts, stamps, handwriting,
logos, multi-page tables and dialects this set does not contain. Treat 79% as an
honest ceiling for *this* distribution and a floor for what the review list has to
carry on real documents.

Reproduce:

```bash
python gen/make_dataset.py 100      # invoices + ground truth
python gen/render.py 0 100          # PDFs, photos, scans
python eval/run_eval.py --config vlm --provider gemini:gemini-flash-lite-latest
python eval/gate.py                 # CI gate: refuses a regression
```

## Repo layout

```
app/            FastAPI service (sync, async, webhook, schema, metrics page)
extract/        pipeline, providers/, normalize, validate, merge, postprocess, ocr
eval/           scorer, runner, CI gate, committed predictions + metrics
gen/            invoice generator and renderer
tests/          14 tests: units, merge, repairs, API contract
docs/models.md  measured model comparison + recommendation table
mcp_server.py   MCP tool server
```

## Limitations, stated plainly

- Arabic item *text* is the weak field (65%): the model transposes letter clusters on
  low-quality scans. Numbers are far stronger than text, which is why the review list
  matters.
- Bad scans are genuinely unreliable (42% whole invoice); the system's value there is
  telling you which fields to check, not pretending.
- The eval measures against synthetic renders; a real-invoice benchmark is the next
  honest step.
- No fine-tuning, by design: this is the layer above the model.

## باختصار

المشروع مش موديل، هو السيستم اللي حواليه: أي موديل يتركب في سطر واحد، ومخرجه JSON ثابت
مع تحقق حسابي ودرجة ثقة لكل حقل وقائمة بالحقول اللي محتاجة مراجعة، وكل الأرقام فوق
مقاسة على ١٠٠ فاتورة عربية — مش تقديرات.
