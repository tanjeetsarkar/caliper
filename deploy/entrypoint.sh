#!/bin/sh
# Prepare the metadata database, then start Caliper. Other commands (for example
# `python -m app.cli validate`) run directly and need no database.
set -eu

if [ "${1:-}" = "uvicorn" ]; then
    echo "caliper: applying database migrations"
    alembic upgrade head

    if [ "${ENV:-local}" = "local" ] && [ ! -f "${DUCKDB_PATH}" ]; then
        echo "caliper: creating the demo warehouse at ${DUCKDB_PATH}"
        python -m app.scripts.seed_local_data
    fi
fi

exec "$@"
