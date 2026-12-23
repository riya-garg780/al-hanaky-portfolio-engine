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

Everyone can create their own account: on the sign-in page click **Create an account** and enter your name, email
and a password (at least 10 characters, with letters and numbers). New accounts can work with all clients;
only the administrator can delete clients and manage users.

Administrator: admin@synthetic.example / Admin-Dev-Pass-2026 (from `.env`: `SEED_ADMIN_EMAIL` / `SEED_ADMIN_PASSWORD`).
Under **Administration → Users & access → Creating accounts** the administrator can limit sign-up to the
company's email domain, or switch sign-up off.

Earlier versions created a SYNTHETIC demo client and demo users (analyst@, reviewer@, readonly@synthetic.example);
these are deleted automatically at start-up.

## How the platform works

1. **Dashboard:** number of clients, reports, queries raised, Excel files filled and comparisons produced.
2. **Clients:** add a client with name, type, AUM and currency.
3. **Reports:** select a client and add as many reports as needed. Each one is read automatically (usually within
   seconds) and listed with its bank, period, closing value, return and any queries. Click **View** to see every
   figure with the page it came from, and **Correct** a figure if needed (the original is kept).
4. **Excel Automation:** attach your Excel file, tick the report(s) to use, click **Fill Excel**, download.
5. **Portfolio Comparison:** tick 2 or 3 reports, optionally pick a benchmark, click **Compare**, then
   **Download Excel** or **Download PDF**. Benchmark data and exchange rates are entered by you, with their source:
   the platform never invents them.

Try it with the sample files in `backend/fixtures/synthetic/` (all SYNTHETIC): the JPM PDF, Citi Excel and
Barclays CSV statements, `SYNTHETIC_Alpha_Quarterly_Template.xlsx` for Excel Automation and
`SYNTHETIC_benchmark_levels.csv` as benchmark data.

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
