.PHONY: up down logs seed types test test-security test-analytics check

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

check:
	cd backend && ruff check app tests && mypy app && lint-imports
	cd frontend && npm run lint && npm run build
