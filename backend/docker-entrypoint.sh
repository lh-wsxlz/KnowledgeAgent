#!/bin/sh
set -e

alembic upgrade head

if [ "${SEED_DEMO:-false}" = "true" ]; then
  python -m scripts.seed_demo
fi

exec uvicorn app.main:app --host 0.0.0.0 --port 8000

