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
| `docs/07_UI_STYLE_GUIDE.md` | Layouts, guards, menus, colours, type and CSS classes for every page |


## Branching and pull requests

All work goes through the `dev` branch. Nobody pushes to `main` directly; `main` only receives tested merges from `dev`.

1. Start from the latest `dev`: `git checkout dev && git pull`.
2. Create one branch per roadmap task, named with the task ID: `git checkout -b cus-04-confirm-booking`.
3. Before opening the PR, pull `dev` again and merge or rebase it into your branch, then run `make check` and `make test`.
4. Open the pull request **into `dev`**, not `main`. One teammate reviews and merges it.
5. Pull `dev` after every merge so your next branch starts from the team's current code.
6. When `dev` is stable (tests pass, demo path works), one PR from `dev` into `main`, reviewed by the team.

Shared files that more than one task edits: `database/04_stored_procedures.sql` (each owner keeps to their own section) and `backend/schema/migrations/` (check the latest number on `dev` before naming yours; see the header of `04_stored_procedures.sql`). Sidebar entries for every role live in `backend/core/navigation.py`.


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

## Try it

With the server running (`cd backend && uv run python manage.py runserver`), these public read-only endpoints open as browsable pages in DEBUG:

| URL | Shows |
|---|---|
| `/api/health/` | Server and database status |
| `/api/catalog/ports/`, `/api/catalog/staterooms/`, `/api/catalog/packages/`, `/api/catalog/dining/` | Public catalogs |
| `/api/cruises/?sort=departure` | Open future cruises with available rooms and lowest nightly fare (`sort`: `departure`, `price`, `nights`, prefix `-` for descending) |
| `/api/cruises/101/` | One cruise: itinerary and fares per room type/side |

### Auth API (session cookie + CSRF)

| Method / URL | Does |
|---|---|
| `GET /api/auth/csrf/` | Sets the `csrftoken` cookie; call first |
| `POST /api/auth/register/` | `username` (no `@`), `email`, `first_name`, `last_name`, `password`, `password_confirm` → new CUSTOMER (unverified) |
| `POST /api/auth/login/` | `login` (username **or** email), `password` → signs in (session cookie) |
| `POST /api/auth/logout/` | Signs out |
| `GET /api/auth/me/` | Current account, role, permissions, `email_verified` |
| `POST /api/auth/password-reset/` | `email` → emails a reset link (same response whether or not the account exists) |
| `POST /api/auth/password-reset/confirm/` | `uid`, `token`, `new_password`, `new_password_confirm` → sets the password; link works once, expires in 1 hour, signs out other sessions |
| `POST /api/auth/verify-email/` | `uid`, `token` → marks the email verified (no login needed) |
| `POST /api/auth/verify-email/resend/` | Sends a new verification link to the signed-in account |

In development, emails are printed in the `runserver` console; each one ends with an `API:` line giving the `uid` and `token` to send. Unverified customers can sign in, but booking and payments will require a verified email.

Every `POST` needs the CSRF token in an `X-CSRFToken` header (the browsable API page adds it for you). Login, registration, reset and verification are rate limited per IP. Example with curl:

```bash
curl -c jar -b jar http://localhost:8000/api/auth/csrf/
curl -c jar -b jar -H "Content-Type: application/json" -H "Referer: http://localhost:8000/" \
     -H "X-CSRFToken: $(grep csrftoken jar | awk '{print $7}')" \
     -d '{"login":"maya@example.test","password":"CareDemo!2026"}' http://localhost:8000/api/auth/login/
curl -b jar http://localhost:8000/api/auth/me/
```

## Database helpers for feature code

- `core/db.py`: `fetch_all`, `fetch_one`, `fetch_value`, `execute`, `insert`, `call_procedure`, `safe_order_by`. Always pass values as parameters; never build SQL from user input.
- `core/transactions.py`: `run_transaction` (atomic, retries deadlocks), `lock_trips` → `lock_group` → `lock_passengers` (enforced order), `named_lock` for published schedule changes.
- `core/audit.py`: `write_audit` inside the same transaction, `entity_key(trip=…, group=…)`.
- `accounts/guards.py`: page guards (`@public_page`, `@customer_required`, `@verified_customer_required`, `@staff_required(...)`, `@staff_permission_required(...)`), mixins and DRF permissions; `home_url_for(user)`.
- `core/navigation.py`: every role's sidebar; templates extend `layouts/public|customer|staff.html` (docs/07).
- `cruises/queries.py`: catalog/cruise reads and `get_group_balance` (from the `GSC_V_GROUP_BALANCE` view).

Sample prompts
- Implement task CUS-01 from the implementation roadmap. Follow AGENTS.md and all referenced specification sections.

- Implement Phase 3 of the implementation roadmap. Complete the tasks in dependency order and update the checklist as each task is verified.

- Review the implementation roadmap, inspect the existing codebase and identify the next incomplete task that is ready for development.