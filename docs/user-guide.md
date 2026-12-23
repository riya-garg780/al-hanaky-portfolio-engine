# User guide

Roles: **Analyst** prepares data and outputs; **Reviewer** checks and publishes; **Read-only** sees published outputs;
**Administrator** manages the platform (see the [admin guide](admin-guide.md)). You only ever see clients you have
been given access to.

Anything built from the SYNTHETIC demo data carries a violet "SYNTHETIC" marker in the app, the workbook and the deck.

## The reporting workflow

Each reporting period for a client is a **reporting package** that moves through:

`Draft → Data Extracted → Mappings Reviewed → Reconciliation Completed → Analyst Approved → Published`

| Move to | Blocked while |
|---|---|
| Data Extracted | no report uploaded, or a report is still processing / failed |
| Mappings Reviewed | any extracted value is still pending; an approved metric has no mapping; a report is not assigned to a portfolio |
| Reconciliation Completed | any **critical** exception is open (reconciliation runs automatically on this step) |
| Analyst Approved | any critical exception is open |
| Published | a critical exception is open; the publisher is the analyst who approved (four-eyes); an AI insight for the package is still a draft |

A reviewer can **Reject / revise** at any stage with a comment, returning the package to an earlier state. Published
packages are frozen: values, exceptions and outputs can no longer change.

## Client Dashboard

**Client Dashboard** (left menu) shows one client at a time: choose the client at the top, or link to it directly with
`/client-dashboard?client=<id>`. It shows:

- total value in the client's base currency: the sum of each portfolio's latest reviewed closing value. Other currencies are
  converted with approved FX rates; a portfolio without an approved rate is shown in its own currency and left out of the
  total, with a note saying so
- a portfolio table (manager, account, value, reported return, income, fees, as-of date, assigned benchmark, data status)
- value by portfolio, asset allocation (whole client weighted by value, and per portfolio), and cumulative return from the
  monthly returns each manager reported
- largest holdings with their source file, reporting packages, generated outputs, insights and recent uploads

Only committed (reviewed) figures appear; nothing is estimated. Read-only users see figures only from published packages,
only published outputs and approved insights, and no uploads.

## 1. Report Upload

1. Pick the client and a reporting package (or create one with the period start and end).
2. Optionally pick the portfolio; otherwise the account number in the report is matched automatically.
3. Drop PDF, scanned PDF, XLSX/XLS, CSV or image files and click **Upload**.

The original file is stored encrypted and never modified. An identical file uploaded again is marked **duplicate**.
The system identifies the bank/manager, client name, account, period, currency and report type and raises an
exception when something does not match (wrong client, different period from the package, unknown account,
missing pages, unreadable scan).

## 2. Data Extraction & Review

For each report you see every extracted value with its **source location** (page, table, row/cell), the **original
text**, the **standardised value**, the mapped field and a **confidence** score. Open the source file to check.

- **✓ / ✕** approve or reject a value. **Approve high-confidence mapped values** approves only values with an approved
  mapping, ≥85% confidence and no warnings; everything else needs an individual decision.
- **Edit** lets you map a label to a standard field (optionally saving the mapping for this client, this manager, or
  globally so it is reused next time) or enter an **override** — an override requires a reason and the original
  value is kept alongside it.
- **Exceptions** lists everything that needs attention with its severity. Resolve or accept each with a note of at
  least 10 characters. Only reviewers and administrators can accept a critical exception.
- **Workflow** shows the package state, the reconciliation checks (pass/fail with expected vs actual) and the
  approval history.

Reconciliation checks: closing value present; roll-forward (opening + flows + income + change − fees = closing);
holdings sum to closing value and to the reported total row; no duplicate holdings; holdings have market values;
allocation weights = 100% and values = closing value; dividends + interest = total income; reported return
consistent with valuation change; monthly returns chain to the period return. A break is never adjusted to make it
pass — it stays open until someone explains it.

## 3. Excel Automation

Upload a client workbook template. The analysis lists sheets, formulas, named ranges, charts, merged cells, data
validation and anything unsupported (e.g. macros are flagged; the VBA project is preserved byte-for-byte). Map
input cells to standard fields, then **Run** for a package. Only input cells are written; formula cells are refused
unless you explicitly approve a formula override (recorded). The run produces: updated workbook (a new file — the
template is never overwritten), change log, mapping report, reconciliation report and exception report. Check cells
(e.g. "difference = 0") are recalculated and reported.

## 4. Portfolio Comparison

Choose two or three portfolios, the return basis and (optionally) a base currency. Results show:
performance (TWR, money-weighted, Modified Dietz, annualised and cumulative where enough history exists, income,
capital, fees, net), allocation, concentration, risk (volatility, max drawdown, Sharpe, beta / tracking error /
information ratio vs the manager-reported benchmark), drivers, holdings overlap, top contributors and detractors —
each as a table of *Metric | A | B | C | Difference | Explanation*, with charts. Different manager methodologies
(e.g. gross vs net of fees) are flagged, not silently combined. Currency conversion uses only imported FX rates; if a
rate is missing the comparison is refused rather than estimated.

## 5. Benchmark Analysis

Benchmark data enters only through an approved provider or an approved CSV import, and must be approved by someone
other than the importer before use. Use **Recommend** to get a justified suggestion (single index or composite) for
a portfolio, then **Approve** or **Override** with a rationale. The analysis shows excess return, tracking error,
information ratio, beta, volatility, drawdown and allocation/selection attribution, with the data source and date.
If no approved data covers the period, no number is shown.

## 6. AI Investment Insights

Ask a question about a package's portfolios. The answer is assembled from approved data and calculated results and is
split into **Facts**, **Calculations**, **Interpretations**, **Assumptions** and **Recommendations**, each citing its
evidence. If an administrator has enabled an AI provider, the model may rephrase the text, but any figure that is not
in the cited evidence is removed. Every insight is a draft until a reviewer (not the author) approves it.

## 7. PowerPoint Generator

Choose the package (reconciliation completed or later), the portfolios, slide order (add/remove/reorder the seven
sections), an approved insight and optionally a branded `.pptx` template. Outputs: editable PPTX (native charts and
tables), PDF and an analysis workbook. Each slide footer carries the sources, data date and status.

## 8. Reports & Downloads

All generated files, versioned. Download individually or as a package bundle (zip). Read-only users see published
outputs only. Every download is logged.
