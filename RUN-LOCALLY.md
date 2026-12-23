# Run the platform on your own computer

You need **Docker Desktop** (Windows or macOS) or Docker Engine with the Compose plugin (Linux). Nothing else.

1. Unzip `al-hanaky-portfolio-engine.zip` and open a terminal in the `al-hanaky-portfolio-engine` folder.
2. Create the local demo settings:
   - macOS / Linux: `cp .env.demo .env`
   - Windows (PowerShell): `Copy-Item .env.demo .env`
3. Build and start everything (first build takes about 5–10 minutes):
   `docker compose up -d --build`
4. Wait until `docker compose ps` shows `api` as healthy and `migrate` as exited (0).
5. Open **http://localhost:3000** in your browser.

## Sign in

| Role | Email | Password |
|---|---|---|
| Administrator | admin@synthetic.example | Admin-Dev-Pass-2026 |
| Analyst | analyst@synthetic.example | Synthetic-Demo-2026 |
| Reviewer | reviewer@synthetic.example | Synthetic-Demo-2026 |
| Read-only | readonly@synthetic.example | Synthetic-Demo-2026 |

## Try the full workflow with the synthetic sample files

Sample files are in `backend/fixtures/synthetic/`.

1. **Analyst → Report Upload:** create a package (period 2026-07-01 to 2026-09-30) and upload
   `SYNTHETIC_JPM_Statement_Q3_2026.pdf`, `SYNTHETIC_Citi_Account_Overview_Q3_2026.xlsx`, `SYNTHETIC_Barclays_Valuation_Q3_2026.csv`.
2. **Data Extraction & Review:** for each report, "Approve high-confidence mapped values", then approve (✓) or reject (✕)
   the rest; accept the exceptions with a note; advance the package to *Reconciliation Completed*.
3. **Benchmark Analysis:** import `SYNTHETIC_fx_rates.csv` (FX) and `SYNTHETIC_benchmark_levels.csv` (benchmarks).
   Sign in as the **reviewer** to approve the benchmark datasets (a different person must approve).
4. **Portfolio Comparison**, **Benchmark Analysis** (Recommend → Approve → Analyse), **AI Investment Insights**,
   **Excel Automation** (upload `SYNTHETIC_Alpha_Quarterly_Template.xlsx`), **PowerPoint Generator**.
5. Analyst advances to *Analyst Approved*; the **reviewer** publishes. The read-only user then sees the published files.

## Stop / reset

- Stop: `docker compose down`
- Stop and delete all data: `docker compose down -v`

## Troubleshooting

- *Port 3000 in use:* change `WEB_PORT` in `.env`, then open that port instead.
- *Docker Hub rate limit (429):* run `docker login`, or use an internal mirror (see docs/installation.md).
- Logs: `docker compose logs api worker migrate`

## Run it in GitHub Codespaces (no installation)

On the repository page click **Code → Codespaces → Create codespace on main**. The codespace builds and starts all
services automatically (first start about 10 minutes; follow progress with `docker compose ps`). When port 3000 is
ready, open the **Ports** tab and click the globe icon next to port 3000 — the link looks like
`https://<codespace-name>-3000.app.github.dev`. Sign in with the accounts above. The port is private to your GitHub
account by default; keep it that way.

## Automatic updates (Codespaces)

New codespaces start `scripts/auto-update.sh` automatically. It checks GitHub every minute; when new changes are
pushed to `main`, it pulls them and rebuilds the services (2–5 minutes), then you refresh the browser.

- Switch it on in an existing codespace: `bash scripts/auto-update.sh --background`
- See what it did: `tail -n 20 auto-update.log`
- Switch it off: `bash scripts/auto-update.sh --stop`

It only runs while the codespace is running. Anything pushed to `main` goes live without a separate check.
