# Architecture

```
Browser ──HTTPS──▶ web (Next.js, App Router)  ──/api/* rewrite──▶ api (FastAPI)
                                                                   │  SQLAlchemy 2 ──▶ PostgreSQL 16 (Alembic migrations)
                                                                   │  Fernet ──▶ encrypted file storage (local volume or S3)
                                                                   └─ enqueue ──▶ Redis ──▶ worker (Celery)  ◀── beat (schedules, retention)
Optional, off by default: Anthropic API (insight wording) · licensed index-data REST APIs
```

The browser never talks to the API host directly: Next.js proxies `/api/*`, so there is no CORS exposure and the
bearer token (kept in `sessionStorage`, cleared on tab close) is sent as a header. File downloads use `fetch` + blob.

## Back end (`backend/app`)

| Module | Responsibility |
|---|---|
| `main.py` | App, CORS, security headers, generic 500 handler (no stack traces to clients), `/health` |
| `security.py` | JWT (HS256), bcrypt, lockout, permission matrix, `require(permission)`, client-isolation helpers |
| `routers/auth_admin.py` | Login, users, permissions, settings, audit log, jobs, monitoring, schedules, providers, retention |
| `routers/core.py` | Clients, portfolios, managers, packages & workflow, upload, extraction review, exceptions, mappings, values |
| `routers/excel.py` | Templates, cell mappings, runs, run outputs |
| `routers/analysis.py` | Comparison, benchmarks (catalog, import, approval, recommend, assign, analyse), FX, insights, presentations, outputs, dashboard |
| `services/extraction/` | `readers` (pdfplumber, pypdfium2 + Tesseract OCR, openpyxl, xlrd, csv) → `parse` (tables, key-value blocks, numbers/dates/currencies) → `engine` (identification, standardisation, provenance, exceptions) |
| `services/normalize.py` | Number/percent/date/currency/ISIN parsing; ambiguous formats are flagged, never guessed |
| `services/mapping.py` | Resolver (client → manager → global → fuzzy ≥ 0.72, never auto-approved), versioned rules |
| `services/commit.py` | Writes approved values into holdings, flows, metrics |
| `services/reconciliation.py` | The eleven reconciliation checks with tolerance `max(RECON_TOL_ABS, RECON_TOL_REL × reference)` |
| `services/workflow.py` | State machine and gates (see the user guide) |
| `services/returns.py`, `risk.py`, `attribution.py`, `fx.py`, `analytics.py` | Deterministic calculations |
| `services/benchmarks.py` | Catalog, CSV import/validation, providers, composites, recommendations, analysis |
| `services/excel_engine.py`, `excel_service.py` | Template analysis, XML-level cell writes, recalculation (pycel), structure comparison, run outputs |
| `services/insights.py`, `llm.py` | Evidence-based answers; optional model rephrasing with number-grounding validation |
| `services/pptx_engine.py`, `exports.py` | PPTX (native charts/tables, optional brand template), PDF (reportlab), analysis workbook |
| `services/scheduling.py`, `tasks.py` | Schedules, retention, Celery tasks (or inline when `TASKS_EAGER=true`) |
| `storage.py`, `audit.py` | Encrypted storage with path-traversal protection; audit logging |

### Data model

36 tables (migration `alembic/versions/0001_initial_schema.py`, plus `0002`): `users`, `user_client_access`, `clients`,
`investment_managers`, `portfolios`, `reporting_periods`, `reporting_packages`, `approvals`, `uploaded_reports`,
`extracted_values`, `securities`, `asset_classifications`, `holdings`, `transactions`, `cash_flows`,
`financial_metrics`, `fx_rates`, `mapping_rules`, `mapping_history`, `excel_templates`, `template_mappings`,
`template_runs`, `benchmarks`, `benchmark_datasets`, `benchmark_observations`, `benchmark_assignments`,
`analysis_runs`, `calculated_metrics`, `reconciliation_exceptions`, `generated_reports`, `ai_insights`, `audit_logs`,
`processing_jobs`, `platform_settings`, `data_providers`, `reporting_schedules`. Foreign keys, unique constraints
(e.g. one package name per client and period, one FX rate per date/pair/source, one observation per dataset and date) and indexes on the lookup columns are
defined in `models.py`.

**Provenance:** every `extracted_values` row stores report, page, table, row/column or cell reference, raw label, raw
text, standardised value, optional override with reason and user, confidence, mapping rule used, issues, status and
reviewer. Holdings and metrics reference the extracted value they came from.

### Calculation methods

| Measure | Method |
|---|---|
| Modified Dietz | (EMV − BMV − ΣCF) / (BMV + Σ wᵢ·CFᵢ), wᵢ = days remaining / days in period; mid-point variant when flow dates are unknown |
| Money-weighted | XIRR on dated flows (bracketed bisection), de-annualised to the period |
| Time-weighted | Geometric linking of sub-period returns (manager-reported monthly returns where provided) |
| Annualised | (1 + R)^(365/days) − 1 only when the period is at least one year; otherwise not shown |
| Volatility, Sharpe, beta, tracking error, IR | Monthly series, annualised ×√12; not computed below 3 observations, flagged "low reliability" below 12 |
| Max drawdown | Peak-to-trough on the cumulative wealth index |
| Concentration | Largest weight, top-10 weight, Herfindahl index, effective number of positions |
| Attribution | Brinson-Fachler (allocation, selection, interaction) — sums to active return; missing segment returns are reported, not invented |
| Drivers between portfolios | Allocation effect (approved benchmark proxies), fee effect, currency effect, explicit residual |
| Composite benchmarks | Weighted returns with monthly/quarterly/annual rebalancing or buy-and-hold drift |

No language model is used for any of these.

### AI insight safeguards

The deterministic answer (facts, calculations, interpretations, assumptions, recommendations, each with evidence ids)
is always produced first. Only if an administrator enabled AI, permitted client data and credentials are present is
the model asked to rephrase it, using structured JSON output. Every number in the model's text must match a value in
the statement's cited evidence (rounding-aware); otherwise the statement falls back to the deterministic wording.
Refusals and truncated responses are handled explicitly. Insights stay drafts until a reviewer approves them.

## Front end (`frontend/`)

Next.js App Router, client components. `lib/api.ts` (fetch wrapper, formatting), `lib/auth.tsx` (session, permission
checks from the server matrix), `components/` (UI kit, pickers, charts with Recharts). Charts use a fixed, colour-vision-
deficiency-checked palette; a portfolio keeps the same colour across every chart and table on a page; each chart has
a table alongside it.

## Security controls

Authentication with bcrypt and JWT; role re-read from the database per request; RBAC matrix enforced server-side;
client isolation on every query; account lockout; encryption at rest of every stored document (Fernet / AES-128-CBC +
HMAC); upload type and size limits; security headers; generic error responses; download links never carry tokens
(except short GET download paths, which are the only routes that accept `?token=`); audit trail of security-relevant
actions; four-eyes on publication, benchmark data and AI insights; production start-up refuses development secrets.
TLS termination is expected at the reverse proxy. Database encryption at rest is a deployment concern (encrypted
volumes / managed PostgreSQL).
