.PHONY: help demo down logs dev-db dev-backend dev-frontend seed types validate \
	test test-integration test-frontend test-e2e check require-test-db

help: ## Show the available commands
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-17s %s\n", $$1, $$2}'

demo: ## Run the full demo in Docker at http://localhost:8000
	docker compose up --build

down: ## Stop the demo
	docker compose down

logs: ## Follow the demo logs
	docker compose logs -f

dev-db: ## Start only PostgreSQL for local development
	docker compose up -d postgres

dev-backend: ## Run the API with auto-reload on :8000 (needs dev-db)
	cd backend && alembic upgrade head && \
		(test -f ../data/local_warehouse.duckdb || python -m app.scripts.seed_local_data) && \
		uvicorn app.main:app --reload --port 8000

dev-frontend: ## Run the web app with hot reload on :5173 (proxies /api to :8000)
	cd frontend && npm run dev

seed: ## Recreate the demo warehouse
	cd backend && python -m app.scripts.seed_local_data

validate: ## Check the metric definitions in ./semantic_models
	cd backend && python -m app.cli validate ../semantic_models

types: ## Regenerate TypeScript API types (needs the API running)
	cd frontend && npm run types -- http://localhost:8000/openapi.json -o src/api/generated.ts

require-test-db:
	@test -n "$${CALIPER_TEST_DATABASE_URL:-}" || \
		{ echo "Set CALIPER_TEST_DATABASE_URL to a PostgreSQL test database." >&2; exit 1; }

test: ## Backend tests (integration tests run when CALIPER_TEST_DATABASE_URL is set)
	cd backend && python -m pytest -q

test-integration: require-test-db ## Backend tests against PostgreSQL
	cd backend && python -m pytest -q tests/integration

test-frontend: ## Web app unit and accessibility tests
	cd frontend && npm test

test-e2e: ## Browser tests against a running Caliper (CALIPER_E2E_BASE_URL)
	cd frontend && npm run test:e2e

check: ## Lint, type-check and build everything
	cd backend && ruff check app tests && mypy app && lint-imports
	cd frontend && npm run lint && npm run build
