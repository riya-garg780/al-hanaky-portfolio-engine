#!/bin/sh
# One-shot: apply database migrations, seed reference data and the administrator (idempotent),
# and remove the artificial demo client if an earlier version created it.
set -e
alembic upgrade head
python -m app.seed --purge-synthetic
