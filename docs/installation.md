# Installation

## Option A — Docker Compose (recommended for shared environments)

Services: `db` (PostgreSQL 16), `redis`, `migrate` (one-shot: Alembic migrations + reference data + first admin),
`api` (FastAPI), `worker` (Celery: extraction, Excel runs, retention), `beat` (Celery scheduler: reporting schedules),
`web` (Next.js, port 3000, proxies `/api/*` to `api`).

1. Copy the environment template and fill in every value marked REQUIRED:

   ```bash
   cp .env.example .env
   ```

   Generate the two secrets:

   ```bash
   python -c "import secrets;print(secrets.token_urlsafe(48))"
   ```

   ```bash
   python -c "from cryptography.fernet import Fernet;print(Fernet.generate_key().decode())"
   ```

   Keep `FILE_ENCRYPTION_KEY` in your secret manager: stored source documents cannot be decrypted without it.
   With `APP_ENV=production` the API refuses to start if the development secrets are still in use, if
   `TASKS_EAGER` is true, or if a non-local CORS origin is not HTTPS.

2. Set `SEED_ADMIN_EMAIL` / `SEED_ADMIN_PASSWORD` for the first administrator (created only if missing; an existing
   user's password is never reset by the seed). Remove them from `.env` after the first start.

3. Start:

   ```bash
   docker compose up -d --build
   ```

4. Put a TLS-terminating reverse proxy (your load balancer, nginx, Caddy…) in front of `web:3000`. The app sets
   `X-Frame-Options`, `nosniff` and `Referrer-Policy`; add HSTS at the proxy.

If Docker Hub rate-limits your builds, point the base images to an internal mirror:

```bash
docker compose build --build-arg PYTHON_IMAGE=<mirror>/python:3.13-slim --build-arg NODE_IMAGE=<mirror>/node:22-alpine
```

Backups: back up the `pgdata` volume (or use `pg_dump`) **and** the `storage` volume (encrypted source files and
generated outputs) together, plus the encryption key separately.

## Option B — Local development without Docker

Requirements: Python 3.13, Node 22, PostgreSQL 16, Redis 7 (optional in development), Tesseract OCR
(`apt-get install tesseract-ocr`, add `tesseract-ocr-ara` for Arabic).

```bash
createuser -P hanaky && createdb -O hanaky hanaky && createdb -O hanaky hanaky_test
```

```bash
cd backend && pip install -r requirements-dev.txt && alembic upgrade head
```

```bash
cd backend && SEED_ADMIN_EMAIL=admin@synthetic.example SEED_ADMIN_PASSWORD='Admin-Dev-Pass-2026' DEMO_PASSWORD='Synthetic-Demo-2026' python -m app.seed --demo
```

Run the API. With the default `TASKS_EAGER=true`, background jobs run inline and no worker is needed:

```bash
cd backend && uvicorn app.main:app --port 8000
```

To exercise the real queue, run the API with `TASKS_EAGER=false` and start a worker:

```bash
cd backend && TASKS_EAGER=false celery -A app.tasks.celery_app worker --loglevel=INFO
```

Front end (development server, proxies `/api` to `API_INTERNAL_URL`, default `http://127.0.0.1:8000`):

```bash
cd frontend && npm ci && npm run dev
```

Demo accounts created by `--demo` (all use `DEMO_PASSWORD`): `analyst@synthetic.example`,
`reviewer@synthetic.example`, `readonly@synthetic.example`, with access to the SYNTHETIC client
"Synthetic Family Office Alpha".

## Running the tests

Backend (uses the `hanaky_test` database, which the suite drops and recreates):

```bash
cd backend && python -m pytest tests -q
```

Front end type-check and production build:

```bash
cd frontend && npm run typecheck && npm run build
```

Browser test of the main flow (needs the API on :8000 and the web app on :3000):

```bash
cd frontend && node e2e/main-flow.js /tmp   # signs in as the admin from .env.demo
```

Regenerate the synthetic fixtures:

```bash
cd backend && python -m fixtures.generate
```

## Configuration reference

All settings are environment variables; see `.env.example` for the full list with comments. Runtime switches that
administrators change without redeploying (AI enablement, effort, retention, upload limit) are in
Administration → Platform & AI settings and are audited.
