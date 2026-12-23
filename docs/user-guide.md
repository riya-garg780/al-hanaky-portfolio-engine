# User guide

The platform has five screens, in the order you use them: **Dashboard → Clients → Reports → Excel Automation →
Portfolio Comparison**. Administrators also see **Administration** (users, settings, audit log; see the
[admin guide](admin-guide.md)). A client chosen on one screen stays selected on the others.

## Signing in

Click **Create an account** on the sign-in page to make your own account (name, email, password). Your account can
work with every client. Administrators can limit sign-up to the company email domain or switch it off
(**Administration → Users & access**), and can create accounts for others there.

## Dashboard

Shown after sign-in:
- number of clients
- reports uploaded (ready, being read, failed)
- **queries raised** (figures that need checking)
- Excel files filled
- comparisons produced

Below that it lists each client (type, AUM, currency, reports, queries, last upload) and the latest reports.

## Clients

Add a client with **name**, **type**, **AUM** (optional, as you enter it) and **currency**. A short client code used
in file names is created automatically. Administrators can **Edit** a client, or **Delete** one together with all its
reports, Excel files and comparisons. Deletion is recorded in the audit log.

## Reports

1. Select the client.
2. Choose one or more files, or drag them in, then click **Upload**. Accepted formats: PDF (including scanned), Excel
   (xlsx/xls), CSV and images (PNG/JPG/TIFF). Unsupported or empty files, and exact duplicates, are refused with the reason.
3. Each report is read automatically. Its status goes **Queued → Reading… → Ready**, and the page updates by itself.

The list shows every report of the client: bank or manager, period, closing value, return and queries. Click **View**
to see:
- every figure read, with the place it was found (page, row/column)
- the holdings
- the queries, e.g. a missing closing value or a client name that differs from the selected client

Figures that were unclear or conflicting are marked **not used**: they are not used anywhere until you correct them.
**Correct** replaces a figure with your value and a reason; the original is kept and the change is audited.
**Retry** re-reads a report that failed; **Delete** removes it.

Nothing is estimated: a figure that is not in the report stays empty everywhere.

## Excel Automation

1. Select the client and attach your Excel file (.xlsx; save old .xls files as .xlsx first). The platform lists the
   places it will fill. It recognises them in three ways:
   - labels such as *Closing value*, *Opening value*, *Total fees*, *Return* or *Income*, with the value cell to the right
   - tables with bank names or account numbers as column headers
   - holdings tables
2. Tick the report(s) to use. They must be for the same period. With one report, every labelled cell is filled from
   it; with several, columns are matched by bank or account.
3. Click **Fill Excel**, then **Download filled Excel**. Formulas, formatting and charts are kept. The screen lists
   every cell written, with its source. Cells with no matching figure are left empty and listed as notes.

Earlier filled files stay available under *Previously filled files*.

## Portfolio Comparison

1. Select the client and tick **2 or 3 reports**.
2. Optionally choose a **benchmark**. Index data is licensed, so the platform has none of its own and never invents
   it. Under *Add a benchmark or upload benchmark data*:
   - add your own benchmark (e.g. a policy mix), or pick one from the list
   - upload a CSV with a `date` column and either `return` (monthly) or `level` (month-end index level)
   - say where the data comes from
3. Choose **Compare in** (the client's currency or a report's currency) and click **Compare**. If reports are in
   different currencies, the screen asks for the exchange rate and its source; it is never assumed.
4. The result shows:
   - closing value and period return charts (the benchmark is included in the return chart)
   - a side-by-side table: value, returns, income, fees, fee drag, risk, concentration and allocation, each with a
     plain explanation
   - the benchmark table: report return, benchmark return over the same period, and the difference
   - the largest holdings

   Warnings point out when, for example, managers report returns on different bases.
5. **Download Excel** or **Download PDF** saves the comparison. Each download is counted on the Dashboard.
