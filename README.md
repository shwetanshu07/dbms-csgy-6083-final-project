# CARE Cruise Line — Part 2 development specification

CS-GY 6083 · Principles of Database Systems · Fall 2026 · Three-person group project

A Django 5.2 / MySQL 8.4 cruise booking and employee management system. The database, accounts, role guards, layouts and the public website run today; booking, payments, the employee workspaces, stored procedures and the six report queries are in progress. **What is done and who owns what: [docs/06_IMPLEMENTATION_ROADMAP.md](docs/06_IMPLEMENTATION_ROADMAP.md)** (the only status list; update it in the same PR as your code).

Contents: [Quick start (Docker only)](#quick-start-docker-only) · [Documentation](#documentation) · [Branching](#branching-and-pull-requests) · [Database setup](#database-setup) · [Run the site](#run-the-site) · [Pages](#pages) · [Assignment requirements](#assignment-requirements-where-they-are-covered) · [Booking race demo](#booking-race-demo-two-mysql-sessions) · [Payment race demo](#payment-race-demo-two-mysql-sessions) · [JSON API](#try-it) · [Code map](#code-map-for-feature-work)


## Quick start (Docker only)

The fastest way to run the site: everything (MySQL and the Django site) runs in Docker, so you need nothing else installed. Developers who run tests or `make` targets also need the host setup in [Database setup](#database-setup).

**You need:** [Docker Desktop](https://www.docker.com/products/docker-desktop/) (running) and `git`. Run the commands in a terminal at the repository root: macOS/Linux, or Git Bash / WSL on Windows.

### First time

```bash
# 1. Settings: the example values work as they are for local use.
cp backend/.env.example backend/.env

# 2. Build and start everything (the first build takes a few minutes).
docker compose up --build
```

`docker compose up` runs four services in order. Only `mysql` and `web` keep running:

1. `mysql` starts. On a new volume, `docker/mysql-init` creates the `care_migrator` and `care_app` accounts.
2. `setup` runs `docker/django-setup.sh` as `care_migrator`. It applies migrations (tables, procedures and views). On an **empty** database it also creates the employee groups and the four demo accounts, loads the seed (`Seed loaded: 219 SQL-managed rows, all counts match.`) and then the sample data (`Sample data loaded.`, see [Sample data](#sample-data)). Then it exits.
3. `grants` gives `care_app` its per-table privileges from `database/grants.sql` as MySQL root, inside the `mysql` image, and exits.
4. `web` starts the site as `care_app`. It waits for steps 2 and 3, and does not start if either fails (`docker compose logs setup grants` shows why).

Open **http://localhost:8000** and sign in with `maya` (customer), `admin`, `ops` or `finance`. The password for all four is `CareDemo!2026` (`DEMO_ACCOUNT_PASSWORD` in `backend/.env`).

### Every day

```bash
docker compose up            # start MySQL + site (setup and grants rerun first); logs here, Ctrl+C stops
docker compose up -d         # or: start in the background
docker compose logs -f web   # watch the site's output (also where emails are printed)
docker compose down          # stop both; the database is kept
```

Code edits in `backend/` reload the site automatically. Emails (account confirmation, password reset) are printed in the `web` log; copy the link from there.

Demo mode (the site's own error pages, as in `make demo`): set `DJANGO_DEBUG=false` and `DJANGO_LOCAL_HTTP=true` in `backend/.env`, then `docker compose up -d --force-recreate web`. Set them back for development.

### After pulling new code

```bash
docker compose up --build    # --build only matters if pyproject.toml / uv.lock changed
```

New migrations and grants are applied automatically before the site starts. Your data is kept; the demo accounts and seed are never loaded twice.

### Start over with a fresh database

`docker compose down -v` **deletes the database**. The next `docker compose up` builds it again from scratch, with the demo accounts and seed.

### Share the site with ngrok

[ngrok](https://ngrok.com/) gives your local site a temporary public `https://` address, e.g. to show it to a teammate.

1. Install ngrok and add your token once: `ngrok config add-authtoken <your-token>` (from the ngrok dashboard).
2. In `backend/.env`, allow the ngrok host and trust it for form posts (otherwise sign-in fails with a CSRF error):
   ```
   DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1,.ngrok-free.app
   DJANGO_CSRF_TRUSTED_ORIGINS=https://*.ngrok-free.app
   ```
   Apply the change: `docker compose up -d --force-recreate web`.
3. With the site running, in a second terminal: `ngrok http 8000`. Open the `https://….ngrok-free.app` address it prints (click **Visit Site** on ngrok's notice page).

The site runs with `DJANGO_DEBUG=true`, so error pages show code and settings, and the demo passwords are public. Share the address only with people you trust and stop ngrok (Ctrl+C) when done. Emailed links still point to `APP_BASE_URL` (`http://localhost:8000`); set it to the ngrok address and recreate `web` if someone else needs them.

### Troubleshooting

| Problem | Fix |
|---|---|
| `Cannot connect to the Docker daemon` | Start Docker Desktop and wait until it is running. |
| `port is already allocated` (3306 or 8000) | Another MySQL or server is using it. Stop it (for example `make run` in another terminal), or move MySQL: set `DB_PORT=3307` in `backend/.env` **and** in a repo-root `.env` (create it; it is gitignored). Compose reads published ports only from the shell or that root file; the `make` targets read `backend/.env`. `WEB_PORT=8001` in the root `.env` moves the site. |
| `Access denied for user 'care_app'` / `'care_migrator'` | The MySQL volume predates the two accounts. `docker compose down -v`, then `docker compose up`. |
| `web` never starts / `dependency failed to start` | `setup` or `grants` failed: `docker compose logs setup grants`. A half-applied migration needs a fresh database (`docker compose down -v`). |
| `400 Bad Request` or `CSRF verification failed` through ngrok | Do step 2 of [Share the site with ngrok](#share-the-site-with-ngrok) and recreate `web`. |
| ngrok `ERR_NGROK_8012` | The site is not running: `docker compose ps`, then `docker compose up -d`. |


## Documentation

| File | Purpose |
|---|---|
| `docs/01_PROJECT_SPECIFICATION.md` | Business rules, scope, assumptions, rubric |
| `docs/02_DATABASE_DESIGN.md` | Original schema, changes, constraints, migration |
| `docs/03_FEATURES_AND_WORKFLOWS.md` | Pages, roles, workflows and validations |
| `docs/04_DATABASE_OPERATIONS.md` | SQL reports, routines, locks, indexes |
| `docs/05_TECHNICAL_GUIDELINES.md` | Technical architecture, security, conventions |
| `docs/06_IMPLEMENTATION_ROADMAP.md` | Implementation phases and checklists |
| `docs/07_UI_STYLE_GUIDE.md` | Layouts, guards, menus, colors, type and CSS classes for every page |


## Branching and pull requests

All work goes through the `dev` branch. Nobody pushes to `main` directly; `main` only receives tested merges from `dev`.

1. Start from the latest `dev`: `git checkout dev && git pull`.
2. Create one branch per roadmap task, named with the task ID: `git checkout -b cus-04-confirm-booking`.
3. Before opening the PR, pull `dev` again and merge or rebase it into your branch, then run `make check` and `make test`.
4. Open the pull request **into `dev`**, not `main`. One teammate reviews and merges it. GitHub runs `make check` and `make test` on MySQL 8.4 for every PR (`.github/workflows/tests.yml`, about 10 minutes); merge only with a green check. If it fails, open **Details** on the PR to see which test broke, and fix your code rather than someone else's test.
5. Pull `dev` after every merge so your next branch starts from the team's current code.
6. When `dev` is stable (tests pass, demo path works), one PR from `dev` into `main`, reviewed by the team.

Shared files that more than one task edits: `database/04_stored_procedures.sql` (each owner keeps to their own section) and `backend/schema/migrations/` (check the latest number on `dev` before naming yours; see the header of `04_stored_procedures.sql`). Sidebar entries for every role live in `backend/core/navigation.py`.


## Database setup

Other `make` targets: `migrate`, `grants`, `demo-accounts`, `seed`, `sample-data`, `check`, `test`. `make reset-db` **destroys** the dev database; the seed and demo accounts can only be loaded into a fresh one.

0. Prerequisites: Docker Desktop and [uv](https://docs.astral.sh/uv/). On macOS, `mysqlclient` compiles against the MySQL client library:
   ```bash
   brew install uv mysql-client pkg-config
   export PKG_CONFIG_PATH="/opt/homebrew/opt/mysql-client/lib/pkgconfig"   # add to ~/.zshrc
   cd backend && uv sync
   ```
   `uv sync` also installs the dev tools, including [Playwright](https://playwright.dev/python/) for browser checks of the running site. Its browser is not a Python package, so download it once per machine: `cd backend && uv run playwright install chromium`.
1. Copy `backend/.env.example` to `backend/.env` and fill in both database accounts (`care_migrator`, `care_app`). If you had the old container running, recreate its volume once (`docker compose down -v`) so the init script creates the two accounts.
2. Start MySQL: `make db-up` (or `docker compose up -d`, which also starts the site container; see [Run the site](#run-the-site)). On a fresh volume, `docker/mysql-init` creates the two accounts.
3. Run `make reset-db`, which:
   1. drops and recreates the database (root);
   2. runs `manage.py migrate` as `care_migrator`, creating `GSC_USER`, the Django framework tables and the 22 tables from `database/01_schema.sql` (applied by the `schema` app's migration);
   3. applies `database/grants.sql` (root);
   4. runs `manage.py create_demo_data` to create the groups, permissions and the `maya`, `admin`, `ops` and `finance` accounts;
   5. runs `manage.py load_seed` to load `database/02_seed_data.sql` and print row counts (expected: 219 SQL-managed rows).
   6. runs `manage.py load_sample_data` to add the sample cruises, customers, bookings and payments (see [Sample data](#sample-data)).
4. Run the site: see [Run the site](#run-the-site). It connects as `care_app`.

Do not create other accounts (for example with `createsuperuser`) before the seed: it requires exactly four. Schema changes after the baseline freeze are new migrations in the `schema` app (see `docs/02_DATABASE_DESIGN.md` D5). Use the Docker MySQL only.

## Run the site

```bash
make db-up                       # start MySQL (after a restart)
make reset-db                    # optional: fresh database with the seed and demo accounts
make run                         # development: detailed error pages
make demo                        # or: like production, for demos and click-throughs
```

Open http://localhost:8000. If port 3306 is taken on your machine, set `DB_PORT=3307` in `backend/.env`. Stop either one with Ctrl+C; they use the same port, so run one at a time.

**Or with Docker Compose only:** `docker compose up` runs the same development server in a container and prepares the database first (migrations, grants, and demo accounts and seed on an empty database); see [Quick start (Docker only)](#quick-start-docker-only). The `web` service (`backend/Dockerfile`) reads `backend/.env`, connects to the `mysql` service, and mounts `backend/` and `database/`, so code edits reload without a rebuild; rebuild (`--build`) after `pyproject.toml` or `uv.lock` changes. It uses port 8000 like `make run`, so run one or the other. The host `make` targets (`reset-db`, `migrate`, `test`, …) work against the same MySQL either way.

| | `make run` (development) | `make demo` (demo mode) |
|---|---|---|
| Mistyped address or someone else's record | Django's yellow debug page, listing every URL | The site's own "Page not found" page |
| A crash (bug) | Traceback, variables and SQL in the browser | "Something went wrong" page; full traceback in the terminal |
| JSON API in the browser | Clickable browsable API | Plain JSON |
| Sign-in, booking, database, emails printed in the terminal, auto-reload on save | Same | Same |

Use `make run` while building and debugging, and `make demo` for the presentation or to see the site as visitors do. Demo mode is `DJANGO_DEBUG=false` plus `DJANGO_LOCAL_HTTP=true`, which only lets sign-in cookies and emails work over plain `http://localhost` (`config/settings.py`); it refuses to start if `DJANGO_ALLOWED_HOSTS` contains anything but local addresses. Nothing in `backend/.env` needs to change. Server errors and "Not Found" warnings print in the terminal in both modes.

| Account | Role | Lands on |
|---|---|---|
| `maya` | Customer (email confirmed; owns the seed reservation on cruise 101) | Customer dashboard (`/my/dashboard/`) |
| `ops` | Operations Manager | Operations dashboard (Account settings until OPS-01) |
| `finance` | Finance Employee | Finance dashboard (`/staff/finance/`) |
| `admin` | Administrator | Admin dashboard (Account settings until ADM-01) |

All four use `DEMO_ACCOUNT_PASSWORD` from `backend/.env` (default `CareDemo!2026`). Sign in with the username or the email. Emails (confirmation, password reset) are printed in the terminal running the site (`make run` or `make demo`); open the link from there.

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
| `/my/travelers/`, `/my/travelers/add/`, `/my/travelers/<id>/edit/`, `/my/travelers/<id>/delete/` | Customers (own profiles; others 404) | `bookings/views.py` `traveler_*` (+ `bookings/forms.py`, `bookings/travelers.py`) | `bookings/travelers.html`, `traveler_form.html`, `traveler_delete.html` | CUS-02 |
| `/my/book/<trip_id>/` then `travelers/`, `rooms/`, `packages/`, `review/` | Verified customers; open future cruises only | `bookings/wizard_views.py` (+ `bookings/wizard.py`, `bookings/billing.py`) | `bookings/wizard_*.html` | CUS-03 |
| `/my/book/<trip_id>/confirm/` (POST), `/my/book/<trip_id>/confirmed/<group_no>/` | Verified customers / owner only | `bookings/wizard_views.py` `confirm_step`, `done` (+ `bookings/booking.py`) | `bookings/wizard_done.html` | CUS-04 |
| `/my/reservations/`, `/my/reservations/<trip_id>/<group_no>/` | Customers (own reservations; others 404) | `bookings/reservation_views.py` `reservation_list`, `reservation_detail` | `bookings/reservations.html`, `reservation_detail.html` | CUS-05 |
| `/my/reservations/<trip_id>/<group_no>/cancel/`, `.../packages/` | Owner; cancel only if unpaid, both only before boarding | `bookings/reservation_views.py` `reservation_cancel`, `reservation_add_packages` | `bookings/reservation_cancel.html`, `reservation_packages.html` | CUS-05 |
| `/my/reservations/<trip_id>/<group_no>/edit/` then `travelers/`, `rooms/`, `packages/`, `review/`, `save/` (POST) | Verified owner; unpaid, before boarding | `bookings/wizard_views.py` (same steps, `Flow` in edit mode) | `bookings/wizard_*.html` | CUS-05 |
| `/my/reservations/<trip_id>/<group_no>/pay/` | Verified owner; active, before boarding, balance due | `payments/views.py` `pay` (+ `payments/forms.py`, `payments/services.py`) | `payments/pay.html` | PAY-01 |
| `/my/payments/<payment_id>/` | Customers (own payments; others 404) | `payments/views.py` `receipt` | `payments/receipt.html` | PAY-01 |
| `/my/payments/` | Customers (own payments only) | `payments/views.py` `history` (+ `payments/queries.py`) | `payments/history.html` | PAY-02 |
| `/staff/finance/` | Finance, Administrator (`view_payments`) | `payments/finance_views.py` `dashboard` (+ `payments/finance_queries.py`) | `finance/dashboard.html` | FIN-01 |
| `/staff/finance/reservations/`, `/staff/finance/reservations/<trip_id>/<group_no>/` | Finance, Administrator (`view_payments` + `view_reservations`) | `payments/finance_views.py` `reservation_list`, `reservation_detail` | `finance/reservations.html`, `finance/reservation_detail.html` | FIN-01 |
| `/staff/finance/balances/` | Finance, Administrator | `payments/finance_views.py` `balances` | `finance/balances.html` | FIN-01 |
| `/staff/finance/payments/`, `/staff/finance/payments.csv` | Finance, Administrator | `payments/finance_views.py` `ledger`, `ledger_csv` | `finance/payments.html` | FIN-01 |
| `/staff/finance/reservations/<trip_id>/<group_no>/record-payment/` | Finance, Administrator (`record_offline_payment`); active, before boarding, balance due | `payments/finance_views.py` `record_payment` (+ `payments/services.py`, `payments/request_keys.py`) | `finance/record_payment.html` | FIN-02 |
| `/staff/finance/analytics/` | Finance, Administrator (`view_financial_reports`) | `payments/finance_views.py` `analytics_page` (+ `payments/analytics.py`, `database/05_analytics_queries.sql`) | `finance/analytics.html` | ANA-01 Q5–Q6, ANA-02 |
| `/staff/admin/analytics/` | Administrator (`view_operational_reports`) | `administration/views.py` `analytics` (+ `payments/analytics.py`, `database/05_analytics_queries.sql`) | `administration/analytics.html` | ANA-01 Q1–Q4, ANA-02 |
| `/staff/admin/standard-prices/` | Administrator (`manage_standard_prices`) | `administration/views.py` `standard_prices` (+ `administration/pricing.py`, `administration/forms.py` `StandardPriceForm`) | `administration/standard_prices.html` (grid: `operations/_fare_matrix.html`) | ADM-02 |
| `/staff/trips/<id>/photo/`, `/staff/catalogs/rooms/<type_id>/photo/` (POST) | Operations, Administrator (`manage_trips` / `manage_ports_catalog`) | `cruises/trip_views.py` `trip_photo`, `cruises/staff_views.py` `room_type_photo` (+ `core/images.py`) | "Cruise photo" card in `operations/trip_detail.html`, Photo column in `operations/catalogs.html` | OPS-06 |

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
| Transactions | `core/transactions.run_transaction` (atomic, audit in the same transaction) | `core/test_transactions.py`, `core/test_audit.py`, `bookings/test_travelers.py` | Helper done; traveler changes CUS-02, booking CUS-04 and booking changes CUS-05 done (`bookings/booking.py`; rollback tests in `bookings/test_booking.py`, every rejection leaves no rows in `bookings/test_reservations.py`); payment PAY-01 done (`payments/services.py`; every refusal leaves no payment or audit row and a payment rolls back with its transaction in `payments/test_procedure.py`) |
| Concurrency and locking | `lock_trips` → `lock_group` → `lock_passengers` (enforced order), `named_lock('CARE_SHIP_SCHEDULE')`, `innodb_lock_wait_timeout = 10` (MySQL's `FOR UPDATE WAIT 10`) | `core/test_transactions.py` (lock waits, timeouts, deadlock retry), `bookings/test_travelers.py` `ConcurrencyTests` (profile edit waits for a booking's passenger lock), `bookings/test_booking.py` `ConcurrencyTests` (same room: exactly one wins; different rooms: distinct group numbers), `bookings/test_reservations.py` `ConcurrencyTests` (a booking waits for a cancel, then gets the freed room; the same package added twice at once is added once), `payments/test_concurrency.py` (two payments that together overpay: exactly one wins; a payment waits and then sees the new balance; cancel vs pay in both orders; the same request twice at once records one payment; a key reused on another reservation is caught by the UNIQUE index) and the two-session demos for [booking](#booking-race-demo-two-mysql-sessions) and [payment](#payment-race-demo-two-mysql-sessions) | Helpers done; same-room race CUS-04, cancel/add races CUS-05, publish race OPS-04, overpay/cancel-vs-pay races PAY-01 and standard-matrix save races ADM-02 (`administration/test_standard_prices.py` `ConcurrencyTests`: a save waits for the matrix lock, two admins saving the same page: exactly one wins) done; demo QA-01 |
| Payment idempotency | `REQUEST_KEY` UUID per intentional payment, kept in the session and the form (`payments/views.py`), replayed or refused by `GSC_SP_RECORD_PAYMENT`, `GSC_UQ_PAYMENT_REQUEST_KEY` plus one retry for simultaneous requests (`payments/services.py`) | `payments/test_procedure.py` `RequestKeyTests`, `payments/test_pages.py` `RequestKeyPageTests` (reload keeps the key; resubmit returns the first receipt; a lost response then a reload shows the payment), `payments/test_concurrency.py` | Done (PAY-01) |
| Deadlock handling | `run_transaction`: retry the whole unit up to twice on 1213, roll back on 1205 | `core/test_transactions.py` | Done |
| Stored procedures called by the web server | `database/04_stored_procedures.sql`: `GSC_SP_CREATE_BOOKING`, `GSC_SP_EDIT_BOOKING`, `GSC_SP_CANCEL_BOOKING`, `GSC_SP_ADD_PACKAGES` with shared steps `GSC_SP_LOCK_OWN_GROUP`, `GSC_SP_CHECK_MEMBERS`, `GSC_SP_CHECK_PACKAGES`, `GSC_FN_GROUP_SNAPSHOT` (migrations `schema/0003_booking_procedures.py`, `0004_booking_changes.py`); `GSC_SP_RECORD_PAYMENT` (migration `schema/0008_payment_procedure.py`); `GSC_SP_CHECK_STANDARD_PRICES` (migration `schema/0009_standard_prices.py`); `core/db.call_procedure` | `bookings/test_booking.py`, `bookings/test_reservations.py`, `payments/test_procedure.py`, `schema/tests.py` (every routine `SQL SECURITY INVOKER`) | Booking CUS-04, CUS-05, payment PAY-01 and standard-rate check ADM-02 done; OPS-03, OPS-04 |
| Six business SQLs (Q1–Q6) | Q1 `cruises/queries.list_available_rooms` (cruise page and booking wizard); Q5 as view `GSC_V_GROUP_BALANCE`; report queries in `database/05_analytics_queries.sql`, run by `payments/analytics.py` with inputs bound as MySQL user variables; the page shows results only: Q5 `Q5_RESERVATION_BALANCES` (WITH, four CTEs) and Q6 `Q6_TOP_CRUISES_BY_CASH` (top N) on `/staff/finance/analytics/`; Q1–Q4 (`Q1_AVAILABLE_ROOMS`, `Q2_REPEAT_GUESTS`, `Q3_BED_UTILIZATION`, `Q4_PACKAGE_CROSS_SELL`) on `/staff/admin/analytics/` | `cruises/test_pages.py` (Q1), `payments/test_finance_analytics.py` (Q5 equals `GSC_V_GROUP_BALANCE` row for row; Q6 zero-payment cruises, ties, date window), `administration/test_business_analytics.py` (Q1–Q4) | Done |
| Extra credit: UDFs, audit history, password reset, Docker, charts, CSV export | `GSC_FN_AGE_AT_DATE`, `GSC_FN_PACKAGE_CHARGE`; `core/audit.py`; AUTH-03 pages; `docker-compose.yml`; finance charts on `/staff/finance/analytics/` (Chart.js: monthly cash columns, payment status pie; `FIN_MONTHLY_CASH`, `FIN_PAYMENT_STATUS`); operational charts on `/staff/admin/analytics/` (rooms booked, bed use, package sales `OPS_PACKAGE_SALES`); payment ledger CSV export `/staff/finance/payments.csv` (spreadsheet formulas neutralized) | `core/test_audit.py`, `accounts/test_pages.py`, `payments/test_finance_analytics.py`, `payments/test_finance_ledger.py`, `administration/test_business_analytics.py` | Done; charts and CSV done; index experiment ANA-03 |

## Sample data

The seed has one cruise and one reservation. `load_sample_data` (`backend/core/management/commands/load_sample_data.py`) adds, with dates relative to the day it runs:

- 4 completed cruises in the past year (Feb–Oct), 11 to 16 rooms each, all paid, with 33 repeat guests (Q2); the Williamses sailed three times.
- A holiday cruise sailing in a week, closed for sales and nearly sold out (22 of 28 rooms); 3 more open cruises next year; a draft (Gulf Coast and Yucatan) that overlaps the open Southern Caribbean cruise, so publishing it shows the schedule rule refusing; and a canceled cruise.
- 37 more customers (85 travelers, including children under 5 and guests over 21), 3 more staff accounts (one inactive). Upcoming cruises have 6 to 22 of their 28 rooms booked, fewer the further out they sail.
- Reservations with packages and fully paid, partly paid and unpaid balances, and 2 canceled reservations.
- On cruise 101, three of the four Haven Suites are booked: room 404 is the last one, for a live "two customers, one last room" demo in the website.

Past cruises are inserted directly in one transaction, with one system audit row (the site cannot create a cruise in the past). Everything else goes through the same functions as the pages: operations creates and publishes the cruises, customers book through `GSC_SP_CREATE_BOOKING`, payments go through `GSC_SP_RECORD_PAYMENT`, so their audit rows are the real ones. Those rows, and the booking, payment and cancel dates, are then backdated over the past year, so reservations and payments arrive gradually rather than all on the day it ran. The command ends with the integrity checks from docs/04 O2 and fails if any breaks. Sample customers and staff sign in with `DEMO_ACCOUNT_PASSWORD` (the staff are shown as having completed their setup link long ago; Alex Kim is deactivated). Operations work is shared between `ops` and Jordan Rivera, and offline payments between `finance` and Priya Nair.

It loads once, right after the seed (`docker compose up` on an empty database and `make reset-db` do this for you). If it stops part-way, reset the database and run it again.

## Booking race demo (two MySQL sessions)

For the presentation (docs/04 O3, docs/06 CUS-04). Two terminals each confirm a booking for the same room on cruise 101 through the same stored procedure the website calls. Run against a fresh `make reset-db` database; afterwards run `make reset-db` again to remove the demo rows.

Open two terminals in the repository root and connect both as the website account:

```bash
docker compose exec mysql sh -c 'MYSQL_PWD="$DB_APP_PASSWORD" mysql -u"$DB_APP_USER" "$MYSQL_DATABASE"'
```

Once, in either session, create two travelers for Maya:

```sql
SELECT id INTO @maya FROM GSC_USER WHERE username = 'maya';
INSERT INTO GSC_PASSENGER (FIRST_NAME, LAST_NAME, DOB, GENDER, NATIONALITY, STREET_ADDRESS, CITY, STATE, POSTAL_CODE, COUNTRY_CODE, MANAGED_BY_USER_ID)
VALUES ('Demo', 'One', '1990-01-01', 'F', 'US', '1 Main St', 'Boston', 'MA', '02101', 'US', @maya),
       ('Demo', 'Two', '1991-01-01', 'M', 'US', '1 Main St', 'Boston', 'MA', '02101', 'US', @maya);
```

In **both** sessions (session A uses `'One'`, session B uses `'Two'`):

```sql
SET SESSION transaction_isolation = 'READ-COMMITTED';   -- same as the website
SET SESSION innodb_lock_wait_timeout = 10;              -- MySQL's FOR UPDATE WAIT 10
SELECT id INTO @maya FROM GSC_USER WHERE username = 'maya';
SELECT PASSENGER_ID INTO @pid FROM GSC_PASSENGER WHERE FIRST_NAME = 'Demo' AND LAST_NAME = 'One';
```

Then:

| Step | Session A | Session B |
|---|---|---|
| 1 | `START TRANSACTION;` then `CALL GSC_SP_CREATE_BOOKING(@maya, 101, JSON_ARRAY(JSON_OBJECT('passenger_id', @pid, 'room_no', 903)), JSON_ARRAY());` returns `GROUP_NO 19` (groups 1–18 are the seed's and the sample data's). Do not commit yet: A now holds the trip row lock. | |
| 2 | | Same two statements (room 903). It **waits** on the trip row lock. |
| 3 | `COMMIT;` | Immediately fails: `ERROR 1644 (45000): room_taken: Room 903 was just booked by someone else. Choose another room.` Then `ROLLBACK;` |

Variations:

- In step 3, wait more than 10 seconds before committing A: B fails with `ERROR 1205 (HY000): Lock wait timeout exceeded` after exactly 10 seconds and its transaction must be rolled back. This happens even if B asks for a different room, because every booking on the same cruise waits for the trip row.
- Use a different room in B (e.g. 904): after A commits, B succeeds with the next number, `GROUP_NO 20`.
- `SELECT * FROM GSC_V_GROUP_BALANCE WHERE TRIP_ID = 101;` shows the new reservations and their bills.

Use `SELECT ... INTO @var` for the lookups as above, not `SET @var = (SELECT ...)`: MySQL runs a subquery inside `SET` as a locking read, so B would block on that lookup (on A's locked traveler row) instead of on the trip lock, which is confusing to explain.

These steps were run on MySQL 8.4 on 2026-12-11 with the results shown; the automated equivalents are in `bookings/test_booking.py` `ConcurrencyTests`.

## Payment race demo (two MySQL sessions)

For the presentation (docs/04 O5, docs/06 PAY-01). Two terminals call `GSC_SP_RECORD_PAYMENT`, the same procedure the website calls, and show the three payment protections: no overpayment, no cancel-vs-pay race, and the request key. Run against a fresh `make reset-db` database and run `make reset-db` again afterwards (the website account cannot delete payments: `GSC_PAYMENT` is append-only for it).

**Why it works.** A payment locks the trip row, then the reservation's group row (`FOR UPDATE`), and only then reads the balance from `GSC_V_GROUP_BALANCE`. Every writer that changes a bill (payment, cancel, add packages, edit) takes the same two locks in the same order, so a second writer waits and then re-checks against committed data. The group lock is what makes payments safe; the trip lock is there so every reservation writer uses one lock order (docs/04 O5 design note).

Open two terminals and connect both as the website account (same command as the booking demo):

```bash
docker compose exec mysql sh -c 'MYSQL_PWD="$DB_APP_PASSWORD" mysql -u"$DB_APP_USER" "$MYSQL_DATABASE"'
```

In **both** sessions:

```sql
SET SESSION transaction_isolation = 'READ-COMMITTED';
SET SESSION innodb_lock_wait_timeout = 10;
SELECT id INTO @maya FROM GSC_USER WHERE username = 'maya';
SELECT id INTO @fin FROM GSC_USER WHERE username = 'finance';
```

Once, in either session, book two unpaid reservations for Maya (groups 19 and 20; 1–18 already exist) for the cancel demos:

```sql
INSERT INTO GSC_PASSENGER (FIRST_NAME, LAST_NAME, DOB, GENDER, NATIONALITY, STREET_ADDRESS, CITY, STATE, POSTAL_CODE, COUNTRY_CODE, MANAGED_BY_USER_ID)
VALUES ('Demo', 'Pay', '1990-01-01', 'F', 'US', '1 Main St', 'Boston', 'MA', '02101', 'US', @maya),
       ('Demo', 'Cancel', '1991-01-01', 'M', 'US', '1 Main St', 'Boston', 'MA', '02101', 'US', @maya);
SELECT PASSENGER_ID INTO @p1 FROM GSC_PASSENGER WHERE FIRST_NAME = 'Demo' AND LAST_NAME = 'Pay';
SELECT PASSENGER_ID INTO @p2 FROM GSC_PASSENGER WHERE FIRST_NAME = 'Demo' AND LAST_NAME = 'Cancel';
CALL GSC_SP_CREATE_BOOKING(@maya, 101, JSON_ARRAY(JSON_OBJECT('passenger_id', @p1, 'room_no', 903)), JSON_ARRAY());  -- GROUP_NO 19, $1,015.00
CALL GSC_SP_CREATE_BOOKING(@maya, 101, JSON_ARRAY(JSON_OBJECT('passenger_id', @p2, 'room_no', 904)), JSON_ARRAY());  -- GROUP_NO 20, $1,120.00
SELECT GROUP_NO, Total_Due, Paid, Outstanding_Balance, Payment_Status FROM GSC_V_GROUP_BALANCE WHERE TRIP_ID = 101;
```

Group 1 (the seed) owes $1,960.00 of $2,460.00.

**1. Overpayment race.** Two payments that each fit the $1,960.00 balance but not together:

| Step | Session A (Maya, online) | Session B (Finance, offline) |
|---|---|---|
| 1 | `START TRANSACTION;` then `CALL GSC_SP_RECORD_PAYMENT(@maya, 101, 1, 1500.00, 'CREDIT_CARD', 'aaaaaaaa-0000-4000-8000-000000000001');` returns the receipt with `BALANCE 460.00`. Do not commit: A holds the trip and group locks. | |
| 2 | | `START TRANSACTION;` then `CALL GSC_SP_RECORD_PAYMENT(@fin, 101, 1, 1000.00, 'CASH', 'bbbbbbbb-0000-4000-8000-000000000001');` **waits**. |
| 3 | `COMMIT;` | Immediately fails: `ERROR 1644 (45000): exceeds_balance: The amount is more than the outstanding balance of $460.00.` Then `ROLLBACK;` |

**2. Request key (retry vs. new payment).** In session A, send step 1's call again unchanged: it returns the same `PAYMENT_ID` with `REPLAYED 1` and inserts nothing. Change only the amount (`1400.00`, same key): `ERROR 1644 (45000): request_key_conflict: This payment request was already used with different details. Reload the page to start a new payment.` `SELECT COUNT(*) FROM GSC_PAYMENT WHERE REQUEST_KEY = 'aaaaaaaa-0000-4000-8000-000000000001';` is 1.

**3. Pay first, cancel second.**

| Step | Session A | Session B |
|---|---|---|
| 1 | `START TRANSACTION;` then `CALL GSC_SP_RECORD_PAYMENT(@maya, 101, 19, 100.00, 'DEBIT_CARD', 'cccccccc-0000-4000-8000-000000000001');` (`BALANCE 915.00`). Do not commit. | |
| 2 | | `START TRANSACTION;` then `CALL GSC_SP_CANCEL_BOOKING(@maya, 101, 19);` **waits**. |
| 3 | `COMMIT;` | Fails: `ERROR 1644 (45000): paid_no_cancel: A reservation with a payment cannot be canceled; refunds are not offered.` Then `ROLLBACK;` |

**4. Cancel first, pay second.**

| Step | Session A | Session B |
|---|---|---|
| 1 | `START TRANSACTION;` then `CALL GSC_SP_CANCEL_BOOKING(@maya, 101, 20);` Do not commit. | |
| 2 | | `START TRANSACTION;` then `CALL GSC_SP_RECORD_PAYMENT(@maya, 101, 20, 100.00, 'DEBIT_CARD', 'dddddddd-0000-4000-8000-000000000001');` **waits**. |
| 3 | `COMMIT;` | Fails: `ERROR 1644 (45000): reservation_canceled: This reservation is canceled.` Then `ROLLBACK;` |

Variation: in step 3 of any demo, wait more than 10 seconds before A ends its transaction. B fails with `ERROR 1205 (HY000): Lock wait timeout exceeded; try restarting transaction` 10 seconds after it started waiting.

These steps were run on MySQL 8.4 on 2026-12-12 (scripted, B starting one second after A and A holding its transaction for four seconds) with the results shown. In each demo B returned within a few milliseconds of A's commit, about three seconds after it called. In the timeout variation B failed 10.03 seconds after its call. The automated equivalents are in `payments/test_concurrency.py`.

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
     -d '{"login":"maya.chen@gmail.com","password":"CareDemo!2026"}' http://localhost:8000/api/auth/login/
curl -b jar http://localhost:8000/api/auth/me/
```

## Code map for feature work

- `core/db.py`: `fetch_all`, `fetch_one`, `fetch_value`, `execute`, `insert`, `call_procedure`, `safe_order_by`. Always pass values as parameters; never build SQL from user input.
- `core/transactions.py`: `run_transaction` (atomic, retries deadlocks), `lock_trips` → `lock_group` → `lock_passengers` (enforced order), `named_lock` for published schedule changes.
- `core/audit.py`: `write_audit` inside the same transaction, `entity_key(trip=…, group=…)`.
- `accounts/guards.py`: page guards (`@public_page`, `@customer_required`, `@verified_customer_required`, `@staff_required(...)`, `@staff_permission_required(...)`), mixins and DRF permissions; `home_url_for(user)`.
- `core/navigation.py`: every role's sidebar; templates extend `layouts/public|customer|staff.html` (docs/07).
- `cruises/queries.py`: catalog/cruise reads, search filters, Q1 `list_available_rooms`, and `get_group_balance` (from the `GSC_V_GROUP_BALANCE` view).
- `bookings/queries.py`: the signed-in customer's reservations (with bill and UPCOMING/PAST/CANCELLED), traveler count, recent payments; `reference(trip, group)` builds `CARE-0101-0003`. Always pass `request.user.id`.
- `bookings/travelers.py`: every traveler profile change (create, update, delete): lock the passenger row, check owner, check reservation membership, write and audit in one transaction.
- `bookings/wizard.py`: booking draft kept in the session only (no DB writes or locks between pages); `build_state` re-checks it against the database on every page; step checks (adult, bed capacity, package age). `bookings/billing.py`: the bill formula for a draft, the same as `GSC_V_GROUP_BALANCE` (tested against it).
- `bookings/booking.py`: `create_booking`, `edit_booking`, `cancel_booking`, `add_packages` each run one stored procedure inside `run_transaction`; the procedure's SIGNAL codes (`room_taken`, `already_on_trip`, ...) arrive as `BusinessRuleViolation.code` (`core/db.py` parses `"<code>: <message>"`).
- `payments/services.py`: `record_payment` runs `GSC_SP_RECORD_PAYMENT` inside `run_transaction`; the only code that writes payments (customer card payments and Finance/Admin offline payments). Pass the actor from the session and the form's request key; retry once on a duplicate key. `payments/request_keys.py`: the request key kept per reservation in the session (reload is a retry; retired once the payment has been seen). `payments/methods.py`: the one list of payment methods and labels (customer vs offline). `payments/queries.py`: owner-filtered receipt and payment history reads.
- `administration/pricing.py`: `save_standard_prices`, the only code that writes `GSC_STANDARD_STATEROOM_PRICE` (ADM-02). Locks the whole matrix in `(TYPE_ID, SIDE_CODE)` order, refuses a save from an outdated page (`matrix_version`), writes the changed cells, then `GSC_SP_CHECK_STANDARD_PRICES` re-checks the matrix; audit `STANDARD_PRICES_UPDATE`. Never touches trip fares.
- `payments/finance_queries.py`: finance reads (dashboard figures, reservation search, balances, ledger). "Recorded by" and online/offline come from each payment's `PAYMENT_RECORD` audit row; travelers are names and rooms only (docs/03 F1). `payments/finance_views.py` + `finance_urls.py`: the `/staff/finance/` pages.
- `payments/analytics.py`: runs a named query from `database/05_analytics_queries.sql` (`run(name, {"trip_id": 101})` sets `@trip_id` with one bound `SET`, then runs the SQL unchanged; `sql(name)` is the text to show). Q1–Q4 are in the same file and format.
- `accounts/services.py`: every account change (register, password reset, verification, profile, password); pages and API both call it.
- `core/middleware.py`: friendly page for `DomainError` raised by HTML views; JSON errors come from `core/api.py`.
- `templates/partials/field.html`, `form_errors.html`: form rendering; `static/css/care.css`, `static/js/care.js` (docs/07).

Sample prompts
- Implement task CUS-01 from the implementation roadmap. Follow AGENTS.md and all referenced specification sections.

- Implement Phase 3 of the implementation roadmap. Complete the tasks in dependency order and update the checklist as each task is verified.

- Review the implementation roadmap, inspect the existing codebase and identify the next incomplete task that is ready for development.