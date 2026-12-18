#!/bin/sh
# One-shot: apply database migrations and seed reference data (idempotent).
set -e
alembic upgrade head
if [ "${SEED_DEMO:-false}" = "true" ]; then
  python -m app.seed --demo
else
  python -m app.seed
fi
