# 06 — Implementation roadmap and checklist

Use this as the shared progress tracker. Every box starts unchecked because the supplied schema and seed still require MySQL execution and integration verification; the remaining application and SQL operations are not yet implemented. Assign a teammate in the task line before starting; check only when code, integration and targeted verification pass. No separate testing or decision-log file. Phase order is approximate; follow explicit dependencies, not phase numbers (AUTH-01 can run alongside DB-02 review and must finish before DB-03 executes the schema; CUS and OPS can parallelize after shared foundation). The supplied SQL files are inputs, not tasks to regenerate. Develop the other three SQL files incrementally with the corresponding tasks (05 T2). The task ID is stable. Read [AGENTS.md](../AGENTS.md) and all linked requirements before coding; section IDs also appear in each heading. The links below indicate minimum required reading, not permission to ignore other applicable rules.

**Common completion rule:** inspect current schema and dependencies, implement once in shared service, verify permissions/negative cases and tests relevant to task; no fabricated evidence. Implement required stored procedures in `database/04_stored_procedures.sql` alongside their corresponding workflow tasks, using 04 O6 and transaction contracts; execute and test each definition before using it. Update this file and code in same PR after review. For blocked tasks note blocker instead of ticking. Assignments are deliberately unassigned.

Example prompt: `Implement CUS-03, following AGENTS.md and the linked requirements. Do not change schema or business rules without approval. Run relevant tests and update checklist only if verified.`

## Phase 1 — Foundation and schema

- [x] **DB-01 — Set up Django/MySQL repository** · Owner: Crosve Lucero
  - Depends on: —.
  - Required reading: [T1](05_TECHNICAL_GUIDELINES.md#t1-stack-and-repository), [T2](05_TECHNICAL_GUIDELINES.md#t2-schema-migration-and-orm-integration), [B1](01_PROJECT_SPECIFICATION.md#b1-purpose-scope-and-sources). (Section references: T1,T2; B1.)
  - Done when: Project runs against Docker MySQL. Env example has both DB accounts, and dependencies are pinned. AUTH_USER_MODEL is configured before migrations. Connection settings per T2 (READ COMMITTED, UTC, lock wait 10, CONN_MAX_AGE 0, `DJANGO_DB_ROLE`). Compose starts MySQL with `--log-bin-trust-function-creators=1`. `docker/mysql-init` creates `care_migrator` and `care_app`. `Makefile` `reset-db` and `grants` targets exist (02 D5 item 6).

- [x] **DB-02 — Review supplied final MySQL schema** · Owner: Crosve Lucero
  - Depends on: DB-01.
  - Required reading: [D1](02_DATABASE_DESIGN.md#d1-retained-tables-and-data-dictionary), [D2](02_DATABASE_DESIGN.md#d2-original-checks-and-cross-row-integrity), [D5](02_DATABASE_DESIGN.md#d5-migration-seed-integrity-and-schema-ownership), [T2](05_TECHNICAL_GUIDELINES.md#t2-schema-migration-and-orm-integration). (Section references: D1,D2,D5; T2.)
  - Done when: Review existing `database/01_schema.sql` against D1–D4 and Part 1 DDL: 20 retained tables plus two new SQL-managed tables, preserved names/keys/FKs/checks and correct MySQL types. Apply the approved D3 ID-generation change: `TRIP_ID`, `PASSENGER_ID` and `PORT_ID` become `AUTO_INCREMENT`, and the header comment is updated. No separate original schema or extension script. Execution occurs in DB-03 after AUTH-01; do not regenerate the supplied file.

- [x] **DB-03 — Execute and verify final MySQL schema** · Owner: Crosve Lucero
  - Depends on: DB-02, AUTH-01.
  - Required reading: [D3](02_DATABASE_DESIGN.md#d3-four-existing-table-extensions), [D4](02_DATABASE_DESIGN.md#d4-three-new-custom-business-tables), [D5](02_DATABASE_DESIGN.md#d5-migration-seed-integrity-and-schema-ownership), [B3](01_PROJECT_SPECIFICATION.md#b3-accounts-and-ownership), [B4](01_PROJECT_SPECIFICATION.md#b4-trips-schedule-pricing-and-public-discovery), [B7](01_PROJECT_SPECIFICATION.md#b7-billing-and-payments), [B8](01_PROJECT_SPECIFICATION.md#b8-staff-roles-audit-and-integrity), [T2](05_TECHNICAL_GUIDELINES.md#t2-schema-migration-and-orm-integration). (Section references: D3,D4,D5; B3,B4,B7,B8; T2.)
  - Done when: Create the migrations-only `schema` app whose first `RunSQL` migration applies `database/01_schema.sql` (with reverse SQL), depending on `accounts.0001_initial`. Run `migrate` on fresh MySQL as `care_migrator`, then apply `database/grants.sql`. `makemigrations --check --dry-run` shows no change to `GSC_` tables other than GSC_USER. This PR merging freezes the `01_schema.sql` baseline (02 D5). Verify 22 SQL-managed tables, four incorporated extensions, two new SQL-managed tables, no booking key or schedule table, original constraints and required indexes. No duplicate Django-managed DDL.

- [ ] **DB-04 — Seed and validate demo data** · Owner: Crosve Lucero · Status: `load_seed` + 219-row count check done; business integrity queries (no shared room, adult per group, capacity, overpayment…) still to add in `05_analytics_queries.sql`
  - Depends on: DB-03, AUTH-02.
  - Required reading: [D5](02_DATABASE_DESIGN.md#d5-migration-seed-integrity-and-schema-ownership), [B4](01_PROJECT_SPECIFICATION.md#b4-trips-schedule-pricing-and-public-discovery), [B5](01_PROJECT_SPECIFICATION.md#b5-booking-and-traveler-eligibility), [B6](01_PROJECT_SPECIFICATION.md#b6-onboard-packages-and-catalogs), [B7](01_PROJECT_SPECIFICATION.md#b7-billing-and-payments), [O2](04_DATABASE_OPERATIONS.md#o2-six-assessed-business-analysis-sqls), [O7](04_DATABASE_OPERATIONS.md#o7-index-candidates-and-security-at-database-layer). (Section references: D5; B4–B7; O2,O7.)
  - Done when: AUTH-02 has provisioned four demo accounts. A `load_seed` management command runs the supplied `database/02_seed_data.sql` once and prints counts. `make reset-db` runs the full sequence end to end on a fresh volume. Verify expected 219 SQL-managed rows, one future trip, three passengers, one reservation, full fixed catalogs and all business integrity checks. Preserve any original export separately; the seed is fictional, not the 424-row historical dataset. Add report-specific fixtures later rather than expanding this initial seed.

- [x] **DB-05 — Shared views, functions, billing primitives** · Owner: Crosve Lucero
  - Depends on: DB-03.
  - Required reading: [O1](04_DATABASE_OPERATIONS.md#o1-shared-derived-views-and-functions), [O2](04_DATABASE_OPERATIONS.md#o2-six-assessed-business-analysis-sqls), [B4](01_PROJECT_SPECIFICATION.md#b4-trips-schedule-pricing-and-public-discovery), [B5](01_PROJECT_SPECIFICATION.md#b5-booking-and-traveler-eligibility), [B7](01_PROJECT_SPECIFICATION.md#b7-billing-and-payments), [D1](02_DATABASE_DESIGN.md#d1-retained-tables-and-data-dictionary). (Section references: O1,O2 Q5; B4,B5,B7; D1.)
  - Done when: Implement required trip summary and group-balance views and functions in `database/03_views_and_functions.sql` as dependent features need them; execute on MySQL; age/nights/Decimal tests; no fan-out. Add later view/function definitions incrementally.

## Phase 2 — Accounts and shared authorization

- [x] **AUTH-01 — Create custom GSC_USER and framework migrations** · Owner: Crosve Lucero
  - Depends on: DB-01.
  - Required reading: [B3](01_PROJECT_SPECIFICATION.md#b3-accounts-and-ownership), [D4](02_DATABASE_DESIGN.md#d4-three-new-custom-business-tables), [T2](05_TECHNICAL_GUIDELINES.md#t2-schema-migration-and-orm-integration), [T4](05_TECHNICAL_GUIDELINES.md#t4-security-and-authorization). (Section references: B3; D4; T2,T4.)
  - Done when: Single AbstractUser model in an `accounts` app (`db_table='GSC_USER'`, BigAutoField `id`, `ACCOUNT_TYPE`/`EMAIL_VERIFIED` physical columns). It has unique normalized email and unique username with no `@`, password hashing, account type and active status. Custom action permissions are in `Meta.permissions`. `create_superuser` sets EMPLOYEE plus Administrator. An authentication backend accepts username or email (02 D4). Django tables are created.

- [ ] **AUTH-02 — Seed groups/permissions and four demo accounts** · Owner: Crosve Lucero · Status: groups, permissions and `create_demo_data` done; last-active-admin protection pending (belongs with ADM-01 user management)
  - Depends on: AUTH-01.
  - Required reading: [B3](01_PROJECT_SPECIFICATION.md#b3-accounts-and-ownership), [B8](01_PROJECT_SPECIFICATION.md#b8-staff-roles-audit-and-integrity), [F1](03_FEATURES_AND_WORKFLOWS.md#f1-authentication-roles-and-navigation), [F7](03_FEATURES_AND_WORKFLOWS.md#f7-administrator-workspace), [D4](02_DATABASE_DESIGN.md#d4-three-new-custom-business-tables), [T4](05_TECHNICAL_GUIDELINES.md#t4-security-and-authorization). (Section references: B3,B8; F1,F7; D4; T4.)
  - Done when: Configure exactly Admin/Ops/Finance groups and actual permissions; provision `maya`, `admin`, `ops`, `finance` with a `create_demo_data` management command that follows the seed comments and reads passwords from the environment; no other accounts exist before the seed; one group per employee, customer none; hashed passwords, no duplicate admin; last admin protection.

- [x] **AUTH-03 — Register, login/logout, password reset and verification** · Owner: Crosve Lucero (JSON API), Gladwin (pages) · Status: JSON API complete (CSRF, register, login, logout, me, password reset, email verification; unverified customers may log in, booking/payment must refuse them). Pages in `accounts/views.py` + `accounts/page_urls.py` with safe `next` redirect, plus Account settings (name, email with re-verification, password); shared logic moved to `accounts/services.py` and used by the API too; `accounts/test_pages.py` passes on MySQL 8.4 (2026-12-11): 25 page tests, full suite of 172 OK
  - Depends on: AUTH-02.
  - Required reading: [B3](01_PROJECT_SPECIFICATION.md#b3-accounts-and-ownership), [F1](03_FEATURES_AND_WORKFLOWS.md#f1-authentication-roles-and-navigation), [F2](03_FEATURES_AND_WORKFLOWS.md#f2-public-pages), [T3](05_TECHNICAL_GUIDELINES.md#t3-services-urls-and-api-contracts), [T4](05_TECHNICAL_GUIDELINES.md#t4-security-and-authorization). (Section references: B3; F1,F2; T3,T4.)
  - Done when: Customer-only registration; valid auth and disabled/error paths; reset/verification via dev mail; safe redirect.

- [x] **AUTH-04 — Shared role guards, layouts and audit service** · Owner: Gladwin · Status: guards (`accounts/guards.py`), menus (`core/navigation.py`), layouts and error pages (`templates/`), shared stylesheet and docs/07 style guide written; audit atomicity already enforced by `core/audit.write_audit`; `accounts/test_guards.py` written, passes on MySQL 8.4 (2026-12-11): 23 guard tests, full suite of 126 OK
  - Depends on: DB-03, AUTH-03.
  - Required reading: [B8](01_PROJECT_SPECIFICATION.md#b8-staff-roles-audit-and-integrity), [F1](03_FEATURES_AND_WORKFLOWS.md#f1-authentication-roles-and-navigation), [F8](03_FEATURES_AND_WORKFLOWS.md#f8-analytics-and-ui-behavior), [07 UI style guide](07_UI_STYLE_GUIDE.md), [D4](02_DATABASE_DESIGN.md#d4-three-new-custom-business-tables), [T3](05_TECHNICAL_GUIDELINES.md#t3-services-urls-and-api-contracts), [T4](05_TECHNICAL_GUIDELINES.md#t4-security-and-authorization). (Section references: B8; F1,F8; D4; T3,T4.)
  - Done when: Staff/customer route guards, role-specific menus, no staff public links; audit atomic; direct URL tests.

## Phase 3 — Public discovery

- [x] **PUB-01 — Public home and catalogs** · Owner: Gladwin · Status: home, ports, staterooms, dining, activities, packages and deck directory pages in `cruises/views.py` + `cruises/page_urls.py`; `cruises/test_pages.py` passes on MySQL 8.4 (2026-12-11): 18 page tests, full suite of 172 OK
  - Depends on: DB-04, AUTH-04.
  - Required reading: [B4](01_PROJECT_SPECIFICATION.md#b4-trips-schedule-pricing-and-public-discovery), [B6](01_PROJECT_SPECIFICATION.md#b6-onboard-packages-and-catalogs), [F2](03_FEATURES_AND_WORKFLOWS.md#f2-public-pages), [F8](03_FEATURES_AND_WORKFLOWS.md#f8-analytics-and-ui-behavior), [D1](02_DATABASE_DESIGN.md#d1-retained-tables-and-data-dictionary), [O2](04_DATABASE_OPERATIONS.md#o2-six-assessed-business-analysis-sqls). (Section references: B4,B6; F2,F8; D1; O2 deck query.)
  - Done when: Home, ports, rooms, dining, packages, activities, deck directory; actual DB data; no private info.

- [x] **PUB-02 — Cruise search and availability** · Owner: Gladwin · Status: `/cruises/` with port, date, nights, trip type and same-room type/beds/max-fare filters (`CruiseSearchForm`, `queries.list_open_future_trips`), Q1 as `queries.list_available_rooms`; `cruises/test_pages.py` passes on MySQL 8.4 (2026-12-11): 18 page tests, full suite of 172 OK
  - Depends on: PUB-01, DB-05.
  - Required reading: [B4](01_PROJECT_SPECIFICATION.md#b4-trips-schedule-pricing-and-public-discovery), [B5](01_PROJECT_SPECIFICATION.md#b5-booking-and-traveler-eligibility), [F2](03_FEATURES_AND_WORKFLOWS.md#f2-public-pages), [O1](04_DATABASE_OPERATIONS.md#o1-shared-derived-views-and-functions), [O2](04_DATABASE_OPERATIONS.md#o2-six-assessed-business-analysis-sqls), [T3](05_TECHNICAL_GUIDELINES.md#t3-services-urls-and-api-contracts). (Section references: B4,B5; F2; O1,O2 Q1; T3.)
  - Done when: Open/future filter, ports, dates, nights, room filters same row, available fare and count; sold-out behavior.

- [x] **PUB-03 — Cruise details and guest-to-login flow** · Owner: Gladwin · Status: `/cruises/<id>/` itinerary, fares, Q1 room list, guest Book goes to login with safe `next`; draft/closed/canceled 404; `cruises/test_pages.py` passes on MySQL 8.4 (2026-12-11): 18 page tests, full suite of 172 OK
  - Depends on: PUB-02, AUTH-03.
  - Required reading: [B4](01_PROJECT_SPECIFICATION.md#b4-trips-schedule-pricing-and-public-discovery), [F2](03_FEATURES_AND_WORKFLOWS.md#f2-public-pages), [F4](03_FEATURES_AND_WORKFLOWS.md#f4-booking-wizard-reservation-detail-and-cancellation), [O1](04_DATABASE_OPERATIONS.md#o1-shared-derived-views-and-functions), [O2](04_DATABASE_OPERATIONS.md#o2-six-assessed-business-analysis-sqls). (Section references: B4; F2,F4; O1,O2 Q1.)
  - Done when: Correct route/nights/stops, offered rooms, book CTA redirects safely; draft/canceled not public.

## Phase 4 — Staff administration and operations

- [ ] **ADM-01 — Admin dashboard/user management** · Owner: unassigned
  - Depends on: AUTH-04.
  - Required reading: [B3](01_PROJECT_SPECIFICATION.md#b3-accounts-and-ownership), [B8](01_PROJECT_SPECIFICATION.md#b8-staff-roles-audit-and-integrity), [F1](03_FEATURES_AND_WORKFLOWS.md#f1-authentication-roles-and-navigation), [F7](03_FEATURES_AND_WORKFLOWS.md#f7-administrator-workspace), [D4](02_DATABASE_DESIGN.md#d4-three-new-custom-business-tables), [T4](05_TECHNICAL_GUIDELINES.md#t4-security-and-authorization). (Section references: B3,B8; F1,F7; D4; T4.)
  - Done when: Provision/activate/deactivate/role change, last admin protection, no reservation agent; authorized legacy linking audited.

- [ ] **ADM-02 — Standard pricing management** · Owner: unassigned
  - Depends on: ADM-01, DB-04.
  - Required reading: [B4](01_PROJECT_SPECIFICATION.md#b4-trips-schedule-pricing-and-public-discovery), [D4](02_DATABASE_DESIGN.md#d4-three-new-custom-business-tables), [F7](03_FEATURES_AND_WORKFLOWS.md#f7-administrator-workspace), [O5](04_DATABASE_OPERATIONS.md#o5-payment-transaction-and-lock-ordering), [O6](04_DATABASE_OPERATIONS.md#o6-stored-procedure-contracts-and-mutation-boundaries). (Section references: B4; D4; F7; O5,O6.)
  - Done when: Complete 28-rate matrix, admin-only update, validation and audit, no retroactive changes.

- [ ] **OPS-01 — Operations dashboard, ports and catalogs** · Owner: unassigned
  - Depends on: AUTH-04, DB-04.
  - Required reading: [B4](01_PROJECT_SPECIFICATION.md#b4-trips-schedule-pricing-and-public-discovery), [B6](01_PROJECT_SPECIFICATION.md#b6-onboard-packages-and-catalogs), [B8](01_PROJECT_SPECIFICATION.md#b8-staff-roles-audit-and-integrity), [F6](03_FEATURES_AND_WORKFLOWS.md#f6-operations-workspace), [D1](02_DATABASE_DESIGN.md#d1-retained-tables-and-data-dictionary), [D2](02_DATABASE_DESIGN.md#d2-original-checks-and-cross-row-integrity), [O6](04_DATABASE_OPERATIONS.md#o6-stored-procedure-contracts-and-mutation-boundaries). (Section references: B4,B6,B8; F6; D1,D2; O6.)
  - Done when: Dedicated dashboard, valid port CRUD and safe metadata edits; protected referenced deletes/immutable catalog rates.

- [ ] **OPS-02 — Draft trips and itinerary editor** · Owner: unassigned
  - Depends on: OPS-01, DB-05.
  - Required reading: [B4](01_PROJECT_SPECIFICATION.md#b4-trips-schedule-pricing-and-public-discovery), [F6](03_FEATURES_AND_WORKFLOWS.md#f6-operations-workspace), [D1](02_DATABASE_DESIGN.md#d1-retained-tables-and-data-dictionary), [D3](02_DATABASE_DESIGN.md#d3-four-existing-table-extensions), [O4](04_DATABASE_OPERATIONS.md#o4-published-schedule--named-locks-no-schedule-table), [O6](04_DATABASE_OPERATIONS.md#o6-stored-procedure-contracts-and-mutation-boundaries). (Section references: B4; F6; D1,D3; O4,O6.)
  - Done when: Draft CRUD, database-generated TRIP_ID (AUTO_INCREMENT, 02 D3), ordered stops and derived nights, overlap drafts allowed; lock trip for edits.

- [ ] **OPS-03 — Draft pricing editor and standard loader** · Owner: unassigned
  - Depends on: OPS-02, ADM-02.
  - Required reading: [B4](01_PROJECT_SPECIFICATION.md#b4-trips-schedule-pricing-and-public-discovery), [F6](03_FEATURES_AND_WORKFLOWS.md#f6-operations-workspace), [F7](03_FEATURES_AND_WORKFLOWS.md#f7-administrator-workspace), [D4](02_DATABASE_DESIGN.md#d4-three-new-custom-business-tables), [O6](04_DATABASE_OPERATIONS.md#o6-stored-procedure-contracts-and-mutation-boundaries). (Section references: B4; F6,F7; D4; O6.)
  - Done when: Load/reset standard, bulk %/fixed, manual edits/blank offers, validate order/positive, routine and audit.

- [ ] **OPS-04 — Trip publication and lifecycle** · Owner: unassigned
  - Depends on: OPS-03.
  - Required reading: [B4](01_PROJECT_SPECIFICATION.md#b4-trips-schedule-pricing-and-public-discovery), [F6](03_FEATURES_AND_WORKFLOWS.md#f6-operations-workspace), [O4](04_DATABASE_OPERATIONS.md#o4-published-schedule--named-locks-no-schedule-table), [O6](04_DATABASE_OPERATIONS.md#o6-stored-procedure-contracts-and-mutation-boundaries), [T3](05_TECHNICAL_GUIDELINES.md#t3-services-urls-and-api-contracts). (Section references: B4; F6; O4,O6; T3.)
  - Done when: GET_LOCK + trip lock; validate overlap, chronology, future/offer; close/cancel/complete rules, immutable published fare/itinerary; release on failure.

- [ ] **OPS-05 — Inventory, reservations and manifest** · Owner: unassigned
  - Depends on: CUS-04, OPS-04.
  - Required reading: [B5](01_PROJECT_SPECIFICATION.md#b5-booking-and-traveler-eligibility), [B8](01_PROJECT_SPECIFICATION.md#b8-staff-roles-audit-and-integrity), [F1](03_FEATURES_AND_WORKFLOWS.md#f1-authentication-roles-and-navigation), [F6](03_FEATURES_AND_WORKFLOWS.md#f6-operations-workspace), [O1](04_DATABASE_OPERATIONS.md#o1-shared-derived-views-and-functions), [O2](04_DATABASE_OPERATIONS.md#o2-six-assessed-business-analysis-sqls), [O6](04_DATABASE_OPERATIONS.md#o6-stored-procedure-contracts-and-mutation-boundaries). (Section references: B5,B8; F1,F6; O1,O2 Q3,O6.)
  - Done when: Per-trip rooms/bed counts, read-only reservations and manifest with clearance; no customer actions or finance ledger.

- [ ] **ADM-03 — Audit log page** · Owner: unassigned
  - Depends on: ADM-01, AUTH-04.
  - Required reading: [B8](01_PROJECT_SPECIFICATION.md#b8-staff-roles-audit-and-integrity), [F7](03_FEATURES_AND_WORKFLOWS.md#f7-administrator-workspace), [D4](02_DATABASE_DESIGN.md#d4-three-new-custom-business-tables), [T4](05_TECHNICAL_GUIDELINES.md#t4-security-and-authorization). (Section references: B8; F7; D4; T4.)
  - Done when: Admin-only searchable safe append-only audit, pagination and cancellation snapshot.

## Phase 5 — Customer booking

- [x] **CUS-01 — Customer dashboard and navigation** · Owner: Gladwin · Status: `/my/dashboard/` (`bookings/views.dashboard`, `bookings/queries.py`): upcoming reservations with status, total and balance from `GSC_V_GROUP_BALANCE`, next sailing, balance due, saved traveler count, recent payments, past/canceled history, empty state; every query filtered by the signed-in customer; customers land here after login. `bookings/test_dashboard.py` passes on MySQL 8.4 (2026-12-11): 8 tests, full suite of 180 OK
  - Depends on: AUTH-04, DB-05.
  - Required reading: [B3](01_PROJECT_SPECIFICATION.md#b3-accounts-and-ownership), [B5](01_PROJECT_SPECIFICATION.md#b5-booking-and-traveler-eligibility), [B7](01_PROJECT_SPECIFICATION.md#b7-billing-and-payments), [F1](03_FEATURES_AND_WORKFLOWS.md#f1-authentication-roles-and-navigation), [F3](03_FEATURES_AND_WORKFLOWS.md#f3-customer-dashboard-and-traveler-directory), [D3](02_DATABASE_DESIGN.md#d3-four-existing-table-extensions), [O1](04_DATABASE_OPERATIONS.md#o1-shared-derived-views-and-functions), [T4](05_TECHNICAL_GUIDELINES.md#t4-security-and-authorization). (Section references: B3,B5,B7; F1,F3; D3; O1; T4.)
  - Done when: Own upcoming/history/balance/traveler count, links, empty state; no other accounts data.

- [x] **CUS-02 — Traveler profile CRUD** · Owner: Gladwin · Status: `/my/travelers/` list (age today via `GSC_FN_AGE_AT_DATE`, reservation count), add, edit and delete with confirmation (`bookings/views.py`, `bookings/forms.py`; nationality and country are dropdowns of the 249 ISO codes in `bookings/countries.py`); all writes in `bookings/travelers.py`: passenger row lock, owner check (others 404), DOB locked and delete refused while on any reservation, audit with changed field names only; new IDs from AUTO_INCREMENT with the 99999999 cap; add page takes a safe `?next=/my/...` so the wizard (CUS-03) can return to its step. `bookings/test_travelers.py` passes on MySQL 8.4 (2026-12-11): 19 tests, full suite of 199 OK
  - Depends on: CUS-01.
  - Required reading: [B3](01_PROJECT_SPECIFICATION.md#b3-accounts-and-ownership), [B5](01_PROJECT_SPECIFICATION.md#b5-booking-and-traveler-eligibility), [D1](02_DATABASE_DESIGN.md#d1-retained-tables-and-data-dictionary), [D3](02_DATABASE_DESIGN.md#d3-four-existing-table-extensions), [F3](03_FEATURES_AND_WORKFLOWS.md#f3-customer-dashboard-and-traveler-directory), [O5](04_DATABASE_OPERATIONS.md#o5-payment-transaction-and-lock-ordering), [O6](04_DATABASE_OPERATIONS.md#o6-stored-procedure-contracts-and-mutation-boundaries), [T3](05_TECHNICAL_GUIDELINES.md#t3-services-urls-and-api-contracts). (Section references: B3,B5; D1,D3; F3; O5,O6; T3.)
  - Done when: All Part 1 fields, optional contacts, owner guard, DOB and referenced delete restrictions; inline wizard creation.

- [x] **CUS-03 — Booking wizard and quote** · Owner: Gladwin · Status: `/my/book/<trip_id>/` travelers → staterooms → packages → review (`bookings/wizard_views.py`), `@verified_customer_required`, open future cruises only; draft in `request.session` only, no DB writes, holds or transactions across pages; every page re-checks the draft against the database and drops stale choices with a note (`bookings/wizard.py`); rules: own travelers, one adult 18+ at sailing, not already on the trip, one free offered room each (Q1), beds for ages 5+ only, package minimum age; itemized server-side quote (`bookings/billing.py`) proven equal to `GSC_V_GROUP_BALANCE` on the seed and to the docs/01 B7 example; inline Add traveler returns to step 1; cruise page Book button opens it. Confirm button appears with CUS-04. `bookings/test_wizard.py` passes on MySQL 8.4 (2026-12-11): 16 tests, full suite of 215 OK
  - Depends on: CUS-02, PUB-03, DB-05.
  - Required reading: [B4](01_PROJECT_SPECIFICATION.md#b4-trips-schedule-pricing-and-public-discovery), [B5](01_PROJECT_SPECIFICATION.md#b5-booking-and-traveler-eligibility), [B6](01_PROJECT_SPECIFICATION.md#b6-onboard-packages-and-catalogs), [B7](01_PROJECT_SPECIFICATION.md#b7-billing-and-payments), [F4](03_FEATURES_AND_WORKFLOWS.md#f4-booking-wizard-reservation-detail-and-cancellation), [D1](02_DATABASE_DESIGN.md#d1-retained-tables-and-data-dictionary), [O1](04_DATABASE_OPERATIONS.md#o1-shared-derived-views-and-functions), [O2](04_DATABASE_OPERATIONS.md#o2-six-assessed-business-analysis-sqls), [T3](05_TECHNICAL_GUIDELINES.md#t3-services-urls-and-api-contracts). (Section references: B4–B7; F4; D1; O1,O2 Q1/Q5; T3.)
  - Done when: Session-only steps, room assignment/bed capacity, age packages, itemized quote, no hold/transaction across pages.

- [x] **CUS-04 — Atomic booking confirmation** · Owner: Gladwin · Status: `GSC_SP_CREATE_BOOKING` in `database/04_stored_procedures.sql` (migration `schema/0003_booking_procedures.py`; `SQL SECURITY INVOKER`, no COMMIT, SIGNAL `<code>: <message>`): locks the trip row, re-checks trip open/before boarding, active verified customer, own travelers (locked after the trip), adult, not already on trip, rooms offered/free/bed capacity, package rules; `COALESCE(MAX(GROUP_NO),0)+1` (≤ 9999, canceled headers keep numbers); inserts header, members, rooms, packages; total from `GSC_V_GROUP_BALANCE`; audit `BOOKING_CREATE`; returns trip, group, total. Called by `bookings/booking.py` inside `run_transaction`; `/my/book/<id>/confirm/` (POST) and confirmation page; errors send the customer back to the right wizard step; repeated click shows the same reservation. No booking request key. Tests: every rejection leaves no rows, rollback after injected failure, same-room race on two connections (exactly one wins), different rooms get distinct group numbers, booking waits for a held trip lock. Two-session demo in README, run on MySQL 8.4 including the 10 s lock timeout. `bookings/test_booking.py` passes on MySQL 8.4 (2026-12-11)
  - Depends on: CUS-03.
  - Required reading: [B5](01_PROJECT_SPECIFICATION.md#b5-booking-and-traveler-eligibility), [B7](01_PROJECT_SPECIFICATION.md#b7-billing-and-payments), [B8](01_PROJECT_SPECIFICATION.md#b8-staff-roles-audit-and-integrity), [D1](02_DATABASE_DESIGN.md#d1-retained-tables-and-data-dictionary), [D3](02_DATABASE_DESIGN.md#d3-four-existing-table-extensions), [F4](03_FEATURES_AND_WORKFLOWS.md#f4-booking-wizard-reservation-detail-and-cancellation), [O3](04_DATABASE_OPERATIONS.md#o3-booking-transaction-row-locks-and-group-number-allocation), [O5](04_DATABASE_OPERATIONS.md#o5-payment-transaction-and-lock-ordering), [O6](04_DATABASE_OPERATIONS.md#o6-stored-procedure-contracts-and-mutation-boundaries), [T3](05_TECHNICAL_GUIDELINES.md#t3-services-urls-and-api-contracts). (Section references: B5,B7,B8; D1,D3; F4; O3,O5,O6; T3.)
  - Done when: Procedure creates group/members/rooms/packages/audit or rollback; per-trip MAX+1, no request key, same-room race test.

- [x] **CUS-05 — Reservation detail, edit/cancel/add packages** · Owner: Gladwin · Status: My reservations list and owner-only detail (itinerary, travelers with ages at sailing, rooms, packages, itemized charges matching `GSC_V_GROUP_BALANCE`, payments, total/paid/balance, status and change deadline). Procedures in `database/04_stored_procedures.sql` (migration `schema/0004_booking_changes.py`): `GSC_SP_EDIT_BOOKING` (unpaid; complete replacement, same group number; the wizard in edit mode), `GSC_SP_CANCEL_BOOKING` (unpaid; children deleted in FK order, header kept as CANCELLED with time, audit snapshot of members/rooms/packages/total; rooms freed, travelers can rebook), `GSC_SP_ADD_PACKAGES` (paid or unpaid; append only). All lock trip then group via `GSC_SP_LOCK_OWN_GROUP` (owner, active customer, RESERVED, trip OPEN or CLOSED, before boarding). Traveler/room and package rules shared with `GSC_SP_CREATE_BOOKING` through `GSC_SP_CHECK_MEMBERS` and `GSC_SP_CHECK_PACKAGES`. Audit `BOOKING_EDIT`, `BOOKING_CANCEL`, `PACKAGE_ADD`. "Make payment" links to `payments:pay` once PAY-01 adds it. `bookings/test_reservations.py` passes on MySQL 8.4 (2026-12-11), including a booking waiting for a cancel and a double add of one package
  - Depends on: CUS-04.
  - Required reading: [B5](01_PROJECT_SPECIFICATION.md#b5-booking-and-traveler-eligibility), [B7](01_PROJECT_SPECIFICATION.md#b7-billing-and-payments), [F4](03_FEATURES_AND_WORKFLOWS.md#f4-booking-wizard-reservation-detail-and-cancellation), [D3](02_DATABASE_DESIGN.md#d3-four-existing-table-extensions), [O3](04_DATABASE_OPERATIONS.md#o3-booking-transaction-row-locks-and-group-number-allocation), [O5](04_DATABASE_OPERATIONS.md#o5-payment-transaction-and-lock-ordering), [O6](04_DATABASE_OPERATIONS.md#o6-stored-procedure-contracts-and-mutation-boundaries). (Section references: B5,B7; F4; D3; O3,O5,O6.)
  - Done when: Owner-only detail/history, unpaid edit/cancel, paid add-only; release inventory and retain group; cutoff and audit.

## Phase 6 — Payments and finance

- [ ] **PAY-01 — Payment procedure and customer payment flow** · Owner: unassigned
  - Depends on: CUS-04, DB-05.
  - Required reading: [B7](01_PROJECT_SPECIFICATION.md#b7-billing-and-payments), [D3](02_DATABASE_DESIGN.md#d3-four-existing-table-extensions), [F5](03_FEATURES_AND_WORKFLOWS.md#f5-payments-and-finance), [O2](04_DATABASE_OPERATIONS.md#o2-six-assessed-business-analysis-sqls), [O5](04_DATABASE_OPERATIONS.md#o5-payment-transaction-and-lock-ordering), [O6](04_DATABASE_OPERATIONS.md#o6-stored-procedure-contracts-and-mutation-boundaries), [T3](05_TECHNICAL_GUIDELINES.md#t3-services-urls-and-api-contracts), [T4](05_TECHNICAL_GUIDELINES.md#t4-security-and-authorization). (Section references: B7; D3; F5; O2 Q5,O5,O6; T3,T4.)
  - Done when: Auto payment ID, unique request key retry, cents, balance check under lock; receipt, duplicate/overpay tests.

- [ ] **PAY-02 — Customer payment history** · Owner: unassigned
  - Depends on: PAY-01.
  - Required reading: [B7](01_PROJECT_SPECIFICATION.md#b7-billing-and-payments), [F3](03_FEATURES_AND_WORKFLOWS.md#f3-customer-dashboard-and-traveler-directory), [F5](03_FEATURES_AND_WORKFLOWS.md#f5-payments-and-finance), [O1](04_DATABASE_OPERATIONS.md#o1-shared-derived-views-and-functions), [T4](05_TECHNICAL_GUIDELINES.md#t4-security-and-authorization). (Section references: B7; F3,F5; O1; T4.)
  - Done when: Own receipts/ledger, filter and status, no other customer data.

- [ ] **FIN-01 — Finance dashboard and ledger** · Owner: unassigned
  - Depends on: PAY-01.
  - Required reading: [B7](01_PROJECT_SPECIFICATION.md#b7-billing-and-payments), [B8](01_PROJECT_SPECIFICATION.md#b8-staff-roles-audit-and-integrity), [F1](03_FEATURES_AND_WORKFLOWS.md#f1-authentication-roles-and-navigation), [F5](03_FEATURES_AND_WORKFLOWS.md#f5-payments-and-finance), [O1](04_DATABASE_OPERATIONS.md#o1-shared-derived-views-and-functions), [O2](04_DATABASE_OPERATIONS.md#o2-six-assessed-business-analysis-sqls). (Section references: B7,B8; F1,F5; O1,O2 Q5/Q6.)
  - Done when: Balances, collections, payment count, date filters, reservation detail; no trip management/public navigation.

- [ ] **FIN-02 — Offline payment recording** · Owner: unassigned
  - Depends on: FIN-01.
  - Required reading: [B7](01_PROJECT_SPECIFICATION.md#b7-billing-and-payments), [F5](03_FEATURES_AND_WORKFLOWS.md#f5-payments-and-finance), [O5](04_DATABASE_OPERATIONS.md#o5-payment-transaction-and-lock-ordering), [O6](04_DATABASE_OPERATIONS.md#o6-stored-procedure-contracts-and-mutation-boundaries), [T4](05_TECHNICAL_GUIDELINES.md#t4-security-and-authorization). (Section references: B7; F5; O5,O6; T4.)
  - Done when: Finance/Admin only, permitted methods, same request key and atomic rules, no edits/deletes/refunds.

## Phase 7 — Analytics, validation and final delivery

- [ ] **ANA-01 — Implement six real SQL reports** · Owner: unassigned
  - Depends on: DB-05, CUS-04, PAY-01.
  - Required reading: [B9](01_PROJECT_SPECIFICATION.md#b9-assessment-evidence-and-extra-credit), [F8](03_FEATURES_AND_WORKFLOWS.md#f8-analytics-and-ui-behavior), [O1](04_DATABASE_OPERATIONS.md#o1-shared-derived-views-and-functions), [O2](04_DATABASE_OPERATIONS.md#o2-six-assessed-business-analysis-sqls). (Section references: B9; F8; O1,O2.)
  - Done when: Implement `database/05_analytics_queries.sql` with Q1–Q6 category, actual rows and business question, correct role filtering; verify results on meaningful data, adding targeted fixtures beyond the minimal seed as needed. Include integrity/experiment queries when developed.

- [ ] **ANA-02 — Charts and dashboards** · Owner: unassigned
  - Depends on: ANA-01, OPS-05, FIN-01.
  - Required reading: [B8](01_PROJECT_SPECIFICATION.md#b8-staff-roles-audit-and-integrity), [B9](01_PROJECT_SPECIFICATION.md#b9-assessment-evidence-and-extra-credit), [F8](03_FEATURES_AND_WORKFLOWS.md#f8-analytics-and-ui-behavior), [O2](04_DATABASE_OPERATIONS.md#o2-six-assessed-business-analysis-sqls), [O8](04_DATABASE_OPERATIONS.md#o8-execution-plans-benchmarks-demo-evidence). (Section references: B8,B9; F8; O2,O8.)
  - Done when: Operational/financial chart role split, correct definitions, actual data; optional CSV.

- [ ] **ANA-03 — Index/EXPLAIN experiments** · Owner: unassigned
  - Depends on: ANA-01.
  - Required reading: [B9](01_PROJECT_SPECIFICATION.md#b9-assessment-evidence-and-extra-credit), [O7](04_DATABASE_OPERATIONS.md#o7-index-candidates-and-security-at-database-layer), [O8](04_DATABASE_OPERATIONS.md#o8-execution-plans-benchmarks-demo-evidence), [D5](02_DATABASE_DESIGN.md#d5-migration-seed-integrity-and-schema-ownership). (Section references: B9; O7,O8; D5.)
  - Done when: Separate benchmark, identical results, before/after plans, measured median/p95/loops, no fake results.

- [ ] **QA-01 — Concurrency and transaction demonstration** · Owner: unassigned
  - Depends on: OPS-04, CUS-05, FIN-02.
  - Required reading: [B4](01_PROJECT_SPECIFICATION.md#b4-trips-schedule-pricing-and-public-discovery), [B5](01_PROJECT_SPECIFICATION.md#b5-booking-and-traveler-eligibility), [B7](01_PROJECT_SPECIFICATION.md#b7-billing-and-payments), [O3](04_DATABASE_OPERATIONS.md#o3-booking-transaction-row-locks-and-group-number-allocation), [O4](04_DATABASE_OPERATIONS.md#o4-published-schedule--named-locks-no-schedule-table), [O5](04_DATABASE_OPERATIONS.md#o5-payment-transaction-and-lock-ordering), [O6](04_DATABASE_OPERATIONS.md#o6-stored-procedure-contracts-and-mutation-boundaries), [T5](05_TECHNICAL_GUIDELINES.md#t5-development-conventions-and-testing). (Section references: B4,B5,B7; O3–O6; T5.)
  - Done when: Two independent MySQL sessions: room race, MAX+1, overpayment, cancel/pay, overlap publish, lock wait/deadlock and rollback.

- [ ] **QA-02 — Integration and permission/security verification** · Owner: unassigned
  - Depends on: ANA-02, QA-01, PAY-02, ADM-03.
  - Required reading: [B3](01_PROJECT_SPECIFICATION.md#b3-accounts-and-ownership), [B4](01_PROJECT_SPECIFICATION.md#b4-trips-schedule-pricing-and-public-discovery), [B5](01_PROJECT_SPECIFICATION.md#b5-booking-and-traveler-eligibility), [B6](01_PROJECT_SPECIFICATION.md#b6-onboard-packages-and-catalogs), [B7](01_PROJECT_SPECIFICATION.md#b7-billing-and-payments), [B8](01_PROJECT_SPECIFICATION.md#b8-staff-roles-audit-and-integrity), [F1](03_FEATURES_AND_WORKFLOWS.md#f1-authentication-roles-and-navigation), [F2](03_FEATURES_AND_WORKFLOWS.md#f2-public-pages), [F3](03_FEATURES_AND_WORKFLOWS.md#f3-customer-dashboard-and-traveler-directory), [F4](03_FEATURES_AND_WORKFLOWS.md#f4-booking-wizard-reservation-detail-and-cancellation), [F5](03_FEATURES_AND_WORKFLOWS.md#f5-payments-and-finance), [F6](03_FEATURES_AND_WORKFLOWS.md#f6-operations-workspace), [F7](03_FEATURES_AND_WORKFLOWS.md#f7-administrator-workspace), [F8](03_FEATURES_AND_WORKFLOWS.md#f8-analytics-and-ui-behavior), [D5](02_DATABASE_DESIGN.md#d5-migration-seed-integrity-and-schema-ownership), [T4](05_TECHNICAL_GUIDELINES.md#t4-security-and-authorization), [T5](05_TECHNICAL_GUIDELINES.md#t5-development-conventions-and-testing). (Section references: B3–B8; F1–F8; D5; T4,T5.)
  - Done when: End-to-end CRUD, negative rules, cross-account isolation, SQLi/XSS/CSRF, no staff customer navigation, data integrity.

- [ ] **DOC-01 — Final demo preparation and report PDF** · Owner: unassigned
  - Depends on: QA-02, ANA-03.
  - Required reading: [B9](01_PROJECT_SPECIFICATION.md#b9-assessment-evidence-and-extra-credit), [D5](02_DATABASE_DESIGN.md#d5-migration-seed-integrity-and-schema-ownership), [O8](04_DATABASE_OPERATIONS.md#o8-execution-plans-benchmarks-demo-evidence), [T6](05_TECHNICAL_GUIDELINES.md#t6-integration-and-delivery). (Section references: B9; D5; O8; T6.)
  - Done when: All three rehearse, actual schema/counts/ERDs/screens/security/SQL results/reflections, PDF report and deadlines checked.

## Coordination and report evidence

Suggested split (team decides): one member schema/routines/concurrency, one customer/public/auth, one employee/analytics. Shared service contracts before parallel coding; review each other’s code; all members understand and attend demo. Use Git branches/PRs and resolve shared migration changes before merge. All task branches start from and merge into `dev`; only `dev` merges into `main` (README, Branching and pull requests). Keep checklist updates small. Record actual test commands, actual EXPLAIN outputs and actual screenshots in implementation repository/report evidence as development proceeds. Report requirements B9 and T6.

Optional extra credit after core passes: reproducible Docker Compose, CSV exports, additional charts, password reset/security checks, targeted indexes, UDFs and audit. Prioritize demonstrated data/DB benefits over new infrastructure. No separate feature required for timed holds, multiple ships, refunds or real gateway.
