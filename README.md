# CARE Cruise Line — Part 2 development specification

CS-GY 6083 · Principles of Database Systems · Fall 2026 · Three-person group project

A Django 5.2 / MySQL 8.4 cruise booking and employee management system. The database, accounts, role guards, layouts and the public website run today; booking, payments, the employee workspaces, stored procedures and the six report queries are in progress. **What is done and who owns what: [docs/06_IMPLEMENTATION_ROADMAP.md](docs/06_IMPLEMENTATION_ROADMAP.md)** (the only status list; update it in the same PR as your code).

Contents: [Documentation](#documentation) · [Branching](#branching-and-pull-requests) · [Database setup](#database-setup) · [Run the site](#run-the-site) · [Pages](#pages) · [Assignment requirements](#assignment-requirements-where-they-are-covered) · [JSON API](#try-it) · [Code map](#code-map-for-feature-work)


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
4. Run the site: see [Run the site](#run-the-site). It connects as `care_app`.

Do not create other accounts (for example with `createsuperuser`) before the seed: it requires exactly four. Schema changes after the baseline freeze are new migrations in the `schema` app (see `docs/02_DATABASE_DESIGN.md` D5). Use the Docker MySQL only.

## Run the site

```bash
make db-up                       # start MySQL (after a restart)
make reset-db                    # optional: fresh database with the seed and demo accounts
cd backend && uv run python manage.py runserver
```

Open http://localhost:8000. If port 3306 is taken on your machine, set `DB_PORT=3307` in `backend/.env`.

| Account | Role | Lands on |
|---|---|---|
| `maya` | Customer (email confirmed; owns the seed reservation on cruise 101) | Customer dashboard (`/my/dashboard/`) |
| `ops` | Operations Manager | Operations dashboard (Account settings until OPS-01) |
| `finance` | Finance Employee | Finance dashboard (Account settings until FIN-01) |
| `admin` | Administrator | Admin dashboard (Account settings until ADM-01) |

All four use `DEMO_ACCOUNT_PASSWORD` from `backend/.env` (default `CareDemo!2026`). Sign in with the username or the email. Emails (confirmation, password reset) are printed in the `runserver` terminal; open the link from there.

## Pages

Every page extends a layout and carries a guard; menus come from `backend/core/navigation.py` (docs/07). Add your pages to this table in the same PR.

| URL | Who | View (backend/…) | Template (backend/templates/…) | Task |
|---|---|---|---|---|
| `/` | Guests, customers | `cruises/views.py` `home` | `cruises/home.html` | PUB-01 |
| `/cruises/` | Guests, customers | `cruises/views.py` `cruise_search` (+ `cruises/forms.py`) | `cruises/search.html` | PUB-02 |
| `/cruises/<id>/` | Guests, customers | `cruises/views.py` `cruise_detail` | `cruises/detail.html` | PUB-03 |
| `/ports/`, `/staterooms/` | Guests, customers | `cruises/views.py` `ports`, `staterooms` | `cruises/ports.html`, `cruises/staterooms.html` | PUB-01 |
| `/onboard/dining/`, `/onboard/activities/`, `/onboard/packages/`, `/onboard/decks/` | Guests, customers | `cruises/views.py` `dining`, `activities`, `packages`, `decks` | `cruises/<name>.html` | PUB-01 |
| `/accounts/login/`, `/accounts/register/` | Guests | `accounts/views.py` `login_view`, `register_view` | `accounts/login.html`, `accounts/register.html` | AUTH-03 |
| `/accounts/logout/` (POST) | Signed in | `accounts/views.py` `logout_view` | — | AUTH-03 |
| `/accounts/password-reset/`, `/accounts/reset/<uid>/<token>/` | Anyone | `accounts/views.py` `password_reset_view`, `password_reset_confirm_view` | `accounts/password_reset*.html` | AUTH-03 |
| `/accounts/verify-email/<uid>/<token>/`, `/accounts/verify-email/resend/` | Anyone / signed in | `accounts/views.py` `verify_email_view`, `resend_verification_view` | `accounts/verify_email.html` | AUTH-03 |
| `/accounts/settings/` | Signed in (customers and staff) | `accounts/views.py` `settings_view` | `accounts/settings.html` | AUTH-03 |
| `/my/dashboard/` | Customers | `bookings/views.py` `dashboard` (+ `bookings/queries.py`) | `bookings/dashboard.html` | CUS-01 |
| `/my/travellers/`, `/my/travellers/add/`, `/my/travellers/<id>/edit/`, `/my/travellers/<id>/delete/` | Customers (own profiles; others 404) | `bookings/views.py` `traveller_*` (+ `bookings/forms.py`, `bookings/travellers.py`) | `bookings/travellers.html`, `traveller_form.html`, `traveller_delete.html` | CUS-02 |
| `/my/book/<trip_id>/` then `travellers/`, `rooms/`, `packages/`, `review/` | Verified customers; open future cruises only | `bookings/wizard_views.py` (+ `bookings/wizard.py`, `bookings/billing.py`) | `bookings/wizard_*.html` | CUS-03 |

Employees opening a public page are sent to their own portal. Errors: guests are sent to sign in, the wrong role gets 403, someone else's record 404, and business-rule or lock errors show a friendly page (`core/middleware.py`, `templates/error.html`).

## Assignment requirements: where they are covered

For the demo and the report (docs/01 B9). Keep this table current as tasks land.

| Requirement | Where | Evidence (tests) | Status |
|---|---|---|---|
| Register and log in | `accounts/views.py`, `accounts/services.py`, JSON API `accounts/api.py` | `accounts/test_pages.py`, `accounts/test_api.py` | Done |
| Different authorization for customers and employees | `accounts/guards.py`, `accounts/roles.py`, `core/navigation.py` | `accounts/test_guards.py`, `bookings/test_dashboard.py` (own data only) | Done |
| Passwords stored securely | Django `set_password` (PBKDF2 hash), validators in settings | `accounts/tests.py`, `accounts/test_api.py` | Done |
| SQL injection prevention | `core/db.py` (bound parameters only), `safe_order_by` allowlist, validated search form | `SecurityEvidenceTests`, `CruiseSearchTests.test_bad_input_is_rejected_not_run` | Done for current pages |
| XSS prevention | Django auto-escaping, no `|safe`/`mark_safe` on data | `SecurityEvidenceTests.test_script_in_a_name_is_escaped_not_run` | Done for current pages |
| CSRF protection | `CsrfViewMiddleware`, token in every form, POST-only state changes | `SecurityEvidenceTests.test_forms_require_a_csrf_token` | Done |
| Transactions | `core/transactions.run_transaction` (atomic, audit in the same transaction) | `core/test_transactions.py`, `core/test_audit.py`, `bookings/test_travellers.py` | Helper done; traveller changes CUS-02 done; booking CUS-04, payment PAY-01 |
| Concurrency and locking | `lock_trips` → `lock_group` → `lock_passengers` (enforced order), `named_lock('CARE_SHIP_SCHEDULE')`, `innodb_lock_wait_timeout = 10` (MySQL's `FOR UPDATE WAIT 10`) | `core/test_transactions.py` (lock waits, timeouts, deadlock retry), `bookings/test_travellers.py` `ConcurrencyTests` (profile edit waits for a booking's passenger lock) | Helpers done; same-room race CUS-04, publish race OPS-04, overpay race PAY-01, demo QA-01 |
| Deadlock handling | `run_transaction`: retry the whole unit up to twice on 1213, roll back on 1205 | `core/test_transactions.py` | Done |
| Stored procedures called by the web server | `database/04_stored_procedures.sql`, `core/db.call_procedure` | — | CUS-04, PAY-01, OPS-03, OPS-04 |
| Six business SQLs (Q1–Q6) | Q1 `cruises/queries.list_available_rooms` (cruise page and booking wizard); Q5 as view `GSC_V_GROUP_BALANCE`; rest in `database/05_analytics_queries.sql` | `cruises/test_pages.py` (Q1) | Q1, Q5 view done; ANA-01 |
| Extra credit: UDFs, audit history, password reset, Docker | `GSC_FN_AGE_AT_DATE`, `GSC_FN_PACKAGE_CHARGE`; `core/audit.py`; AUTH-03 pages; `docker-compose.yml` | `core/test_audit.py`, `accounts/test_pages.py` | Done; index experiment ANA-03, charts ANA-02 |

## Try it

The JSON API (used by tests and for checking things by hand):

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

## Code map for feature work

- `core/db.py`: `fetch_all`, `fetch_one`, `fetch_value`, `execute`, `insert`, `call_procedure`, `safe_order_by`. Always pass values as parameters; never build SQL from user input.
- `core/transactions.py`: `run_transaction` (atomic, retries deadlocks), `lock_trips` → `lock_group` → `lock_passengers` (enforced order), `named_lock` for published schedule changes.
- `core/audit.py`: `write_audit` inside the same transaction, `entity_key(trip=…, group=…)`.
- `accounts/guards.py`: page guards (`@public_page`, `@customer_required`, `@verified_customer_required`, `@staff_required(...)`, `@staff_permission_required(...)`), mixins and DRF permissions; `home_url_for(user)`.
- `core/navigation.py`: every role's sidebar; templates extend `layouts/public|customer|staff.html` (docs/07).
- `cruises/queries.py`: catalog/cruise reads, search filters, Q1 `list_available_rooms`, and `get_group_balance` (from the `GSC_V_GROUP_BALANCE` view).
- `bookings/queries.py`: the signed-in customer's reservations (with bill and UPCOMING/PAST/CANCELLED), traveller count, recent payments; `reference(trip, group)` builds `CARE-0101-0003`. Always pass `request.user.id`.
- `bookings/travellers.py`: every traveller profile change (create, update, delete): lock the passenger row, check owner, check reservation membership, write and audit in one transaction.
- `bookings/wizard.py`: booking draft kept in the session only (no DB writes or locks between pages); `build_state` re-checks it against the database on every page; step checks (adult, bed capacity, package age). `bookings/billing.py`: the bill formula for a draft, the same as `GSC_V_GROUP_BALANCE` (tested against it).
- `accounts/services.py`: every account change (register, password reset, verification, profile, password); pages and API both call it.
- `core/middleware.py`: friendly page for `DomainError` raised by HTML views; JSON errors come from `core/api.py`.
- `templates/partials/field.html`, `form_errors.html`: form rendering; `static/css/care.css`, `static/js/care.js` (docs/07).

Sample prompts
- Implement task CUS-01 from the implementation roadmap. Follow AGENTS.md and all referenced specification sections.

- Implement Phase 3 of the implementation roadmap. Complete the tasks in dependency order and update the checklist as each task is verified.

- Review the implementation roadmap, inspect the existing codebase and identify the next incomplete task that is ready for development.