# CARE developer commands. Run from the repository root.
# Requires: Docker (MySQL container) and uv (Python environment).
# Settings come from backend/.env (copy backend/.env.example first).

include backend/.env
export

# Website account (default) vs migrator account (DDL, seed, tests). The variable must
# prefix the uv command itself, not the `cd`.
MANAGE          = cd backend && uv run python manage.py
MANAGE_MIGRATOR = cd backend && DJANGO_DB_ROLE=migrator uv run python manage.py

# Root is used only here, inside the container, for drop/create and grants. MYSQL_PWD
# avoids the "password on the command line" warning without hiding real errors.
MYSQL_ROOT = docker compose exec -T mysql sh -c 'MYSQL_PWD="$$MYSQL_ROOT_PASSWORD" mysql -uroot "$$@"' --

.PHONY: db-up run demo migrate makemigrations check test grants seed sample-data demo-accounts reset-db

db-up:            ## Start MySQL and wait until it is healthy
	docker compose up -d --wait mysql

run:              ## Start the site for development (DJANGO_DEBUG from backend/.env; detailed error pages)
	$(MANAGE) runserver

demo:             ## Start the site like production on http://localhost:8000 (friendly error pages, tracebacks in this terminal)
	cd backend && DJANGO_DEBUG=false DJANGO_LOCAL_HTTP=true uv run python manage.py runserver --insecure

migrate:          ## Apply all migrations (Django tables + database/*.sql) as the migrator
	$(MANAGE_MIGRATOR) migrate

makemigrations:   ## Generate Django migrations (accounts only; GSC_ tables are SQL-managed)
	$(MANAGE_MIGRATOR) makemigrations

check:            ## Django system checks + fail if model changes lack a migration
	$(MANAGE_MIGRATOR) check
	$(MANAGE_MIGRATOR) makemigrations --check --dry-run

test:             ## Run the test suite on a throwaway MySQL test database
	$(MANAGE_MIGRATOR) test

grants:           ## (root) Apply per-table privileges for the website account; safe to rerun
	sed 's/__APP_USER__/$(DB_APP_USER)/g' database/grants.sql | $(MYSQL_ROOT) $(MYSQL_DATABASE)
	@echo "Grants applied for $(DB_APP_USER)."

demo-accounts:    ## Create the 3 employee groups and the 4 demo accounts
	$(MANAGE_MIGRATOR) create_demo_data

seed:             ## Load database/02_seed_data.sql once and verify row counts
	$(MANAGE_MIGRATOR) load_seed

sample-data:      ## Add sample cruises, customers, bookings and payments (once, right after seed)
	$(MANAGE_MIGRATOR) load_sample_data

reset-db: db-up   ## DESTROYS the dev database and rebuilds it: schema, grants, accounts, seed, sample data
	$(MYSQL_ROOT) -e "DROP DATABASE IF EXISTS \`$(MYSQL_DATABASE)\`; CREATE DATABASE \`$(MYSQL_DATABASE)\` CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;"
	$(MAKE) migrate
	$(MAKE) grants
	$(MAKE) demo-accounts
	$(MAKE) seed
	$(MAKE) sample-data
