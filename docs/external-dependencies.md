# External dependencies

The platform runs fully without any external service. Each integration below is **implemented behind an interface,
disabled by default, and has not been tested against the live service** — only against mocked transports. Nothing in
the app reports a successful integration that has not actually happened: an unconfigured provider returns an explicit
"not configured" error (HTTP 424), and no benchmark value is ever shown without approved data.

## 1. Benchmark index data (licensed)

| Provider | Catalog codes | Credential variable | Status |
|---|---|---|---|
| S&P Dow Jones Indices | `SP500` | `SPDJI_API_KEY` | Registered, disabled — needs licence + endpoint |
| MSCI | `MSCI_WORLD`, `MSCI_ACWI`, `MSCI_EM` | `MSCI_API_KEY` | Registered, disabled — needs licence + endpoint |
| Bloomberg | `BBG_US_AGG`, `BBG_GLOBAL_AGG` | `BLOOMBERG_API_KEY` | Registered, disabled — needs licence + endpoint |
| Saudi Exchange (Tadawul) | `TASI` | `TADAWUL_API_KEY` | Registered, disabled — needs licence + endpoint |
| Cash proxies | `USD_CASH_3M`, `SAR_CASH_3M` | — | CSV import of an approved source |
| Approved CSV import | any | — | **Enabled** — works today |

Premium index data is not freely available; Preferred Square must hold the appropriate licence (including
redistribution rights for client presentations) before enabling a provider.

**Working today — approved CSV import** (Benchmark Analysis → Import): columns `date,benchmark_code,level` (one row
per month-end, total-return levels). Lines beginning with `#` are comments. Each upload is validated (dates, gaps,
non-positive or duplicate levels, extreme jumps) and creates a *pending* dataset per benchmark that someone other
than the importer must approve before use. FX rates use `date,base,quote,rate`.

**REST adapter contract** (`services/benchmarks.py::RestApiProvider`), configured in Administration → Data providers:

```json
{"url": "https://<vendor host>/indices/{code}/levels?from={start}&to={end}",
 "auth_header": "Authorization", "auth_prefix": "Bearer ",
 "code_map": {"SP500": "<vendor index id>"}}
```

The response must be JSON `[{"date": ..., "level": ...}]` or `{"data": [...]}`. The key is read from the
environment variable named on the provider; the API refuses secret-like keys inside the stored configuration.
Vendors whose APIs do not match this shape (e.g. Bloomberg B-PIPE/BLPAPI, Data License files) need a small adapter
class registered in `PROVIDER_KINDS` — this has **not** been built because it depends on the licensed product's
actual interface. Until then, export from the vendor terminal and use the CSV import.

## 2. Anthropic API (optional insight wording)

- Variables: `AI_PROVIDER=anthropic`, `ANTHROPIC_API_KEY`, `AI_MODEL` (default `claude-opus-5-5`).
- Also requires an administrator to enable AI **and** to allow client data in Platform & AI settings.
- Uses the official `anthropic` Python SDK with structured JSON output, server-side refusal fallback, and explicit
  handling of `refusal` and `max_tokens` stop reasons. Output numbers are validated against the cited evidence.
- Data sent: the deterministic answer and its evidence for the selected portfolios (figures, labels, holdings names);
  no source documents. Review this against client agreements and your data-processing terms before enabling.
- Tested with a fake client only (`tests/test_insights.py`); **not exercised against the live API**.

## 3. Object storage (optional)

`STORAGE_BACKEND=s3` with `S3_BUCKET` (and `S3_ENDPOINT_URL` for S3-compatible stores) stores the same encrypted
blobs in a bucket. Requires `pip install boto3` in the API/worker image and AWS credentials from the environment or
instance role. **Not tested**; the default `local` backend (a Docker volume) is tested.

## 4. OCR

Tesseract is installed in the API image (English and Arabic). Scanned documents produce lower-confidence values and a
`low_ocr_confidence` exception; they always require human review.

## 5. Single sign-on

Not implemented. Authentication is local (email + password). If the firm requires Entra ID / Okta SSO, add an OIDC
login that issues the same session token; the RBAC and client-isolation layers are independent of how the user signs in.
