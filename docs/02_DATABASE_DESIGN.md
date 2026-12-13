# 02 — Database design

Physical design baseline for MySQL 8.4 InnoDB, based on actual Part 1 report DDL and counts. Business policies: [01](01_PROJECT_SPECIFICATION.md); operations: [04](04_DATABASE_OPERATIONS.md). IDs D1–D5. Do not infer original seed rows from the mockup.

## D1. Retained tables and data dictionary

All 20 original tables remain. Columns below use original names and proposed MySQL types; `?` = nullable, all other original columns NOT NULL. The physical PK order is deliberate. Original NUMBER(p,0) converted to signed INT (except 10-digit PAYMENT_ID → BIGINT); preserve original domain limits where applicable and never silently truncate IDs. Original Oracle precision sizes are shown in parentheses in the column dictionary where relevant. DECIMAL precision preserved. VARCHAR2 → VARCHAR with same length; CHAR unchanged; use utf8mb4 and consistent collations for FKs. Oracle DATE has time-of-day; map DOB to DATE, PAYMENT_DATE and itinerary to DATETIME, restaurant hours to TIME. No Oracle sequences, tablespaces, NLS settings or Oracle-specific syntax in deployed schema. All foreign key columns must match target type/signedness/character set/collation.

| Table | Primary key (ordered) | Part 1 rows |
|---|---|---:|
| `GSC_ACTIVITY_TYPE` | `ACTIVITY_TYPE_ID` | 13 |
| `GSC_ACTIVITY_UNIT` | `FLOOR_NO, ACTIVITY_TYPE_ID` | 17 |
| `GSC_GROUP_MEMBER` | `PASSENGER_ID, TRIP_ID` | 45 |
| `GSC_MEAL_TYPE` | `MEAL_TYPE_ID` | 5 |
| `GSC_PASSENGER` | `PASSENGER_ID` | 23 |
| `GSC_PASSENGER_PKG` | `PACKAGE_ID, TRIP_ID, PASSENGER_ID` | 39 |
| `GSC_PAYMENT` | `PAYMENT_ID` | 44 |
| `GSC_PKG` | `PACKAGE_ID` | 5 |
| `GSC_PKG_RESTAURANT` | `RESTAURANT_ID, PACKAGE_ID` | 5 |
| `GSC_PORT` | `PORT_ID` | 15 |
| `GSC_RESTAURANT` | `RESTAURANT_ID` | 9 |
| `GSC_RESTAURANT_MEAL` | `RESTAURANT_ID, MEAL_TYPE_ID` | 14 |
| `GSC_ROOM_ASSIGNMENT` | `TRIP_ID, PASSENGER_ID` | 45 |
| `GSC_SHIP_SIDE` | `SIDE_CODE` | 4 |
| `GSC_STATEROOM` | `STATEROOM_NO` | 28 |
| `GSC_STATEROOM_TYPE` | `STATEROOM_TYPE_ID` | 7 |
| `GSC_TRIP` | `TRIP_ID` | 10 |
| `GSC_TRIP_GROUP` | `GROUP_NO, TRIP_ID` | 21 |
| `GSC_TRIP_PORT_STOP` | `STOP_SEQ, TRIP_ID` | 35 |
| `GSC_TRIP_STATEROOM_PRICE` | `TRIP_ID, TYPE_ID, SIDE_CODE` | 40 |

Total historical Part 1 rows: **424** (reported counts, not the expected count of the new development seed; see D5).

### Original columns mapped to MySQL

**GSC_ACTIVITY_TYPE**

- `ACTIVITY_TYPE_ID INT` (Oracle NUMBER(2) originally)
- `ACTIVITY_NAME VARCHAR(30)`
- `MIN_AGE INT` ? (Oracle NUMBER(2) originally)

**GSC_ACTIVITY_UNIT**

- `ACTIVITY_TYPE_ID INT` (Oracle NUMBER(2) originally)
- `FLOOR_NO INT` (Oracle NUMBER(2) originally)

**GSC_GROUP_MEMBER**

- `TRIP_ID INT` (Oracle NUMBER(6) originally)
- `PASSENGER_ID INT` (Oracle NUMBER(8) originally)
- `GROUP_NO INT` (Oracle NUMBER(4) originally)

**GSC_MEAL_TYPE**

- `MEAL_TYPE_ID INT` (Oracle NUMBER(2) originally)
- `MEAL_NAME VARCHAR(30)`

**GSC_PASSENGER**

- `PASSENGER_ID INT` (Oracle NUMBER(8) originally)
- `FIRST_NAME VARCHAR(40)`
- `MIDDLE_NAME VARCHAR(40)` ?
- `LAST_NAME VARCHAR(40)`
- `DOB DATE`
- `GENDER CHAR(1)`
- `NATIONALITY CHAR(2)`
- `STREET_ADDRESS VARCHAR(120)`
- `CITY VARCHAR(60)`
- `STATE VARCHAR(60)`
- `POSTAL_CODE VARCHAR(10)`
- `COUNTRY_CODE CHAR(2)`
- `EMAIL VARCHAR(120)` ?
- `PHONE VARCHAR(20)` ?

**GSC_PASSENGER_PKG**

- `TRIP_ID INT` (Oracle NUMBER(6) originally)
- `PASSENGER_ID INT` (Oracle NUMBER(8) originally)
- `PACKAGE_ID INT` (Oracle NUMBER(2) originally)

**GSC_PAYMENT**

- `PAYMENT_ID BIGINT` (Oracle NUMBER(10) originally)
- `TRIP_ID INT` (Oracle NUMBER(6) originally)
- `GROUP_NO INT` (Oracle NUMBER(4) originally)
- `PAYMENT_DATE DATETIME`
- `PAYMENT_AMOUNT DECIMAL(10,2)`
- `PAYMENT_METHOD VARCHAR(12)`

**GSC_PKG**

- `PACKAGE_ID INT` (Oracle NUMBER(2) originally)
- `PACKAGE_NAME VARCHAR(40)`
- `PRICE DECIMAL(6,2)`
- `CHARGE_BASIS VARCHAR(10)`
- `MIN_AGE INT` (Oracle NUMBER(2) originally) DEFAULT 5

**GSC_PKG_RESTAURANT**

- `PACKAGE_ID INT` (Oracle NUMBER(2) originally)
- `RESTAURANT_ID INT` (Oracle NUMBER(3) originally)

**GSC_PORT**

- `PORT_ID INT` (Oracle NUMBER(3) originally)
- `PORT_NAME VARCHAR(100)`
- `STREET_ADDRESS VARCHAR(120)`
- `CITY VARCHAR(60)`
- `STATE VARCHAR(60)`
- `POSTAL_CODE VARCHAR(10)`
- `COUNTRY CHAR(2)`
- `NEAREST_AIRPORT VARCHAR(100)`
- `PARKING_SPOTS INT` (Oracle NUMBER(6) originally)

**GSC_RESTAURANT**

- `RESTAURANT_ID INT` (Oracle NUMBER(3) originally)
- `RESTAURANT_NAME VARCHAR(40)`
- `FLOOR_NO INT` (Oracle NUMBER(2) originally)
- `OPEN_TIME TIME`
- `CLOSE_TIME TIME`

**GSC_RESTAURANT_MEAL**

- `RESTAURANT_ID INT` (Oracle NUMBER(3) originally)
- `MEAL_TYPE_ID INT` (Oracle NUMBER(2) originally)

**GSC_ROOM_ASSIGNMENT**

- `TRIP_ID INT` (Oracle NUMBER(6) originally)
- `PASSENGER_ID INT` (Oracle NUMBER(8) originally)
- `STATEROOM_NO INT` (Oracle NUMBER(4) originally)

**GSC_SHIP_SIDE**

- `SIDE_CODE VARCHAR(4)`
- `SIDE_NAME VARCHAR(30)`
- `PRICE_ORDER INT` (Oracle NUMBER(1) originally)

**GSC_STATEROOM**

- `STATEROOM_NO INT` (Oracle NUMBER(4) originally)
- `TYPE_ID INT` (Oracle NUMBER(2) originally)
- `SIDE_CODE VARCHAR(4)`
- `FLOOR_NO INT` (Oracle NUMBER(2) originally)

**GSC_STATEROOM_TYPE**

- `STATEROOM_TYPE_ID INT` (Oracle NUMBER(2) originally)
- `TYPE_NAME VARCHAR(40)`
- `SIZE_SQFT INT` (Oracle NUMBER(4) originally)
- `NUM_BED INT` (Oracle NUMBER(1) originally)
- `NUM_BATHROOM DECIMAL(2,1)`
- `NUM_BALCONY INT` (Oracle NUMBER(1) originally)

**GSC_TRIP**

- `TRIP_ID INT` (Oracle NUMBER(6) originally)
- `TRIP_NAME VARCHAR(255)`

**GSC_TRIP_GROUP**

- `TRIP_ID INT` (Oracle NUMBER(6) originally)
- `GROUP_NO INT` (Oracle NUMBER(4) originally)

**GSC_TRIP_PORT_STOP**

- `TRIP_ID INT` (Oracle NUMBER(6) originally)
- `STOP_SEQ INT` (Oracle NUMBER(2) originally)
- `PORT_ID INT` (Oracle NUMBER(3) originally)
- `ARRIVAL_DT DATETIME`
- `DEPARTURE_DT DATETIME`

**GSC_TRIP_STATEROOM_PRICE**

- `TRIP_ID INT` (Oracle NUMBER(6) originally)
- `TYPE_ID INT` (Oracle NUMBER(2) originally)
- `SIDE_CODE VARCHAR(4)`
- `PRICE DECIMAL(8,2)`

### Retained foreign keys (column order matters)

| Child table / columns | Parent table / columns |
|---|---|
| `GSC_ACTIVITY_UNIT(ACTIVITY_TYPE_ID)` | `GSC_ACTIVITY_TYPE(ACTIVITY_TYPE_ID)` |
| `GSC_GROUP_MEMBER(PASSENGER_ID)` | `GSC_PASSENGER(PASSENGER_ID)` |
| `GSC_GROUP_MEMBER(GROUP_NO, TRIP_ID)` | `GSC_TRIP_GROUP(GROUP_NO, TRIP_ID)` |
| `GSC_PASSENGER_PKG(PASSENGER_ID, TRIP_ID)` | `GSC_GROUP_MEMBER(PASSENGER_ID, TRIP_ID)` |
| `GSC_PASSENGER_PKG(PACKAGE_ID)` | `GSC_PKG(PACKAGE_ID)` |
| `GSC_PAYMENT(GROUP_NO, TRIP_ID)` | `GSC_TRIP_GROUP(GROUP_NO, TRIP_ID)` |
| `GSC_PKG_RESTAURANT(PACKAGE_ID)` | `GSC_PKG(PACKAGE_ID)` |
| `GSC_PKG_RESTAURANT(RESTAURANT_ID)` | `GSC_RESTAURANT(RESTAURANT_ID)` |
| `GSC_RESTAURANT_MEAL(MEAL_TYPE_ID)` | `GSC_MEAL_TYPE(MEAL_TYPE_ID)` |
| `GSC_RESTAURANT_MEAL(RESTAURANT_ID)` | `GSC_RESTAURANT(RESTAURANT_ID)` |
| `GSC_ROOM_ASSIGNMENT(PASSENGER_ID, TRIP_ID)` | `GSC_GROUP_MEMBER(PASSENGER_ID, TRIP_ID)` |
| `GSC_ROOM_ASSIGNMENT(STATEROOM_NO)` | `GSC_STATEROOM(STATEROOM_NO)` |
| `GSC_STATEROOM(SIDE_CODE)` | `GSC_SHIP_SIDE(SIDE_CODE)` |
| `GSC_STATEROOM(TYPE_ID)` | `GSC_STATEROOM_TYPE(STATEROOM_TYPE_ID)` |
| `GSC_TRIP_GROUP(TRIP_ID)` | `GSC_TRIP(TRIP_ID)` |
| `GSC_TRIP_PORT_STOP(PORT_ID)` | `GSC_PORT(PORT_ID)` |
| `GSC_TRIP_PORT_STOP(TRIP_ID)` | `GSC_TRIP(TRIP_ID)` |
| `GSC_TRIP_STATEROOM_PRICE(SIDE_CODE)` | `GSC_SHIP_SIDE(SIDE_CODE)` |
| `GSC_TRIP_STATEROOM_PRICE(TRIP_ID)` | `GSC_TRIP(TRIP_ID)` |
| `GSC_TRIP_STATEROOM_PRICE(TYPE_ID)` | `GSC_STATEROOM_TYPE(STATEROOM_TYPE_ID)` |

Retain UNIQUE `GSC_STATEROOM_TYPE(TYPE_NAME)` and the original reverse unique index `GSC_ROOM_ASSIGNMENT(PASSENGER_ID,TRIP_ID)` required for the membership relationship/access path. Do not change composite keys to synthetic ids. Default delete/update action RESTRICT/NO ACTION; controlled procedures delete dependent rows in correct order.

## D2. Original checks and cross-row integrity

Preserve all 21 original checks. Use named MySQL checks where supported (test regex expressions on target version; if unsupported in a CHECK, enforce identical validation via trigger/service with evidence, not silent removal). Nullable optional checks pass NULL. Use explicit current-date validation in application/service; nondeterministic current time cannot be assumed usable in MySQL CHECK.

| Table | Check name suffix (GSC_CK_) | Condition |
|---|---|---|
| ACTIVITY_UNIT | UNIT_FLOOR | FLOOR_NO BETWEEN 1 AND 11 |
| PASSENGER | PASS_GENDER | GENDER IN ('M','F','O') |
| PASSENGER | PASS_EMAIL | EMAIL IS NULL OR REGEXP_LIKE(EMAIL,'^[^@ ]+@[^@ ]+[.][^@ ]+$') |
| PASSENGER | PASS_PHONE | PHONE IS NULL OR REGEXP_LIKE(PHONE,'^[+]?[0-9() -]{7,20}$') |
| PASSENGER | PASS_DOB | DOB BETWEEN '1900-01-01' AND '2099-12-31'; also DOB <= today via service |
| PAYMENT | PAY_AMOUNT | PAYMENT_AMOUNT > 0 |
| PAYMENT | PAY_METHOD | PAYMENT_METHOD IN ('CREDIT_CARD','DEBIT_CARD','CASH','CHECK','WIRE') |
| PKG | PKG_PRICE | PRICE > 0 |
| PKG | PKG_CHARGE_BASIS | CHARGE_BASIS IN ('PER_NIGHT','PER_TRIP') |
| PKG | PKG_MIN_AGE | MIN_AGE >= 5 |
| PORT | PORT_PARKING | PARKING_SPOTS >= 0 |
| RESTAURANT | REST_FLOOR | FLOOR_NO BETWEEN 1 AND 11 |
| RESTAURANT | REST_HOURS | CLOSE_TIME > OPEN_TIME |
| STATEROOM | ROOM_FLOOR | FLOOR_NO BETWEEN 1 AND 11 |
| STATEROOM_TYPE | TYPE_SIZE | SIZE_SQFT > 0 |
| STATEROOM_TYPE | TYPE_BEDS | NUM_BED BETWEEN 1 AND 6 |
| STATEROOM_TYPE | TYPE_BATHROOMS | NUM_BATHROOM > 0 |
| STATEROOM_TYPE | TYPE_BALCONIES | NUM_BALCONY BETWEEN 0 AND 2 |
| TRIP_PORT_STOP | STOP_SEQ | STOP_SEQ >= 1 |
| TRIP_PORT_STOP | STOP_DEP_AFTER_ARR | DEPARTURE_DT > ARRIVAL_DT |
| TRIP_STATEROOM_PRICE | PRICE | PRICE > 0 |

Other rules requiring multiple rows or tables (not ordinary CHECK): one group per room/trip, paying bed capacity, all members assigned, group contains adult, eligible age, standard/trip side price ordering, chronology, trip interval overlap, owner account type, staff group cardinality, cutoff, payment balance, immutable historical data. Use atomic service/stored routines and locks (04 O3–O6), plus data-quality queries. No fake CHECK with subqueries. Optional activity age nonnegative, uppercase two-letter ISO values, positive ID/sequence numbers enforced by validation. Maintain only FWD/AFT/PORT/STBD with ranking 1–4; verify actual Part 1 values before seeding. Preserve original foreign key constraints and add indexes based on evidence.

## D3. Four existing-table extensions

All additions are targeted. SQL types below assume `GSC_USER.ID` signed BIGINT (Django BigAutoField); adapt exact case and type consistently. Legacy owner and creation fields nullable until controlled backfill; new records require them at service boundary. Do not regenerate legacy IDs.

| Table | New/modified column | Type / constraints / semantics |
|---|---|---|
| GSC_PASSENGER | MANAGED_BY_USER_ID | BIGINT NULL FK → GSC_USER.ID; index. Customer managing profile. |
| GSC_TRIP | TRIP_STATUS | VARCHAR(12) NOT NULL DEFAULT 'DRAFT', CHECK in DRAFT,OPEN,CLOSED,COMPLETED,CANCELLED. Backfill based on actual dates/approved status. |
| GSC_TRIP_GROUP | BOOKED_BY_USER_ID | BIGINT NULL FK → GSC_USER.ID; index. Reservation owner, not actor. |
| GSC_TRIP_GROUP | BOOKING_STATUS | VARCHAR(12) NOT NULL DEFAULT 'RESERVED', CHECK in RESERVED,CANCELLED. |
| GSC_TRIP_GROUP | CREATED_AT | DATETIME NULL (legacy unknown; new rows required). |
| GSC_TRIP_GROUP | CANCELLED_AT | DATETIME NULL; set iff CANCELLED, check consistency with status and CREATED_AT when known. |
| GSC_PAYMENT | PAYMENT_ID | BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY; preserve original IDs, next > max. |
| GSC_PAYMENT | REQUEST_KEY | CHAR(36) NULL UNIQUE, canonical UUID; new writes require nonnull; legacy NULL allowed. |
| GSC_TRIP | TRIP_ID | INT NOT NULL AUTO_INCREMENT (approved ID-generation change below). |
| GSC_PASSENGER | PASSENGER_ID | INT NOT NULL AUTO_INCREMENT (approved ID-generation change below). |
| GSC_PORT | PORT_ID | INT NOT NULL AUTO_INCREMENT (approved ID-generation change below). |

**Approved ID-generation change (2026-12-08).** `TRIP_ID`, `PASSENGER_ID` and `PORT_ID` are database-generated `AUTO_INCREMENT` keys, the same treatment as `PAYMENT_ID`. The column type stays signed `INT`, so child FKs are unchanged. This replaces the earlier baseline of `MAX()+1` under a per-entity named ID lock, which existed only because Part 1 had no sequences. Explicit IDs in the seed or a legacy import are preserved, and the counter continues after the highest existing value. Gaps after rolled-back inserts are acceptable. The original precision domains (`TRIP_ID` NUMBER(6) ≤ 999999, `PASSENGER_ID` NUMBER(8) ≤ 99999999, `PORT_ID` NUMBER(3) ≤ 999) remain service rules, because MySQL does not allow CHECK constraints on AUTO_INCREMENT columns. Map these columns in Django as `AutoField(primary_key=True, db_column=...)`. UUID primary keys were considered and rejected: they would break Part 1 key preservation, do not fit the per-trip composite group key, and enlarge every InnoDB secondary index. `GROUP_NO` is unchanged: it restarts per trip, so it stays `COALESCE(MAX(GROUP_NO),0)+1` under the trip row lock (04 O3).

**Approved photo columns (2026-12-13).** `GSC_TRIP.IMAGE_PATH` and `GSC_STATEROOM_TYPE.IMAGE_PATH`, both `VARCHAR(255) NULL` (NULL = no photo), added by migration `schema/0010_image_paths.py` because `01_schema.sql` is frozen (D5). They hold a path relative to Django's `MEDIA_ROOT` (`backend/media/`), such as `trips/101-a3f9c2e1.jpg`, never a full disk path or URL, so a row works on every machine and in Docker. CHECK constraints `GSC_CK_TRIP_IMAGE_PATH` (`^trips/[A-Za-z0-9_-]+\.(jpg|png)$`) and `GSC_CK_TYPE_IMAGE_PATH` (`^rooms/...`) refuse anything else. The image files live on disk, not in MySQL; `core/images.py` is their only writer (PNG/JPEG up to 2 MB, a new random file name per upload, the old file removed only after the row change commits).

No `REQUEST_KEY` on GSC_TRIP_GROUP. No extra group counter; no separate booking, ship, floor, subtype or schedule-lock table. Existing columns remain as D1. Do not duplicate total_due, balance, nights, departure/arrival port, passenger age or price derived from stable catalogs. No stored credit card/bank details. Reservation reference derived from composite key.

## D4. Three new custom business tables

### GSC_USER (Django-managed AbstractUser)

Set `AUTH_USER_MODEL` before first migration. Use `db_table='GSC_USER'`, `id = BigAutoField(primary_key=True)` (physical column `id`, signed BIGINT, required by the supplied SQL), standard username (unique VARCHAR(150)), password (Django hash VARCHAR(128)), first_name/last_name (VARCHAR(150), may be blank), email (VARCHAR(254), normalized and unique, mandatory), is_active, is_staff, is_superuser, last_login (nullable), date_joined, ACCOUNT_TYPE VARCHAR(8) CHECK CUSTOMER/EMPLOYEE, EMAIL_VERIFIED boolean default false (staff provisioned explicitly). Use case-insensitive unique normalized login email; avoid raw password writes. Standard Django flags represent framework capabilities, not substitute for application authorization. Reserve true superuser for controlled bootstrap; no unrestricted customer actions for staff. Keep username/email uniqueness. Login accepts either username or email through one explicit authentication backend: input containing `@` is matched case-insensitively against the normalized email, otherwise against username. Usernames must not contain `@` (Django's default validator allows it), so the two lookups can never match different accounts. Every login failure returns the same generic error. Define the custom action permissions (03 F1) in the user model's `Meta.permissions`, so Django migrations create them. The user manager's `create_superuser` must set `ACCOUNT_TYPE='EMPLOYEE'` and the Administrator group. Do not create any account other than the four demo accounts before loading the seed, because the seed verifies that exactly four exist. No customer or employee subtype table.

Django generated `auth_group(id,name unique)` rows: Administrator, Operations Manager, Finance Employee; `GSC_USER_groups(id,user_id,group_id,unique pair)` maps accounts. `auth_permission` and `auth_group_permissions` map individual permissions; also Django user-permissions, content types, sessions, migrations and admin log tables as configured. The supplied SQL expects `GSC_USER` with physical columns `id`, `username`, `ACCOUNT_TYPE`, `is_active`, and the Django-generated `GSC_USER_groups(user_id,group_id)` and `auth_group(id,name)` names. Keep these mappings consistent and inspect migrations rather than hand-create duplicate tables. Example: user 101 CUSTOMER no group; 103 EMPLOYEE→group 1 Admin; 104→group 2 Operations; 105→group 3 Finance. Exactly one employee group, no employee groups for customers; enforce atomically in user provisioning service. No direct arbitrary permissions that bypass matrix. Passenger ownership FK references user, application/routine validates type.

### GSC_STANDARD_STATEROOM_PRICE

| Column | Type | Constraint |
|---|---|---|
| TYPE_ID | INT | PK part 1; FK GSC_STATEROOM_TYPE(STATEROOM_TYPE_ID) |
| SIDE_CODE | VARCHAR(4) | PK part 2; FK GSC_SHIP_SIDE(SIDE_CODE) |
| PRICE | DECIMAL(8,2) | NOT NULL CHECK PRICE>0; same as trip fare |
| UPDATED_BY_USER_ID | BIGINT | FK GSC_USER(ID); NULL only for seed/system |
| UPDATED_AT | DATETIME | NOT NULL, timestamp |

Composite PK (TYPE_ID,SIDE_CODE). Complete matrix, one rate for each type/side. Initial defaults in USD (included in the supplied illustrative seed, not original trip prices; admin may adjust):

| Type | FWD | AFT | PORT | STBD |
|---|---:|---:|---:|---:|
| Haven Suite | 330 | 345 | 360 | 375 |
| Club Balcony Suite | 250 | 265 | 280 | 295 |
| Family Large Balcony | 210 | 225 | 240 | 255 |
| Family Balcony | 180 | 195 | 210 | 225 |
| Oceanview Window | 150 | 165 | 180 | 195 |
| Inside Stateroom | 115 | 130 | 145 | 160 |
| Studio Stateroom | 90 | 105 | 120 | 135 |

Match by actual type ID/name and side code in the loaded dataset; do not overwrite existing trip fares. Admin validates and saves entire matrix atomically; loader reads one consistent matrix snapshot, copies independently into a draft, bulk adjustments and manual overrides permitted. No FK from trip-price to defaults (they are not dynamically linked).

### GSC_AUDIT_LOG

| Column | Type | Constraint |
|---|---|---|
| AUDIT_ID | BIGINT | PK AUTO_INCREMENT |
| ACTOR_USER_ID | BIGINT | nullable system actor, FK GSC_USER(ID) |
| ACTION_TYPE | VARCHAR(40) | NOT NULL |
| ENTITY_TYPE | VARCHAR(40) | NOT NULL |
| ENTITY_KEY | VARCHAR(120) | NOT NULL; composite entity encoded unambiguously |
| OLD_VALUES | JSON | nullable |
| NEW_VALUES | JSON | nullable |
| CREATED_AT | DATETIME(6) | NOT NULL |

Index `(ENTITY_TYPE,ENTITY_KEY,CREATED_AT)` and actor/time if queries justify. Write audit in same transaction, append-only; do not log passwords, tokens, financial credentials or unnecessary PII. FK restrict account deletion; deactivate instead. Example entity key `trip=101;group=3`. Cancellation captures former member IDs, rooms and package IDs (plus necessary financial summary) before deletion.

### Logical relationships (new edges)

```mermaid
erDiagram
 GSC_USER ||--o{ GSC_PASSENGER : manages
 GSC_USER ||--o{ GSC_TRIP_GROUP : owns
 GSC_TRIP ||--o{ GSC_TRIP_GROUP : contains
 GSC_TRIP_GROUP ||--o{ GSC_GROUP_MEMBER : includes
 GSC_PASSENGER ||--o{ GSC_GROUP_MEMBER : travels
 GSC_GROUP_MEMBER ||--o| GSC_ROOM_ASSIGNMENT : assigned
 GSC_GROUP_MEMBER ||--o{ GSC_PASSENGER_PKG : purchases
 GSC_TRIP_GROUP ||--o{ GSC_PAYMENT : pays
 GSC_STATEROOM ||--o{ GSC_ROOM_ASSIGNMENT : used
 GSC_STATEROOM_TYPE ||--o{ GSC_STANDARD_STATEROOM_PRICE : defaults
 GSC_SHIP_SIDE ||--o{ GSC_STANDARD_STATEROOM_PRICE : defaults
 GSC_TRIP ||--o{ GSC_TRIP_STATEROOM_PRICE : offers
 GSC_TRIP ||--o{ GSC_TRIP_PORT_STOP : visits
 GSC_PORT ||--o{ GSC_TRIP_PORT_STOP : located
 GSC_USER o|--o{ GSC_AUDIT_LOG : acts
```

Diagram simplifies original catalog edges; actual full FK list in D1. User ownership optional for legacy; mandatory for new customer records. Room assignment physically 0..1 from member, exactly one by confirmation rule. Standard rates copied into trip rates, no relational edge. Updated ERDs for report must expand all 23 business tables and show keys/cardinalities/optionalities (Django framework tables may be shown separately).

## D5. Migration, seed, integrity and schema ownership

1. Use the supplied [01_schema.sql](../database/01_schema.sql) as the final MySQL DDL for a fresh database: 20 original tables with all four Part 2 extensions and the D3 ID-generation change incorporated, plus GSC_STANDARD_STATEROOM_PRICE and GSC_AUDIT_LOG (22 SQL-managed tables). Preserve original table/column/constraint names, PK/FK order and the original checks/indexes; MySQL reports primary keys as PRIMARY. Do not create a separate original schema or extension script. Retain the Oracle DDL/report and any original export separately. Verify the supplied schema against D1–D4 on MySQL; never disable FK checks for arbitrary application writes.
2. Set AUTH_USER_MODEL before the first `migrate`. All schema changes are applied through Django migrations, with the SQL files remaining the source of truth for the 22 domain tables:
   - The `accounts` app creates GSC_USER (signed BIGINT `id`) and the framework tables.
   - A migrations-only `schema` app applies `01_schema.sql` through `RunSQL`. Its first migration depends on `accounts.0001_initial` and has reverse SQL that drops the 22 tables child-first. One `manage.py migrate` therefore builds the whole database in the right order, the `django_migrations` table records what was applied, and test databases receive the full schema automatically.
   - Django never generates DDL for the 22 tables. Their models are `managed=False`, and `makemigrations --check --dry-run` must show no change to any `GSC_` table other than GSC_USER. Django cannot express the composite FKs, named CHECKs, comments and collation that the Part 1 DDL requires.
   - `01_schema.sql` is the editable baseline until the DB-03 PR merges. After that it is frozen, and every change is a new, small `schema` migration with forward and reverse SQL. MySQL DDL auto-commits, so a failed migration means a database reset, not a rollback.
   - Views, functions and procedures (files 03/04) are also applied through `schema` migrations. Pass each `CREATE PROCEDURE`/`CREATE FUNCTION` as its own statement without `DELIMITER`, because `RunSQL` splits plain strings on semicolons.
   - Domain SQL migration owner is the database team. See 05 T2.
3. Use [02_seed_data.sql](../database/02_seed_data.sql) for fresh development, not the original Part 1 export. Provision four fictional accounts through Django first: `maya` (CUSTOMER), `admin` (Administrator), `ops` (Operations Manager), `finance` (Finance Employee). Use the `create_demo_data` management command, adapted from the seed's provisioning comments with passwords taken from environment variables. It creates the three groups, their permissions and the four accounts. Use hashed passwords and no raw auth INSERTs. Load the seed once, after the schema and accounts exist, with the `load_seed` management command. That command runs `02_seed_data.sql` through the `mysql` client and prints row counts. The seed is development data and is never a migration. It resolves user IDs by username; do not hardcode account IDs. The seed contains 219 SQL-managed records: full fixed catalogs (including 28 rooms, 7 room types, 4 sides, 13 activity types, 17 activity units, 9 restaurants, 5 packages, 35 illustrative ports and 28 standard rates); one OPEN seven-night future trip, 4 stops, 28 trip fares, 3 passengers, 1 group, 3 memberships, 3 room assignments, 3 package purchases, 2 partial payments and 1 audit entry. Exact per-table expectations are in the seed itself. No arbitrary 40-row cap; keep the initial transactional dataset small as supplied and add test/analytics fixtures separately when needed. The source report gives counts/DDL, not exact original INSERTs; room numbering and port details are illustrative. If an actual original export is later imported, do so separately, preserving identifiers/values, checking historical integrity and documenting approved corrections. Preserve legacy owner/created/request key NULL when unknown. Backfill only verified customer owners, never via shared email. Never claim the demo dataset equals the report.
4. After seed, compare actual counts to 02_seed_data.sql (not the historical 424-row baseline); validate original CHECK behavior, FK pairs and indexes, no missing room/fare, no shared room among groups, adult/capacity/age, no overlap, no overpayment, valid roles and ownership. The two supplied scripts have been statically checked but not executed against live MySQL 8.4; actual setup and validation remain required. `SHOW CREATE TABLE`, `SHOW INDEX`, `information_schema` tables/columns/constraints/key_column_usage/statistics; export actual final DDL and counts for report. Preserve fractional NUM_BATHROOM (e.g. 1.5). Keep benchmark synthetic data in separate database, not production/demo originals.
5. Logical delete policies: physical delete only unreferenced traveler/port/draft or safe unreferenced catalog metadata; no delete payments, audit, users with history or published trips. Canceled group header retained. Restore from backup if migration fails. Use `BIGINT` for user/audit/payment IDs, `INT` for other numeric identifiers, decimal prices; test integer and precision limits, especially group number original 4-digit domain (set explicit maximum 9999 or document widened domain; baseline retain 9999, fail clearly if exhausted).
6. Database accounts and reset (04 O7):
   - `care_migrator` has all privileges on the project and test databases. It runs migrations, demo-account provisioning, seed loading and tests.
   - `care_app` is the website's connection. It has SELECT/INSERT/UPDATE/DELETE on ordinary tables, only SELECT/INSERT on `GSC_PAYMENT` and `GSC_AUDIT_LOG` (append-only enforced by MySQL), and EXECUTE.
   - Root is used only by the reset script.
   - Users are created by `docker/mysql-init` on a fresh volume. Per-table grants live in `database/grants.sql`, applied as root after migrations, because MySQL cannot grant on tables that do not yet exist and cannot revoke one table from a database-wide grant. Add a line for every new table.
   - `make reset-db`: drop/create database (root) → `migrate` (migrator) → `grants.sql` (root) → `create_demo_data` → `load_seed` → print counts. Use the Docker MySQL only: table names are uppercase and case-sensitive on Linux, unlike a native macOS install.
