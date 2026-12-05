.PHONY: up down logs seed types test test-security test-analytics test-integration \
	test-frontend sim-herd sim-cancel sim-slow sim-normal check require-test-db

up:
	docker compose up --build

down:
	docker compose down

logs:
	docker compose logs -f

seed:
	cd backend && python -m app.scripts.seed_local_data

types:
	cd frontend && mkdir -p src/api && npm run types -- http://localhost:8000/openapi.json -o src/api/generated.ts

test:
	cd backend && python -m pytest

test-security:
	cd backend && python -m pytest tests/security

test-analytics:
	cd backend && python -m pytest tests/analytics

require-test-db:
	@test -n "$${CALIPER_TEST_DATABASE_URL:-}" || \
		{ echo "Set CALIPER_TEST_DATABASE_URL to a PostgreSQL test database." >&2; exit 1; }

test-integration: require-test-db
	cd backend && python -m pytest -q -s tests/integration

test-frontend:
	cd frontend && npm test

sim-herd: require-test-db
	cd backend && python -m pytest -q -s tests/integration/test_herd.py

sim-cancel: require-test-db
	cd backend && CHAOS_LATENCY_MS=2000 python -m pytest -q -s tests/integration/test_cancellation.py

sim-slow:
	@echo "Recreating the local backend with 2500 ms warehouse delay; restore with make sim-normal."
	CHAOS_LATENCY_MS=2500 docker compose up -d --no-deps --force-recreate backend

sim-normal:
	@echo "Restoring the backend using the configured CHAOS_LATENCY_MS from your environment/.env."
	docker compose up -d --no-deps --force-recreate backend

check:
	cd backend && ruff check app tests && mypy app && lint-imports
	cd frontend && npm run lint && npm run build
