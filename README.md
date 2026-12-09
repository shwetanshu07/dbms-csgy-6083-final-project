# CARE Cruise Line — Part 2 development specification

CS-GY 6083 · Principles of Database Systems · Fall 2026 · Three-person group project

This is the finalized design baseline and interactive prototype for a Django/MySQL cruise booking and employee management system. The two supplied SQL files establish the initial database foundation; the Django backend, actual MySQL setup and verification, remaining database routines and final submission report are not yet implemented.


## Documentation

| File | Purpose |
|---|---|
| `docs/01_PROJECT_SPECIFICATION.md` | Business rules, scope, assumptions, rubric |
| `docs/02_DATABASE_DESIGN.md` | Original schema, changes, constraints, migration |
| `docs/03_FEATURES_AND_WORKFLOWS.md` | Pages, roles, workflows and validations |
| `docs/04_DATABASE_OPERATIONS.md` | SQL reports, routines, locks, indexes |
| `docs/05_TECHNICAL_GUIDELINES.md` | Technical architecture, security, conventions |
| `docs/06_IMPLEMENTATION_ROADMAP.md` | Implementation phases and checklists |


## Database setup

Other `make` targets: `migrate`, `grants`, `demo-accounts`, `seed`, `check`, `test`. `make reset-db` **destroys** the dev database; the seed and demo accounts can only be loaded into a fresh one.

0. Prerequisites: Docker Desktop and [uv](https://docs.astral.sh/uv/). On macOS, `mysqlclient` compiles against the MySQL client library:
   ```bash
   brew install uv mysql-client pkg-config
   export PKG_CONFIG_PATH="/opt/homebrew/opt/mysql-client/lib/pkgconfig"   # add to ~/.zshrc
   cd backend && uv sync
   ```
1. Copy `backend/.env.example` to `backend/.env` and fill in both database accounts (`care_migrator`, `care_app`). If you had the old container running, recreate its volume once (`docker compose down -v`) so the init script creates the two accounts.
2. Start MySQL: `docker compose up -d`. On a fresh volume, `docker/mysql-init` creates the two accounts.
3. Run `make reset-db`, which:
   1. drops and recreates the database (root);
   2. runs `manage.py migrate` as `care_migrator`, creating `GSC_USER`, the Django framework tables and the 22 tables from `database/01_schema.sql` (applied by the `schema` app's migration);
   3. applies `database/grants.sql` (root);
   4. runs `manage.py create_demo_data` to create the groups, permissions and the `maya`, `admin`, `ops` and `finance` accounts;
   5. runs `manage.py load_seed` to load `database/02_seed_data.sql` and print row counts (expected: 219 SQL-managed rows).
4. Run the site: `manage.py runserver`. It connects as `care_app`.

Do not create other accounts (for example with `createsuperuser`) before the seed: it requires exactly four. Schema changes after the baseline freeze are new migrations in the `schema` app (see `docs/02_DATABASE_DESIGN.md` D5). Use the Docker MySQL only.

Sample prompts
- Implement task CUS-01 from the implementation roadmap. Follow AGENTS.md and all referenced specification sections.

- Implement Phase 3 of the implementation roadmap. Complete the tasks in dependency order and update the checklist as each task is verified.

- Review the implementation roadmap, inspect the existing codebase and identify the next incomplete task that is ready for development.