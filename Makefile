# CARE developer commands. Run from the repository root.
# Requires: Docker (MySQL container) and uv (Python environment).
# Settings come from backend/.env (copy backend/.env.example first).

include backend/.env
export

# Website account (default) vs migrator account (DDL, seed, tests). The variable must
# prefix the uv command itself, not the `cd`.
MANAGE          = cd backend && uv run python manage.py
MANAGE_MIGRATOR = cd backend && DJANGO_DB_ROLE=migrator uv run python manage.py

.PHONY: db-up migrate makemigrations check test

db-up:            ## Start MySQL and wait until it is healthy
	docker compose up -d --wait mysql

migrate:          ## Apply all migrations as the migrator account
	$(MANAGE_MIGRATOR) migrate

makemigrations:   ## Generate Django migrations (accounts only; GSC_ tables are SQL-managed)
	$(MANAGE_MIGRATOR) makemigrations

check:            ## Django system checks + fail if model changes lack a migration
	$(MANAGE_MIGRATOR) check
	$(MANAGE_MIGRATOR) makemigrations --check --dry-run

test:             ## Run the test suite on a throwaway MySQL test database
	$(MANAGE_MIGRATOR) test
