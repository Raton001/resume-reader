.PHONY: help up down logs build infra migrate test lint samples frontend-check

help:            ## Show available commands
	@grep -E '^[a-z-]+:.*##' Makefile | awk -F':.*## ' '{printf "  %-16s %s\n", $$1, $$2}'

up:              ## Build and start the full stack
	docker compose up -d --build

down:            ## Stop the stack (data volumes are kept)
	docker compose down

logs:            ## Follow backend + worker logs
	docker compose logs -f backend worker

infra:           ## Start only PostgreSQL and Redis (local development)
	docker compose up -d postgres redis

migrate:         ## Apply database migrations (local venv)
	cd backend && .venv/bin/alembic upgrade head

test:            ## Run the backend test suite (needs `make infra`)
	cd backend && .venv/bin/pytest -q

lint:            ## Lint backend and frontend
	cd backend && .venv/bin/ruff check app tests
	cd frontend && npx tsc --noEmit && npm run lint

frontend-check:  ## Production build of the frontend
	cd frontend && npm run build

samples:         ## Regenerate the fictional sample resumes
	cd backend && .venv/bin/python scripts/generate_samples.py
