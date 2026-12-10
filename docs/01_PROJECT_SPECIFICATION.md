# 01 — Project specification

**CARE (Cruise Anytime Recreation Excellence)** · CS-GY 6083 · Part 2 · Implementation baseline

This document defines the business rules. Physical data design is in [02](02_DATABASE_DESIGN.md), pages in [03](03_FEATURES_AND_WORKFLOWS.md), database behavior in [04](04_DATABASE_OPERATIONS.md), technical rules in [05](05_TECHNICAL_GUIDELINES.md), tasks in [06](06_IMPLEMENTATION_ROADMAP.md). IDs B1–B9 are stable references for coding agents.

## B1. Purpose, scope and sources

Build a browser-accessible system over the Part 1 relational schema. Guests discover cruises; registered customers manage travellers, book staterooms and optional packages, and make simulated payments; employees operate the cruise line and analyze data. The project must demonstrate real CRUD (including safe deletion where appropriate), relational integrity, multiple-table queries, database-side routines, transaction concurrency and security. Use MySQL and Django, not a static mock as the assessed product.

Source basis: Part 1 assignment (business case and guidelines); Part 1 report (40 assumptions, 21 checks, relational DDL, counts); Part 2 assignment (pp. 1–3, web interface, demo, report, six SQL categories and extra credit); subsequent agreed project discussions. Part 1 wording has ambiguities (e.g. “over 5” vs “5 and up,” “over 21,” and “activities are fee”). The policies below resolve those for implementation; they are not new claims about the professor's wording. Preserve the original assumptions unless explicitly extended. The actual full Part 1 INSERT/export is not included. For initial development, use the supplied `database/02_seed_data.sql`: a minimal fictional dataset with full fixed catalogs, one trip, three passengers and four Django-provisioned accounts. It is not a reconstruction of the exact original records; preserve any original export separately if available. See 02 D5.

**In scope:** public discovery, authentication, role-specific dashboards, passenger profiles, booking and cancellation, full-trip packages, group payments, standard and trip-specific pricing, itinerary management, port/catalog management, manifests, operational/financial analytics, audit, SQL performance experiments. **Out of scope:** real payment gateway, bank/card numbers, refunds, activities/restaurant seat reservations, individual activity usage, multiple ships, waitlists, timed room holds, dynamic pricing, travel agents or reservation agents, loyalty, check-in/boarding tracking, HR/payroll, microservices.

## B2. Original Part 1 assumptions (numbered to match the report)

| # | Retained assumption / interpretation |
|---:|---|
| 1 | CARE operates one ship. |
| 2 | 11 floors numbered 1–11. |
| 3 | All money is USD. |
| 4 | Round trips or one-way trips are allowed. |
| 5 | First/last port derived from lowest/highest STOP_SEQ; not duplicated in trip. |
| 6 | First stop arrival is boarding start, first departure is sail; last arrival is dock, last departure is end of disembarkation. Both dates mandatory at every stop. |
| 7 | Nights derived from days between first departure and last arrival. |
| 8 | Store DOB, derive age. |
| 9 | Name/address split into atomic columns. |
| 10 | Nationality/country two-letter ISO codes; gender M/F/O. |
| 11 | Passenger phone/email optional. |
| 12 | Passenger phone/email not unique; families may share them. |
| 13 | Solo traveller is a group of one. |
| 14 | Group numbers unique within each trip; composite group PK. |
| 15 | Passenger belongs to exactly one group per trip if travelling; can belong to different groups on different trips. |
| 16 | Room number uniquely identifies physical room with type, side and floor. |
| 17 | NUM_BED is capacity for guests aged 5+; no separate limit for under-5 children in the academic model. |
| 18 | A group can occupy multiple rooms. |
| 19 | Different groups cannot share a room on a trip. |
| 20 | Per-trip, per-type, per-side nightly fare; only offered combinations have a price row. |
| 21 | Round Clock Cafe stored 00:00:00–23:59:59; no 24-hour flag. |
| 22 | Beverages/light food/alcoholic beverage are meal types. |
| 23 | Only specialty dining package linked to its five restaurants. |
| 24 | Casino and night club minimum age 21; other activities no limit. |
| 25 | Package minimum age 5 except Unlimited Bar 21. |
| 26 | Package purchase covers full trip; no partial dates. |
| 27 | Package prices fixed for all trips and over time; no price-at-purchase field. Per-night × nights, per-trip once. |
| 28 | Payments belong to trip group, not individual passengers. |
| 29 | No refunds; positive payments only. |
| 30 | No card/bank details; payment method only. |
| 31 | Port can exist before it is visited. |
| 32 | Package purchases optional for each group member. |
| 33 | Packages may have zero associated restaurants (all except specialty dining). |
| 34 | Restaurants may have zero associated packages. |
| 35 | Exactly one room for each travelling member at confirmed booking; physical FK only permits a member to receive an assignment. |
| 36 | Stateroom type name unique. |
| 37 | TRIP_NAME descriptive, not unique. |
| 38 | Activities are informational, not bookable or separately tracked. |
| 39 | Floor stored as checked column, not separate table. |
| 40 | PRICE_ORDER stores ship-side ranking: Forward < Aft < Port < Starboard (FWD, AFT, PORT, STBD). |

## B3. Accounts and ownership

- `GSC_USER` is a single authentication table for customers and employees. No customer/employee subtype or custom role table. Use Django Groups and Permissions, with exactly three groups for employees: Administrator, Operations Manager, Finance Employee. Each employee has exactly one group; customers have none. No Reservation Agent.
- Guest means unauthenticated visitor, not stored user. Customer self-registers, verifies email and can reset password. An unverified customer may sign in, but booking confirmation, booking changes and payments must refuse them until the email is verified (team decision 2026-12-08). Admin provisions staff; staff cannot self-register. Disabled accounts cannot authenticate. Last active administrator must not be removed/demoted/deactivated.
- Passenger is an actual traveller, not a login. A customer can manage several passenger profiles and multiple reservations. A customer may travel themselves (a separate passenger row) or gift a cruise without travelling. A passenger need not have a login. Passenger email is not account identity and may be shared. No automatic claiming by matching email.
- New passenger profiles have one managing customer account; new groups have one owning customer account. Old Part 1 rows may remain unlinked until explicitly verified/linked by admin through a controlled migration/maintenance action. No customer can access unlinked legacy data. Owner fields cannot refer to employees. Staff reservation access is role-based and for work purposes only, never ownership. Staff-assisted booking is omitted to keep scope small. Employees have separate work accounts; if they want to book personally, use a customer account.
- Customer can create/edit/delete their unreferenced traveller profiles; name/contact/address updates permitted subject to validation. DOB changes prohibited if referenced by any retained membership, to preserve billing. No duplicate passenger membership per trip; the academic system identifies a person by passenger ID, not by deduplicating real people across different accounts. Do not claim global identity matching.

## B4. Trips, schedule, pricing and public discovery

Trip lifecycle: DRAFT → OPEN → CLOSED → COMPLETED. DRAFT/OPEN/CLOSED can become CANCELLED subject to rules; COMPLETED/CANCELLED terminal. Draft deletion allowed only without references; remove stops/prices first. `OPEN` means published for sales; only OPEN with future boarding start may accept new reservations. CLOSED is manual sales closure; eligible existing reservations can still be managed/paid before boarding. No automatic background scheduler needed: server checks cutoff on every request; ops closes and completes manually. Complete only after last departure/disembarkation. A trip with any active group cannot be cancelled (no refunds); empty published cancellation uses schedule lock. Cancelled trips hidden from sale; completed trips available only in authorized history/analytics.

Publication: at least two stops; sequence contiguous 1..n; valid ports; departure > arrival per stop; next arrival > previous departure; first boarding strictly future; nights >=1; at least one positive offered fare matching real physical room. Validate side ordering per type in `PRICE_ORDER`, skipping unoffered sides. Published interval [first arrival, last departure) must not overlap another OPEN/CLOSED/COMPLETED trip, because only one ship. Same boundary allowed (no turnover buffer in this model). Drafts may overlap. Validate on publication inside named lock (04 O4); all schedule-changing published operations use same lock. Additional policy: published itinerary, name if used for reference, fares and offered combinations immutable. No changes to historic room type/side/capacity or package price/age/basis that would alter existing bills. Catalog descriptive updates allowed; referenced records cannot be deleted.

Standard pricing: new `GSC_STANDARD_STATEROOM_PRICE` one row per type/side (7×4=28 with original catalog), positive and strictly increasing in side rank. Admin alone edits defaults; operations/admin view and copy into a draft, optionally apply uniform % and/or fixed USD adjustment, manually override cells, remove unoffered combinations or reset. Formula ROUND(default × (1+pct/100) + fixed, 2), positive/order checked after rounding. Load/reset replaces draft matrix only after explicit confirmation if saved values exist. Standard rate changes never rewrite any trip matrix; each saved draft remains independent until explicitly reloaded. Freeze on publish. Actual customer fare comes ONLY from `GSC_TRIP_STATEROOM_PRICE`; do not join defaults into billing.

Public search: open future cruises, departure/destination/visited port, dates, nights, round-trip/one-way, room type, paying-bed capacity and maximum nightly per-person fare. Filters on room must match the same offered available room. Show available room count and minimum eligible available nightly fare, not whole-trip total; sold-out detail can show no rooms without booking. Public views include ports, itinerary, staterooms, restaurants, meals, packages, activities and deck directory. Never expose passenger, reservation, payment or draft details publicly.

## B5. Booking and traveller eligibility

Age is completed years as of date of first sailing departure (same date for entire trip), calculated from DOB. Use 5 inclusive for beds/fares and package minimum, 21 inclusive for bar and restricted activities, 18 inclusive for at least one adult per group. Under-5 children stay free and do not use paying-bed capacity; still require room assignment. These are academic assumptions, not real maritime occupancy policy. All amounts USD; one documented timezone (UTC recommended for stored timestamps; label UI consistently). Nights = DATEDIFF(DATE(last arrival), DATE(first departure)), not elapsed hours or number of stops.

Customer wizard: select open trip → select own travellers (at least one adult) → choose offered rooms for each traveller → optional eligible packages → itemized review → confirm. A saved passenger profile is not yet a member. Session draft does not reserve inventory and does not hold a DB transaction. Room list excludes occupied rooms by other active groups on the selected trip. Every passenger exactly one room; each room one group per trip; bed count uses only age >=5. Never let a passenger belong to two groups on same trip. Same room can be booked by a different group on another trip. Group may use several rooms; no room-level group charge, fare per paying person.

On confirm, authenticate active customer, verify ownership, trip/cutoff, duplicate membership, room and package constraints again inside atomic transaction. Allocate group number per trip using locked `MAX()+1` (starts at 1); preserve `(GROUP_NO,TRIP_ID)` PK and `(PASSENGER_ID,TRIP_ID)` membership PK. Create header/members/assignments/purchases/audit or rollback all. No booking REQUEST_KEY. If an identical retry hits membership constraint, show existing booking link when authorized or useful conflict message; do not create duplicate. Confirmation occupies rooms even if unpaid. Public reference can be derived e.g. CARE-0101-0003; not stored separately.

Reservation lifecycle: RESERVED or CANCELLED; completed history derived from trip state. Before boarding on OPEN/CLOSED trip, unpaid owner may edit travellers, rooms and packages atomically or cancel. After first payment, cannot remove/change members/rooms/packages or cancel; may add eligible full-trip packages until boarding. No refunds. Unpaid cancellation removes package/room/member children in FK order, retains header with timestamp and audit snapshot so number never reused. Release inventory and allow same traveller to rebook. No booking/changes/payment once boarding starts. Closed sales reject new reservations; existing modifications still subject to these rules. No physical check-in recorded; manifest shows financial clearance only, not proof of boarding.

## B6. Onboard packages and catalogs

| Package | Price (USD) | Charge basis | Minimum age |
|---|---:|---|---:|
| Water and Non-Alcoholic | 40 | PER_NIGHT | 5 |
| Unlimited Bar | 80 | PER_NIGHT | 21 |
| Internet 200 minutes, 100 GB | 150 | PER_TRIP | 5 |
| Unlimited Internet | 250 | PER_TRIP | 5 |
| Specialty Dining | 60 | PER_NIGHT | 5 |

At most one of each package per passenger per trip; distinct packages may coexist (including both internet offerings, unless team explicitly revises policy). No partial purchase, transfer, package booking date or seat reservations. Age from B5. Specialty dining linked to Italian, La-carte, Mexican, Japanese, Chinese restaurants. Other packages no restaurant links. Meal types include breakfast/lunch/dinner/beverages/light food/alcoholic beverage (preserve actual catalog rows). Activity minimum age is advisory display, no activity purchases. Interpret apparent assignment typo “fee” as included/free entertainment in absence of activity charge records; no activity charges. Restaurant hours same-day OPEN_TIME < CLOSE_TIME, 24-hour cafe sentinel from B2. Use catalog entries in Part 1, not mock names as migration source. Ops may manage safe descriptors/port data; no historical pricing-impacting edits.

## B7. Billing and payments

Room charge per passenger = 0 if age <5, otherwise trip fare for assigned room's type and side × nights. Package charge = fixed package price × nights if PER_NIGHT, otherwise once. Sum independently at group level: total = room + package; paid = sum of positive group payments; balance = total − paid. Use DECIMAL and round monetary values to cents. Never store derived totals, ages, nights, payment status. Avoid joining multiple one-to-many relations before aggregating (fan-out). If missing room/fare or invalid trip summary, block billing/payment and report invalid data, not zero charge. Display total, paid, balance and UNPAID/PARTIAL/FULLY PAID; OVERPAID or INVALID are legacy data-quality exceptions, not allowable new writes. Zero total is FULLY PAID. Booking cancellation policy is based on whether any payment exists, not the display status.

Example: 7 nights, two adults + child aged 3, $115/night/person, two water packages and one $150 internet package: room $1,610, water $560, internet $150, total $2,320. Pay $500, remaining $1,820. A second intentional $500 allowed; a retry of same request not allowed to insert again.

Customers submit simulated credit/debit payments; finance/admin record offline cash/check/wire or already-received card/debit payment (method only). No actual funds, real card numbers or payment gateway. Amount >0, <= current outstanding balance, max two decimals. Each payment is append-only; no edits/deletes/refunds. `PAYMENT_ID` numeric AUTO_INCREMENT; `REQUEST_KEY` unique UUID generated once per intentional payment before sending, reused on retry; verify same owner/target/amount/method and return original receipt. Different payload with same key rejected. All new payments require key; legacy nullable. Validate and lock before recalculating balance; audit in same transaction. Replaying a successful matching payment may return receipt even after cutoff; never create new payment then.

## B8. Staff roles, audit and integrity

Administrator manages users, group membership, default rates, all operational/finance/report functions and full audit log, subject to same domain constraints (not bypassing them). Operations manages trips, ports, inventory, permitted catalog metadata, and views reservations/manifests/operational analytics; cannot edit standard rates or record payments. Finance sees reservations as needed for payment work, records offline payments, views outstanding balances, ledger and financial analytics; cannot edit trip schedule or passenger profiles. All three have dedicated workspaces. No Public Website or Explore Cruises in employee sidebars; no customer booking or personal traveller functions while signed in as staff. Guests can browse public website, customers browse and book. Do not rely on menus for security.

Audit significant writes: staff provisioning/role/status, profile changes, standard/draft fare changes, publication/cancellation/lifecycle, booking create/edit/cancel, package addition, payment. Store actor (nullable only for system), action, entity key, time, safe old/new JSON or summary; cancellation snapshot must preserve room/member/package details. Do not log credentials, payment tokens or excessive PII. Audit append-only; admin read-only access. Restrict direct DML so every mutation follows locking and authorization. See 04 O3–O6.

## B9. Assessment, evidence and extra credit

Part 2 assignment: 100 points, 20% course weight; demo 80, report 20. All three team members attend remote demo and know code/design; show running application, meaningful data, actual source and RDBMS behavior. Report PDF only on Brightspace before professor's deadline, with course/section, names/IDs/date, TOC, executive summary (about page), logical/relational models and assumptions, software, actual MySQL DDL, list/count of all tables, screenshots, security details, lessons learned/reflections; six business SQLs with query, actual results, business question, proper alias/functions/sorting. Include work distribution and concurrency evidence. No invented figures. Check course site for deadline/demo slots.

Q1 ≥3 tables joined; Q2 multi-row subquery; Q3 correlated subquery; Q4 set operator; Q5 inline view/WITH; Q6 top/bottom N. See 04 O2. REST style recommended by assignment. SQL injection/XSS prevention, transactions, concurrency and deadlock handling mandatory; professor's lecture `FOR UPDATE WAIT` demonstrated with MySQL equivalent (confirm dialect requirement if needed). Extra credit up to 6% of earned Part 2 score, only for Part 2 (overflow above 100 handled per assignment). Prioritize actual before/after index experiment, charts, stored routines/UDFs, password reset/security, audit history; Docker setup optional. Avoid overengineering. Original rubric source pages 1–3, Part 1 pages with original assumptions and DDL; report recorded 15 ports vs business case 35; the supplied seed contains 35 illustrative ports (not a verified original export). The minimal seed is for initial development, not sufficient evidence for every report; add targeted test/analytics fixtures later, keep synthetic benchmark data separate, and report actual dataset counts rather than historical Part 1 counts. See 02 D5 and 04 O8.
