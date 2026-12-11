# CARE Cruise Line — shared coding-agent instructions

This repository implements CS-GY 6083 Principles of Database Systems, Part 2, on top of the team's Part 1 Oracle relational model. The agreed target is Django 5.2 LTS, Python 3.12 and MySQL 8.4 LTS (InnoDB). These are implementation targets, not claims that dependencies are installed. Use this document as the common entry point for Codex, Claude Code and human developers.

## Documentation index

| File | Authority / contents |
|---|---|
| [01 Project Specification](docs/01_PROJECT_SPECIFICATION.md) | Scope, assignment rubric, original assumptions, new business policies and assessment requirements. |
| [02 Database Design](docs/02_DATABASE_DESIGN.md) | Physical schema, keys, foreign keys, checks, migration and data ownership. |
| [03 Features and Workflows](docs/03_FEATURES_AND_WORKFLOWS.md) | Public/customer/staff pages, role matrix, CRUD, UI and end-to-end workflows. |
| [04 Database Operations](docs/04_DATABASE_OPERATIONS.md) | Views, six required SQLs, procedures, functions, transactions, locks, payment idempotency, indexes and experiments. |
| [05 Technical Guidelines](docs/05_TECHNICAL_GUIDELINES.md) | Django architecture, integration, security, development and verification conventions. |
| [06 Implementation Roadmap](docs/06_IMPLEMENTATION_ROADMAP.md) | Task IDs, dependencies, exact section references, acceptance checks and progress. |
| [07 UI Style Guide](docs/07_UI_STYLE_GUIDE.md) | Layouts, route guards, navigation, colour/type tokens, CSS classes and formatting for every template. Read before writing any page. |
| [Mockup](docs/mockup/index.html) | Browser-only illustrative UI; not source of truth for logic, security or SQL. |
| [README](README.md) | Getting started, team workflow and demo/report expectations. |

The original Part 1 report, Part 1 assignment and Part 2 assignment are supplied by the team separately. This package intentionally omits the references folder. If present locally, consult them especially for DDL, rubric and original data. Do not fabricate missing source data. The team has supplied [01_schema.sql](database/01_schema.sql) (final SQL-managed schema) and [02_seed_data.sql](database/02_seed_data.sql) (minimal fictional development data, not the original Part 1 export). Use these files as the starting point; do not regenerate the schema or seed from the specification or mockup. Review and test them on MySQL before marking the roadmap tasks complete. Develop the remaining three SQL files incrementally as specified in 05 T2.

## Required workflow for every task

1. Read this file, roadmap, relevant linked sections of documents 01–05 and inspect existing code/migrations. Read shared business rules (01 B1–B8), role rules (03 F1) and security/transaction rules relevant to the task even when a roadmap reference is abbreviated. Follow cross-references; do not assume another agent implemented them.
2. Identify the task ID, its dependencies, existing interfaces and whether another teammate owns the task. If blocked, report the dependency rather than inventing a parallel schema or implementation.
3. Make the smallest coherent change consistent with the agreed design. Preserve physical Part 1 keys and FK order; do not add surrogate keys or new domain tables without team approval. Do not silently change business rules. Use one shared implementation of each calculation and mutation.
4. Verify with targeted tests against MySQL where SQL/locking is involved. Include authorization/negative cases for affected workflows. Never report mock results as database evidence.
5. Only check off a roadmap task after its completion criteria are met. State what changed, tests run, remaining blockers and any design questions. Do not mark other members' tasks done without verification.

## Non-negotiable design decisions

- One `GSC_USER` table; `GSC_PASSENGER` is an independent traveller entity. No customer/employee subtype or role tables. Django groups: Administrator, Operations Manager, Finance Employee only. Customers have no staff group; each employee has exactly one. No reservation agent or staff-assisted booking. Staff workspaces have no Public Website or Explore Cruises links.
- Three new custom business tables: `GSC_USER`, `GSC_AUDIT_LOG`, `GSC_STANDARD_STATEROOM_PRICE`. Preserve original 20 tables. Only four legacy tables receive Part 2 extensions, plus the approved ID-generation change; see 02 D3. `01_schema.sql` defines the 22 SQL-managed tables in their final form. One `migrate` applies everything: the `accounts` app creates `GSC_USER` and framework tables first, then the migrations-only `schema` app runs the SQL through `RunSQL` (02 D5). Never let Django generate DDL for any `GSC_` table other than `GSC_USER`. Do not create a separate legacy schema or extension script for initial setup. Preserve original table/column/constraint names and keys; use the `GSC_` prefix for any team-approved new domain tables.
- Admin maintains global standard rates; admin/operations copy and adjust draft trip rates. Published itinerary and prices frozen; bills use trip rates only.
- Booking confirmation is atomic; use trip row `SELECT ... FOR UPDATE`, then validate availability and allocate `COALESCE(MAX(GROUP_NO),0)+1` per trip. Keep cancelled group headers. No booking `REQUEST_KEY`.
- `TRIP_ID`, `PASSENGER_ID` and `PORT_ID` are `AUTO_INCREMENT` (02 D3); no named ID locks and no UUID primary keys. Only `GROUP_NO` uses per-trip `MAX()+1`.
- Login accepts username or email; usernames contain no `@` (02 D4). Pages are server-rendered templates; DRF only for small JSON endpoints with session auth (05 T1).
- The website connects as `care_app` (append-only grants on payment/audit); migrations, seed and tests use `care_migrator`; routines are `SQL SECURITY INVOKER` (02 D5 item 6, 04 O6–O7).
- Payment uses numeric auto-increment `PAYMENT_ID` and unique UUID `REQUEST_KEY`, reused on retries. Never store financial credentials or process real payments. No refunds.
- Published schedule changes acquire MySQL `GET_LOCK('CARE_SHIP_SCHEDULE',10)` on the same connection BEFORE transaction; release in finally AFTER commit/rollback. No `GSC_SCHEDULE_LOCK` table. Drafts can overlap; published trips cannot. Use bounded row-lock wait and consistent lock order (04 O3–O5).
- Pages extend `layouts/public.html`, `layouts/customer.html` or `layouts/staff.html`, carry a guard from `accounts/guards.py`, take their menu from `core/navigation.py` and use only `static/css/care.css` classes: no Bootstrap or other CSS framework, no `<style>` blocks or inline styles (docs/07).
- Use parameterized SQL/ORM; enforce backend access and ownership, not merely UI visibility. Use Django password hashing, CSRF and escaped templates. Never use root credentials in the application or commit secrets.
- MySQL, not SQLite, is the authority for transaction, procedure, constraint and performance tests. No invented EXPLAIN results or timing claims.

## Conflict resolution

Professor's assignment requirements are mandatory. The final docs 01–07 are the agreed Part 2 baseline; they supersede earlier Part 2 proposals and the mockup. Part 1 report is authoritative for unmodified schema/assumptions. If docs conflict with one another or the assignment, stop and surface the exact conflict; do not choose silently. Update the relevant specification and affected links in the same reviewed PR whenever a team-approved decision changes. Use README for setup, not an alternate spec. Keep CLAUDE.md a thin pointer to this file.
