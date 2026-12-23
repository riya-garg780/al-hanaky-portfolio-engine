# Development checklist

Legend: ✅ implemented and covered by automated tests · 🟡 implemented, partially verified (see note) ·
⛔ depends on an external licence/credential — interface built, not live-tested · ❌ not implemented

Evidence as of 15 Dec 2026:

- **Backend:** `python -m pytest tests -q` → **144 passed, 0 failed** (PostgreSQL 16), including `tests/test_simple.py`
  for the main screens (clients with AUM, reports per client, automatic processing, value correction, Excel filling,
  comparison with benchmark and exchange rate, Excel/PDF export, dashboard counts, client isolation, deletion).
- **Upgrade path:** a database at migration 0002 holding the old SYNTHETIC demo client was upgraded with
  `docker-entrypoint-migrate.sh`: migration 0003 applied, demo client, its 3 portfolios and the demo users removed.
- **Front end:** `npm run typecheck` clean; `npm run build` produced the 6 main routes.
- **Browser test** (`frontend/e2e/main-flow.js`, Chromium, production build, API running **without** the Celery
  worker): sign in → empty dashboard → add client with AUM → upload 3 reports (all Ready) → report detail with page
  references → attach Excel file → fill from 3 reports → download → compare 2 reports (SAR/USD exchange rate
  requested and entered) → benchmark data upload → compare against S&P 500 → download Excel and PDF → dashboard
  counts updated. Passed with **no page errors and no server errors**. Passed with **no browser console or page errors**. Repetitive row-by-row value decisions and
  the FX/benchmark file imports in that script use the signed-in user's own token rather than clicks (marked `[API]`).
- All 12 pages and all 8 administration tabs were loaded as an administrator with no console errors.
- **Docker:** both images build. The API, migration, worker, scheduler and web containers ran in production mode with
  generated secrets, and both browser test scripts passed against them (database and Redis were provided by the
  host because the registry rate-limited the postgres/redis image pulls). The OCR system packages (Debian apt) could not be
  downloaded in the build sandbox, so the final image with Tesseract was not built here. Building surfaced and fixed one
  bug: an unavailable Pillow pin.

## 1. File intake & extraction

| Item | Status | Evidence |
|---|---|---|
| Native PDF, XLSX, XLS, CSV readers | ✅ | `test_extraction.py::test_native_formats[3 banks]` |
| Scanned PDF and image OCR | ✅ | `test_ocr_inputs[scanned pdf, png]` (Tesseract) |
| Identify bank, client, account, period, currency, report type | ✅ | `test_native_formats`, `test_controls.py::test_client_mismatch_is_critical` |
| Holdings, ISIN/ticker, asset class, sector, geography, qty, price, MV, cost, P&L, income, cash, flows, fees, returns, benchmark returns | ✅ | `test_native_formats`, `test_holdings_sum_to_reported_total`, e2e |
| Provenance (document, page, table/cell, original, standardised, confidence) | ✅ | `test_e2e.py::test_04`, review UI |
| Duplicates | ✅ | `test_e2e.py::test_02_duplicate_upload_detected` |
| Missing pages | ✅ | `test_missing_page_detected` |
| Unreadable values (incl. `#REF!`) and missing fields | ✅ | `test_unreadable_values_and_missing_fields_flagged` |
| Conflicting figures | ✅ | `test_conflicting_figures_flagged_and_not_resolved_silently` |
| Inconsistent periods | ✅ | `test_inconsistent_period_is_critical` |
| Unsupported / corrupt files | ✅ | `test_unsupported_and_corrupt_files`, `test_upload_rejects_unsupported_and_oversized` |
| Ambiguous number formats not guessed | ✅ | `test_european_number_format_is_not_guessed`, `test_normalize.py` |
| Exception review UI | ✅ | review page; walkthrough |
| Real bank report layouts | 🟡 | Only synthetic layouts tested. Real statements will need manager profiles/mapping rules tuned on first use. |

## 2. Standardisation & mapping

| Item | Status | Evidence |
|---|---|---|
| Client / manager / global rules, precedence | ✅ | `test_mapping_resolver_precedence_and_fuzzy_not_auto_approved` |
| Reuse of approved mappings + version history | ✅ | `test_unmapped_field_then_reusable_mapping_with_history` |
| Fuzzy suggestions never auto-approved | ✅ | same |
| Methodology-sensitive mappings flagged | ✅ | `test_methodology_sensitive_mapping_flagged` |
| Manual corrections with reason; original kept | ✅ | `test_override_requires_reason_and_preserves_original` |
| Currency, date, number, percent, ISIN normalisation | ✅ | `test_normalize.py` (28 tests) |
| AI-assisted mapping suggestions | ⛔ | Endpoint built, gated by admin settings; tested only with AI disabled |

## 3. Excel automation

| Item | Status | Evidence |
|---|---|---|
| Template analysis (formulas, named ranges, charts, merged cells, validation, macros) | ✅ | `test_analyze_identifies_structure`, `test_fixture_template_analysis` |
| Inputs written, formulas/formatting/charts preserved | ✅ | `test_inputs_written_formulas_preserved`, `test_compare_structure_detects_no_formula_loss` |
| Formula overwrite only when approved, recorded | ✅ | `test_formula_override_only_when_approved_and_recorded` |
| Macro workbook: flagged, VBA preserved | ✅ | `test_macro_workbook_flagged_and_vba_preserved` |
| Unsupported workbooks | ✅ | `test_unsupported_workbooks`, `test_merged_and_missing_sheet_skipped` |
| Recalculation and check cells | ✅ | `test_recalculation_and_check_cells` (pycel; functions pycel does not support are reported, not guessed) |
| Outputs: workbook, change log, mapping, reconciliation, exception reports | ✅ | `test_e2e.py::test_06`, `test_15` |
| Original never overwritten | ✅ | `test_e2e.py::test_06` |

## 4. Portfolio analytics

| Item | Status | Evidence |
|---|---|---|
| Modified Dietz, XIRR, TWR linking, annualisation | ✅ | `test_calculations.py` (hand-calculated) |
| Volatility, drawdown, Sharpe, beta, TE, IR, concentration | ✅ | `test_risk_statistics`, `test_max_drawdown`, `test_sharpe`, `test_concentration` |
| Attribution / drivers with explicit residual | ✅ | `test_brinson_fachler_sums_to_active_return`, `test_decomposition_residual_is_explicit` |
| 2–3 portfolio comparison table with differences and explanations, charts, downloads | ✅ | `test_e2e.py::test_07`, walkthrough screenshot |
| Multi-currency via imported FX only; refuses when missing | ✅ | `test_e2e.py::test_07` |
| Methodology differences flagged | ✅ | comparison warnings |

## 5. Benchmark engine

| Item | Status | Evidence |
|---|---|---|
| Catalog (S&P 500, MSCI World/ACWI/EM, TASI, Bloomberg US/Global Agg, cash) | ✅ | `test_benchmarks.py` |
| Approved CSV import with validation, four-eyes approval | ✅ | `test_import_rejects_bad_files`, `test_invalid_dataset_is_rejected_and_not_usable`, e2e test_08 |
| Composites with rebalancing and drift | ✅ | `test_composite_rebalancing_and_drift` |
| Recommendation with justification; analyst approve/override | ✅ | e2e test_08 |
| Excess, TE, IR, beta, vol, drawdown, attribution, source and date | ✅ | e2e test_08 |
| No data → no numbers | ✅ | `test_no_data_means_no_numbers` |
| Licensed provider APIs (S&P, MSCI, Bloomberg, Tadawul) | ⛔ | `test_rest_provider_contract_with_mocked_transport`, `test_provider_not_configured_is_explicit`; no licence/endpoint available |

## 6. AI insights

| Item | Status | Evidence |
|---|---|---|
| Deterministic evidence-cited answer; facts / calculations / interpretations / assumptions / recommendations | ✅ | `test_deterministic_answer_sections_and_citations` |
| Disabled by default; client-data permission | ✅ | `test_llm_disabled_by_default`, `test_client_data_permission_required` |
| Number grounding; fabricated figures rejected | ✅ | `test_grounded_numbers_accepted_and_fabricated_rejected`, `test_llm_output_is_validated_before_use` |
| Refusal / truncation handling | ✅ | `test_structured_call_handles_stop_reasons` (fake client) |
| Reviewer approval before publication | ✅ | e2e test_09, `test_four_eyes_publication` |
| Live model call | ⛔ | Needs `ANTHROPIC_API_KEY`; not exercised |

## 7. PowerPoint & exports

| Item | Status | Evidence |
|---|---|---|
| 7 sections + title, custom order, native charts/tables | ✅ | `test_e2e.py::test_10`, `test_10b` |
| Brand template | ✅ | `test_10b_presentation_custom_template_and_order` |
| Sources, data date, status and SYNTHETIC marker on every slide | ✅ | test_10; rendered deck inspected visually |
| PPTX, PDF, analysis XLSX; bundle zip | ✅ | test_10, `test_12` |
| Requires reconciliation completed; approved insight only | ✅ | test_10 |

## 8. Controls, security, operations

| Item | Status | Evidence |
|---|---|---|
| Roles & RBAC matrix | ✅ | `test_rbac_matrix_enforced[8 cases]`, `test_permission_matrix_invariants` |
| Auth: bcrypt, JWT, tampering, lockout, weak passwords, role from DB | ✅ | `test_security.py` (23 tests) |
| Client isolation | ✅ | `test_client_isolation` |
| Encryption at rest, path traversal | ✅ | `test_storage_is_encrypted_at_rest`, `test_storage_path_traversal_blocked` |
| Audit trail and access logs | ✅ | `test_audit_log_records_logins_and_is_admin_only`, e2e test_14 |
| Workflow gates, reject/revise, four-eyes publish, frozen after publish | ✅ | `test_controls.py`, e2e test_03, 05, 12, 13 |
| Critical reconciliation breaks block publication; figures never altered | ✅ | `test_reconciliation_break_blocks_workflow_and_figures_are_not_altered` |
| Retention, schedules, monitoring, platform settings | ✅ | `test_operations.py` |
| Production refuses development secrets | ✅ | `test_production_refuses_dev_secrets` |
| Administration UI (users, settings, mappings, providers, managers, schedules, audit, jobs) | ✅ | loaded in browser, no errors |
| Docker images | 🟡 | Images built and run (see above); OCR apt layer and the bundled postgres/redis services not exercised here |
| S3 storage | ⛔ | Implemented, untested |
| SSO | ❌ | Not implemented (local accounts only) |
| Re-encryption on key rotation | ❌ | Not implemented |
| Penetration test / load test | ❌ | Not performed |

## Before production

1. Build and run the Docker images in your environment; run the test suite and the browser walkthrough there.
2. Set production secrets (`.env.example`); terminate TLS at a proxy; use encrypted database storage and backups.
3. Validate extraction on a small set of real, consented statements per bank in a controlled environment and tune
   mapping rules; keep synthetic and real data in separate deployments.
4. Obtain index-data licences and configure providers (or use approved CSV exports).
5. Decide on AI use with compliance; if enabled, run it on synthetic data first.
6. Independent security review / penetration test.
